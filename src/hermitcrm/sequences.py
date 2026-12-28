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


"""Sequence definitions: `sequences.toml` (spec 6.1).

A sequence is a reusable plan of steps (email, call, LinkedIn, WhatsApp, task).
The shipped library is `default_sequences.toml` in the package; a sequence in
the data folder's own `sequences.toml` replaces a shipped one with the same id
as a whole (no deep merge: a sequence is one plan). A sequence with a problem
is left out of the library and its problems are listed for `hermitcrm check`;
it can then not be used for a new enrolment, and a running enrolment never
reads the definition again (it runs from its own snapshot, enrolments.py).

Template texts are one string for every language, or a table by language
(`en`, `de`, `nl`, `fr`). Fields are `{first}`, `{last}`, `{company}`,
`{title}`, `{owner_first_name}`, `{owner_name}` and the folder's own fields
that are marked for messaging; `{{` and `}}` are literal braces.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field, replace
from importlib import resources
from pathlib import Path

FILENAME = "sequences.toml"
SHIPPED = "default_sequences.toml"
STEP_TYPES = ("email", "call", "linkedin", "whatsapp", "task")
TEXT_TYPES = ("email", "linkedin", "whatsapp")
MODES = ("auto", "manual")
TEXTS = ("ai", "template")
THREADS = ("reply", "new")
ACTIONS = ("connect", "message")
LANGUAGES = ("en", "de", "nl", "fr")
FIELDS = ("first", "last", "company", "title", "owner_first_name", "owner_name")
MAX_STEPS, MAX_WAIT_DAYS, MAX_SKIP_AFTER = 12, 60, 30
ID = re.compile(r"^[a-z0-9][a-z0-9-]*$")
ID_MAX = 40
TEXT_FIELDS = ("subject", "body", "pitch")
# `{{` and `}}` are literal braces; `{name}` is a field.
_TOKEN = re.compile(r"\{\{|\}\}|\{([^{}]*)\}")


class SequenceError(Exception):
    """A sequence cannot be used, or a text cannot be rendered: plain words."""


class SequenceProblems(SequenceError):
    """The Library editor refused a save or a remove: every reason, in `problems`."""

    def __init__(self, problems: list[str]):
        self.problems = list(problems)
        super().__init__("; ".join(self.problems))


@dataclass(frozen=True)
class Step:
    n: int                      # 1-based
    type: str
    wait_days: int = 0
    skip_after_days: int | None = None
    mode: str = "auto"          # email only
    text: str = ""              # "ai" | "template"; "" for call and task
    brief: str = ""
    framework: str = ""
    thread: str = "reply"       # email only; the first email is always "new"
    action: str = "connect"     # linkedin only
    title: str = ""             # task only
    subject: dict = field(default_factory=dict)   # language -> text; "" = every language
    body: dict = field(default_factory=dict)
    pitch: dict = field(default_factory=dict)
    # Email only: files that go with the mail, as paths inside the data folder that
    # may use template fields (a per-person screenshot, say). Read at enrol time.
    files: tuple[str, ...] = ()

    @property
    def is_auto_email(self) -> bool:
        return self.type == "email" and self.mode == "auto"


@dataclass(frozen=True)
class Sequence:
    id: str
    name: str
    approach: str = ""
    pool: str = "main"
    call_stops: tuple[str, ...] = ("conversation",)
    track_opens: bool = False
    # The person's own choice in sequences.toml: an enrolment whose texts pass
    # every check is approved when it is enrolled, so its emails go out on their
    # days without a click. Off unless set.
    auto_approve: bool = False
    steps: tuple[Step, ...] = ()

    @property
    def has_ai(self) -> bool:
        return any(s.text == "ai" for s in self.steps)

    @property
    def types(self) -> list[str]:
        return [s.type for s in self.steps]

    def text(self, step: Step, field_name: str, language: str) -> str | None:
        """The step's `subject`, `body` or `pitch` in `language`: that language's
        text, else the text for every language, else None."""
        texts = getattr(step, field_name)
        if language in texts:
            return texts[language]
        return texts.get("")


@dataclass
class Library:
    sequences: dict[str, Sequence] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)   # "sequences.toml: sequence 'x' step 2: ..."

    def get(self, sid: str) -> Sequence | None:
        return self.sequences.get(sid)


def default_text() -> str:
    return resources.files("hermitcrm").joinpath(SHIPPED).read_text(encoding="utf-8")


def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def fields_in(text: str) -> list[str]:
    """The `{field}` names a template uses, in order, once each."""
    out: list[str] = []
    for m in _TOKEN.finditer(text or ""):
        name = m.group(1)
        if name is not None and name not in out:
            out.append(name)
    return out


def stray_brace(text: str) -> bool:
    """A `{` or `}` that is neither a field nor a doubled literal brace: a typo
    such as `{first` that would otherwise go out as it is."""
    return bool(re.search(r"[{}]", _TOKEN.sub("", text or "")))


STRAY = "a lone { or } (a field is {name}; write {{ or }} for a brace itself)"


def render(template: str, fields: dict[str, str]) -> str:
    """`template` with every `{field}` filled from `fields`. An unknown field or
    an empty value raises SequenceError: a text with a hole is never written.
    So does a lone brace."""
    if stray_brace(template):
        raise SequenceError(STRAY)

    def fill(m: re.Match) -> str:
        whole = m.group(0)
        if whole == "{{":
            return "{"
        if whole == "}}":
            return "}"
        name = m.group(1)
        if name not in fields:
            raise SequenceError(f"unknown field {{{name}}}")
        value = fields[name]
        if value is None or not str(value).strip():
            raise SequenceError(f"{{{name}}} is empty for this contact")
        return str(value)
    return _TOKEN.sub(fill, template or "")


def _texts(value, where: str, problems: list[str]) -> dict:
    """A template text: one string, or a table by language."""
    if value is None:
        return {}
    if isinstance(value, str):
        return {"": value} if value.strip() else {}
    if isinstance(value, dict):
        out = {}
        for lang, text in value.items():
            if lang not in LANGUAGES:
                problems.append(f"{where}: language '{lang}' (known: {', '.join(LANGUAGES)})")
            elif not isinstance(text, str):
                problems.append(f"{where}: the {lang} text must be text")
            elif text.strip():
                out[lang] = text
        return out
    problems.append(f"{where}: must be text, or a table by language")
    return {}


def _step(table, n: int, sid: str, first_email: bool, filename: str,
          known_fields: frozenset[str]) -> tuple[Step | None, list[str]]:
    where = f"{filename}: sequence '{sid}' step {n}"
    problems: list[str] = []
    if not isinstance(table, dict):
        return None, [f"{where}: a step is a table of keys"]

    def bad(what: str) -> None:
        problems.append(f"{where}: {what}")

    def text(key: str) -> str:
        value = table.get(key, "")
        if not isinstance(value, str):
            bad(f"{key} must be text")
            return ""
        return value

    def choice(key: str, known: tuple[str, ...], default: str) -> str:
        value = table.get(key, default)
        if not isinstance(value, str) or value not in known:
            bad(f"{key} '{value}' (known: {', '.join(known)})")
            return default
        return value

    kind = table.get("type")
    if not isinstance(kind, str) or kind not in STEP_TYPES:
        bad(f"type '{kind}' (known: {', '.join(STEP_TYPES)})")
        return None, problems
    wait = table.get("wait_days", 0)
    if not _whole(wait) or not 0 <= wait <= MAX_WAIT_DAYS:
        bad(f"wait_days is a whole number from 0 to {MAX_WAIT_DAYS}")
        wait = 0
    mode = choice("mode", MODES, "auto") if kind == "email" else "auto"
    skip = table.get("skip_after_days")
    if skip is not None:
        if not _whole(skip) or not 1 <= skip <= MAX_SKIP_AFTER:
            bad(f"skip_after_days is a whole number from 1 to {MAX_SKIP_AFTER}")
            skip = None
        elif kind == "email" and mode == "auto":
            bad("skip_after_days is for a step a person does, not an automatic email")
            skip = None
    texts = {"subject": {}, "body": {}, "pitch": {}}
    how, brief = "", text("brief")
    thread, action, title, framework = "reply", "connect", "", text("framework")
    if kind in TEXT_TYPES:
        how = choice("text", TEXTS, "template")
        for key in TEXT_FIELDS:
            texts[key] = _texts(table.get(key), f"{where}: {key}", problems)
        if kind == "email":
            thread = "new" if first_email else choice("thread", THREADS, "reply")
        if kind == "linkedin":
            action = choice("action", ACTIONS, "connect")
        if how == "template":
            if not texts["body"]:
                bad("body is required for a template text")
            if kind == "email" and thread == "new" and not texts["subject"]:
                bad("subject is required on the first email and on a new thread")
            for key in TEXT_FIELDS:
                for lang, value in texts[key].items():
                    if stray_brace(value):
                        bad(f"{key}: {STRAY}")
                    for name in fields_in(value):
                        if name not in known_fields:
                            bad(f"{key}: unknown field {{{name}}}")
        elif how == "ai" and not brief.strip():
            bad("brief is required for an AI text")
        if how == "ai" and kind == "whatsapp":
            bad("a WhatsApp text is a template (the AI drafts emails and LinkedIn texts)")
    files: list[str] = []
    raw_files = table.get("files", [])
    if not isinstance(raw_files, list) or not all(isinstance(f, str) and f.strip()
                                                  for f in raw_files):
        bad("files is a list of paths inside the data folder")
    elif raw_files:
        if kind != "email" or how != "template":
            bad("files are for an email step with a template text")
        for f in raw_files:
            if f.startswith(("/", "~")) or ".." in f.replace("\\", "/").split("/"):
                bad(f"files: {f!r} must be a path inside the data folder")
            if stray_brace(f):
                bad(f"files: {STRAY}")
            for name in fields_in(f):
                if name not in known_fields:
                    bad(f"files: unknown field {{{name}}}")
            files.append(f.strip())
    if kind == "task":
        title = text("title")
        if not title.strip():
            bad("title is required on a task step")
    if problems:
        return None, problems
    return Step(n=n, type=kind, wait_days=wait, skip_after_days=skip, mode=mode, text=how,
                brief=brief, framework=framework, thread=thread, action=action,
                title=title, files=tuple(files), **texts), []


def _sequence(table, filename: str, call_outcomes: tuple[str, ...],
              known_fields: frozenset[str]) -> tuple[Sequence | None, str, list[str]]:
    if not isinstance(table, dict):
        return None, "", [f"{filename}: a [[sequence]] is a table of keys"]
    sid = table.get("id")
    sid = sid if isinstance(sid, str) else ""
    where = f"{filename}: sequence '{sid}'"
    problems: list[str] = []
    if not ID.fullmatch(sid) or len(sid) > ID_MAX:
        problems.append(f"{where}: the id is lower case letters, digits and hyphens, "
                        f"at most {ID_MAX} characters")
    name = table.get("name")
    if not isinstance(name, str) or not name.strip():
        problems.append(f"{where}: name is required")
        name = ""
    approach = table.get("approach", "")
    if not isinstance(approach, str):
        problems.append(f"{where}: approach must be text")
        approach = ""
    pool = table.get("pool", "main")
    if not isinstance(pool, str) or not pool.strip():
        problems.append(f"{where}: pool must be text")
        pool = "main"
    stops = table.get("call_stops", ["conversation"])
    if not isinstance(stops, list) or not all(isinstance(s, str) for s in stops):
        problems.append(f"{where}: call_stops is a list of call outcomes")
        stops = []
    elif call_outcomes:
        for s in stops:
            if s not in call_outcomes:
                problems.append(f"{where}: call_stops '{s}' is not a call outcome "
                                f"(known: {', '.join(call_outcomes)})")
    track = table.get("track_opens", False)
    if not isinstance(track, bool):
        problems.append(f"{where}: track_opens is true or false")
        track = False
    auto = table.get("auto_approve", False)
    if not isinstance(auto, bool):
        problems.append(f"{where}: auto_approve is true or false")
        auto = False
    raw = table.get("step", [])
    if not isinstance(raw, list) or not raw:
        problems.append(f"{where}: has no steps")
        raw = []
    elif len(raw) > MAX_STEPS:
        problems.append(f"{where}: has {len(raw)} steps; at most {MAX_STEPS}")
        raw = []
    steps: list[Step] = []
    seen_email = False
    for n, step_table in enumerate(raw, start=1):
        is_email = isinstance(step_table, dict) and step_table.get("type") == "email"
        step, errors = _step(step_table, n, sid, is_email and not seen_email, filename,
                             known_fields)
        seen_email = seen_email or is_email
        problems += errors
        if step is not None:
            steps.append(step)
    if problems:
        return None, sid, problems
    return Sequence(id=sid, name=name, approach=approach, pool=pool.strip(),
                    call_stops=tuple(stops), track_opens=track, auto_approve=auto,
                    steps=tuple(steps)), sid, []


def parse(text: str, call_outcomes: tuple[str, ...] = (), *, filename: str = FILENAME,
          custom_fields: tuple[str, ...] = ()) -> Library:
    """Every [[sequence]] in `text`. A file that is not valid TOML is one problem."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        return Library({}, [f"{filename}: not valid TOML ({exc})"])
    raw = data.get("sequence", [])
    if not isinstance(raw, list):
        return Library({}, [f"{filename}: sequence: write each one as a [[sequence]] table"])
    known = frozenset(FIELDS) | frozenset(custom_fields)
    library = Library()
    seen: set[str] = set()
    for table in raw:
        seq, sid, problems = _sequence(table, filename, tuple(call_outcomes), known)
        if sid and sid in seen:
            library.problems.append(f"{filename}: sequence '{sid}' is defined twice")
            library.sequences.pop(sid, None)
            continue
        if sid:
            seen.add(sid)
        library.problems += problems
        if seq is not None:
            library.sequences[seq.id] = seq
    return library


