# Copyright 2026 Gijs Bos
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


"""The Library editor: create, edit and remove a sequence of the folder's own
`sequences.toml` from the app (spec 6.10). Re-exported by `sequences`.

The file is often written by hand, so the editor never rewrites it whole. It
finds the `[[sequence]]` block of the sequence being edited (`blocks`), puts a
freshly written block (`dump`) in its place or at the end, and keeps every
other byte. It then proves the result: the file read as TOML, with the edited
sequence left out, must be what it was before, and the edited sequence must
read back as written. Anything else is refused with the reason; nothing is ever
changed silently. A form carries `base`, the file's fingerprint when it was
opened, so a file changed meanwhile (by hand, or in another window) is refused
too.

Running enrolments never read the definition again (they run from their own
snapshot), except while one is being prepared: its AI steps read the step's
framework. A sequence with an enrolment being prepared cannot be edited or
removed until it is in Review."""

from __future__ import annotations

import hashlib
import re
import tomllib
from collections import Counter
from collections.abc import Mapping
from pathlib import Path

from hermitcrm import sequences
from hermitcrm.sequences import (FILENAME, LANGUAGES, MAX_STEPS, TEXT_FIELDS, TEXT_TYPES,
                                 SequenceError, SequenceProblems)

SEQUENCE_KEYS = ("id", "name", "approach", "pool", "call_stops", "track_opens")
STEP_KEYS = ("type", "wait_days", "skip_after_days", "mode", "text", "thread", "action",
             "title", "brief", "framework", "subject", "body", "pitch")
LAYOUT = ("the file is laid out in a way the Library cannot edit safely; "
          "edit it by hand")
STALE = (f"{FILENAME} changed since this form was opened (by hand, or in another "
         "window); open it again")
# A control character other than tab and new line, or DEL: TOML cannot hold it
# as it is, and no text of a sequence needs it.
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


# ------------------------------------------------------------------ the table


def _texts_value(texts: dict):
    if list(texts) == [""]:
        return texts[""]
    return {lang: texts[lang] for lang in LANGUAGES if lang in texts}


def table_of(seq: sequences.Sequence) -> dict:
    """The TOML table of `seq`: what `dump` writes, and what `parse` reads back
    as the same sequence. Keys `parse` would ignore are left out."""
    table: dict = {"id": seq.id, "name": seq.name}
    if seq.approach:
        table["approach"] = seq.approach
    table["pool"] = seq.pool
    table["call_stops"] = list(seq.call_stops)
    if seq.track_opens:
        table["track_opens"] = True
    steps = []
    first_email = True
    for s in seq.steps:
        step: dict = {"type": s.type, "wait_days": s.wait_days}
        if s.skip_after_days is not None:
            step["skip_after_days"] = s.skip_after_days
        if s.type == "email":
            step["mode"] = s.mode
        if s.type in TEXT_TYPES:
            step["text"] = s.text
        if s.type == "email":
            if not first_email:          # the first email always starts the thread
                step["thread"] = s.thread
            first_email = False
        if s.type == "linkedin":
            step["action"] = s.action
        if s.type == "task":
            step["title"] = s.title
        if s.brief:
            step["brief"] = s.brief
        if s.framework:
            step["framework"] = s.framework
        for key in TEXT_FIELDS:
            texts = getattr(s, key)
            if texts:
                step[key] = _texts_value(texts)
        steps.append(step)
    table["step"] = steps
    return table


def _string(value: str) -> str:
    from hermitcrm.setup import toml_value
    # toml_value writes JSON escapes, which TOML reads; JSON leaves DEL as it
    # is and TOML does not allow it raw.
    return toml_value(value).replace("\x7f", "\\u007f")


def _value(value) -> str:
    from hermitcrm.setup import toml_value
    if isinstance(value, str):
        return _string(value)
    if isinstance(value, dict):         # a text by language, in LANGUAGES order
        other = [k for k in value if k not in LANGUAGES]
        if other:
            raise ValueError(f"language {other[0]!r} (known: {', '.join(LANGUAGES)})")
        return "{" + ", ".join(f"{k} = {_string(value[k])}" for k in LANGUAGES
                               if k in value) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_value(v) for v in value) + "]"
    return toml_value(value)


