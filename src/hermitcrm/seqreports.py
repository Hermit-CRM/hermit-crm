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

"""The Sequences section of the reports (spec 6.12): per sequence, per step and
per mailbox. Read only, like the rest of `reports`; `reports.build` calls
`report` with its Rows registry, so every number links to its rows.

The cohort is the enrolments approved in the period; everything that happened
to them since counts, also after the period's end. They are grouped by
`sequence`, labelled with the library's name, else the enrolment's own `name`.

- enrolled, replied, positive, bounced (stop reason `bounced`), opted out
  (`opted-out`), finished without a reply (state `finished`).
- Replied: stopped with `replied` (the engine's verdict, whichever contact
  wrote). The reply is the first inbound interaction at the company (a meeting
  is not a reply, as in the engine) at or after the first done step, else the
  enrolment's `finished` time; with no step done the search starts on the day
  of enrolling (a reply that came during review). It is credited to the last
  step done (state `done`, never `skipped`) at or before it, else to step 1.
- Positive: that reply or a later inbound one has outcome interested or
  successful, or a confirmed `interested` verdict (as `learning.ladder`).
- Opened (open tracking, spec 6.14): an email of the enrolment has a likely-human
  open. Only once any mail was tracked, and marked unreliable.
- Per step: done (state `done`), replied, positive.
- Per mailbox: email outreach items sent in the period whose `sent_with` is an
  interaction, by `mailboxes.sent_by` under a list ("" and `NO_BOX` on the row
  before the mailboxes list), all on `default` without one; bounced: those on
  the suppression list as `bounced`; today's count and cap from `health`.

Rows keys (enrolment rows, except the mailboxes' interaction rows):

    seq.<sequence id>.enrolled | replied | positive | bounced | opted_out
                     | finished_no_reply
                     | opened   (only once a mail was tracked; unreliable)
    seq.<sequence id>.step.<n>.done | replied | positive
    seqbox.<box id>.sent | bounced         (box id `before-list` for mail sent
                                            before the list)
"""

from __future__ import annotations

from datetime import datetime

from . import enrolments, mailboxes, outreach, send, sequences, suppress
from .i18n import N_, gettext
from .models import ValidationError
from .reports import Period, Row, Rows, interaction_row
from .store import Store, load_config

SEQUENCE_FIELDS = ("enrolled", "replied", "positive", "bounced", "opted_out",
                   "finished_no_reply")
STEP_FIELDS = ("done", "replied", "positive")
MAILBOX_FIELDS = ("sent", "bounced")
LABELS = {"enrolled": N_("enrolled"), "replied": N_("replied"), "positive": N_("positive"),
          "bounced": N_("bounced"), "opted_out": N_("opted out"),
          "finished_no_reply": N_("finished without a reply"), "done": N_("done"),
          "sent": N_("sent")}
BEFORE_LIST = "before-list"     # not a box id: those start with a letter and have no "-"
BEFORE_LIST_LABEL = N_("before the mailboxes list")
POSITIVE_OUTCOMES = (outreach.INTERESTED, "successful")


def report(store: Store, period: Period, today, rows: Rows,
           config: dict | None = None) -> dict | None:
    """The section, or None (and no rows keys) when the folder has no enrolment
    and no email outreach item that carries one. `today` is the day of the
    mailboxes' count and cap."""
    root = store.root
    every = enrolments.every(root)
    if not every and not _any_sequence_email(root):
        return None
    items = outreach.items(root)
    if config is None:
        config = load_config(root)
    notes: list[str] = []
    # Open tracking: the column is there only once a mail was tracked, and says it
    # is unreliable. Without it the section is what it always was.
    opened = {i.enrolment for i in items if i.enrolment and i.channel == "email"
              and i.opens > 0} if any(i.track_token for i in items) else None
    section = {"sequences": _sequences(store, period, every, rows, config, opened),
               "mailboxes": _mailboxes(store, period, today, items, rows, config, notes),
               "notes": notes}
    if opened is not None:
        section["opens"] = True
    return section