def custom_field_keys(root: Path | str) -> tuple[str, ...]:
    """The folder's own company and contact fields marked for messaging
    (fields.toml). A contact field holds what differs per person, such as a
    personal link."""
    from hermitcrm import fields as fields_mod
    from hermitcrm.messaging import RESERVED_SLOTS
    try:
        defs = fields_mod.load(root)
    except Exception:       # a broken fields.toml is reported by its own check
        return ()
    return tuple(d.key for d in defs if d.applies_to in ("company", "contact") and d.messaging
                 and d.key not in RESERVED_SLOTS and d.key not in FIELDS)


def parse_args(root: Path | str | None,
               config: dict | None = None) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(call_outcomes, custom_fields): what `parse` checks a folder's sequences
    against, exactly as `load` does."""
    if config is None and root is not None:
        from hermitcrm.store import load_config
        try:
            config = load_config(root)
        except Exception:
            config = {}
    from hermitcrm.models import DEFAULT_CALL_OUTCOMES
    outcomes = tuple(str(o) for o in ((config or {}).get("call_outcomes")
                                      or DEFAULT_CALL_OUTCOMES))
    custom = custom_field_keys(root) if root is not None else ()
    return outcomes, custom


def shipped(call_outcomes: tuple[str, ...] = (),
            custom_fields: tuple[str, ...] = ()) -> Library:
    """The shipped library as a folder with these call outcomes reads it. A
    shipped `call_stops` outcome the folder does not have (it renamed or dropped
    `conversation`) is left out, not a problem: the person cannot fix the
    shipped file, and an outcome no call of theirs can have never ends an
    enrolment anyway. Their own copy, made in the Library, picks the folder's."""
    library = parse(default_text(), filename=SHIPPED, custom_fields=custom_fields)
    if call_outcomes:
        for sid, seq in list(library.sequences.items()):
            stops = tuple(s for s in seq.call_stops if s in call_outcomes)
            if stops != seq.call_stops:
                library.sequences[sid] = replace(seq, call_stops=stops)
    return library


