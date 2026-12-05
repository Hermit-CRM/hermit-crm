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

"""The sequence runner: everything about sequences that reads or writes the
folder (spec 6.4 to 6.7). The decisions are `seqengine.advance`'s; this module
gathers the facts, applies the decision and writes it.

Preview and enrol: `preview` says who would be enrolled and who not, and why,
without writing; `enrol` writes one enrolment (state `review`) and one drafted
outreach item per email step, in one commit per contact.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from . import calling, enrolments, messaging, outreach, seqengine, sequences
from .enrolments import Enrolment, StepRun
from .seqengine import add_working_days
from .models import unique_slug
from .store import Store, load_config

SUPPORTED_TYPES = ("email", "call", "task")     # phase 3 widens this


@dataclass
class Row:
    company: str
    contact: str
    language: str = ""
    reason: str = ""                    # "" = will be enrolled
    overridable: bool = False           # Enrol anyway can lift the reason
    warnings: list[str] = field(default_factory=list)
    skipped: dict[int, str] = field(default_factory=dict)   # step n -> why it is skipped
    dates: dict[int, date] = field(default_factory=dict)    # step n -> earliest date
    # The rendered texts of the email steps, step n -> (subject, body): what
    # `enrol` writes, so the preview and the items say the same.
    texts: dict[int, tuple[str, str]] = field(default_factory=dict)

    @property
    def record(self) -> str:
        return f"{self.company}/{self.contact}"


@dataclass
class Preview:
    sequence: sequences.Sequence
    rows: list[Row]                     # in
    left_out: list[Row]


def _send_settings(config: dict):
    from .send import settings_from_config
    return settings_from_config(config)


def fields_for(store: Store, company, contact, config: dict) -> dict[str, str]:
    """The values a template can use for this contact. An empty value stays
    empty (`sequences.render` then leaves the contact out); a built-in name wins
    over a custom field of the same name."""
    from . import fields as fields_mod
    owner = str(config.get("owner_name") or "").strip()
    out: dict[str, str] = {}
    try:
        defs = {d.key: d for d in fields_mod.load(store.root)}
    except Exception:   # a broken fields.toml is `check`'s to report
        defs = {}
    for key in sequences.custom_field_keys(store.root):
        d = defs.get(key)
        value = (company.extra or {}).get(key)
        out[key] = d.display(value) if d is not None else str(value or "")
    out.update({
        "first": contact.first_name or "",
        "last": contact.last_name or "",
        "company": company.name or "",
        "title": contact.title or "",
        "owner_first_name": owner.split()[0] if owner else "",
        "owner_name": owner,
    })
    return out


def check(store: Store, item: outreach.Item) -> list[str]:
    """The hard checks of an item's text: the same call at approval and at send."""
    return outreach.check_item(store, item)


def _usable(library: sequences.Library, sequence_id: str) -> sequences.Sequence:
    seq = library.get(sequence_id)
    if seq is None:
        mine = [p for p in library.problems if f"sequence '{sequence_id}'" in p]
        raise sequences.SequenceError("; ".join(mine) if mine
                                      else f"no sequence '{sequence_id}'")
    for step in seq.steps:
        if step.type not in SUPPORTED_TYPES:
            raise sequences.SequenceError(f"{step.type} steps are not available yet")
        if step.text == "ai":
            raise sequences.SequenceError("AI steps are not available yet")
    return seq


def _first_email(seq: sequences.Sequence) -> sequences.Step | None:
    return next((s for s in seq.steps if s.type == "email"), None)


def _texts(seq: sequences.Sequence, row: Row, values: dict[str, str]) -> str:
    """Render every email step that is not skipped into `row.texts`; the reason
    the contact is left out, or ""."""
    first = _first_email(seq)
    first_subject = ""
    for step in seq.steps:
        if step.type != "email" or step.n in row.skipped:
            continue
        body = seq.text(step, "body", row.language)
        own_subject = step.n == (first.n if first else 0) or step.thread == "new"
        subject = seq.text(step, "subject", row.language) if own_subject else ""
        if body is None or (own_subject and subject is None):
            return f"no text in {row.language} for step {step.n}"
        try:
            body = sequences.render(body, values)
            subject = sequences.render(subject, values) if own_subject else ""
        except sequences.SequenceError as exc:
            return str(exc)
        if step.n == (first.n if first else 0):
            first_subject = subject
        if not own_subject:
            subject = f"Re: {first_subject}" if first_subject else ""
        row.texts[step.n] = (subject, body)
    return ""