def dump(table: dict) -> str:
    """One `[[sequence]]` block for `table`, ending with one newline. The same
    table always gives the same text: keys in a fixed order, steps indented."""
    unknown = [k for k in table if k not in SEQUENCE_KEYS and k != "step"]
    unknown += [k for step in table.get("step", []) for k in step if k not in STEP_KEYS]
    if unknown:
        raise ValueError(f"keys a sequence does not have: {', '.join(unknown)}")
    lines = ["[[sequence]]"]
    for key in SEQUENCE_KEYS:
        if key == "call_stops":
            lines.append(f"call_stops = {_value(list(table.get(key, [])))}")
        elif key in table:
            lines.append(f"{key} = {_value(table[key])}")
    for step in table.get("step", []):
        lines += ["", "  [[sequence.step]]"]
        lines += [f"  {key} = {_value(step[key])}" for key in STEP_KEYS if key in step]
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ the form

_STEP_FIELD = re.compile(r"step-(\d{1,3})-type")


def _values(form: Mapping, key: str) -> list:
    if hasattr(form, "getlist"):
        return list(form.getlist(key))
    value = form.get(key)
    if value is None:
        return []
    return list(value) if isinstance(value, (list, tuple)) else [value]


def table_from_form(form: Mapping[str, str]) -> tuple[dict, list[str]]:
    """The sequence table the editor form describes, and the form's own problems
    (what `parse` cannot see because the table could not hold it). A number
    that is not a whole number stays as typed, so the form shows it again."""
    problems: list[str] = []

    def text(key: str, where: str) -> str:
        value = form.get(key)
        if isinstance(value, (list, tuple)):
            value = value[-1] if value else ""
        if not isinstance(value, str):
            return ""
        value = value.replace("\r\n", "\n").replace("\r", "\n")
        if _CONTROL.search(value):
            problems.append(f"{where}: a control character (a text holds letters, "
                            "tabs and new lines)")
        return value

    def number(key: str, where: str, name: str, blank):
        value = text(key, where).strip()
        if not value:
            return blank
        if re.fullmatch(r"[0-9]{1,6}", value):
            return int(value)
        problems.append(f"{where}: {name} is a whole number")
        return value

    table: dict = {"id": text("id", "id").strip(), "name": text("name", "name").strip()}
    approach = text("approach", "approach").strip()
    if approach:
        table["approach"] = approach
    table["pool"] = text("pool", "pool").strip() or "main"
    stops = [s.strip() for s in _values(form, "call_stops") if isinstance(s, str) and s.strip()]
    if not stops and "call_stops_present" not in form:
        stops = ["conversation"]
    for s in stops:
        if _CONTROL.search(s):
            problems.append("call_stops: a control character")
    table["call_stops"] = list(dict.fromkeys(stops))
    if text("track_opens", "track_opens").strip().lower() in ("true", "1", "on", "yes"):
        table["track_opens"] = True
    numbers = sorted({int(m.group(1)) for key in form.keys()
                      if (m := _STEP_FIELD.fullmatch(str(key)))})
    if len(numbers) > MAX_STEPS:
        problems.append(f"{len(numbers)} steps; at most {MAX_STEPS}")
    steps = []
    for at, n in enumerate(numbers, start=1):
        where, f = f"step {at}", f"step-{n}-"
        kind = text(f + "type", where).strip()
        step: dict = {"type": kind,
                      "wait_days": number(f + "wait_days", where, "wait_days", 0)}
        skip = number(f + "skip_after_days", where, "skip_after_days", None)
        if skip is not None:
            step["skip_after_days"] = skip
        if kind == "email":
            step["mode"] = text(f + "mode", where).strip() or "auto"
        if kind in TEXT_TYPES:
            step["text"] = text(f + "text", where).strip() or "template"
        if kind == "email":
            thread = text(f + "thread", where).strip()
            if thread:
                step["thread"] = thread
        if kind == "linkedin":
            step["action"] = text(f + "action", where).strip() or "connect"
        if kind == "task":
            step["title"] = text(f + "title", where).strip()
        brief = text(f + "brief", where)
        if brief.strip():
            step["brief"] = brief
        framework = text(f + "framework", where).strip()
        if framework:           # chosen on an AI step; carried as it is on any other
            step["framework"] = framework
        for key in text_fields(kind):
            one = text(f + key, where)
            per = {lang: v for lang in LANGUAGES
                   if (v := text(f"{f}{key}-{lang}", where)).strip()}
            if one.strip() and per:
                problems.append(f"{where}: {key}: one text for every language, or a text "
                                "per language, not both")
                step[key] = {"": one, **per}
            elif one.strip():
                step[key] = one
            elif per:
                step[key] = per
        steps.append(step)
    table["step"] = steps
    return table, problems


