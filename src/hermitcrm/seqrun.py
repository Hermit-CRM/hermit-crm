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

from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from . import calling, enrolments, messaging, outreach, sequences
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