def load(root: Path | str | None, config: dict | None = None) -> Library:
    """The shipped library, then the folder's `sequences.toml`: a sequence there
    replaces a shipped one with the same id as a whole."""
    outcomes, custom = parse_args(root, config)
    library = shipped(outcomes, custom)
    path = Path(root) / FILENAME if root is not None else None
    if path is not None and path.is_file():
        try:
            mine = parse(path.read_text(encoding="utf-8"), outcomes, custom_fields=custom)
        except (OSError, UnicodeDecodeError) as exc:
            mine = Library({}, [f"{FILENAME}: cannot be read ({exc})"])
        library.problems += mine.problems
        # A folder sequence with a problem is unusable, also when the shipped
        # library has one with its id: the person meant theirs, not ours.
        for problem in mine.problems:
            m = re.match(rf"{re.escape(FILENAME)}: sequence '([^']*)'", problem)
            if m:
                library.sequences.pop(m.group(1), None)
        library.sequences.update(mine.sequences)
    return library


def validate(root: Path | str) -> list[str]:
    return load(root).problems


# The Library editor (create, edit and remove a folder sequence) lives in
# seqedit.py; its names are part of this module's interface. Looked up when
# first used: seqedit imports this module, in whichever order the two load.
EDITOR = ("blocks", "dump", "editable", "fingerprint", "origin", "remove", "save",
          "table_from_form", "table_of")


def __getattr__(name: str):
    if name in EDITOR:
        from hermitcrm import seqedit
        return getattr(seqedit, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