def text_fields(kind: str) -> tuple[str, ...]:
    return {"email": ("subject", "body"), "linkedin": ("body", "pitch"),
            "whatsapp": ("body",)}.get(kind, ())


# ------------------------------------------------------------------ the file


def _header(line: str) -> tuple[bool, str] | None:
    """(is `[[sequence]]` itself, first key of the header) for a table header
    line, as tomllib reads it; None when tomllib cannot read the line alone."""
    try:
        data = tomllib.loads(line.rstrip("\r"))
    except tomllib.TOMLDecodeError:
        return None
    if len(data) != 1:
        return None
    first = next(iter(data))
    whole = line.lstrip().startswith("[[") and data == {first: [{}]}
    return whole and first == "sequence", first


def _scan(line: str, quote: str, depth: int) -> tuple[str, int, bool]:
    """Carry the open multi-line string (`quote`) and bracket depth of a value
    over one line. Also says whether the line holds anything but a comment."""
    i, content = 0, bool(quote) or depth > 0
    while i < len(line):
        if quote == '"""':
            if line[i] == "\\":
                i += 2
                continue
            if line.startswith('"""', i):
                quote = ""
                i += 3
                while i < len(line) and line[i] == '"':     # up to two quotes before it
                    i += 1
                continue
            i += 1
            continue
        if quote == "'''":
            end = line.find("'''", i)
            if end < 0:
                break
            quote, i = "", end + 3
            while i < len(line) and line[i] == "'":
                i += 1
            continue
        ch = line[i]
        if ch == "#":
            break
        if not ch.isspace():
            content = True
        if line.startswith('"""', i) or line.startswith("'''", i):
            quote, i = line[i:i + 3], i + 3
            continue
        if ch == '"':
            i += 1
            while i < len(line) and line[i] != '"':
                i += 2 if line[i] == "\\" else 1
        elif ch == "'":
            end = line.find("'", i + 1)
            i = len(line) if end < 0 else end
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth = max(0, depth - 1)
        i += 1
    return quote, depth, content


def blocks(text: str) -> list[tuple[int, int, str]]:
    """(start, end, id) of each top-level `[[sequence]]` block of `text`: from
    its header line to its last line that holds more than a comment, so the
    comments and blank lines before the next table stay outside it. A header is
    any line tomllib reads as the `sequence` array of tables; a block goes on
    through `[[sequence.step]]` and `[sequence.…]` sub-tables and ends at the
    next other header. Lines are split on \\n only (a \\r stays in its line)."""
    found: list[list] = []
    quote, depth, offset = "", 0, 0
    current = None
    for line in text.split("\n"):
        start, offset = offset, offset + len(line) + 1
        end = min(offset, len(text))
        if not quote and depth == 0 and line.lstrip().startswith("["):
            head = _header(line)
            if head is not None and head[0]:
                current = [start, end]
                found.append(current)
            elif head is not None and head[1] == "sequence" and current is not None:
                current[1] = end
            else:
                current = None
            continue
        quote, depth, content = _scan(line, quote, depth)
        if content and current is not None:
            current[1] = end
    out = []
    for start, end in found:
        try:
            raw = tomllib.loads(text[start:end]).get("sequence", [{}])[0]
            sid = raw.get("id")
        except (tomllib.TOMLDecodeError, AttributeError, IndexError, KeyError):
            sid = None
        out.append((start, end, sid if isinstance(sid, str) else ""))
    return out


def _path(root) -> Path:
    return Path(root) / FILENAME


def _bytes(root) -> bytes | None:
    path = _path(root)
    if not path.is_file():
        return None
    try:
        return path.read_bytes()
    except OSError as exc:
        raise SequenceProblems([f"{FILENAME} cannot be read ({exc})"]) from None