def _dates(seq: sequences.Sequence, row: Row, today: date, days: tuple[int, ...]) -> None:
    """The earliest day of every step that is not skipped: the wait counts from
    the step before it that will run."""
    last: date | None = None
    for step in seq.steps:
        if step.n in row.skipped:
            continue
        last = add_working_days(today if last is None else last, step.wait_days, days)
        row.dates[step.n] = last


def _skips(seq: sequences.Sequence, company, contact, settings) -> dict[int, str]:
    out: dict[int, str] = {}
    blocked = ""
    if contact.email:
        from .send import blocked_country
        blocked = blocked_country(settings, company)
    for step in seq.steps:
        if step.type == "email":
            if not contact.email:
                out[step.n] = "no email address"
            elif blocked:
                out[step.n] = f"email to {blocked} is blocked"
        elif step.type == "call" and not calling.parse_numbers(contact.phone or ""):
            out[step.n] = "no phone number"
    return out


def preview(store: Store, sequence_id: str, contacts: list[str], *, anyway=(),
            config: dict | None = None, now: datetime | None = None) -> Preview:
    """Who `contacts` ("company/contact") would be enrolled in the sequence, with
    the earliest date of each step, and who would be left out and why. Writes
    nothing. `anyway`: records the person enrols although a judgement rule left
    them out (never a fact such as do-not-contact or a closed stage)."""
    root = Path(store.root)
    config = config if config is not None else load_config(root)
    now = now or store.now()
    seq = _usable(sequences.load(root, config), sequence_id)
    settings = _send_settings(config)
    messages = messaging.load_messages(root)
    anyway = {str(r) for r in anyway}

    rows: list[Row] = []
    left_out: list[Row] = []
    asked: list[str] = []
    for ref in contacts:
        ref = str(ref)
        if ref not in asked:
            asked.append(ref)
    to_select: list[str] = []
    lifted: list[str] = []
    for ref in asked:
        cslug, _, pslug = ref.partition("/")
        company = store.get(cslug)
        if company is None or pslug not in company.contacts:
            left_out.append(Row(cslug, pslug, reason="not in the CRM"))
            continue
        open_ones = enrolments.open_for(root, cslug, pslug) or enrolments.open_for(root, cslug)
        if open_ones:
            left_out.append(Row(cslug, pslug,
                                reason=f"already in a sequence ({open_ones[0].id})"))
            continue
        if not store.stages.is_open(company.stage):
            left_out.append(Row(cslug, pslug,
                                reason=f"its company is {company.stage} (a closed or parked "
                                       "stage)"))
            continue
        (lifted if ref in anyway else to_select).append(ref)

    need_address = any(s.type != "email" for s in seq.steps)
    picked: list[outreach.Candidate] = []

    def run(refs: list[str], override: bool) -> None:
        sel = outreach.select(store, contacts=refs, channel="email", kind="first-touch",
                              limit=len(refs), config=config, today=now.date(),
                              override=override, need_approach=seq.has_ai,
                              need_address=not need_address)
        if sel.gate:
            raise sequences.SequenceError(sel.gate)
        for cand in sel.excluded + sel.stage_left_out:
            left_out.append(Row(cand.company.slug, cand.contact.slug,
                                reason=cand.reason or f"its company is {cand.stage_blocked}",
                                overridable=cand.overridable and not cand.never_lifted))
        for cand in sel.over_limit:
            left_out.append(Row(cand.company.slug, cand.contact.slug,
                                reason="over the batch limit"))
        picked.extend(sel.picked)

    for ref in lifted:          # one at a time: `override` applies to one named contact
        run([ref], True)
    if to_select:
        run(to_select, False)

    taken: set[str] = set()
    for cand in picked:
        company, contact = cand.company, cand.contact
        row = Row(company.slug, contact.slug, warnings=list(cand.warnings))
        if company.slug in taken:
            row.reason = "its company already has a contact in this batch"
            left_out.append(row)
            continue
        row.language = messaging.draft_language(company, contact, messages=messages)
        row.skipped = _skips(seq, company, contact, settings)
        row.reason = _texts(seq, row, fields_for(store, company, contact, config))
        if not row.reason and len(row.skipped) == len(seq.steps):
            row.reason = "every step would be skipped"
        if row.reason:
            row.texts = {}
            left_out.append(row)
            continue
        _dates(seq, row, now.date(), settings.days)
        taken.add(company.slug)
        rows.append(row)
    return Preview(sequence=seq, rows=rows, left_out=left_out)