def _any_sequence_email(root) -> bool:
    """Cheap: is any outreach item an email of an enrolment? Only a file whose
    front matter has an `enrolment:` line (written only when set) is parsed, and
    the scan stops at the first one."""
    folder = outreach.outreach_dir(root)
    for path in sorted(folder.glob("*.md")) if folder.is_dir() else []:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, ValueError):
            continue
        if "\nenrolment:" not in text.split("\n---", 1)[0]:
            continue
        try:
            item = outreach.item_from_text(path.stem, text)
        except (ValidationError, ValueError):
            continue
        if item.channel == "email" and item.enrolment:
            return True
    return False


# ------------------------------------------------------------------ sequences


def _enrolment_row(store: Store, e: enrolments.Enrolment, name: str, when=None,
                   note: str = "") -> Row:
    company = store.get(e.company)
    contact = company.contacts.get(e.contact) if company is not None else None
    who = contact.name if contact is not None else e.contact
    return Row("enrolment", e.company, company.name if company is not None else e.company,
               f"{who}: {name}", cslug=e.contact if contact is not None else "",
               contact=who, id=e.id, date=when if when is not None else e.approved,
               stage=company.stage if company is not None else "",
               status=e.state + (f": {e.stop_reason}" if e.stop_reason else ""), note=note)


def _inbound(store: Store, company: str) -> list:
    """The inbound interactions of the company that are a reply, oldest first."""
    c = store.get(company)
    if c is None:
        return []
    return sorted((i for i in c.interactions if i.direction == "in" and i.channel != "meeting"
                   and i.date is not None), key=lambda i: (i.date, i.id))


def _credit(store: Store, e: enrolments.Enrolment, checks: dict) -> tuple[int, bool]:
    """(the step a replied enrolment's reply is credited to, whether it was positive)."""
    done = sorted((s for s in e.steps if s.state == "done" and s.done is not None),
                  key=lambda s: (s.done, s.n))
    answers = _inbound(store, e.company)
    if done:
        since = done[0].done
    elif e.created is not None:
        since = datetime.combine(e.created.date(), datetime.min.time())
    else:
        since = None
    first = next((i for i in answers if since is None or i.date >= since), None)
    when = first.date if first is not None else e.finished
    if when is None:
        credited = done[-1].n if done else 1
    else:
        before = [s for s in done if s.done <= when]
        credited = before[-1].n if before else 1
    positive = False
    if when is not None:
        for i in answers:
            if i.date < when:
                continue
            found = checks.get(f"{e.company}/{i.id}") or {}
            if (i.outcome or "").strip().lower() in POSITIVE_OUTCOMES or (
                    found.get("verdict") == outreach.INTERESTED
                    and found.get("by") == outreach.BY_YOU):
                positive = True
                break
    return credited, positive


def _sequences(store: Store, period: Period, every, rows: Rows, config: dict,
               opened: set | None = None) -> list[dict]:
    """Per sequence. `opened`: the enrolments with an email opened (open tracking),
    None when no mail was ever tracked (no `opened` column)."""
    library = sequences.load(store.root, config)
    checks = outreach.load_checks(store.root)
    groups: dict[str, list[enrolments.Enrolment]] = {}
    for e in every:
        if e.approved is not None and e.approved in period:
            groups.setdefault(e.sequence, []).append(e)
    out = []
    for sid, members in groups.items():
        known = library.get(sid)
        name = known.name if known is not None else (
            next((e.name for e in members if e.name), "") or sid)
        found: dict[str, list[Row]] = {f: [] for f in SEQUENCE_FIELDS}
        opens: list[Row] = []
        steps: dict[int, dict] = {}
        for e in members:
            row = _enrolment_row(store, e, name)
            found["enrolled"].append(row)
            if opened is not None and e.id in opened:
                opens.append(row)
            for s in e.steps:
                if s.n not in steps:
                    steps[s.n] = {"type": s.type, "action": s.action,
                                  "rows": {f: [] for f in STEP_FIELDS}}
                if s.state == "done":
                    steps[s.n]["rows"]["done"].append(_enrolment_row(
                        store, e, name, when=s.done, note=f"step {s.n} {s.type}"))
            replied = e.stop_reason == "replied"
            if replied:
                credited, positive = _credit(store, e, checks)
                found["replied"].append(row)
                step_rows = steps.setdefault(credited, {
                    "type": "", "action": "", "rows": {f: [] for f in STEP_FIELDS}})["rows"]
                step_rows["replied"].append(row)
                if positive:
                    found["positive"].append(row)
                    step_rows["positive"].append(row)
            elif e.state == "finished":
                found["finished_no_reply"].append(row)
            if e.stop_reason == "bounced":
                found["bounced"].append(row)
            elif e.stop_reason == "opted-out":
                found["opted_out"].append(row)
        out.append({
            "id": sid, "name": name,
            **{f: len(found[f]) for f in SEQUENCE_FIELDS},
            "keys": {f: rows.put(f"seq.{sid}.{f}", f"{name}: {gettext(LABELS[f])}", found[f])
                     for f in SEQUENCE_FIELDS},
            "steps": [_step(rows, sid, name, n, steps[n]) for n in sorted(steps)],
        })
        if opened is not None:
            out[-1]["opened"] = len(opens)
            out[-1]["keys"]["opened"] = rows.put(
                f"seq.{sid}.opened", gettext("%(name)s: opened (unreliable)") % {
                    "name": name}, opens)
    return sorted(out, key=lambda r: (r["name"].lower(), r["id"]))