def _hash(data: bytes | None) -> str:
    return "" if data is None else hashlib.sha256(data).hexdigest()


def _decode(data: bytes | None) -> str:
    """The file as it is (no newline translation); "" if there is none."""
    try:
        return "" if data is None else data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SequenceProblems([f"{FILENAME} cannot be read ({exc})"]) from None


def _read(root) -> str:
    return _decode(_bytes(root))


def fingerprint(root) -> str:
    """What a form carries as `base`: a hash of the file's bytes, "" when there
    is no file."""
    return _hash(_bytes(root))


class _File:
    """The folder's file, read and checked: its text, its TOML, its blocks by id."""

    def __init__(self, root):
        data = _bytes(root)
        self.fingerprint = _hash(data)
        self.text = _decode(data)
        try:
            self.data = tomllib.loads(self.text)
        except tomllib.TOMLDecodeError as exc:
            raise SequenceProblems([f"{FILENAME} is not valid TOML ({exc}); fix it by hand "
                                    "first"]) from None
        raw = self.data.get("sequence", [])
        if not isinstance(raw, list) or not all(isinstance(t, dict) for t in raw):
            raise SequenceProblems([f"{FILENAME}: sequence is not an array of "
                                    "[[sequence]] tables; fix it by hand first"])
        self.tables = raw
        self.blocks = blocks(self.text)
        if len(self.blocks) != len(raw):
            raise SequenceProblems([LAYOUT])
        for (start, end, _), table in zip(self.blocks, raw):
            try:
                alone = tomllib.loads(self.text[start:end]).get("sequence")
            except tomllib.TOMLDecodeError:
                alone = None
            if alone != [table]:
                raise SequenceProblems([LAYOUT])
        twice = [sid for sid, n in Counter(t.get("id") for t in raw
                                          if isinstance(t.get("id"), str)).items() if n > 1]
        if twice:
            raise SequenceProblems([f"sequence '{sid}' is defined twice in {FILENAME}; fix it "
                                    "by hand first" for sid in twice])
        self.ids = [t.get("id") for t in raw]

    def block(self, sid: str) -> tuple[int, int, str] | None:
        return next((b for b in self.blocks if b[2] == sid), None)

    def table(self, sid: str) -> dict | None:
        return next((t for t in self.tables if t.get("id") == sid), None)

    @property
    def newline(self) -> str:
        crlf = self.text.count("\r\n")
        return "\r\n" if crlf and crlf == self.text.count("\n") else "\n"


def _shipped_tables() -> list[dict]:
    try:
        raw = tomllib.loads(sequences.default_text()).get("sequence", [])
    except tomllib.TOMLDecodeError:
        return []
    return [t for t in raw if isinstance(t, dict)] if isinstance(raw, list) else []


def _shipped_ids() -> set[str]:
    return {t.get("id") for t in _shipped_tables() if isinstance(t.get("id"), str)}


def origin(root, sid: str) -> str:
    """"folder" (yours), "override" (yours, in place of a shipped one with its id),
    "shipped" (only the shipped one), or "" (no such sequence). Reads the file's
    TOML only; a file that is not valid TOML holds nothing here."""
    try:
        data = tomllib.loads(_read(root))
        mine = data.get("sequence", [])
        mine = {t.get("id") for t in mine if isinstance(t, dict)} if isinstance(mine, list) \
            else set()
    except (tomllib.TOMLDecodeError, SequenceProblems):
        mine = set()
    shipped = _shipped_ids()
    if sid in mine:
        return "override" if sid in shipped else "folder"
    return "shipped" if sid in shipped else ""


def _unknown_keys(table: dict) -> list[str]:
    out = [k for k in table if k not in SEQUENCE_KEYS and k != "step"]
    steps = table.get("step", [])
    for n, step in enumerate(steps if isinstance(steps, list) else [], start=1):
        if isinstance(step, dict):
            out += [f"step {n} {k}" for k in step if k not in STEP_KEYS]
    return out


def _preparing(root, ids) -> tuple[int, int]:
    """The enrolments of `ids` that are `preparing`: (being prepared, failed).
    A failed one stays `preparing` with the reason in `stop_note` (seqrun.prepare)."""
    from hermitcrm import enrolments
    found = [e for e in enrolments.every(root) if e.state == "preparing" and e.sequence in ids]
    failed = sum(1 for e in found if e.stop_note)
    return len(found) - failed, failed


