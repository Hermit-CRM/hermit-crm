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


"""The enrolment file: `sequences/<id>.md`, one contact going through one
sequence (spec 6.3).

Front matter only, every key always written in a fixed order, so the same
enrolment gives the same bytes. `steps` is the snapshot of the definition the
engine needs (a later edit of `sequences.toml` never changes a running
enrolment) plus what happened to each step; one flow map per step and line.
The texts live in the step's outreach item, not here.

Like an outreach item an enrolment is not a record: the reader is lenient and
`hermitcrm check` reports a file it cannot read, which every list leaves out.

    preparing ──> review ──> active ──> finished
                    │           │  ▲
                    │           ▼  │
                    │         paused
                    ▼           │
                 stopped <──────┘
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from . import safewrite
from .models import (ValidationError, fmt_date, fmt_datetime, parse_date, parse_datetime,
                     unique_slug)
from .paths import contained
from .store import build_file, split_file

DIR = "sequences"
STATES = ("preparing", "review", "active", "paused", "finished", "stopped")
OPEN_STATES = ("preparing", "review", "active", "paused")
STOP_REASONS = ("replied", "meeting", "call", "bounced", "opted-out", "do-not-contact",
                "stage", "manual", "declined")
STEP_STATES = ("pending", "due", "done", "skipped")
KEYS = ("state", "sequence", "name", "company", "contact", "language", "approach", "pool",
        "mailbox", "call_stops", "step", "steps", "stop_reason", "decline_reason",
        "stop_note", "paused_until", "auto_replies", "batch", "created", "approved", "finished")
STEP_KEYS = ("n", "type", "wait_days", "skip_after_days", "mode", "thread", "action",
             "title", "brief", "item", "state", "due", "done", "by", "note")
_ALWAYS = ("n", "type", "wait_days", "state")
_ID = re.compile(r"^[0-9A-Za-z][0-9A-Za-z-]*$")


@dataclass
class StepRun:
    n: int
    type: str
    wait_days: int = 0
    skip_after_days: int | None = None
    mode: str = ""
    thread: str = ""
    action: str = ""
    title: str = ""
    brief: str = ""
    item: str = ""              # the outreach item of a text step
    state: str = "pending"
    due: date | None = None     # the day it became due
    done: datetime | None = None    # also set when the step was skipped
    by: str = ""                # the interaction that completed it
    note: str = ""

    @property
    def is_closed(self) -> bool:
        return self.state in ("done", "skipped")

    def to_dict(self) -> dict:
        out: dict = {}
        for key in STEP_KEYS:
            value = getattr(self, key)
            if key in ("due",):
                value = fmt_date(value)
            elif key == "done":
                value = fmt_datetime(value)
            if key in _ALWAYS or (value is not None and value != ""):
                out[key] = value
        return out

    @classmethod
    def from_dict(cls, raw) -> StepRun:
        if not isinstance(raw, dict):
            raise ValidationError({"steps": "a step is a map of keys"})

        def s(key: str) -> str:
            value = raw.get(key)
            return "" if value is None else str(value)

        def whole(key: str) -> int | None:
            value = raw.get(key)
            if isinstance(value, bool) or value is None or value == "":
                return None
            try:
                return int(value)
            except (TypeError, ValueError, OverflowError):   # OverflowError: .inf
                raise ValidationError({"steps": f"{key} is not a whole number"}) from None

        n = whole("n")
        state = s("state") or "pending"
        if n is None or n < 1:
            raise ValidationError({"steps": "a step has no number"})
        if state not in STEP_STATES:
            raise ValidationError({"steps": f"step {n}: unknown state {state!r}"})
        return cls(n=n, type=s("type"), wait_days=whole("wait_days") or 0,
                   skip_after_days=whole("skip_after_days"), mode=s("mode"),
                   thread=s("thread"), action=s("action"), title=s("title"),
                   brief=s("brief"), item=s("item"), state=state,
                   due=parse_date(raw.get("due")), done=parse_datetime(raw.get("done")),
                   by=s("by"), note=s("note"))


@dataclass
class Enrolment:
    id: str = ""
    state: str = "preparing"
    sequence: str = ""
    name: str = ""
    company: str = ""
    contact: str = ""
    language: str = ""
    approach: str = ""
    pool: str = "main"
    mailbox: str = ""
    call_stops: list[str] = field(default_factory=list)
    step: int = 1               # the current step, 1-based; len(steps) + 1 when all are behind
    steps: list[StepRun] = field(default_factory=list)
    stop_reason: str = ""
    decline_reason: str = ""
    stop_note: str = ""
    paused_until: date | None = None
    # The Message-IDs of the out-of-office mails that paused it (format 30), so
    # the same one never pauses it twice; written only when there is one.
    auto_replies: list[str] = field(default_factory=list)
    batch: str = ""
    created: datetime | None = None
    approved: datetime | None = None
    finished: datetime | None = None

    @property
    def is_open(self) -> bool:
        return self.state in OPEN_STATES

    @property
    def record(self) -> str:
        return f"{self.company}/{self.contact}"

    @property
    def path(self) -> str:
        return f"{DIR}/{self.id}.md"

    @property
    def current(self) -> StepRun | None:
        """The step the enrolment is at, None once every step is behind it."""
        for s in self.steps:
            if s.n == self.step:
                return s
        return None

    def step_at(self, n: int) -> StepRun | None:
        return next((s for s in self.steps if s.n == n), None)

    def to_frontmatter(self) -> dict:
        meta: dict = {}
        for key in KEYS:
            value = getattr(self, key)
            if key == "steps":
                value = [s.to_dict() for s in value]
            elif key == "call_stops":
                value = list(value)
            elif key == "paused_until":
                value = fmt_date(value)
            elif key == "auto_replies":
                if not value:
                    continue
                value = list(value)
            elif key in ("created", "approved", "finished"):
                value = fmt_datetime(value)
            meta[key] = value
        return meta


def from_text(enrolment_id: str, text: str) -> Enrolment:
    meta, _ = split_file(text)
    if not isinstance(meta, dict) or not meta:
        raise ValidationError({"file": "front matter is missing or not a mapping"})

    def s(key: str) -> str:
        value = meta.get(key)
        return "" if value is None else str(value)

    state = s("state").strip()
    if state not in STATES:
        raise ValidationError({"state": f"unknown state {state!r} (allowed: "
                                        f"{', '.join(STATES)})"})
    raw_steps = meta.get("steps") or []
    if not isinstance(raw_steps, list):
        raise ValidationError({"steps": "steps is a list"})
    steps = [StepRun.from_dict(x) for x in raw_steps]
    stops = meta.get("call_stops") or []
    seen = meta.get("auto_replies") or []
    step = meta.get("step")
    try:
        step = int(step) if step not in (None, "") and not isinstance(step, bool) else 1
    except (TypeError, ValueError, OverflowError):
        raise ValidationError({"step": "step is not a whole number"}) from None
    return Enrolment(
        id=enrolment_id, state=state, sequence=s("sequence").strip(), name=s("name"),
        company=s("company").strip(), contact=s("contact").strip(),
        language=s("language").strip(), approach=s("approach"),
        pool=s("pool").strip() or "main", mailbox=s("mailbox").strip(),
        call_stops=[str(x) for x in stops] if isinstance(stops, list) else [],
        step=step, steps=steps, stop_reason=s("stop_reason").strip(),
        decline_reason=s("decline_reason").strip(), stop_note=s("stop_note"),
        paused_until=parse_date(meta.get("paused_until")),
        auto_replies=[str(x) for x in seen] if isinstance(seen, list) else [],
        batch=s("batch"),
        created=parse_datetime(meta.get("created")),
        approved=parse_datetime(meta.get("approved")),
        finished=parse_datetime(meta.get("finished")))


def to_text(e: Enrolment) -> str:
    return build_file(e.to_frontmatter(), "")


def folder(root: Path | str) -> Path:
    return Path(root) / DIR


def file_path(root: Path | str, enrolment_id: str) -> Path | None:
    if not _ID.fullmatch(enrolment_id or ""):
        return None
    return contained(folder(root), f"{enrolment_id}.md")


def new_id(root: Path | str, when: datetime, sequence: str, company: str,
           contact: str) -> str:
    base = f"{when:%Y-%m-%dT%H%M}-{sequence}-{company}-{contact}"
    d = folder(root)
    taken = {p.stem for p in d.glob("*.md")} if d.is_dir() else set()
    return unique_slug(base, taken)


def get(root: Path | str, enrolment_id: str) -> Enrolment | None:
    """The enrolment, or None when it is not there or cannot be read."""
    path = file_path(root, enrolment_id)
    if path is None or not path.is_file():
        return None
    try:
        return from_text(enrolment_id, path.read_text(encoding="utf-8"))
    except (ValidationError, ValueError, OSError):
        return None


def every(root: Path | str) -> list[Enrolment]:
    """Every enrolment that can be read, newest first."""
    d = folder(root)
    out = []
    for path in sorted(d.glob("*.md")) if d.is_dir() else []:
        try:
            out.append(from_text(path.stem, path.read_text(encoding="utf-8")))
        except (ValidationError, ValueError, OSError):
            continue
    return sorted(out, key=lambda e: (e.created or datetime.min, e.id), reverse=True)


def any_open(root: Path | str) -> bool:
    """Cheap: is any enrolment file open? Reads only the `state:` line."""
    d = folder(root)
    if not d.is_dir():
        return False
    for path in d.glob("*.md"):
        try:
            with path.open(encoding="utf-8") as f:
                for line in f:
                    if line.startswith("state:"):
                        if line.split(":", 1)[1].strip().strip("'\"") in OPEN_STATES:
                            return True
                        break
        except (OSError, ValueError):   # ValueError: not UTF-8; `check` reports it
            continue
    return False


def write(root: Path | str, e: Enrolment) -> str:
    """Write the enrolment's file; returns its path relative to the folder."""
    path = file_path(root, e.id)
    if path is None:
        raise ValidationError({"id": f"not a valid enrolment id: {e.id!r}"})
    path.parent.mkdir(parents=True, exist_ok=True)
    safewrite.write_text(path, to_text(e))
    return e.path


def problems(root: Path | str) -> list[str]:
    """One line per enrolment file that cannot be read, for `hermitcrm check`."""
    d = folder(root)
    out = []
    for path in sorted(d.glob("*.md")) if d.is_dir() else []:
        try:
            from_text(path.stem, path.read_text(encoding="utf-8"))
        except (ValidationError, ValueError, OSError) as exc:
            detail = "; ".join(exc.errors.values()) if isinstance(exc, ValidationError) \
                else str(exc)
            out.append(f"{DIR}/{path.name}: {detail}")
    return out


def open_for(root: Path | str, company: str, contact: str = "") -> list[Enrolment]:
    """The open enrolments of the company, or of one contact when given."""
    return [e for e in every(root) if e.is_open and e.company == company
            and (not contact or e.contact == contact)]