def _step_runs(seq: sequences.Sequence, row: Row) -> list[StepRun]:
    runs = []
    for s in seq.steps:
        run = StepRun(n=s.n, type=s.type, wait_days=s.wait_days,
                      skip_after_days=s.skip_after_days,
                      mode=s.mode if s.type == "email" else "",
                      thread=s.thread if s.type == "email" else "",
                      action=s.action if s.type == "linkedin" else "",
                      title=s.title, brief=s.brief)
        if s.n in row.skipped:
            run.state, run.note = "skipped", row.skipped[s.n]
        runs.append(run)
    return runs


def enrol(store: Store, plan: Preview, *, now: datetime | None = None) -> list[Enrolment]:
    """Write the preview's rows: per contact one enrolment in `review` and one
    drafted item per email step, in one commit. A row whose contact or company
    has an open enrolment by now is dropped (the preview may be minutes old, and
    a second submit must not make a second enrolment)."""
    root = Path(store.root)
    now = now or store.now()
    seq = plan.sequence
    first = _first_email(seq)
    batch = f"{now:%Y-%m-%dT%H%M}-{seq.id}"
    made: list[Enrolment] = []
    with store.lock:
        for row in plan.rows:
            if row.reason or enrolments.open_for(root, row.company):
                continue
            e = Enrolment(id=enrolments.new_id(root, now, seq.id, row.company, row.contact),
                          state="review", sequence=seq.id, name=seq.name,
                          company=row.company, contact=row.contact, language=row.language,
                          approach=seq.approach, pool=seq.pool,
                          call_stops=list(seq.call_stops), step=1,
                          steps=_step_runs(seq, row), batch=batch, created=now)
            items: list[outreach.Item] = []
            taken = ({f.stem for f in outreach.outreach_dir(root).glob("*.md")}
                     if outreach.outreach_dir(root).is_dir() else set())
            for run in e.steps:
                if run.type != "email" or run.state == "skipped":
                    continue
                subject, body = row.texts[run.n]
                kind = (outreach.FIRST_TOUCH if first is not None and run.n == first.n
                        else outreach.FOLLOW_UP)
                item_id = unique_slug(f"{now:%Y-%m-%dT%H%M}-email-{row.company}-{row.contact}",
                                      taken)
                taken.add(item_id)
                item = outreach.Item(
                    id=item_id, state="drafted", kind=kind, channel="email",
                    company=row.company, contact=row.contact, subject=subject, body=body,
                    language=row.language, batch=batch, created=now, drafted=now,
                    flags=list(row.warnings), enrolment=e.id, step=run.n)
                item.body = _with_opt_out(store, item)
                item.checks = check(store, item)
                run.item = item.id
                items.append(item)
            message = f"sequence: {e.id} enrolled"
            with store.batch(message):
                # The enrolment first: a crash between the two writes leaves an
                # enrolment that names a missing item (it pauses), never an item
                # that belongs to nothing.
                paths = [enrolments.write(root, e)]
                paths += [outreach.write_item(root, item) for item in items]
                store.notify(message, paths)
            made.append(e)
    return made