def _step(rows: Rows, sid: str, name: str, n: int, step: dict) -> dict:
    kind = step["type"] + (f" {step['action']}" if step["action"] else "")
    return {"n": n, "type": step["type"], "label": f"{n} {kind}".strip(),
            **{f: len(step["rows"][f]) for f in STEP_FIELDS},
            "keys": {f: rows.put(f"seq.{sid}.step.{n}.{f}",
                                 gettext("%(name)s, step %(n)s (%(kind)s): %(count)s") % {
                                     "name": name, "n": n, "kind": kind or gettext("step"),
                                     "count": gettext(LABELS[f])},
                                 step["rows"][f])
                     for f in STEP_FIELDS}}


# ------------------------------------------------------------------ mailboxes


def _mailboxes(store: Store, period: Period, today, items, rows: Rows, config: dict,
               notes: list[str]) -> list[dict]:
    base = send.settings_from_config(config)
    roster = mailboxes.load(config, base)
    try:
        bounced = {e.item for e in suppress.load(store.root) if e.reason == "bounced" and e.item}
    except suppress.SuppressError as exc:
        bounced = set()
        notes.append(gettext("Bounces are not counted: %(error)s") % {"error": exc})
    sent: dict[str, list[Row]] = {}
    hit: dict[str, list[Row]] = {}
    for item in items:
        if item.channel != "email" or item.state != "sent" or not item.sent_with \
                or item.sent not in period:
            continue
        company = store.get(item.company)
        it = next((i for i in company.interactions if i.id == item.sent_with), None) \
            if company is not None else None
        if it is None:
            continue
        if roster.implicit:
            box = mailboxes.DEFAULT_ID
        else:
            box = mailboxes.sent_by(roster, item.mailbox)
            if box in ("", mailboxes.NO_BOX):
                box = BEFORE_LIST
        row = interaction_row(company, it)
        sent.setdefault(box, []).append(row)
        if item.id in bounced:
            hit.setdefault(box, []).append(row)
    now = datetime.combine(today, store.now().time())
    health = {h["id"]: h for h in mailboxes.health(
        store, roster, base, send.SendState.load(store.root), now,
        mailboxes.sent_map(store, items))}
    ids = list(roster.ids) + sorted(b for b in sent if b not in roster.ids and b != BEFORE_LIST)
    if BEFORE_LIST in sent:
        ids.append(BEFORE_LIST)
    out = []
    for box in ids:
        h = health.get(box)
        label = gettext(BEFORE_LIST_LABEL) if box == BEFORE_LIST else (
            (h["from"] or box) if h is not None
            else gettext("%(box)s (not a working mailbox in config.toml)") % {"box": box})
        found = {"sent": sent.get(box, []), "bounced": hit.get(box, [])}
        out.append({"id": box, "label": label, "from": h["from"] if h is not None else "",
                    "count": h["count"] if h is not None else None,
                    "cap": h["cap"] if h is not None else None,
                    **{f: len(found[f]) for f in MAILBOX_FIELDS},
                    "keys": {f: rows.put(f"seqbox.{box}.{f}",
                                         gettext("Mailbox %(label)s: %(count)s") % {
                                             "label": label, "count": gettext(LABELS[f])}, found[f])
                             for f in MAILBOX_FIELDS}})
    return out
