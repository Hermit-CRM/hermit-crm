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

"""Data format versions and migrations for a Hermit CRM data folder.

The folder carries a committed ``.hermitcrm-format`` file holding one integer.
A folder without it counts as format 0 when it has ``companies/`` (data from
before versioning) and as the latest format otherwise (nothing to migrate).

Migrations are numbered and idempotent, and never touch an interaction body;
most change front matter only, a few add a file the folder did not have. ``ensure_current`` runs every pending one and records the result in
ONE git commit, so ``git revert <sha>`` undoes an upgrade. A folder newer
than this code is refused with an upgrade hint.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from .models import COUNTRY_CODE_ALIASES, DEFAULT_OUTCOMES, normalise_rule
from . import safewrite
from .store import WriteLock, build_file, split_file
from .updates import UPGRADE_HINT

FORMAT_FILE = ".hermitcrm-format"
LEGACY_FORMAT_FILE = ".owncrm-format"  # before the rename to Hermit CRM
GIT_AUTHOR = ["-c", "user.name=hermitcrm", "-c", "user.email=hermitcrm@localhost"]


class FormatTooNew(Exception):
    """The data folder was written by a newer Hermit CRM."""


@dataclass
class Migration:
    version: int
    title: str
    glob: str                      # files it may touch, relative to the data folder
    apply: Callable[[dict], dict] | None = None   # front matter in, front matter out
    # Some changes are not about front matter at all. A folder step runs after
    # every file pass, is handed the front matter as the run will leave it (not
    # as the disk still has it), and returns the paths it wrote so a dry run can
    # list them like any other change.
    folder: Callable[..., list[str]] | None = None


def _noop(meta: dict) -> dict:
    return meta


def _rename_key(meta: dict, old: str, new: str) -> dict:
    """Rename a key in place (same position); an existing `new` wins."""
    if old not in meta:
        return meta
    if new in meta:
        return {k: v for k, v in meta.items() if k != old}
    return {(new if k == old else k): v for k, v in meta.items()}


def m1_my_score(meta: dict) -> dict:
    return _rename_key(meta, "gijs_score", "my_score")


def m2_country_codes(meta: dict) -> dict:
    country = str(meta.get("country") or "").strip()
    code = COUNTRY_CODE_ALIASES.get(country.upper())
    if not code:
        return meta
    return {**meta, "country": code}


# Legacy spellings of an outcome (matched case-insensitively) and what they
# mean now; "" is "not yet known". Anything else is free text and stays as is.
OUTCOME_ALIASES = {
    "success": "successful", "succesful": "successful", "successful": "successful",
    "unsuccessful": "unsuccessful",
    "pending": "", "unknown": "",
}


def m3_outcome(meta: dict) -> dict:
    """Fold the old `result` verdict (success | unsuccessful) into `outcome`:
    it fills an empty outcome; an outcome already holding a list value wins;
    then `result` goes. Free text in `outcome` is kept verbatim."""
    if "outcome" not in meta and "result" not in meta:
        return meta
    raw = meta.get("outcome")
    outcome = str(raw or "").strip()
    outcome = OUTCOME_ALIASES.get(outcome.lower(), outcome)
    result = str(meta.get("result") or "").strip()
    if result and not outcome:
        outcome = OUTCOME_ALIASES.get(result.lower(), result)
    if outcome == str(raw or "").strip():
        outcome = raw  # unchanged: keep the parsed value (None for an empty key)
    if "outcome" in meta:
        return {k: (outcome if k == "outcome" else v) for k, v in meta.items() if k != "result"}
    # No outcome key at all (hand-written file): it takes the place of `result`.
    return {("outcome" if k == "result" else k): (outcome if k == "result" else v)
            for k, v in meta.items()}


# Stage values renamed since earlier formats (old -> new).
STAGE_RENAMES = {"reached-out": "engaged"}


def m4_stage_engaged(meta: dict) -> dict:
    """Rename the `reached-out` stage to `engaged`, in `stage` and in every
    `stage_history` entry (`from` and `to`)."""
    new = dict(meta)
    stage = str(meta.get("stage") or "").strip()
    if stage in STAGE_RENAMES:
        new["stage"] = STAGE_RENAMES[stage]
    history = meta.get("stage_history")
    if isinstance(history, list):
        entries = []
        for item in history:
            if isinstance(item, dict):
                item = {k: (STAGE_RENAMES.get(v, v) if k in ("from", "to") and isinstance(v, str)
                            else v) for k, v in item.items()}
            entries.append(item)
        if entries != history:
            new["stage_history"] = entries
    return new if new != meta else meta


# The four fields a Hermit CRM used to have built in, with the shape they had.
# A folder that used any of them keeps working because they become definitions:
# the values never move, only the description of them is new.
LEGACY_FIELDS = [
    ("my_score", "my score", "number", ["detail", "board", "companies"],
     "your own 0 to 10"),
    ("fit_score", "fit", "number", ["detail", "board", "companies"], "0 to 100"),
    ("fte_estimate", "FTE estimate", "text", ["detail", "companies"],
     "as written, e.g. ~13"),
    ("ae_count", "AE count", "number", ["detail"], ""),
]


def m5_custom_fields(data_dir: Path, meta_by_path: dict, write: bool) -> list[str]:
    """Describe the four built-in fields this version removed.

    Not one company file is touched: the keys were ordinary YAML before and are
    ordinary YAML now. What changes is that Hermit CRM no longer knows them by
    name, so the folder has to say what they are. A folder that never used them
    gets no fields.toml at all.
    """
    from . import fields as fields_mod

    target = data_dir / fields_mod.FILENAME
    if target.exists():
        return []
    used = set()
    for rel, meta in meta_by_path.items():
        if not rel.endswith("/company.md"):
            continue
        used |= {key for key, _, _, _, _ in LEGACY_FIELDS if key in meta}
    if not used:
        return []
    defs = [fields_mod.FieldDef(key=key, label=label, type=kind, show_in=show_in,
                                help=help_text)
            for key, label, kind, show_in, help_text in LEGACY_FIELDS if key in used]
    if write:
        fields_mod.write(data_dir, defs)
    return [fields_mod.FILENAME]


def _insert_section(text: str, section: str) -> str:
    """Put a section before the first `## ` heading (where people add their own)."""
    at = text.find("\n## ")
    if at == -1:
        return text.rstrip("\n") + "\n\n" + section
    return text[:at].rstrip("\n") + "\n\n" + section + text[at:]


def m6_agent_guard(data_dir: Path, meta_by_path: dict, write: bool) -> list[str]:
    """Block history-rewriting git commands for agents; say so in CLAUDE.md.

    `.claude/settings.json` gets the deny rules merged in (anything else in it
    stays). CLAUDE.md and AGENTS.md written before backups existed get the
    "Backups and undo" rules; a file that already mentions `hermitcrm backup`
    is left alone, and a folder without one does not get one.
    """
    from . import guard
    from .datafolder import AGENT_BACKUP_RULES

    changed = []
    try:
        if guard.write(data_dir, apply=write):
            changed.append(guard.SETTINGS)
    except guard.GuardError:
        pass  # a settings file we cannot parse is left as it is; doctor says so
    for name in ("CLAUDE.md", "AGENTS.md"):
        path = data_dir / name
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        if "hermitcrm backup" in text:
            continue
        if write:
            path.write_text(_insert_section(text, AGENT_BACKUP_RULES), encoding="utf-8")
        changed.append(name)
    return changed


# "01/10/2026: didn't accept invite" -- day first, as a European writes it.
_DATED_NOTE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4}):")


def _note_date(meta: dict, key: str) -> datetime | None:
    value = meta.get(key)
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value)) if value else None
    except ValueError:
        return None


def _split_notes(body: str, fallback: datetime) -> list[tuple[datetime, str]]:
    """A contact's notes body as (date, text) notes. A line that starts with a
    day/month/year date is its own note on that day; the lines between those
    are one note dated `fallback`. Text is kept verbatim."""
    notes: list[tuple[datetime, list[str]]] = []
    undated: list[str] = []

    def flush() -> None:
        if any(line.strip() for line in undated):
            notes.append((fallback, list(undated)))
        undated.clear()

    for line in body.replace("\r\n", "\n").split("\n"):
        m = _DATED_NOTE.match(line)
        when = None
        if m:
            day, month, year = (int(g) for g in m.groups())
            try:
                when = datetime(year, month, day)
            except ValueError:
                when = None  # not a real date: an ordinary line
        if when is None:
            undated.append(line)
            continue
        flush()
        notes.append((when, [line]))
    flush()
    return [(when, "\n".join(lines).strip("\n") + "\n") for when, lines in notes]


# A company body, as people and imports wrote it. A line that opens a note starts
# (after optional spaces) with a date: day first with `-`, `/` or `.` between 1-2
# digit day and month and a 4-digit year, or ISO year first; then the end of the
# line, a space, `:` or `-`. `Imported fields (2026-09-14):` opens one too.
_DAY_FIRST = re.compile(r"^\s*(\d{1,2})([-/.])(\d{1,2})\2(\d{4})(?=$|[\s:\-])")
_ISO_FIRST = re.compile(r"^\s*(\d{4})-(\d{2})-(\d{2})(?=$|[\s:\-])")
_IMPORTED_FIELDS = re.compile(r"^\s*Imported fields \((\d{4})-(\d{2})-(\d{2})\):")


def _opening_date(line: str) -> datetime | None:
    """The date a line opens a company note with, or None for an ordinary line
    (an impossible date such as 31-04-2026 is an ordinary line)."""
    if m := _DAY_FIRST.match(line):
        day, _, month, year = m.groups()
    elif m := (_ISO_FIRST.match(line) or _IMPORTED_FIELDS.match(line)):
        year, month, day = m.groups()
    else:
        return None
    try:
        return datetime(int(year), int(month), int(day))
    except ValueError:
        return None


def _split_company_notes(body: str, fallback: datetime) -> list[tuple[datetime, str]]:
    """A company's notes body as (date, text) notes. A line that opens with a date
    (see _opening_date) starts a note on that day, and every line after it, up to
    the next such line, belongs to the same note; text before the first dated line
    is one note dated `fallback`. Text is kept verbatim, bar blank lines at both
    ends of a note."""
    segments: list[tuple[datetime, list[str]]] = [(fallback, [])]
    for line in body.replace("\r\n", "\n").split("\n"):
        when = _opening_date(line)
        if when is not None:
            segments.append((when, []))
        segments[-1][1].append(line)
    notes = []
    for when, lines in segments:
        while lines and not lines[0].strip():
            lines.pop(0)
        while lines and not lines[-1].strip():
            lines.pop()
        if lines:
            notes.append((when, "\n".join(lines) + "\n"))
    return notes


def _body_to_notes(data_dir: Path, path: Path, meta: dict, company_dir: Path,
                   contact: str, write: bool, claimed: set[Path],
                   split=_split_notes) -> list[str]:
    """Port the notes body of one contact or company file to note interactions
    in the company's `interactions/` folder and strip the body, keeping the
    front matter byte for byte. Returns the files it changes (empty when the
    file has no body). `claimed` holds the names taken in this run (a dry run
    writes none)."""
    from .models import Interaction, interaction_to_frontmatter

    text = path.read_text(encoding="utf-8")
    _, body = split_file(text)
    if not body.strip():
        return []
    fallback = (_note_date(meta, "created") or _note_date(meta, "updated")
                or datetime.now().replace(second=0, microsecond=0))
    folder = company_dir / "interactions"
    changed: list[str] = []
    for when, note in split(body, fallback):
        it = Interaction(id="", date=when, channel="note", contact=contact,
                         source="migration", body=note)
        base, n = it.base_id(), 1
        target = folder / f"{base}.md"
        while target.exists() or target in claimed:
            n += 1
            target = folder / f"{base}-{n}.md"
        claimed.add(target)
        if write:
            folder.mkdir(exist_ok=True)
            safewrite.write_text(target, build_file(interaction_to_frontmatter(it), note))
        changed.append(target.relative_to(data_dir).as_posix())
    if write:
        safewrite.write_text(path, text[:len(text) - len(body)])
    changed.append(path.relative_to(data_dir).as_posix())
    return changed


def m7_contact_notes(data_dir: Path, meta_by_path: dict, write: bool) -> list[str]:
    """Contact notes become note interactions; the contact file loses its body.

    A note is an interaction like any other (channel `note`, no direction,
    `source: migration`), on the contact's timeline. The contact's front matter
    is kept byte for byte; only the text after it goes. Running it again finds
    no body and does nothing.
    """
    changed: list[str] = []
    claimed: set[Path] = set()
    for rel, meta in sorted(meta_by_path.items()):
        if "/contacts/" not in rel:
            continue
        path = data_dir / rel
        changed += _body_to_notes(data_dir, path, meta, path.parent.parent, path.stem,
                                  write, claimed)
    return changed


def m19_company_notes(data_dir: Path, meta_by_path: dict, write: bool) -> list[str]:
    """Company notes become note interactions; company.md loses its body.

    Same as m7, for the company, but split by _split_company_notes: a line that
    opens with a date (21-10-2026, 21/10/2026, 21.10.2026, 2026-10-21, or
    `Imported fields (2026-09-14):`) starts a note on that day and keeps the lines
    under it; the text before the first one is a note at `created`. Each is a
    company-level note (channel `note`, no contact, `source: migration`) in the
    company's `interactions/` folder. The front matter of company.md is kept
    byte for byte, `updated` included. Running it again finds no body and does
    nothing.
    """
    changed: list[str] = []
    claimed: set[Path] = set()
    for rel, meta in sorted(meta_by_path.items()):
        path = data_dir / rel
        if path.name != "company.md" or path.parent.parent.name != "companies":
            continue
        changed += _body_to_notes(data_dir, path, meta, path.parent, "", write, claimed,
                                  _split_company_notes)
    return changed


# Run state of the routines; new folders ignore it from `init` (datafolder.GITIGNORE).
ROUTINES_STATE = "inbox/.last-routines.json"


def _ignore_line(data_dir: Path, line: str, write: bool) -> bool:
    """Add one line to .gitignore (made if absent), keeping every other byte."""
    path = data_dir / ".gitignore"
    existing = path.read_text(encoding="utf-8") if path.is_file() else ""
    if line in (entry.strip() for entry in existing.splitlines()):
        return False
    if write:
        sep = "" if not existing or existing.endswith("\n") else "\n"
        path.write_text(existing + sep + line + "\n", encoding="utf-8")
    return True


def m8_adjust_skill(data_dir: Path, meta_by_path: dict, write: bool) -> list[str]:
    """Teach the folder's agents to adjust Hermit (Make it yours).

    The /hermit skill for Claude Code is written unless the folder has one
    (a file of that name with the user's own text is kept). CLAUDE.md and
    AGENTS.md get the "Adjusting Hermit" rules unless they already mention
    `hermitcrm help adjust`; a folder without them does not get them. And the
    routines' run state is kept out of git, as new folders already do.
    """
    from .datafolder import AGENT_ADJUST_RULES, SKILL, write_skill

    changed = []
    if write_skill(data_dir, apply=write):
        changed.append(SKILL)
    for name in ("CLAUDE.md", "AGENTS.md"):
        path = data_dir / name
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        if "hermitcrm help adjust" in text:
            continue
        if write:
            path.write_text(_insert_section(text, AGENT_ADJUST_RULES), encoding="utf-8")
        changed.append(name)
    if _ignore_line(data_dir, ROUTINES_STATE, write):
        changed.append(".gitignore")
    return changed


def m9_angle(meta: dict) -> dict:
    """Interactions gained an optional `angle`. A hand-written one is trimmed
    and put in lower case; an empty one is dropped (the app omits it when
    empty). A file without `angle` is returned as it is."""
    if "angle" not in meta:
        return meta
    raw = meta["angle"]
    if raw is None or not str(raw).strip():
        return {k: v for k, v in meta.items() if k != "angle"}
    value = str(raw).strip().lower()
    if value == raw:
        return meta
    return {k: (value if k == "angle" else v) for k, v in meta.items()}


def m10_learning(meta: dict) -> dict:
    """Outreach items gained `lessons_used` and reason chips (`tags`) on a
    tracked edit, both optional and both absent when empty. Hand-written ones
    are put in the form the app writes; a file without them is returned as it
    is."""
    from hermitcrm.outreach import clean_lesson_ids, clean_tags

    out = meta
    if "lessons_used" in meta:
        ids = clean_lesson_ids(meta["lessons_used"])
        if not ids:
            out = {k: v for k, v in out.items() if k != "lessons_used"}
        elif ids != meta["lessons_used"]:
            out = {k: (ids if k == "lessons_used" else v) for k, v in out.items()}
    edits = meta.get("edits")
    if isinstance(edits, list) and any(isinstance(e, dict) and "tags" in e for e in edits):
        fixed = []
        for e in edits:
            if isinstance(e, dict) and "tags" in e:
                tags = clean_tags(e["tags"])
                e = ({k: (tags if k == "tags" else v) for k, v in e.items()} if tags
                     else {k: v for k, v in e.items() if k != "tags"})
            fixed.append(e)
        if fixed != edits:
            out = {k: (fixed if k == "edits" else v) for k, v in out.items()}
    return out


def m11_exemplars(meta: dict) -> dict:
    """Outreach items gained `exemplars_used`, optional and absent when empty:
    the ids (`correction:<item>`, `outcome:<item>`) of the examples that were in
    the draft prompt. A hand-written one is put in the form the app writes; a
    file without it is returned as it is."""
    from hermitcrm.outreach import clean_exemplar_ids

    if "exemplars_used" not in meta:
        return meta
    ids = clean_exemplar_ids(meta["exemplars_used"])
    if not ids:
        return {k: v for k, v in meta.items() if k != "exemplars_used"}
    if ids != meta["exemplars_used"]:
        return {k: (ids if k == "exemplars_used" else v) for k, v in meta.items()}
    return meta


def m12_send_keys(meta: dict) -> dict:
    """Outreach items gained the keys that scheduling, sending and the LinkedIn
    session write (`queued`, `send_at`, `send_hash`, `message_id`, `send_tries`,
    `send_error`, `send_note`, `invite_sent`, `accepted`, `pitch_sent`). They are
    added empty, right after `skipped` where the app writes them; a key the file
    already has stays where it is. A file that has them all is returned as it is."""
    from hermitcrm.outreach import SEND_KEYS

    missing = [k for k in SEND_KEYS if k not in meta]
    if not missing:
        return meta
    anchor = "skipped" if "skipped" in meta else next(
        (k for k in ("sent_with", "sent", "ready") if k in meta), None)
    empty = {k: (0 if k == "send_tries" else None) for k in missing}
    out: dict = {}
    for key, value in meta.items():
        out[key] = value
        if key == anchor:
            out.update(empty)
    if anchor is None:
        out.update(empty)
    return out


def m14_agent_send(data_dir: Path, meta_by_path: dict, write: bool) -> list[str]:
    """Teach the folder's agents that they never schedule or send mail unasked.
    CLAUDE.md and AGENTS.md get the "Sending mail" rules unless they already
    mention `hermitcrm help sending`; a folder without them does not get them."""
    from .datafolder import AGENT_SEND_RULES

    changed = []
    for name in ("CLAUDE.md", "AGENTS.md"):
        path = data_dir / name
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        if "hermitcrm help sending" in text:
            continue
        if write:
            path.write_text(_insert_section(text, AGENT_SEND_RULES), encoding="utf-8")
        changed.append(name)
    return changed


def m29_agent_sequences(data_dir: Path, meta_by_path: dict, write: bool) -> list[str]:
    """Teach the folder's agents that they never approve a sequence. CLAUDE.md
    and AGENTS.md get the "Sequences" rules unless they already mention
    `hermitcrm sequence`; a folder without them does not get them."""
    from .datafolder import AGENT_SEQUENCE_RULES

    changed = []
    for name in ("CLAUDE.md", "AGENTS.md"):
        path = data_dir / name
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        if "`hermitcrm sequence`" in text:
            continue
        if write:
            path.write_text(_insert_section(text, AGENT_SEQUENCE_RULES), encoding="utf-8")
        changed.append(name)
    return changed


def m31_agent_mailboxes(data_dir: Path, meta_by_path: dict, write: bool) -> list[str]:
    """Teach the folder's agents that the `mailboxes` list is the person's. In
    CLAUDE.md and AGENTS.md the exact old "Never change the send_* settings"
    bullet becomes the one frozen in `AGENT_SEND_RULES_M31_LINE` (migration 33
    later swaps that for the current one), first occurrence only. A file the person
    edited (no exact old bullet), one that already has the new bullet, and one
    with CRLF line ends are left alone; every other byte stays."""
    from .datafolder import AGENT_SEND_RULES_M31_LINE as new
    from .datafolder import AGENT_SEND_RULES_OLD_LINE as old

    changed = []
    for name in ("CLAUDE.md", "AGENTS.md"):
        path = data_dir / name
        if not path.is_file():
            continue
        text = path.read_bytes().decode("utf-8")
        if "\r\n" in text or new in text or old not in text:
            continue
        if write:
            safewrite.write_text(path, text.replace(old, new, 1))
        changed.append(name)
    return changed


def m32_agent_sequence_move(data_dir: Path, meta_by_path: dict, write: bool) -> list[str]:
    """Teach the folder's agents that they move an enrolment to another mailbox only
    when asked, and never with `--checked`. In CLAUDE.md and AGENTS.md the exact old
    first two "Sequences" bullets become the current ones, first occurrence only. A
    file the person edited (no exact old bullets), one that already has the new ones,
    and one with CRLF line ends are left alone; every other byte stays."""
    from .datafolder import AGENT_SEQUENCE_RULES, AGENT_SEQUENCE_RULES_OLD_BULLETS as old

    new = AGENT_SEQUENCE_RULES[AGENT_SEQUENCE_RULES.index("- A sequence"):
                               AGENT_SEQUENCE_RULES.index("- You may edit")]
    changed = []
    for name in ("CLAUDE.md", "AGENTS.md"):
        path = data_dir / name
        if not path.is_file():
            continue
        text = path.read_bytes().decode("utf-8")
        if "\r\n" in text or new in text or old not in text:
            continue
        if write:
            safewrite.write_text(path, text.replace(old, new, 1))
        changed.append(name)
    return changed


def m33_agent_tracking(data_dir: Path, meta_by_path: dict, write: bool) -> list[str]:
    """Teach the folder's agents that open tracking's settings and its relay secret
    are the person's. In CLAUDE.md and AGENTS.md the exact "Never change the send_*
    settings" bullet migration 31 wrote becomes the current one, first occurrence
    only. A file the person edited (no exact bullet), one that already has the new
    bullet, and one with CRLF line ends are left alone; every other byte stays.
    Outreach items may now record open tracking (track_token, opens, opened,
    open_last), absent until used: nothing to change in an item file."""
    from .datafolder import AGENT_SEND_RULES
    from .datafolder import AGENT_SEND_RULES_M31_LINE as old

    new = AGENT_SEND_RULES[AGENT_SEND_RULES.index("- Never change"):
                           AGENT_SEND_RULES.index("- Pause is")]
    changed = []
    for name in ("CLAUDE.md", "AGENTS.md"):
        path = data_dir / name
        if not path.is_file():
            continue
        text = path.read_bytes().decode("utf-8")
        if "\r\n" in text or new in text or old not in text:
            continue
        if write:
            safewrite.write_text(path, text.replace(old, new, 1))
        changed.append(name)
    return changed


def m17_drop_angle(meta: dict) -> dict:
    """The angle concept was retired: the `angle` key is dropped from outreach
    items (format 17) and interactions (format 18). Nothing else changes; a file
    without `angle` is returned as it is."""
    if "angle" not in meta:
        return meta
    return {k: v for k, v in meta.items() if k != "angle"}


def m15_framework(meta: dict) -> dict:
    """Outreach items gained an optional `framework`: the id of the framework a
    first touch was drafted with, absent when empty. A hand-written one is trimmed
    and put in lower case; an empty one is dropped. A file without `framework`, or
    with it in the form the app writes, is returned as it is. Format 16 runs the
    same step over interactions, which carry the framework of the item they log."""
    if "framework" not in meta:
        return meta
    raw = meta["framework"]
    if raw is None or not str(raw).strip():
        return {k: v for k, v in meta.items() if k != "framework"}
    value = str(raw).strip().lower()
    if value == raw:
        return meta
    return {k: (value if k == "framework" else v) for k, v in meta.items()}


def m24_lead_rule(meta: dict) -> dict:
    """Outreach items and interactions gained an optional `lead_rule`: the research
    rule whose gap led the message (`r08`), absent when empty. A hand-written one is
    trimmed and put in lower case; an empty one or one not shaped like a rule id is
    dropped. A file without `lead_rule`, or with it as the app writes it, is returned
    as it is. Format 24 runs this over items, format 25 over interactions."""
    if "lead_rule" not in meta:
        return meta
    raw = meta["lead_rule"]
    value = normalise_rule(raw)
    if not value:
        return {k: v for k, v in meta.items() if k != "lead_rule"}
    if value == raw:
        return meta
    return {k: (value if k == "lead_rule" else v) for k, v in meta.items()}


def m26_call_fields(meta: dict) -> dict:
    """Interactions gained an optional `call_outcome` and `call_type` (outbound
    calls only), absent when empty. An empty one is dropped; a hand-written one
    is trimmed with inner whitespace collapsed. Nothing is matched against
    config (a migration has none) and no value someone wrote is dropped. A file
    without them, or with them as the app writes them, is returned as it is."""
    changed = False
    out = {}
    for key, value in meta.items():
        if key in ("call_outcome", "call_type") and (value is None or isinstance(value, str)):
            # Text only: a list, number or date (a clashing custom field) stays as it is.
            if value is None or not value.strip():
                changed = True
                continue
            clean = " ".join(str(value).split())
            if clean != value:
                changed = True
                value = clean
        out[key] = value
    return out if changed else meta


MIGRATIONS = [
    Migration(1, "rename gijs_score to my_score", "companies/*/company.md", m1_my_score),
    Migration(2, "country UK→GB, USA→US", "companies/*/company.md", m2_country_codes),
    Migration(3, "interaction result folded into outcome",
              "companies/*/interactions/*.md", m3_outcome),
    Migration(4, "stage reached-out renamed to engaged", "companies/*/company.md",
              m4_stage_engaged),
    Migration(5, "scores and team size become fields you define",
              "companies/*/company.md", folder=m5_custom_fields),
    Migration(6, "agents may not rewrite history (.claude/settings.json)", "CLAUDE.md",
              folder=m6_agent_guard),
    Migration(7, "contact notes become note interactions", "companies/*/contacts/*.md",
              folder=m7_contact_notes),
    Migration(8, "agents learn to adjust Hermit (/hermit skill)", "CLAUDE.md",
              folder=m8_adjust_skill),
    Migration(9, "interactions get an optional angle", "companies/*/interactions/*.md",
              m9_angle),
    Migration(10, "outreach drafts record the lessons they used and your reason chips",
              "outreach/*.md", m10_learning),
    Migration(11, "outreach drafts record the examples they were shown",
              "outreach/*.md", m11_exemplars),
    Migration(12, "outreach items get the keys for scheduling, sending and LinkedIn sessions",
              "outreach/*.md", m12_send_keys),
    Migration(13, "interactions may have the source outreach (nothing to change in a file)",
              "companies/*/interactions/*.md", _noop),
    Migration(14, "agents never schedule or send mail unasked (CLAUDE.md, AGENTS.md)",
              "CLAUDE.md", folder=m14_agent_send),
    Migration(15, "outreach drafts record their framework", "outreach/*.md", m15_framework),
    Migration(16, "interactions get an optional framework", "companies/*/interactions/*.md",
              m15_framework),
    Migration(17, "outreach items lose the retired angle", "outreach/*.md", m17_drop_angle),
    Migration(18, "interactions lose the retired angle", "companies/*/interactions/*.md",
              m17_drop_angle),
    Migration(19, "company notes become note interactions", "companies/*/company.md",
              folder=m19_company_notes),
    Migration(20, "interactions may have attachments (nothing to change in a file)",
              "companies/*/interactions/*.md", _noop),
    Migration(21, "interactions may have the source linkedin-import (nothing to change in a file)",
              "companies/*/interactions/*.md", _noop),
    Migration(22, "outreach items may record a draft made on purpose for a company that is not open (nothing to change in a file)",
              "outreach/*.md", _noop),
    Migration(23, "outreach items may have attachments (nothing to change in a file)",
              "outreach/*.md", _noop),
    Migration(24, "outreach items record the rule that led the message", "outreach/*.md",
              m24_lead_rule),
    Migration(25, "interactions record the rule that led the message",
              "companies/*/interactions/*.md", m24_lead_rule),
    Migration(26, "interactions may record a call outcome and a call type",
              "companies/*/interactions/*.md", m26_call_fields),
    Migration(27, "outreach items may belong to a sequence: enrolment, step, mailbox, the state planned, the channel whatsapp (nothing to change in a file)",
              "outreach/*.md", _noop),
    Migration(28, "interactions may have the source reply-import (nothing to change in a file)",
              "companies/*/interactions/*.md", _noop),
    Migration(29, "agents learn the rules for sequences (CLAUDE.md, AGENTS.md)",
              "CLAUDE.md", folder=m29_agent_sequences),
    Migration(30, "sequence enrolments may record the out-of-office mails that paused them (nothing to change in a file)",
              "sequences/*.md", _noop),
    Migration(31, "agents learn that the mailboxes list is the person's (CLAUDE.md, AGENTS.md)",
              "CLAUDE.md", folder=m31_agent_mailboxes),
    Migration(32, "agents move an enrolment to another mailbox only when asked, never with --checked (CLAUDE.md, AGENTS.md)",
              "CLAUDE.md", folder=m32_agent_sequence_move),
    Migration(33, "outreach items may record open tracking: track_token, opens, opened, open_last (nothing to change in a file); agents learn that the tracking settings and relay secret are the person's (CLAUDE.md, AGENTS.md)",
              "CLAUDE.md", folder=m33_agent_tracking),
]
LATEST = MIGRATIONS[-1].version


def current_format(data_dir: Path | str) -> int:
    data_dir = Path(data_dir)
    path = data_dir / FORMAT_FILE
    if not path.exists() and (data_dir / LEGACY_FORMAT_FILE).exists():
        path = data_dir / LEGACY_FORMAT_FILE
    if path.exists():
        text = path.read_text(encoding="utf-8").strip()
        try:
            return int(text)
        except ValueError:
            raise FormatTooNew(f"{path} does not hold a number: {text!r}") from None
    return 0 if (data_dir / "companies").is_dir() else LATEST


def write_format(data_dir: Path | str, version: int = LATEST) -> Path:
    path = Path(data_dir) / FORMAT_FILE
    safewrite.write_text(path, f"{version}\n")
    return path


def pending(data_dir: Path | str) -> list[Migration]:
    current = current_format(data_dir)
    if current > LATEST:
        raise FormatTooNew(
            f"This data folder is format {current}, but Hermit CRM understands up to "
            f"format {LATEST}. Upgrade Hermit CRM first: {UPGRADE_HINT}")
    return [m for m in MIGRATIONS if m.version > current]


def _run(migrations: list[Migration], data_dir: Path, write: bool) -> dict[int, list[str]]:
    """Apply in order (in memory when not writing); changed files per version."""
    changed: dict[int, list[str]] = {m.version: [] for m in migrations}
    staged: dict[Path, tuple[dict, str]] = {}
    for m in migrations:
        if m.apply is None:
            continue
        for path in sorted(data_dir.glob(m.glob)):
            if path in staged:
                meta, body = staged[path]
            else:
                try:
                    meta, body = split_file(path.read_text(encoding="utf-8"))
                except Exception:
                    continue  # `hermitcrm check` reports unreadable files
            new = m.apply(dict(meta))
            if new != meta or list(new) != list(meta):
                changed[m.version].append(path.relative_to(data_dir).as_posix())
            staged[path] = (new, body)
    if write:
        touched = {p for files in changed.values() for p in files}
        for path, (meta, body) in staged.items():
            if path.relative_to(data_dir).as_posix() in touched:
                safewrite.write_text(path, build_file(meta, body))
    # Folder steps run last and see the front matter as this run leaves it. A
    # step that read the disk instead would see the state before the file
    # passes, which is a different folder in a dry run and in a real one.
    after = {path.relative_to(data_dir).as_posix(): meta for path, (meta, _) in staged.items()}
    for m in migrations:
        if m.folder is None:
            continue
        # Its glob may name files no other migration in this batch read.
        for path in sorted(data_dir.glob(m.glob)):
            rel = path.relative_to(data_dir).as_posix()
            if rel not in after:
                try:
                    after[rel], _ = split_file(path.read_text(encoding="utf-8"))
                except Exception:
                    continue
        changed[m.version] += m.folder(data_dir, after, write)
    return changed


def dry_run(data_dir: Path | str) -> str:
    data_dir = Path(data_dir)
    todo = pending(data_dir)
    current = current_format(data_dir)
    if not todo:
        gone = missing_agent_files(data_dir)
        return (f"Data format {current} is current; nothing to migrate."
                + (f"\nMissing, and put back by `hermitcrm migrate`: {', '.join(gone)}"
                   if gone else ""))
    lines = [f"Data format {current} → {LATEST}:"]
    for version, files in _run(todo, data_dir, write=False).items():
        title = next(m.title for m in todo if m.version == version)
        lines.append(f"  {version}. {title}: {len(files)} file(s)")
        lines += [f"     {f}" for f in files]
    lines.append("Dry run; run any command (or `hermitcrm migrate`) to apply.")
    return "\n".join(lines)


def _is_git_repo(data_dir: Path) -> bool:
    proc = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=data_dir,
                          capture_output=True, text=True)
    return proc.returncode == 0 and Path(proc.stdout.strip()).resolve() == data_dir.resolve()


def _adopt_legacy_format_file(data_dir: Path) -> str:
    """Rename .owncrm-format (pre-rename folders) to .hermitcrm-format, committed."""
    old, new = data_dir / LEGACY_FORMAT_FILE, data_dir / FORMAT_FILE
    if not old.exists() or new.exists():
        return ""
    old.rename(new)
    message = f"migrate: rename {LEGACY_FORMAT_FILE} to {FORMAT_FILE}"
    if _is_git_repo(data_dir):
        paths = [LEGACY_FORMAT_FILE, FORMAT_FILE]
        subprocess.run(["git", "add", "-A", "--", *paths], cwd=data_dir, check=True,
                       capture_output=True)
        subprocess.run(["git", *GIT_AUTHOR, "commit", "-q", "-m", message, "--", *paths],
                       cwd=data_dir, capture_output=True)
    return message


def ensure_current(data_dir: Path | str) -> str:
    """Run pending migrations in one commit; '' when there was nothing to do."""
    data_dir = Path(data_dir)
    if not pending(data_dir) and not _legacy_format_file_waiting(data_dir):
        return ""  # the usual case: no lock, so a long write elsewhere never stalls it
    # The store's lock (.git/hermitcrm.lock): two processes starting on an old
    # folder at once migrate one after the other, and the second finds nothing
    # left to do; a write in the web app or the daily sync never interleaves.
    with WriteLock(data_dir):
        return _ensure_current_locked(data_dir)


def _legacy_format_file_waiting(data_dir: Path) -> bool:
    return (data_dir / LEGACY_FORMAT_FILE).exists() and not (data_dir / FORMAT_FILE).exists()


def _ensure_current_locked(data_dir: Path) -> str:
    renamed = _adopt_legacy_format_file(data_dir)
    todo = pending(data_dir)
    if not todo:
        return renamed
    before = current_format(data_dir)
    changed = _run(todo, data_dir, write=True)
    write_format(data_dir, LATEST)
    titles = "; ".join(m.title for m in todo)
    message = f"migrate: data format {before} → {LATEST} ({titles})"
    files = sorted({f for fs in changed.values() for f in fs} | {FORMAT_FILE})
    _commit(data_dir, files, message)
    return f"{message}: {len(files) - 1} file(s) changed"


def _commit(data_dir: Path, files: list[str], message: str) -> None:
    """Commit exactly these files, if the folder is a git repo and they changed."""
    if not _is_git_repo(data_dir):
        return
    # A folder may keep a file a migration wrote out of git (.claude/ in its
    # .gitignore, say); that file is changed on disk, just not committed.
    ignored = subprocess.run(["git", "check-ignore", "--", *files], cwd=data_dir,
                             capture_output=True, text=True).stdout.splitlines()
    files = [f for f in files if f not in ignored]
    if not files:
        return
    subprocess.run(["git", "add", "--", *files], cwd=data_dir, check=True,
                   capture_output=True)
    staged = subprocess.run(["git", "diff", "--cached", "--quiet", "--", *files],
                            cwd=data_dir, capture_output=True)
    if staged.returncode != 0:  # nothing staged means the data was already current
        subprocess.run(["git", *GIT_AUTHOR, "commit", "-q", "-m", message, "--", *files],
                       cwd=data_dir, check=True, capture_output=True)


def missing_agent_files(data_dir: Path | str) -> list[str]:
    """Files the current format gives a folder that are gone from this one, or
    that still hold an older text Hermit wrote.

    Today that is the /hermit skill and the skills pack (`/hermit-daily` and
    the rest): a clone of a folder that keeps `.claude/` out of git never had
    them, a folder made by an older Hermit lacks the pack, and a person may
    have deleted one. A skill with text of the user's own is never listed.
    """
    from .datafolder import SKILL, write_skill, write_skills

    data_dir = Path(data_dir)
    if current_format(data_dir) < 8:
        return []  # migration 8 writes it; `pending` already says so
    return ([SKILL] if write_skill(data_dir, apply=False) else []) + write_skills(
        data_dir, apply=False)


def repair(data_dir: Path | str) -> str:
    """Put back what `missing_agent_files` lists, in one commit; '' if nothing was.

    Only `hermitcrm migrate` calls this, never the run before every command,
    so a skill deleted on purpose stays deleted until you ask for it back.
    """
    from .datafolder import SKILL, write_skill, write_skills

    data_dir = Path(data_dir)
    files = missing_agent_files(data_dir)
    if not files:
        return ""
    write_skill(data_dir)
    write_skills(data_dir)
    pack = len([f for f in files if f != SKILL])
    pack_text = f"{pack} Claude Code skill{'s' if pack != 1 else ''}"
    if SKILL not in files:
        message = f"migrate: write {pack_text}"
    else:
        message = "migrate: put back the /hermit skill" + (f" and {pack_text}" if pack else "")
    _commit(data_dir, files, message)
    return f"{message} ({', '.join(files)})"
