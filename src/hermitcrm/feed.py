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

"""The middle column of the company and contact pages: what is planned and
what happened, as one feed.

Open to-dos are `upcoming`, in the order the company's to-do list gives them
(due first, undated last). Everything else is an entry: each interaction, and
each to-do once it is done, dated by the day it was ticked off. The entries
come newest first, grouped by calendar month; an entry without a date (an
older file's done task, a hand-edited interaction) goes to `undated`, after
the months.

On a contact page the feed is that person's: their interactions and to-dos,
plus the notes about the whole company (marked `own=False`). With
`scope="all"` it is the company's whole feed, with only their entries `own`.

Pure: it reads a `Company`, never the store, and writes nothing.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from . import dateformat
from .i18n import N_, gettext
from .models import Channel, Interaction, Todo

KINDS: tuple[str, ...] = (
    Channel.NOTE.value, Channel.EMAIL.value, Channel.CALL.value, Channel.MEETING.value,
    Channel.LINKEDIN.value, Channel.WHATSAPP.value, "task",
)

LABELS: dict[str, str] = {
    "note": N_("Notes"), "email": N_("Emails"), "call": N_("Calls"),
    "meeting": N_("Meetings"), "linkedin": "LinkedIn", "whatsapp": "WhatsApp",
    "task": N_("Tasks"),
}

SCOPES = ("own", "all")


@dataclass(frozen=True)
class Entry:
    """One line of the feed: an interaction, or a to-do that is done."""

    kind: str
    when: datetime | None
    interaction: Interaction | None = None
    todo: Todo | None = None
    own: bool = True


@dataclass(frozen=True)
class Feed:
    upcoming: list[Todo]
    months: list[tuple[str, list[Entry]]]
    undated: list[Entry]
    counts: dict[str, int]
    kinds: list[str]
    total: int


def label(kind: str) -> str:
    """A kind's chip label; a kind Hermit does not know keeps its own name."""
    return gettext(LABELS[kind]) if kind in LABELS else kind


def _newest_first(entry: Entry):
    # Sorted with reverse=True: later first, an interaction before a task on
    # the same minute, then interaction ids descending.
    is_interaction = entry.interaction is not None
    return (entry.when, is_interaction, entry.interaction.id if is_interaction else "")


def build(company, contact: str = "", scope: str = "own") -> Feed:
    """The feed of a company page (`contact` empty) or of one person's page."""
    if scope not in SCOPES:
        scope = "own"
    everyone = not contact or scope == "all"

    def todo_is_theirs(t: Todo) -> bool:
        return bool(contact) and t.contact is not None and t.contact.slug == contact

    def wanted_todo(t: Todo) -> bool:
        return everyone or todo_is_theirs(t)

    upcoming = [t for t in company.open_todos() if wanted_todo(t)]

    entries: list[Entry] = []
    for i in company.interactions:
        if contact:
            mine = i.contact == contact
            if not (everyone or mine or (i.is_note and not i.contact)):
                continue
            own = mine
        else:
            own = True
        entries.append(Entry(kind=i.channel, when=i.date, interaction=i, own=own))
    for t in company.todos():
        if not t.done or not wanted_todo(t):
            continue
        when = datetime(t.done_on.year, t.done_on.month, t.done_on.day) if t.done_on else None
        entries.append(Entry(kind="task", when=when, todo=t,
                             own=todo_is_theirs(t) if contact else True))

    dated = sorted((e for e in entries if e.when is not None), key=_newest_first, reverse=True)
    undated = [e for e in entries if e.when is None]
    months: list[tuple[str, list[Entry]]] = []
    for e in dated:
        name = dateformat.month_year(e.when)
        if months and months[-1][0] == name:
            months[-1][1].append(e)
        else:
            months.append((name, [e]))

    counts: dict[str, int] = {}
    for e in entries:
        counts[e.kind] = counts.get(e.kind, 0) + 1
    if upcoming:
        counts["task"] = counts.get("task", 0) + len(upcoming)
    known = [k for k in KINDS if counts.get(k)]
    unknown = sorted(k for k in counts if k not in KINDS)
    return Feed(upcoming=upcoming, months=months, undated=undated, counts=counts,
                kinds=known + unknown, total=len(entries) + len(upcoming))


def shown(value: str, feed: Feed) -> str:
    """The kind a `?show=` value names, when the feed has any of it; else ""
    (everything)."""
    return value if value in feed.kinds else ""
