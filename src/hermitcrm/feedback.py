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

"""The Feedback form (Help -> Feedback): turn what someone typed into a file they can send.

Hermit CRM has no server to post to, and adding one would undo the whole point, so
this module never touches the network. It builds a Markdown report, the web app writes
it into the data folder like any other record, and the person sends it themselves --
from their mail app or Gmail by a prefilled link to ``feedback_email`` (the project's
address unless config.toml says otherwise), or by copying the text.

It also decides when Home asks for feedback (``should_ask``): from counts and dates
already in the folder plus two dates of its own, kept in ``.git/hermitcrm-feedback.json``.
Nothing about what the person does in the app is recorded, and nothing leaves the machine.

What goes in the report is deliberately narrow. Diagnostics are the facts that make a
bug reproducible (version, Python, platform, how much data, which optional features
are switched on) and nothing that identifies anybody: no names, no company names, no
mail addresses, and no filesystem paths -- a data folder path is usually
/Users/<their name>/..., which is exactly the kind of leak nobody expects from a
"send diagnostics" checkbox. The tester sees the whole report before anything is sent.
"""

from __future__ import annotations

import json
import logging
import os
import urllib.parse
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from .i18n import N_
from .models import slugify

logger = logging.getLogger("hermitcrm.feedback")

# Where a report goes unless config.toml sets feedback_email: the project's own
# contact address, the one the website's About page publishes. The one real address
# in the code (CLAUDE.md names the exception); tests import it from here.
DEFAULT_ADDRESS = "feedback@hermitcrm.io"

# (value, what the person sees). The first is the default.
KINDS = [
    ("idea", N_("An idea or a wish")),
    ("bug", N_("Something is broken")),
    ("confusing", N_("Something confused me")),
    ("missing", N_("Something is missing")),
    ("praise", N_("Something worked well")),
]
KIND_VALUES = [value for value, _ in KINDS]

# mailto: has no standard length limit and clients differ; Outlook has historically
# truncated around 2 000 characters. The file on disk always holds the whole thing.
MAILTO_LIMIT = 1800

# The derived one-line summary (file name, commit message, mail subject).
SUMMARY_LIMIT = 60

SHORTENED_NOTE = ("[Shortened to fit in a mail link. The sender's saved report has "
                  "the rest: ask them for it.]")

# When Home asks (should_ask). One line each to change.
MIN_INTERACTIONS = 10     # the folder is in real use
MIN_FOLDER_DAYS = 14      # days since the data folder's first commit
LATER_DAYS = 30           # quiet after "Ask me later"
AFTER_REPORT_DAYS = 90    # quiet after a report is saved through the form
IGNORED_DAYS = 7          # on show this long without a click counts as "later"

STATE_FILE = "hermitcrm-feedback.json"


def diagnostics(version: str, python: str, platform: str, counts: dict,
                data_format=None, features: dict | None = None) -> list[str]:
    """The automatic facts, as lines. Every value here is a number, a flag or a version."""
    lines = [
        f"Hermit CRM {version} on Python {python} ({platform})",
        "Data folder: %d companies, %d contacts, %d interactions%s" % (
            int(counts.get("companies", 0)), int(counts.get("contacts", 0)),
            int(counts.get("interactions", 0)),
            f", format {data_format}" if data_format is not None else ""),
    ]
    for name, value in (features or {}).items():
        lines.append(f"{name}: {value}")
    return lines


def report(kind: str, summary: str, detail: str, reporter: str = "",
           facts: list[str] | None = None, now: datetime | None = None,
           version: str = "") -> str:
    """The Markdown a tester sends. Front matter so a reader can sort a pile of them."""
    now = now or datetime.now()
    kind = kind if kind in KIND_VALUES else KIND_VALUES[0]
    summary = " ".join(str(summary or "").split()) or "(no summary)"
    head = [
        "---",
        "kind: feedback",
        f"about: {kind}",
        f"version: {version}",
        f"date: {now.strftime('%Y-%m-%dT%H:%M:%S')}",
        "---",
        "",
        f"# {summary}",
        "",
        str(detail or "").strip() or "(nothing else written)",
    ]
    if reporter.strip():
        head += ["", "## From", "", reporter.strip()]
    if facts:
        head += ["", "## About this install (filled in automatically)", ""]
        head += [f"- {line}" for line in facts]
    return "\n".join(head).rstrip() + "\n"


def summary_from(text: str, limit: int = SUMMARY_LIMIT) -> str:
    """The first line with words in it, spacing collapsed, cut at a word boundary
    near ``limit`` characters (with an ellipsis when cut)."""
    line = next((" ".join(row.split()) for row in str(text or "").splitlines()
                 if row.strip()), "")
    if len(line) <= limit:
        return line
    cut = line[:limit + 1].rsplit(" ", 1)[0] if " " in line[:limit + 1] else line[:limit]
    return cut.rstrip(" ,;:-") + "\u2026"


def filename(summary: str, now: datetime | None = None) -> str:
    """feedback/2026-09-18-1432-sorting-puts-empty-rows-first.md"""
    now = now or datetime.now()
    slug = slugify(summary or "feedback", default="feedback")[:60].strip("-") or "feedback"
    return f"feedback/{now.strftime('%Y-%m-%d-%H%M')}-{slug}.md"