def _with_opt_out(store: Store, item: outreach.Item) -> str:
    """The body with the playbook's opt-out line, added the way the drafter adds
    it (the AI drafter, `outreach.py`): the text, a blank line, the line, a new line."""
    rules = outreach.channel_rules(item.channel, messaging.load_messages(store.root))
    line = outreach.opt_out_line(store.root, item.kind, item.channel, item.language or "en",
                                 rules)
    body = item.body.strip("\n")
    if line and " ".join(line.split()) not in " ".join(body.split()):
        body = body + "\n\n" + line
    return body + "\n"


# ------------------------------------------------------------------ facts


def facts(store: Store, e: Enrolment, now: datetime, config: dict) -> seqengine.Facts:
    """What the engine needs to know about this enrolment's contact at `now`.
    Reads only; a suppression list that cannot be read raises (the caller holds
    or skips, never guesses)."""
    from . import bcc, calendar_sync, suppress
    from .models import do_not_contact
    root = Path(store.root)
    settings = _send_settings(config)
    company = store.get(e.company)
    contact = company.contacts.get(e.contact) if company is not None else None
    items: dict[str, seqengine.ItemFact] = {}
    for s in e.steps:
        if s.item:
            item = outreach.get_item(root, s.item)
            if item is not None:
                items[s.item] = seqengine.ItemFact(item.state, item.sent, item.sent_with,
                                                   item.send_error or item.send_note)
    if company is None or contact is None:
        return seqengine.Facts(now=now, days=settings.days, items=items, in_crm=False,
                               send_on=settings.enabled and not settings.missing)
    since = e.created.date() if e.created else None
    touches = tuple(
        seqengine.Touch(i.id, i.date, i.channel, i.direction, i.contact, i.call_outcome)
        for i in company.interactions
        if i.date is not None and (since is None or i.date.date() >= since))
    suppressed = ""
    if contact.email:
        listed = suppress.lookup(root, contact.email)
        if listed is not None:
            suppressed = listed.reason or "manual"
    ahead = any(e.company in [str(c.get("slug", "")) for c in row.get("companies") or []
                              if isinstance(c, dict)]
                for row in calendar_sync.read_upcoming(bcc.Inbox(root), now))
    return seqengine.Facts(
        now=now, days=settings.days, touches=touches, items=items, in_crm=True,
        suppressed=suppressed, do_not_contact=do_not_contact(company, contact),
        stage_open=store.stages.is_open(company.stage), stage=company.stage,
        meeting_ahead=ahead, send_on=settings.enabled and not settings.missing)


# ---------------------------------------------------------------- actions
#
# Each action is one commit and reads the enrolment and its items again under
# the store's lock just before it writes, so it never acts on a copy the runner
# or another page changed a moment ago.

PAUSE_ALL_NOTE = "paused by you (all)"
UNSENT = ("drafted", "planned", "ready", "queued", "failed")


def _get(store: Store, enrolment_id: str) -> Enrolment:
    e = enrolments.get(store.root, enrolment_id)
    if e is None:
        raise sequences.SequenceError(f"no enrolment {enrolment_id!r} (or its file cannot be "
                                      "read: hermitcrm check)")
    return e


def _need(e: Enrolment, *states: str, doing: str) -> None:
    if e.state not in states:
        raise sequences.SequenceError(f"{e.id} is {e.state}; only an enrolment that is "
                                      f"{' or '.join(states)} can be {doing}")


def _items(store: Store, e: Enrolment) -> list[outreach.Item]:
    out = []
    for s in e.steps:
        if s.item:
            item = outreach.get_item(store.root, s.item)
            if item is not None:
                out.append(item)
    return out


def _commit(store: Store, message: str, enrolment: Enrolment | None = None,
            items=()) -> None:
    root = Path(store.root)
    with store.batch(message):
        paths = [enrolments.write(root, enrolment)] if enrolment is not None else []
        paths += [outreach.write_item(root, i) for i in items]
        store.notify(message, paths)