def _preparing_problem(counts: tuple[int, int]) -> str:
    running, failed = counts
    out = []
    if running:
        out.append(f"{running} enrolment{'s' if running != 1 else ''} of this sequence "
                   f"{'are' if running != 1 else 'is'} being prepared (the AI reads the "
                   "sequence while it writes); edit it once they are in Review")
    if failed:
        one = failed == 1
        out.append(f"preparing failed for {failed} enrolment{'' if one else 's'} of this "
                   f"sequence: prepare {'it' if one else 'them'} again or decline "
                   f"{'it' if one else 'them'} in Review")
    return "; ".join(out)


def _mine(problems: list[str], sid: str) -> list[str]:
    """The problems of sequence `sid`, without the file and sequence prefix."""
    prefix = re.compile(rf"^[^:]*: sequence '{re.escape(sid)}'(?::| )\s*")
    return [prefix.sub("", p) for p in problems if f"sequence '{sid}'" in p]


def editable(root, sid: str) -> str:
    """"" when the editor can open `sid`; else why not, in plain words."""
    try:
        file = _File(root)
    except SequenceProblems as exc:
        return str(exc)
    table = file.table(sid)
    shipped = next((t for t in _shipped_tables() if t.get("id") == sid), None)
    if table is None and shipped is None:
        return f"no sequence '{sid}'"
    outcomes, custom = sequences.parse_args(root)
    if table is not None:
        lib = sequences.parse(file.text, outcomes, custom_fields=custom)
    else:
        table = shipped
        lib = sequences.parse(sequences.default_text(), outcomes, filename=sequences.SHIPPED,
                              custom_fields=custom)
    mine = _mine(lib.problems, sid)
    if mine:
        return f"fix it in {FILENAME}: " + "; ".join(mine)
    unknown = _unknown_keys(table)
    if unknown:
        return (f"it has keys the Library does not edit ({', '.join(unknown)}); edit it in "
                f"{FILENAME}")
    preparing = _preparing(root, {sid})
    if any(preparing):
        return _preparing_problem(preparing)
    return ""


# ------------------------------------------------------------------ writing


def _without(data: dict, sid: str | None) -> tuple[dict, list]:
    rest = {k: v for k, v in data.items() if k != "sequence"}
    return rest, [t for t in data.get("sequence", []) if sid is None or t.get("id") != sid]


def _write(store, text: str, message: str) -> None:
    from hermitcrm import safewrite
    with store.batch(message):
        safewrite.write_text(_path(store.root), text)
        store.notify(message, [FILENAME])