def subject(summary: str) -> str:
    return f"Hermit CRM feedback: {summary}"


def mail_body(kind: str, detail: str, reporter: str = "", facts: list[str] | None = None,
              limit: int | None = MAILTO_LIMIT) -> tuple[str, bool]:
    """The text of the mail: what the person wrote first, then who, then the facts.
    Gijs reads it, so when it must fit ``limit`` it is the written part that is cut,
    between words, the facts stay, and the last line says so. Returns (body, cut)."""
    labels = dict(KINDS)
    kind = kind if kind in labels else KIND_VALUES[0]
    written = str(detail or "").strip() or "(nothing written)"
    tail = []
    if str(reporter or "").strip():
        tail += ["", f"From: {reporter.strip()}"]
    tail += ["", "--", f"About: {labels[kind]}"]
    tail += list(facts or [])
    rest = "\n".join(tail)
    whole = f"{written}\n{rest}\n"
    if limit is None or len(whole) <= limit:
        return whole, False
    # Room for the written part: what the facts and the note leave, never less
    # than a few lines (a body over the limit beats one with nothing in it).
    overhead = len("\n[...]\n") + len("\n\n") + len("\n")   # the joins below
    room = max(limit - len(rest) - len(SHORTENED_NOTE) - overhead, 200)
    part = written[:room]
    if " " in part or "\n" in part:
        part = part[:max(part.rfind(" "), part.rfind("\n"))]
    return f"{part.rstrip()}\n[...]\n{rest}\n\n{SHORTENED_NOTE}\n", True


def _query(fields: dict) -> str:
    # quote, not quote_plus: spaces as %20, which every mail client reads as a space.
    return urllib.parse.urlencode(fields, quote_via=urllib.parse.quote)


def mailto(address: str, summary: str, body: str) -> str:
    """A prefilled mail link for the mail app, or '' when there is no address."""
    address = str(address or "").strip()
    if not address:
        return ""
    return f"mailto:{urllib.parse.quote(address, safe='@')}?" + _query(
        {"subject": subject(summary), "body": body})


def gmail(address: str, summary: str, body: str) -> str:
    """Gmail's compose window, prefilled, or '' when there is no address. A plain
    link the browser opens in a new tab; the app itself sends nothing."""
    address = str(address or "").strip()
    if not address:
        return ""
    return "https://mail.google.com/mail/?" + _query(
        {"view": "cm", "fs": "1", "to": address, "su": subject(summary), "body": body})


# ------------------------------------------------------------- the ask on Home


@dataclass(frozen=True)
class AskState:
    """The two dates behind the ask: no card before ``quiet_until``; ``shown_since``
    is the first day the card was on show (for the "ignored for a week" rule)."""
    quiet_until: date | None = None
    shown_since: date | None = None


def should_ask(today: date, interactions: int, started: date | None, state: AskState,
               enabled: bool = True, intro: bool = False) -> tuple[bool, AskState]:
    """Whether Home shows the card today, and the state to remember afterwards (the
    same object when nothing changed). Pure: the caller reads the clock, the counts
    and the file, and writes the state back when it differs."""
    if (not enabled or intro or interactions < MIN_INTERACTIONS or started is None
            or (today - started).days < MIN_FOLDER_DAYS):
        return False, state
    if state.quiet_until and today < state.quiet_until:
        return False, state
    if state.shown_since is None:
        return True, AskState(quiet_until=state.quiet_until, shown_since=today)
    if (today - state.shown_since).days >= IGNORED_DAYS:
        return False, later(today)
    return True, state


def later(today: date) -> AskState:
    """'Ask me later' (and a card left unanswered for a week)."""
    return AskState(quiet_until=today + timedelta(days=LATER_DAYS))


def reported(today: date) -> AskState:
    """A report saved through the form."""
    return AskState(quiet_until=today + timedelta(days=AFTER_REPORT_DAYS))


def state_path(root) -> Path:
    from . import send   # the runtime tier ask_state.py and send.py use
    return send.runtime_dir(root) / STATE_FILE


def _date(value) -> date | None:
    try:
        return date.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None


def load_state(root) -> AskState:
    """The dates, or none: a missing or damaged file reads as empty (the worst case
    is one ask too many). Never raises."""
    try:
        data = json.loads(state_path(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):   # UnicodeDecodeError and JSONDecodeError are ValueErrors
        return AskState()
    if not isinstance(data, dict):
        return AskState()
    return AskState(_date(data.get("quiet_until")), _date(data.get("shown_since")))


def save_state(root, state: AskState) -> None:
    """Temp file, then replace. Never raises: a state that cannot be written is logged."""
    file = state_path(root)
    body = json.dumps({key: value.isoformat() for key, value in
                       (("quiet_until", state.quiet_until),
                        ("shown_since", state.shown_since)) if value},
                      indent=1) + "\n"
    temp = file.with_name(f"{STATE_FILE}.{os.getpid()}.tmp")
    try:
        temp.write_text(body, encoding="utf-8")
        os.replace(temp, file)
    except OSError:
        logger.warning("could not write %s", file, exc_info=True)
    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