def _skip(item: outreach.Item, reason: str, note: str, when: datetime) -> None:
    """As `outreach.skip_open_for_company` writes a skip."""
    item.state, item.skip_reason, item.skipped = "skipped", reason, when
    item.skip_note = " ".join((note or "").split())
    item.queued = item.send_at = None


def skip_items(store: Store, e: Enrolment, *, first_reason: str = "", note: str = "",
               now: datetime | None = None) -> list[str]:
    """Skip every open item of the enrolment: the first with `first_reason` (and
    the note) when given, the others with `sequence-stopped`. Part of the
    caller's commit when called inside a batch, else one commit."""
    now = now or store.now()
    done: list[outreach.Item] = []
    with store.lock:
        for item in _items(store, e):
            if not item.is_open:
                continue
            if first_reason and not done:
                _skip(item, first_reason, note, now)
            else:
                _skip(item, outreach.SEQUENCE_STOPPED, "", now)
            done.append(item)
        if done:
            _commit(store, f"sequence: {e.id} items skipped", items=done)
    return [i.id for i in done]


def changed_items(store: Store, enrolment_id: str) -> list[outreach.Item]:
    """The enrolment's unsent items whose approval fingerprint is missing or no
    longer matches: what someone changed after approval (a hand edit, an agent)."""
    from .send import item_hash
    e = _get(store, enrolment_id)
    return [i for i in _items(store, e)
            if i.state in UNSENT and (not i.send_hash or i.send_hash != item_hash(i))]


def _rules_refusal(store: Store, e: Enrolment, config: dict, now: datetime) -> str:
    """The preview's rules for this contact again, with this enrolment's own
    items not counted: a reason Enrol anyway could not lift, or ""."""
    need_address = any(s.type != "email" for s in e.steps)
    sel = outreach.select(store, contacts=[e.record], channel="email", kind="first-touch",
                          limit=1, config=config, today=now.date(), need_approach=False,
                          need_address=not need_address,
                          ignore={s.item for s in e.steps if s.item})
    for cand in sel.excluded + sel.stage_left_out:
        if cand.reason and not cand.overridable:
            return cand.reason
    return ""


def approve(store: Store, enrolment_id: str, *, now: datetime | None = None) -> Enrolment:
    """The person approves the enrolment and its texts. People reply, bounce and
    get disqualified while a batch waits in review, so it looks again first: an
    exit rule stops the enrolment instead; a rule of the preview that cannot be
    lifted, or a text that fails its checks now, refuses and changes nothing.
    Nothing is released here: the next run does that (`run(only=...)`)."""
    from .send import item_hash
    now = now or store.now()
    config = load_config(store.root)
    with store.lock:
        e = _get(store, enrolment_id)
        _need(e, "review", doing="approved")
        trial = copy.deepcopy(e)
        trial.state, trial.approved = "active", now
        event = seqengine.exit_event(trial, facts(store, trial, now, config))
        if event is not None and event[0] == "stop":
            stop(store, e.id, event[1], now=now)
            raise sequences.SequenceError(f"not approved: {event[1]}")
        if event is not None:
            raise sequences.SequenceError(f"not approved: {event[1]}")
        why = _rules_refusal(store, e, config, now)
        if why:
            raise sequences.SequenceError(f"not approved: {why}")
        items = _items(store, e)
        missing = [s.item for s in e.steps if s.item and s.item not in {i.id for i in items}]
        if missing:
            raise sequences.SequenceError(f"not approved: item {missing[0]} is missing")
        problems = [f"{i.id}: {p}" for i in items for p in check(store, i)]
        if problems:
            raise sequences.SequenceError("not approved, a check fails:\n" + "\n".join(problems))
        wrong = [i for i in items if i.state != "drafted"]
        if wrong:
            raise sequences.SequenceError(f"not approved: {wrong[0].id} is {wrong[0].state}")
        for item in items:
            item.state, item.ready, item.checks = "planned", now, []
            item.send_hash = item_hash(item)
        e.state, e.approved = "active", now
        _commit(store, f"sequence: {e.id} approved", e, items)
    return e