def save(store, table: dict, *, old_id: str = "", base: str = "") -> str:
    """Write `table` as a sequence of the folder's `sequences.toml`: in place of
    `old_id`'s block when the file has one, else at the end (a new sequence, or
    your own version of a shipped one). Returns the commit message, or "" when
    the sequence reads the same as before (nothing is written). Raises
    SequenceProblems, writing nothing, when: the file is not valid TOML, its
    `sequence` is not an array of tables or is laid out so its blocks cannot be
    found, an id is in it twice, `base` is not the file's fingerprint, the
    sequence has an enrolment being prepared, another sequence of the file has
    the new id, a shipped id is taken by a form that did not start from it, the
    old block holds keys the editor does not know, the sequence does not read
    back as written or has a problem `load` would report (or adds one), seqrun
    would not enrol it (`_usable`, `_check_frameworks`), or anything else in
    the file reads differently afterwards."""
    from hermitcrm import seqrun
    root = Path(store.root)
    new_id = table.get("id") if isinstance(table.get("id"), str) else ""
    with store.lock:
        file = _File(root)
        if base != file.fingerprint:
            raise SequenceProblems([STALE])
        shipped = _shipped_ids()
        mine = set(file.ids)
        if old_id and old_id not in mine and old_id not in shipped:
            raise SequenceProblems([f"no sequence '{old_id}' any more"])
        if new_id != old_id and new_id in mine:
            raise SequenceProblems([f"a sequence '{new_id}' is already in {FILENAME}; "
                                    "pick another id"])
        if new_id in shipped and new_id not in mine and old_id != new_id:
            raise SequenceProblems([f"'{new_id}' is the id of a shipped sequence; open that "
                                    "one in the Library to make your own version of it"])
        if old_id in mine:
            unknown = _unknown_keys(file.table(old_id))
            if unknown:
                raise SequenceProblems([f"it has keys the Library does not edit "
                                        f"({', '.join(unknown)}); edit it in {FILENAME}"])
        preparing = _preparing(root, {old_id, new_id} - {""})
        if any(preparing):
            raise SequenceProblems([_preparing_problem(preparing)])
        try:
            block = dump(table)
        except (ValueError, TypeError) as exc:
            raise SequenceProblems([str(exc)]) from None
        written = tomllib.loads(block)["sequence"][0]
        nl = file.newline
        block = block.replace("\n", nl)
        current = file.text
        if old_id in mine:
            start, end, _ = file.block(old_id)
            new = current[:start] + block + current[end:]
        else:
            sep = ("" if not current or current.endswith(nl + nl)
                   else nl if current.endswith("\n") else nl + nl)
            new = current + sep + block
        try:
            new_data = tomllib.loads(new)
        except tomllib.TOMLDecodeError:
            raise SequenceProblems([LAYOUT]) from None
        before = _without(file.data, old_id if old_id in mine else None)
        if _without(new_data, new_id) != before or \
                [t for t in new_data.get("sequence", []) if t.get("id") == new_id] != [written]:
            raise SequenceProblems([LAYOUT])
        outcomes, custom = sequences.parse_args(root)
        lib_now = sequences.parse(current, outcomes, custom_fields=custom)
        lib_new = sequences.parse(new, outcomes, custom_fields=custom)
        if new_id not in lib_new.sequences:
            raise SequenceProblems(_mine(lib_new.problems, new_id)
                                   or [p for p in lib_new.problems if p not in lib_now.problems]
                                   or ["the sequence cannot be read back"])
        added = [p for p in lib_new.problems if p not in lib_now.problems]
        if added:
            raise SequenceProblems(added)
        seq = lib_new.sequences[new_id]
        try:
            seqrun._usable(lib_new, new_id)
            seqrun._check_frameworks(root, seq)
        except SequenceError as exc:
            raise SequenceProblems([str(exc)]) from None
        if old_id == new_id:
            if old_id in mine:
                was = lib_now.sequences.get(old_id)
            else:
                was = sequences.parse(sequences.default_text(), outcomes,
                                      filename=sequences.SHIPPED,
                                      custom_fields=custom).sequences.get(old_id)
            if was == seq:
                return ""
        message = f"sequences: {new_id} saved"
        _write(store, new, message)
        return message


def remove(store, sid: str, *, base: str) -> str:
    """Take sequence `sid` out of the folder's `sequences.toml`, with the blank
    lines that set its block apart. A shipped sequence with that id comes back.
    Returns the commit message; raises SequenceProblems, writing nothing."""
    root = Path(store.root)
    with store.lock:
        file = _File(root)
        if base != file.fingerprint:
            raise SequenceProblems([STALE])
        if sid not in file.ids:
            if sid in _shipped_ids():
                raise SequenceProblems([f"'{sid}' is a shipped sequence: there is nothing of "
                                        f"yours to remove"])
            raise SequenceProblems([f"no sequence '{sid}' in {FILENAME}"])
        preparing = _preparing(root, {sid})
        if any(preparing):
            raise SequenceProblems([_preparing_problem(preparing)])
        current = file.text
        start, end, _ = file.block(sid)
        if current[end:].strip() == "":         # the last block: the blank lines before it go
            before = re.findall(r"[^\n]*\n", current[:start])
            while before and not before[-1].strip():
                start -= len(before.pop())
            end = len(current)
        else:                                   # else the blank lines after it go
            while True:
                nxt = current.find("\n", end)
                if nxt < 0 or current[end:nxt].strip():
                    break
                end = nxt + 1
        new = current[:start] + current[end:]
        try:
            new_data = tomllib.loads(new)
        except tomllib.TOMLDecodeError:
            raise SequenceProblems([LAYOUT]) from None
        if _without(new_data, None) != _without(file.data, sid):
            raise SequenceProblems([LAYOUT])
        message = f"sequences: {sid} removed"
        _write(store, new, message)
        return message
