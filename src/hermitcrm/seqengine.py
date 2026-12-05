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


"""The sequence engine: a pure function decides what happens next (spec 6.6, 6.7).

`advance(enrolment, facts)` takes an enrolment and the facts about its contact
at one moment and returns the changed enrolment, the effects for the runner
(`seqrun.run`) and one plain line per change. It reads no file and writes
nothing: same input, same output. The runner gathers the facts and applies the
decision.

Order per enrolment: the exit rules first (a reply, a meeting, a call that
ended it, a bounce, an opt-out, do-not-contact, a closed stage, a record that
is gone), then the paused state, then the steps: completion of the current
step, the due date of the next one (`done date + wait_days` working days),
and its release. Events count from the day the enrolment was created, not
from approval: a reply that came while the batch waited in review counts.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from .enrolments import Enrolment, StepRun

WEEKDAYS = (0, 1, 2, 3, 4)


@dataclass(frozen=True)
class Touch:
    """One interaction of the company since the day the enrolment was created."""
    id: str
    when: datetime
    channel: str
    direction: str              # "out" | "in" | "" (a note)
    contact: str = ""
    call_outcome: str = ""


@dataclass(frozen=True)
class ItemFact:
    state: str
    sent: datetime | None = None
    sent_with: str = ""
    note: str = ""              # the item's send_error, else its send_note


@dataclass(frozen=True)
class Facts:
    now: datetime
    days: tuple[int, ...] = WEEKDAYS    # working days, Monday = 0 (send_days)
    touches: tuple[Touch, ...] = ()
    items: dict = field(default_factory=dict)   # item id -> ItemFact
    in_crm: bool = True
    suppressed: str = ""        # "" | "bounced" | "opted-out" | "manual"
    do_not_contact: bool = False
    stage_open: bool = True
    stage: str = ""
    meeting_ahead: bool = False
    send_on: bool = True        # sending is on and fully configured


@dataclass(frozen=True)
class Effect:
    kind: str                   # "queue" | "ready" | "skip-items"
    item: str = ""


def add_working_days(day: date, n: int, days: tuple[int, ...]) -> date:
    """`day` itself when n is 0 and it is a working day, else the next working
    day; for n > 0 the n-th working day after `day`. No working days at all
    means every day is one."""
    work = set(days) or set(range(7))
    if n <= 0:
        while day.weekday() not in work:
            day += timedelta(days=1)
        return day
    while n > 0:
        day += timedelta(days=1)
        if day.weekday() in work:
            n -= 1
    return day


def _since_created(e: Enrolment, when: datetime) -> bool:
    return e.created is None or when.date() >= e.created.date()


def exit_event(e: Enrolment, facts: Facts) -> tuple[str, str] | None:
    """The first exit rule that applies: ("stop", reason) or ("pause", note)."""
    if not facts.in_crm:
        return "pause", f"{e.company}/{e.contact} is not in the CRM any more"
    if facts.do_not_contact:
        return "stop", "do-not-contact"
    if facts.suppressed == "bounced":
        return "stop", "bounced"
    if facts.suppressed:
        return "stop", "opted-out"
    for t in facts.touches:
        if t.direction == "in" and t.channel != "meeting" and _since_created(e, t.when):
            return "stop", "replied"
    if facts.meeting_ahead or any(t.channel == "meeting" and _since_created(e, t.when)
                                  for t in facts.touches):
        return "stop", "meeting"
    for t in facts.touches:
        if (t.channel == "call" and t.direction == "out" and t.contact == e.contact
                and _since_created(e, t.when) and t.call_outcome
                and t.call_outcome in e.call_stops):
            return "stop", "call"
    if not facts.stage_open:
        return "pause", f"the company is {facts.stage} now"
    return None


def _is_auto_email(step: StepRun) -> bool:
    return step.type == "email" and step.mode != "manual"


def _release(step: StepRun, facts: Facts) -> Effect:
    if _is_auto_email(step) and facts.send_on:
        return Effect("queue", step.item)
    return Effect("ready", step.item)


def _anchor(e: Enrolment, step: StepRun) -> date | None:
    """The day the wait of `step` counts from: the latest done (or skipped) step
    before it, else the day of approval."""
    dates = [s.done.date() for s in e.steps if s.n < step.n and s.done is not None]
    if dates:
        return max(dates)
    return e.approved.date() if e.approved else None


def _close(e: Enrolment, step: StepRun, state: str, when: datetime, lines: list[str],
           *, by: str = "", note: str = "") -> None:
    step.state, step.done = state, when
    if by:
        step.by = by
    if note:
        step.note = note
    e.step = step.n + 1
    lines.append(f"step {step.n} {'done' if state == 'done' else 'skipped'}")


def _pause(e: Enrolment, note: str, lines: list[str]) -> None:
    e.state, e.stop_note, e.paused_until = "paused", note, None
    lines.append(f"paused: {note}")


def _due_email(e: Enrolment, step: StepRun, facts: Facts, effects: list[Effect],
               lines: list[str]) -> bool:
    """A due email step: True when it moved on (done or skipped)."""
    fact = facts.items.get(step.item) if step.item else None
    if fact is None:
        _pause(e, f"item {step.item or '(none)'} is missing", lines)
        return False
    if fact.state in ("sent", "logged"):
        _close(e, step, "done", fact.sent or facts.now, lines, by=fact.sent_with)
        return True
    if fact.state == "skipped":
        _close(e, step, "skipped", facts.now, lines, note="skipped by you")
        return True
    if fact.state == "failed":
        _pause(e, fact.note or f"item {step.item} failed", lines)
        return False
    not_on_its_way = (fact.state == "planned"
                      or (fact.state == "ready" and _is_auto_email(step) and facts.send_on))
    if not_on_its_way:
        if fact.note:
            _pause(e, fact.note, lines)
        else:       # a crash between two writes, or Resume cleared the note: release again
            effects.append(_release(step, facts))
            lines.append(f"step {step.n} due")
        return False
    if fact.state in ("queued", "ready"):
        return False                    # on its way, or the person's to send
    _pause(e, f"item {step.item} is {fact.state}, not approved", lines)
    return False


def _steps(e: Enrolment, facts: Facts, effects: list[Effect], lines: list[str]) -> None:
    today = facts.now.date()
    for _ in range(3 * len(e.steps) + 3):
        if e.state != "active":
            return
        if e.step > len(e.steps):
            e.state, e.finished = "finished", facts.now
            lines.append("finished")
            return
        step = e.step_at(e.step)
        if step is None:            # a hand-edited file: no step with this number
            _pause(e, f"step {e.step} is missing from the enrolment", lines)
            return
        if step.is_closed:
            e.step += 1
            continue
        if step.state == "pending":
            anchor = _anchor(e, step)
            if anchor is None:
                return
            earliest = add_working_days(anchor, step.wait_days, facts.days)
            if today < earliest:
                return
            if step.type == "email" and step.thread == "reply" and not any(
                    s.type == "email" and s.state == "done" for s in e.steps if s.n < step.n):
                _close(e, step, "skipped", facts.now, lines,
                       note="no earlier email to reply to")
                continue
            # A step that comes due on a day off is due from the next working
            # day: its skip deadline counts working days from there.
            step.state, step.due = "due", add_working_days(max(earliest, today), 0, facts.days)
            lines.append(f"step {step.n} due")
            if step.type == "email":
                effects.append(_release(step, facts))
                return                  # released: the next run sees where it went
            continue
        # due
        if step.type == "email":
            if _due_email(e, step, facts, effects, lines):
                continue
        elif step.type == "call":
            calls = sorted((t for t in facts.touches
                            if t.channel == "call" and t.direction == "out"
                            and t.contact == e.contact and step.due is not None
                            and t.when.date() >= step.due), key=lambda t: (t.when, t.id))
            if calls:
                _close(e, step, "done", calls[0].when, lines, by=calls[0].id)
                continue
        if (e.state == "active" and step.state == "due" and not _is_auto_email(step)
                and step.skip_after_days and step.due is not None
                and today > add_working_days(step.due, step.skip_after_days, facts.days)):
            _close(e, step, "skipped", facts.now, lines,
                   note=f"not done in {step.skip_after_days} working days")
            continue
        return


def advance(e: Enrolment, facts: Facts) -> tuple[Enrolment, list[Effect], list[str]]:
    """(enrolment, effects, lines). The argument is never changed: a changed copy
    comes back, or the same object when nothing changed."""
    if e.state not in ("active", "paused"):
        return e, [], []
    new = copy.deepcopy(e)
    effects: list[Effect] = []
    lines: list[str] = []
    event = exit_event(new, facts)
    if event is not None:
        kind, what = event
        if kind == "stop":
            new.state, new.stop_reason, new.finished = "stopped", what, facts.now
            new.paused_until = None
            return new, [Effect("skip-items")], [f"stopped ({what})"]
        if new.state == "paused" and new.stop_note == what and new.paused_until is None:
            return e, [], []
        _pause(new, what, lines)
        return new, [], lines
    if new.state == "paused":
        if new.paused_until is None or facts.now.date() < new.paused_until:
            return e, [], []
        new.state, new.paused_until, new.stop_note = "active", None, ""
        lines.append("resumed")
        current = new.current
        if current is not None and current.state == "due":
            current.due = add_working_days(facts.now.date(), 0, facts.days)   # from the resume
    _steps(new, facts, effects, lines)
    if new == e and not effects:
        return e, [], []
    return new, effects, lines