def reapprove(store: Store, enrolment_id: str, *, now: datetime | None = None) -> Enrolment:
    """Approve again the texts that changed after approval (`changed_items`), and
    no other. The caller shows them to the person first: nothing is approved
    that nobody was shown. A paused enrolment becomes active."""
    from .send import item_hash
    with store.lock:
        e = _get(store, enrolment_id)
        _need(e, "paused", "active", doing="approved again")
        changed = changed_items(store, e.id)
        problems = [f"{i.id}: {p}" for i in changed for p in check(store, i)]
        if problems:
            raise sequences.SequenceError("not approved, a check fails:\n" + "\n".join(problems))
        for item in changed:
            item.send_hash = item_hash(item)
            item.checks, item.send_error, item.send_note = [], "", ""
        if e.state == "paused":
            e.state, e.stop_note, e.paused_until = "active", "", None
        _commit(store, f"sequence: {e.id} approved again", e, changed)
    return e


def decline(store: Store, enrolment_id: str, reason: str, note: str = "") -> Enrolment:
    """Not this contact after all: the reason counts once, on the first item."""
    if reason not in outreach.MANUAL_SKIP_REASONS:
        raise sequences.SequenceError(f"say why with one of: "
                                      f"{', '.join(outreach.MANUAL_SKIP_REASONS)}")
    now = store.now()
    note = " ".join((note or "").split())
    with store.lock:
        e = _get(store, enrolment_id)
        _need(e, "preparing", "review", doing="declined")
        e.state, e.stop_reason, e.decline_reason = "stopped", "declined", reason
        e.stop_note, e.finished = note, now
        message = f"sequence: {e.id} declined"
        with store.batch(message):
            skip_items(store, e, first_reason=reason, note=note, now=now)
            _commit(store, message, e)
    return e


def pause(store: Store, enrolment_id: str, note: str = "") -> Enrolment:
    """Hold the enrolment. A mail of it in the send queue goes back to `planned`
    with its approval kept, so nothing of a paused enrolment waits to go out."""
    with store.lock:
        e = _get(store, enrolment_id)
        _need(e, "active", doing="paused")
        items = _unqueue(store, e)
        e.state, e.stop_note, e.paused_until = "paused", note or "paused by you", None
        _commit(store, f"sequence: {e.id} paused", e, items)
    return e


def _unqueue(store: Store, e: Enrolment) -> list[outreach.Item]:
    out = []
    for item in _items(store, e):
        if item.state == "queued":
            item.state, item.queued, item.send_at = "planned", None, None
            out.append(item)
    return out


def _resume_refusal(store: Store, e: Enrolment) -> str:
    company = store.get(e.company)
    if company is None or e.contact not in company.contacts:
        return f"{e.record} is not in the CRM any more"
    if not store.stages.is_open(company.stage):
        return f"the company is {company.stage} now"
    changed = changed_items(store, e.id)
    if changed:
        n = len(changed)
        return (f"{n} text{'s' if n != 1 else ''} changed outside the app: read and approve "
                f"{'them' if n != 1 else 'it'} with hermitcrm sequence reapprove {e.id}")
    return ""


def _resumed(store: Store, e: Enrolment, now: datetime) -> list[outreach.Item]:
    """Set `e` active; the current step's item loses the note of what held it,
    and a due step counts its days from today. Returns the items to write."""
    e.state, e.stop_note, e.paused_until = "active", "", None
    out = []
    current = e.current
    if current is not None and current.state == "due":
        current.due = now.date()
    if current is not None and current.item:
        item = outreach.get_item(store.root, current.item)
        if item is not None and (item.send_error or item.send_note):
            item.send_error = item.send_note = ""
            out.append(item)
    return out


def resume(store: Store, enrolment_id: str) -> Enrolment:
    now = store.now()
    with store.lock:
        e = _get(store, enrolment_id)
        _need(e, "paused", doing="resumed")
        why = _resume_refusal(store, e)
        if why:
            raise sequences.SequenceError(why)
        items = _resumed(store, e, now)
        _commit(store, f"sequence: {e.id} resumed", e, items)
    return e


def pause_all(store: Store, note: str = "") -> list[str]:
    """Pause every active enrolment (a week away). One commit."""
    note = note or PAUSE_ALL_NOTE
    done: list[str] = []
    with store.lock:
        every = [e for e in enrolments.every(store.root) if e.state == "active"]
        if not every:
            return []
        message = f"sequence: paused {len(every)} enrolment{'s' if len(every) != 1 else ''}"
        with store.batch(message):
            for e in every:
                items = _unqueue(store, e)
                e.state, e.stop_note, e.paused_until = "paused", note, None
                _commit(store, message, e, items)
                done.append(e.id)
    return done


def resume_all(store: Store, note: str = "") -> list[str]:
    """Resume the enrolments `pause_all` paused with this note; one that cannot
    resume (its company closed, a text changed) stays paused. One commit."""
    note = note or PAUSE_ALL_NOTE
    now = store.now()
    done: list[str] = []
    with store.lock:
        every = [e for e in enrolments.every(store.root)
                 if e.state == "paused" and e.stop_note == note and not _resume_refusal(store, e)]
        if not every:
            return []
        message = f"sequence: resumed {len(every)} enrolment{'s' if len(every) != 1 else ''}"
        with store.batch(message):
            for e in every:
                _commit(store, message, e, _resumed(store, e, now))
                done.append(e.id)
    return done


def stop(store: Store, enrolment_id: str, reason: str = "manual", note: str = "", *,
         now: datetime | None = None) -> Enrolment:
    """End the enrolment for good; its open items are skipped."""
    if reason not in enrolments.STOP_REASONS:
        raise sequences.SequenceError(f"the reason is one of {', '.join(enrolments.STOP_REASONS)}")
    now = now or store.now()
    with store.lock:
        e = _get(store, enrolment_id)
        if not e.is_open:
            raise sequences.SequenceError(f"{e.id} is {e.state} already")
        e.state, e.stop_reason, e.finished, e.paused_until = "stopped", reason, now, None
        e.stop_note = " ".join((note or "").split())
        message = f"sequence: {e.id} stopped ({reason})"
        with store.batch(message):
            skip_items(store, e, now=now)
            _commit(store, message, e)
    return e


def step_done(store: Store, enrolment_id: str, *, skipped: bool = False,
              note: str = "") -> Enrolment:
    """Tick off (or skip) the current step: a call, a task, or a manual email.
    An email step can only be skipped here: it is done when the mail is sent
    (Send now) or the mail you sent is logged."""
    now = store.now()
    with store.lock:
        e = _get(store, enrolment_id)
        _need(e, "active", doing="ticked off")
        step = e.current
        if (step is None or step.state != "due"
                or (step.type == "email" and step.mode != "manual")):
            raise sequences.SequenceError(f"step {e.step} is not a step you can tick off")
        if step.type == "email" and not skipped:
            raise sequences.SequenceError(f"step {step.n} is an email: send it (Send now) or "
                                          "log the mail you sent, or skip the step")
        items = []
        if step.item:
            item = outreach.get_item(store.root, step.item)
            if item is not None and item.is_open:
                _skip(item, outreach.SEQUENCE_STOPPED, "", now)
                items.append(item)
        step.state, step.done = ("skipped" if skipped else "done"), now
        step.note = " ".join((note or "").split()) or ("skipped by you" if skipped else "")
        e.step = step.n + 1
        _commit(store, f"sequence: {e.id} step {step.n} {'skipped' if skipped else 'done'}",
                e, items)
    return e


def may_send_now(store: Store, item: outreach.Item) -> bool:
    """Send now on a sequence's mail: only the `ready` item of the current, due,
    manual email step of an active enrolment (the send path checks it again)."""
    e = enrolments.get(store.root, item.enrolment)
    step = e.current if e is not None else None
    return (item.state == "ready" and e is not None and e.state == "active"
            and step is not None and step.item == item.id and step.state == "due"
            and step.type == "email" and step.mode == "manual")
