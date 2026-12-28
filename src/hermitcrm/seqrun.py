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
import re
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from . import calling, enrolments, messaging, outreach, seqengine, sequences
from .enrolments import Enrolment, StepRun
from .i18n import N_, english, gettext as _, ngettext
from .seqengine import add_working_days
from .models import unique_slug
from .store import Store, load_config

SUPPORTED_TYPES = sequences.STEP_TYPES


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
    # The message after they accept, of a LinkedIn connect step: step n -> text.
    pitches: dict[int, str] = field(default_factory=dict)
    approach: str = ""                  # the approach's name `select` checked them against
    ai_steps: list[int] = field(default_factory=list)   # AI steps that run: drafted by prepare
    files: dict[int, list[Path]] = field(default_factory=dict)  # email step n -> files to attach

    @property
    def record(self) -> str:
        return f"{self.company}/{self.contact}"


@dataclass
class Preview:
    sequence: sequences.Sequence
    rows: list[Row]                     # in
    left_out: list[Row]

    @property
    def ai_drafts(self) -> int:
        """The AI drafts preparing this batch costs."""
        return sum(len(r.ai_steps) for r in self.rows)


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
        source = contact if d is not None and d.applies_to == "contact" else company
        value = (getattr(source, "extra", None) or {}).get(key)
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
                                      else _("no sequence '%(id)s'") % {"id": sequence_id})
    for step in seq.steps:
        if step.type not in SUPPORTED_TYPES:
            raise sequences.SequenceError(_("%(type)s steps are not available yet")
                                          % {"type": step.type})
        if step.text == "ai" and step.type not in outreach.CHANNELS:
            raise sequences.SequenceError(_("step %(step)s: a %(type)s text is a template")
                                          % {"step": step.n, "type": step.type})
    return seq


def _check_frameworks(root: Path, seq: sequences.Sequence) -> None:
    """An AI step's `framework` must be one the folder has."""
    named = [s for s in seq.steps if s.text == "ai" and s.framework]
    if not named:
        return
    from . import frameworks
    library = frameworks.load(root)
    for step in named:
        try:
            frameworks.resolve(library, override=step.framework)
        except ValueError as exc:
            raise sequences.SequenceError(_("step %(step)s: %(why)s")
                                          % {"step": step.n, "why": exc}) from None


def _first_email(seq: sequences.Sequence) -> sequences.Step | None:
    return next((s for s in seq.steps if s.type == "email"), None)


def _files(root: Path | None, step: sequences.Step, values: dict[str, str]) -> list[Path]:
    """The files of an email step for one contact: each path rendered with the
    contact's fields, inside the data folder, and there. Raises SequenceError."""
    out: list[Path] = []
    if not step.files:
        return out
    if root is None:
        raise sequences.SequenceError(_("step %(step)s has files but no data folder")
                                      % {"step": step.n})
    base = Path(root).resolve()
    for template in step.files:
        path = (base / sequences.render(template, values)).resolve()
        if base not in path.parents:
            raise sequences.SequenceError(_("step %(step)s: %(file)s is outside the data folder")
                                          % {"step": step.n, "file": path})
        if not path.is_file():
            raise sequences.SequenceError(_("step %(step)s: no file %(file)s")
                                          % {"step": step.n,
                                             "file": path.relative_to(base).as_posix()})
        out.append(path)
    return out


def _texts(seq: sequences.Sequence, row: Row, values: dict[str, str],
           root: Path | None = None) -> str:
    """Render every text step that is not skipped into `row.texts` (and a
    LinkedIn connect step's pitch into `row.pitches`); the reason the contact is
    left out, or ""."""
    first = _first_email(seq)
    first_subject = ""
    first_ai = first is not None and first.text == "ai"
    for step in seq.steps:
        if step.type not in sequences.TEXT_TYPES or step.n in row.skipped:
            continue
        if step.text == "ai":           # drafted when the enrolment is prepared
            row.ai_steps.append(step.n)
            continue
        if step.type != "email":
            body = seq.text(step, "body", row.language)
            if body is None:
                return _("no text in %(language)s for step %(step)s") % {
                    "language": row.language, "step": step.n}
            pitch = (seq.text(step, "pitch", row.language) or ""
                     if step.type == "linkedin" and step.action == "connect" else "")
            try:
                row.texts[step.n] = ("", sequences.render(body, values))
                if pitch:
                    row.pitches[step.n] = sequences.render(pitch, values)
            except sequences.SequenceError as exc:
                return str(exc)
            continue
        body = seq.text(step, "body", row.language)
        own_subject = step.n == (first.n if first else 0) or step.thread == "new"
        subject = seq.text(step, "subject", row.language) if own_subject else ""
        if body is None or (own_subject and subject is None):
            return _("no text in %(language)s for step %(step)s") % {
                "language": row.language, "step": step.n}
        try:
            body = sequences.render(body, values)
            subject = sequences.render(subject, values) if own_subject else ""
            if step.files:
                row.files[step.n] = _files(root, step, values)
        except sequences.SequenceError as exc:
            return str(exc)
        if step.n == (first.n if first else 0):
            first_subject = subject
        if not own_subject:
            # Re: an AI subject is written when the enrolment is prepared.
            subject = f"Re: {first_subject}" if first_subject and not first_ai else ""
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
                out[step.n] = _("no email address")
            elif blocked:
                out[step.n] = _("email to %(country)s is blocked") % {"country": blocked}
        elif step.type == "call" and not calling.parse_numbers(contact.phone or ""):
            out[step.n] = _("no phone number")
        elif step.type == "linkedin" and not (contact.linkedin or "").strip():
            out[step.n] = _("no LinkedIn profile")
        elif step.type == "whatsapp" and calling.whatsapp_number(contact.phone or "") is None:
            out[step.n] = _("no phone number with a country code")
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
    _check_frameworks(root, seq)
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
        cslug, _sep, pslug = ref.partition("/")
        company = store.get(cslug)
        if company is None or pslug not in company.contacts:
            left_out.append(Row(cslug, pslug, reason=_("not in the CRM")))
            continue
        open_ones = enrolments.open_for(root, cslug, pslug) or enrolments.open_for(root, cslug)
        if open_ones:
            left_out.append(Row(cslug, pslug, reason=_("already in a sequence (%(id)s)")
                                % {"id": open_ones[0].id}))
            continue
        if not store.stages.is_open(company.stage):
            left_out.append(Row(cslug, pslug,
                                reason=_("its company is %(stage)s (a closed or parked stage)")
                                % {"stage": company.stage}))
            continue
        (lifted if ref in anyway else to_select).append(ref)

    need_address = any(s.type != "email" for s in seq.steps)
    picked: list[outreach.Candidate] = []

    def run(refs: list[str], override: bool) -> None:
        sel = outreach.select(store, contacts=refs, channel="email", kind="first-touch",
                              limit=len(refs), config=config, today=now.date(),
                              override=override, need_approach=seq.has_ai,
                              need_address=not need_address, approach=seq.approach)
        if sel.gate:
            raise sequences.SequenceError(sel.gate)
        for cand in sel.excluded + sel.stage_left_out:
            left_out.append(Row(cand.company.slug, cand.contact.slug,
                                reason=cand.reason or _("its company is %(stage)s")
                               % {"stage": cand.stage_blocked},
                                overridable=cand.overridable and not cand.never_lifted))
        for cand in sel.over_limit:
            left_out.append(Row(cand.company.slug, cand.contact.slug,
                                reason=_("over the batch limit")))
        picked.extend(sel.picked)

    for ref in lifted:          # one at a time: `override` applies to one named contact
        run([ref], True)
    if to_select:
        run(to_select, False)

    taken: set[str] = set()
    for cand in picked:
        company, contact = cand.company, cand.contact
        row = Row(company.slug, contact.slug, warnings=list(cand.warnings),
                  approach=cand.approach or "")
        if company.slug in taken:
            row.reason = _("its company already has a contact in this batch")
            left_out.append(row)
            continue
        row.language = messaging.draft_language(company, contact, messages=messages)
        row.skipped = _skips(seq, company, contact, settings)
        row.reason = _texts(seq, row, fields_for(store, company, contact, config), store.root)
        if not row.reason and len(row.skipped) == len(seq.steps):
            row.reason = _("every step would be skipped")
        if row.reason:
            row.texts = {}
            left_out.append(row)
            continue
        _dates(seq, row, now.date(), settings.days)
        taken.add(company.slug)
        rows.append(row)
    return Preview(sequence=seq, rows=rows, left_out=left_out)


LINKEDIN_SKIP_AFTER_DAYS = 3


def _kind(seq: sequences.Sequence, step: sequences.Step) -> str:
    """The first email and every LinkedIn connect are first touches (a connect
    counts against the invite caps and offers Accepted whatever its place); a
    WhatsApp message is one when no text step comes before it."""
    if step.type == "email":
        first = _first_email(seq)
        return outreach.FIRST_TOUCH if first is not None and step.n == first.n \
            else outreach.FOLLOW_UP
    if step.type == "linkedin":
        return outreach.FIRST_TOUCH if step.action == "connect" else outreach.FOLLOW_UP
    earlier = any(s.type in sequences.TEXT_TYPES for s in seq.steps if s.n < step.n)
    return outreach.FOLLOW_UP if earlier else outreach.FIRST_TOUCH


def _step_runs(seq: sequences.Sequence, row: Row) -> list[StepRun]:
    runs = []
    for s in seq.steps:
        # A LinkedIn step not done in 3 working days is skipped (spec 6.2): a
        # full invite cap never stalls the steps behind it.
        skip = s.skip_after_days
        if skip is None and s.type == "linkedin":
            skip = LINKEDIN_SKIP_AFTER_DAYS
        run = StepRun(n=s.n, type=s.type, wait_days=s.wait_days,
                      skip_after_days=skip,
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
                          state="preparing" if row.ai_steps else "review",
                          sequence=seq.id, name=seq.name,
                          company=row.company, contact=row.contact, language=row.language,
                          approach=seq.approach or row.approach, pool=seq.pool,
                          call_stops=list(seq.call_stops), step=1,
                          steps=_step_runs(seq, row), batch=batch, created=now)
            items: list[outreach.Item] = []
            taken = ({f.stem for f in outreach.outreach_dir(root).glob("*.md")}
                     if outreach.outreach_dir(root).is_dir() else set())
            for run in e.steps:
                if (run.type not in sequences.TEXT_TYPES or run.state == "skipped"
                        or run.n in row.ai_steps):
                    continue
                subject, body = row.texts[run.n]
                kind = _kind(seq, seq.steps[run.n - 1])
                item_id = unique_slug(f"{now:%Y-%m-%dT%H%M}-{run.type}-{row.company}-"
                                      f"{row.contact}", taken)
                taken.add(item_id)
                item = outreach.Item(
                    id=item_id, state="drafted", kind=kind, channel=run.type,
                    company=row.company, contact=row.contact, subject=subject, body=body,
                    pitch=row.pitches.get(run.n, ""),
                    language=row.language, batch=batch, created=now, drafted=now,
                    flags=list(row.warnings), enrolment=e.id, step=run.n)
                item.body = _with_opt_out(store, item)
                files = row.files.get(run.n, [])
                if files:
                    from .attachments import Incoming
                    item.attachments = store.add_files(
                        row.company, [Incoming(f.name, f.read_bytes()) for f in files])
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
                paths += [store.attachment_path(row.company, a.file)
                          for item in items for a in item.attachments]
                store.notify(message, paths)
            made.append(e)
    if seq.auto_approve:
        # The person chose this in sequences.toml: what passes every check is
        # approved now, exactly as it was written; the rest waits in Review.
        wanted = {e.id: review_code(store, e) for e in made if e.state == "review"}
        if wanted:
            approve_ready(store, wanted, now=now)
    return made


def connect_outlook(store: Store, plan: Preview, config: dict, now: datetime) -> str:
    """How many of the batch's LinkedIn connect steps the invite caps will likely
    skip (spec 6.2), or "" when it has none. Invites left: the lower of today's
    and this week's; a step waits its skip_after_days, so this is a guess."""
    from . import linkedin
    connects = sum(1 for row in plan.rows for s in plan.sequence.steps
                   if s.type == "linkedin" and s.action == "connect" and s.n not in row.skipped)
    if not connects:
        return ""
    cfg = linkedin.settings_from_config(config)
    have = linkedin.counters(store, now, cfg)
    today = max(0, cfg.invites_per_day - have.invites_today)
    week = max(0, cfg.invites_per_week - have.invites_week)
    left = 0 if have.blocked else min(today, week)
    steps = ngettext("%(count)s connect step", "%(count)s connect steps",
                     connects) % {"count": connects}
    invites = ngettext("%(count)s invite left", "%(count)s invites left",
                       left) % {"count": left}
    return _("%(steps)s; about %(about)s will be skipped at the current invite cap "
             "(%(invites)s: %(today)s today, %(week)s this week)") % {
        "steps": steps, "about": max(0, connects - left), "invites": invites,
        "today": today, "week": week}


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



# ---------------------------------------------------------------- prepare
#
# An enrolment with AI steps is written `preparing` (its template items only);
# prepare researches the contact once and drafts each AI step, giving every
# later draft the texts before it, then moves it to `review` in one commit. It
# runs as a background job (`prepare_all`); a failure leaves the enrolment
# `preparing` with the reason in `stop_note`, and nothing of its AI steps.

PREPARE_KIND = "sequence-prepare"


class PrepareError(sequences.SequenceError):
    """A preparation that could not finish: plain words."""


def _run_kind(e: Enrolment, run: StepRun) -> str:
    """`_kind`'s rules on the enrolment's own snapshot of the steps."""
    if run.type == "email":
        first = next((s for s in e.steps if s.type == "email"), None)
        return outreach.FIRST_TOUCH if first is not None and first.n == run.n \
            else outreach.FOLLOW_UP
    if run.type == "linkedin":
        return outreach.FIRST_TOUCH if run.action == "connect" else outreach.FOLLOW_UP
    earlier = any(s.type in sequences.TEXT_TYPES for s in e.steps if s.n < run.n)
    return outreach.FOLLOW_UP if earlier else outreach.FIRST_TOUCH


def _first_email_run(e: Enrolment) -> StepRun | None:
    return next((s for s in e.steps if s.type == "email"), None)


def earlier_texts(e: Enrolment, texts: dict[int, outreach.Item], before: int) -> str:
    """The texts of the steps before `before`, in order, each headed with its
    step: what a later draft must not repeat."""
    parts = []
    for s in e.steps:
        if s.n >= before:
            break
        item = texts.get(s.n)
        if item is None:
            continue
        head = f"Step {s.n} ({s.type})" + (f", subject: {item.subject}" if item.subject else "")
        text = item.body.strip()
        if item.pitch.strip():
            text += f"\n(after they accept: {item.pitch.strip()})"
        parts.append(f"{head}\n{text}")
    return "\n\n".join(parts)[:outreach.REPLY_LIMIT]


def _ask(store: Store, e: Enrolment, run: StepRun, kind: str, company, contact, approach,
         research, texts: dict[int, outreach.Item], framework, drafter) -> outreach.Draft:
    """One AI draft for `run`, given the texts of the other steps: the subject
    set as the step needs it. Raises PrepareError when there is no usable draft."""
    brief = outreach.make_brief(store, company, contact, approach, research,
                                language=e.language)
    brief.step = run.brief
    try:
        draft = drafter.draft(kind, company, contact, research, run.type, approach=approach,
                              brief=brief, language=e.language, framework=framework,
                              sequence_texts=earlier_texts(e, texts, run.n))
    except Exception as exc:
        raise PrepareError(_("step %(step)s: no usable draft from the AI: %(why)s")
                           % {"step": run.n, "why": exc or type(exc).__name__}) from exc
    if draft.failed:
        raise PrepareError(_("step %(step)s: no usable draft from the AI: %(why)s")
                           % {"step": run.n, "why": draft.failed})
    if run.type != "email":
        draft.subject = ""
    else:
        first = _first_email_run(e)
        first_item = texts.get(first.n) if first is not None else None
        if first is not None and first.n != run.n and run.thread != "new":
            draft.subject = f"Re: {first_item.subject}" if first_item is not None else ""
    return draft


def _draft_step(store: Store, e: Enrolment, run: StepRun, company, contact, approach,
                research, texts: dict[int, outreach.Item], library, step_framework: str,
                drafter, now: datetime) -> outreach.Item:
    """One AI draft for `run`, as an item (not written). Raises PrepareError."""
    from . import frameworks
    kind = _run_kind(e, run)
    flags: list[str] = []
    framework = None
    if kind == outreach.FIRST_TOUCH:
        try:
            framework, note = frameworks.resolve(
                library, approach.default_framework if approach else "", step_framework)
        except ValueError as exc:
            raise PrepareError(_("step %(step)s: %(why)s")
                               % {"step": run.n, "why": exc}) from None
        if note:
            flags.append(note)
        framework, why = outreach.meet_needs(library, approach, framework, research.findings)
        if why:
            flags.append(why)
    draft = _ask(store, e, run, kind, company, contact, approach, research, texts, framework,
                 drafter)
    item = outreach.Item(
        id="", kind=kind, channel=run.type, company=e.company, contact=e.contact,
        approach=approach.name if approach is not None else e.approach,
        framework=framework.id if framework is not None else "",
        research_level=research.level, findings=list(research.findings),
        proposals=research.proposals, notes_linked=True,
        flags=flags + [n for n in research.notes if n not in flags],
        batch=e.batch, created=now, enrolment=e.id, step=run.n)
    fallback = not any(f.usable for f in research.findings)
    outreach._apply_draft(item, draft, fallback, now)
    if run.type == "email":
        item.body = _with_opt_out(store, item)
    return item


@english()
def prepare(store: Store, enrolment_id: str, researcher, drafter, *,
            config: dict | None = None, now: datetime | None = None) -> Enrolment:
    """Research the contact and draft every AI step of a `preparing` enrolment;
    it goes to `review`. A failure keeps it `preparing` with the reason in
    `stop_note` and raises; an enrolment declined meanwhile gets nothing."""
    root = Path(store.root)
    config = config if config is not None else load_config(root)
    now = now or store.now()
    e = _get(store, enrolment_id)
    _need(e, "preparing", doing=_("prepared"))
    try:
        return _prepare(store, e, researcher, drafter, config, now)
    except Exception as exc:
        why = str(exc) or type(exc).__name__
        with store.lock:
            fresh = enrolments.get(root, e.id)
            if fresh is not None and fresh.state == "preparing":
                fresh.stop_note = " ".join(
                    (_("preparation failed: %(why)s") % {"why": why}).split())[:300]
                _commit(store, f"sequence: {e.id} preparation failed", fresh)
        if isinstance(exc, sequences.SequenceError):
            raise
        raise PrepareError(why) from exc


def _prepare(store: Store, e: Enrolment, researcher, drafter, config: dict,
             now: datetime) -> Enrolment:
    from . import frameworks, notes, playbook
    from .enrich import EnrichError
    root = Path(store.root)
    company = store.get(e.company)
    contact = company.contacts.get(e.contact) if company is not None else None
    if contact is None:
        raise PrepareError(_("%(record)s is not in the CRM any more")
                           % {"record": e.record})
    approach = playbook.load(root).approach(e.approach) if e.approach else None
    library = frameworks.load(root)
    seq = sequences.load(root, config).get(e.sequence)
    todo = [s for s in e.steps
            if s.type in sequences.TEXT_TYPES and s.state != "skipped" and not s.item]
    texts = {s.n: i for s in e.steps if s.item
             for i in [outreach.get_item(root, s.item)] if i is not None}
    drafted: list[outreach.Item] = []
    if todo:
        try:
            research = researcher.research(company, contact)
        except (EnrichError, outreach.OutreachError) as exc:
            research = outreach.Research(level=getattr(researcher, "level", ""),
                                         notes=[f"research failed: {exc}"])
        with store.batch(f"sequence: {e.id} research"):
            notes.save_findings(store, company.slug, contact.slug, research.findings)
        research.findings = notes.snapshot(store.get(company.slug), contact.slug,
                                           store.today())
        for run in todo:
            step_def = (seq.steps[run.n - 1]
                        if seq is not None and len(seq.steps) >= run.n
                        and seq.steps[run.n - 1].type == run.type else None)
            item = _draft_step(store, e, run, company, contact, approach, research, texts,
                               library, step_def.framework if step_def else "", drafter, now)
            texts[run.n] = item
            drafted.append(item)
    with store.lock:
        fresh = enrolments.get(root, e.id)
        if fresh is None or fresh.state != "preparing":
            return fresh if fresh is not None else e
        taken = ({f.stem for f in outreach.outreach_dir(root).glob("*.md")}
                 if outreach.outreach_dir(root).is_dir() else set())
        for item in drafted:
            item.id = unique_slug(f"{now:%Y-%m-%dT%H%M}-{item.channel}-{e.company}-"
                                  f"{e.contact}", taken)
            taken.add(item.id)
            fresh.step_at(item.step).item = item.id
            item.checks = check(store, item)
        changed = list(drafted)
        first = _first_email_run(fresh)
        first_item = texts.get(first.n) if first is not None else None
        for run in fresh.steps:     # a template reply to an AI first email: Re: its subject
            if (run.type != "email" or first is None or run.n == first.n
                    or run.thread == "new" or not run.item or first_item is None):
                continue
            item = outreach.get_item(root, run.item)
            if item is None or item.ai_body or item.state != "drafted":
                continue
            if item.subject in ("", f"Re: {first_item.subject}"):
                item.subject = f"Re: {first_item.subject}"
                item.checks = check(store, item)
                changed.append(item)
        fresh.state, fresh.stop_note = "review", ""
        _commit(store, f"sequence: {e.id} prepared", fresh, changed)
    return fresh


def prepare_all(store: Store, ids: list[str], researcher, drafter, report=None) -> dict:
    """The job: prepare each enrolment; one that fails is a line, the rest go on."""
    import logging
    lines: list[str] = []
    prepared = 0
    for n, eid in enumerate(ids):
        if report is not None:
            report(_("Preparing %(id)s") % {"id": eid}, done=n, total=len(ids))
        try:
            e = prepare(store, eid, researcher, drafter)
        except sequences.SequenceError as exc:
            lines.append(_("%(id)s: not prepared (%(why)s)") % {"id": eid, "why": exc})
            continue
        except Exception as exc:                    # one never stops the others
            logging.getLogger(__name__).exception("preparing %s", eid)
            lines.append(_("%(id)s: not prepared (%(why)s)") % {"id": eid, "why": exc})
            continue
        if e.state == "review":
            prepared += 1
            lines.append(_("%(id)s: prepared") % {"id": eid})
        else:
            lines.append(_("%(id)s: not prepared (it is %(state)s now)")
                         % {"id": eid, "state": e.state})
    return {"lines": lines, "prepared": prepared, "link": "/sequences?tab=review",
            "link_text": _("Review them")}


# ----------------------------------------------------------------- review
#
# What the Sequences page's Review tab and its cards need: the problems of an
# enrolment's texts (the hard checks, and a later text that says the same as an
# earlier one), a code for what the card showed, editing a text before and
# after approval, regenerating an AI step, and the earliest day of each step.

REPEAT_SHARE = 0.8      # a later text that shares this much of its words repeats
REPEAT_MIN_WORDS = 5    # texts shorter than this (a connect note) are not compared


def _words(store: Store, item: outreach.Item) -> set[str]:
    """The words of a text without its opt-out line, greeting and sign-off."""
    rules = outreach.channel_rules(item.channel, messaging.load_messages(store.root))
    line = outreach.opt_out_line(store.root, item.kind, item.channel, item.language or "en",
                                 rules)
    lines = [x for x in outreach.without_line(item.body, line).splitlines() if x.strip()]
    return set(re.findall(r"\w+", "\n".join(lines[1:-1]).lower()))


def review_problems(store: Store, e: Enrolment,
                    items: list[outreach.Item] | None = None) -> dict[str, list[str]]:
    """Item id -> what is wrong with its text: the hard checks, and `repeats
    step n` when an AI text and another share `REPEAT_SHARE` of the words of
    the shorter one. Only texts not sent yet; no problem, no key. `items`: the
    texts as they would be (an edit not written yet), else as on disk."""
    texts = [i for i in (items if items is not None else _items(store, e))
             if i.state in UNSENT]
    texts.sort(key=lambda i: i.step)
    out = {i.id: list(check(store, i)) for i in texts}
    words = {i.id: _words(store, i) for i in texts}
    for n, a in enumerate(texts):
        for b in texts[n + 1:]:
            if not (a.ai_body or b.ai_body):
                continue
            small = min(len(words[a.id]), len(words[b.id]))
            if small >= REPEAT_MIN_WORDS and \
                    len(words[a.id] & words[b.id]) / small >= REPEAT_SHARE:
                out[b.id].append(_("repeats step %(step)s") % {"step": a.step})
    return {k: v for k, v in out.items() if v}


def _no_text_yet(e: Enrolment) -> str:
    run = next((s for s in e.steps if s.type in sequences.TEXT_TYPES
                and s.state != "skipped" and not s.item), None)
    return _("step %(step)s has no text yet: prepare it") % {
        "step": run.n} if run is not None else ""


def review_code(store: Store, e: Enrolment) -> str:
    """`shown_code` over every text of the enrolment: what its card shows."""
    return shown_code(store, _items(store, e))


def _problems_or_unreadable(store: Store, e: Enrolment) -> dict | str:
    try:
        return review_problems(store, e)
    except Exception as exc:          # a file broken by hand: not ready, never a crash
        return f"a file of it cannot be read: {exc}"


def ready_to_approve(store: Store) -> list[Enrolment]:
    """Enrolments in review with every text written and no problem, oldest first."""
    out = [e for e in enrolments.every(store.root)
           if e.state == "review" and not _no_text_yet(e) and not _problems_or_unreadable(store, e)]
    return sorted(out, key=lambda e: (e.created or datetime.min, e.id))


CHANGED_SINCE = "changed since you looked"


def approve_ready(store: Store, wanted: dict[str, str], *,
                  now: datetime | None = None) -> tuple[list[str], list[str]]:
    """Approve the enrolments the person was shown (id -> `review_code`), each
    only when it is still ready and its texts are as shown. Returns (approved
    ids, "<id>: <why>" for the others). Approved ones are released by a run
    after the locks are let go."""
    done: list[str] = []
    not_done: list[str] = []
    with held(store):            # once: a busy send refuses the batch, not each in turn
        ready = {e.id: e for e in ready_to_approve(store)}
        for eid, code in wanted.items():
            e = ready.get(eid)
            if e is None or review_code(store, e) != code:
                not_done.append(f"{eid}: {_('changed since you looked')}")
                continue
            try:
                approve(store, eid, now=now, shown=code)
            except sequences.SequenceError as exc:
                not_done.append(f"{eid}: {exc}")
                continue
            done.append(eid)
    for eid in done:
        run(store.root, store=store, only=eid, now=now)
    return done, not_done


def _settle(store: Store, item: outreach.Item, matched: bool, found: list[str]) -> None:
    """After a change to an item's text: a draft gets its checks; an approved
    item (planned and later) must pass them all, keeps no accepted problems
    and gets a new stamp only when the old one matched the file it replaced."""
    from .send import approval_hash
    if item.state == "drafted":
        item.checks = check(store, item)
        return
    if found:
        raise sequences.SequenceError(_("Not saved: %(id)s: %(problems)s")
                                      % {"id": item.id, "problems": "; ".join(found)})
    item.checks = []
    if matched:
        item.send_hash = approval_hash(store, item)


def _matches(store: Store, item: outreach.Item) -> bool:
    """Was the item approved as it is now? Not while its mailbox is gone: a new stamp
    then would lose the box's From address, so an edit leaves it to approve again."""
    from . import mailboxes
    from .send import approval_matches, box_gone
    roster = mailboxes.load(load_config(store.root))
    return approval_matches(store, item, roster) and not box_gone(store, item, roster)


def _rewrite_re(store: Store, e: Enrolment, old: str, new: str,
                matched: dict[str, bool]) -> list[outreach.Item]:
    """The reply-thread emails whose subject is `Re: <old>` (or empty) get
    `Re: <new>`. Not a tracked edit: the subject follows the first email."""
    first = _first_email_run(e)
    out = []
    for run in e.steps:
        if (run.type != "email" or first is None or run.n == first.n
                or run.thread == "new" or not run.item):
            continue
        item = outreach.get_item(store.root, run.item)
        if item is None or item.state not in UNSENT or item.message_id:
            continue
        if item.subject in ("", f"Re: {old}") and item.subject != f"Re: {new}":
            matched[item.id] = _matches(store, item)
            item.subject = f"Re: {new}"
            out.append(item)
    return out


def _save_changed(store: Store, e: Enrolment, changed: list[outreach.Item],
                  matched: dict[str, bool], message: str) -> None:
    current = {i.id: i for i in _items(store, e)}
    current.update({i.id: i for i in changed})
    found = review_problems(store, e, list(current.values()))
    for item in changed:
        _settle(store, item, matched.get(item.id, False), found.get(item.id, []))
    _commit(store, message, None, changed)


def _clean_note(note: str) -> str:
    try:
        return outreach._clean_note(note)
    except outreach.OutreachError as exc:
        raise sequences.SequenceError(str(exc)) from None


def edit_text(store: Store, item_id: str, subject: str | None = None,
              body: str | None = None, pitch: str | None = None, note: str = "", *,
              now: datetime | None = None) -> tuple[outreach.Item, list[int]]:
    """Save the person's edit of a sequence text (None: that part unchanged),
    in review or after approval. An AI text's change is a tracked edit with
    `note`. After approval the text must pass every check (else nothing is
    saved) and keeps its approval: the person wrote it. A file someone changed
    by hand since approval keeps its moved fingerprint (Read and approve again).
    A new subject on the first email carries over to the replies. Returns the
    item and the steps whose subject followed. One commit."""
    now = now or store.now()
    note = _clean_note(note)
    if body is not None and not body.strip():
        raise sequences.SequenceError(_("Not saved: the text is empty"))
    with held(store):
        item = outreach.get_item(store.root, item_id)
        if item is None or not item.enrolment:
            raise sequences.SequenceError(_("no sequence text %(id)r") % {"id": item_id})
        e = _get(store, item.enrolment)
        _need(e, "review", "active", "paused", doing=_("edited"))
        if item.message_id:
            raise sequences.SequenceError(
                _("%(id)s: a try to send it may have gone out; look in Sent first")
                % {"id": item.id})
        if item.state not in UNSENT:
            raise sequences.SequenceError(
                _("%(id)s is %(state)s; only a text not sent yet can be edited")
                % {"id": item.id, "state": item.state})
        run_ = e.step_at(item.step)
        if run_ is None or run_.is_closed:
            raise sequences.SequenceError(_("step %(step)s is already done or skipped")
                                          % {"step": item.step})
        matched = {item.id: _matches(store, item)}
        old_subject = item.subject
        outreach._edit(item, subject, body, pitch)
        if item.channel == "email":
            item.body = _with_opt_out(store, item)
        outreach.track_edit(item, note, now)
        changed = [item]
        first = _first_email_run(e)
        if first is not None and first.n == item.step and item.subject != old_subject:
            changed += _rewrite_re(store, e, old_subject, item.subject, matched)
        _save_changed(store, e, changed, matched, f"sequence: {e.id} step {item.step} edited")
    return item, [i.step for i in changed[1:]]


def _typed_differs(item: outreach.Item, typed: dict) -> bool:
    """Whether the fields as a browser posted them differ from the item's text
    (line endings and a subject's spacing do not count)."""
    import copy
    probe = copy.copy(item)
    outreach._edit(probe, typed.get("subject"), typed.get("body"), typed.get("pitch"))
    return (probe.subject, probe.body, probe.pitch) != (item.subject, item.body, item.pitch)


def save_typed(store: Store, enrolment_id: str, typed: dict[int, dict], *,
               now: datetime | None = None) -> tuple[list[int], list[int]]:
    """Save every step whose text as posted from its card (step -> subject, body,
    pitch, note) differs from the text the card was rendered from. A `Re:`
    subject that followed an edit of the first email is kept when its own field
    was left as shown. Returns (saved steps, steps whose subject followed)."""
    saved: list[int] = []
    followed: list[int] = []
    with held(store):
        e = _get(store, enrolment_id)
        before = {i.step: i for i in _items(store, e)}
        for n in sorted(typed):
            item = before.get(n)
            if item is None or not _typed_differs(item, typed[n]):
                continue
            fresh = outreach.get_item(store.root, item.id)
            fields = {k: typed[n].get(k) for k in ("subject", "body", "pitch")}
            if fresh is not None and fresh.subject != item.subject and \
                    fields["subject"] is not None and \
                    " ".join(fields["subject"].split()) == item.subject:
                fields["subject"] = None          # it followed step 1: keep that
            _item, rewritten = edit_text(store, item.id, note=typed[n].get("note", ""),
                                     now=now, **fields)
            saved.append(n)
            followed += [r for r in rewritten if r not in followed]
    return saved, [n for n in followed if n not in saved]


def approve_typed(store: Store, enrolment_id: str, typed: dict[int, dict], shown: str, *,
                  now: datetime | None = None) -> tuple[Enrolment, list[int]]:
    """Approve from a card: first save what was typed in its fields, then approve
    those texts. `shown` is the code of the texts the card was rendered with, so
    nothing else is approved. Returns the enrolment and the steps saved."""
    with held(store):
        e = _get(store, enrolment_id)
        _need(e, "review", doing=_("approved"))
        if review_code(store, e) != shown:
            raise sequences.SequenceError(
                _("not approved: the texts changed since you read them; look again"))
        saved, _followed = save_typed(store, enrolment_id, typed, now=now)
        try:
            e = approve(store, enrolment_id, now=now,
                        shown=review_code(store, _get(store, enrolment_id)))
        except sequences.SequenceError as exc:
            if not saved:
                raise
            steps = ", ".join(str(n) for n in saved)
            raise sequences.SequenceError(
                _("your change to step %(steps)s is saved, but %(why)s")
                % {"steps": steps, "why": exc}) from None
    return e, saved

def regenerate(store: Store, enrolment_id: str, step: int, drafter, note: str = "", *,
               now: datetime | None = None) -> outreach.Item:
    """A new AI draft for one AI step of an enrolment in review, from the notes
    as they are now. The old text, its edits and `note` move to `earlier`. The
    draft is written only when nothing changed meanwhile (an approval, an edit);
    a failed draft changes nothing. One commit."""
    from . import frameworks, notes, playbook
    now = now or store.now()
    note = _clean_note(note)
    root = Path(store.root)
    e = _get(store, enrolment_id)
    _need(e, "review", doing=_("regenerated"))
    run_ = e.step_at(step)
    if run_ is None or not run_.item:
        raise sequences.SequenceError(_("step %(step)s has no text to regenerate")
                                      % {"step": step})
    item = outreach.get_item(root, run_.item)
    if item is None:
        raise sequences.SequenceError(_("item %(id)s is missing") % {"id": run_.item})
    if not item.ai_body:
        raise sequences.SequenceError(_("step %(step)s is a template text: edit it instead")
                                      % {"step": step})
    if item.state != "drafted":
        raise sequences.SequenceError(_("%(id)s is %(state)s")
                                      % {"id": item.id, "state": item.state})
    start = (item.subject, item.body, item.pitch, list(item.edits))
    company = store.get(e.company)
    contact = company.contacts.get(e.contact) if company is not None else None
    if contact is None:
        raise sequences.SequenceError(_("%(record)s is not in the CRM any more")
                                      % {"record": e.record})
    approach = playbook.load(root).approach(item.approach) if item.approach else None
    kind = _run_kind(e, run_)
    framework = None
    if kind == outreach.FIRST_TOUCH:
        library = frameworks.load(root)
        framework, _note = outreach.item_framework(library, item)
        if framework is not None:
            framework, _note = outreach.meet_needs(library, approach, framework,
                                                    item.findings)
    research = outreach.Research(
        findings=notes.snapshot(company, contact.slug, store.today()),
        level=item.research_level)
    texts = {s.n: i for s in e.steps if s.item and s.n != step
             for i in [outreach.get_item(root, s.item)] if i is not None}
    draft = _ask(store, e, run_, kind, company, contact, approach, research, texts, framework,
                 drafter)
    with held(store):
        fresh = enrolments.get(root, e.id)
        cur = outreach.get_item(root, item.id)
        if (fresh is None or fresh.state != "review" or cur is None or cur.state != "drafted"
                or (cur.subject, cur.body, cur.pitch, list(cur.edits)) != start):
            raise sequences.SequenceError(_("it changed while the new text was being written; "
                                            "nothing was saved"))
        old_subject = cur.subject
        cur.earlier.append(outreach.Earlier(
            ai_subject=cur.ai_subject, ai_pitch=cur.ai_pitch, ai_body=cur.ai_body,
            model=cur.model, drafted=outreach.fmt_datetime(cur.drafted),
            replaced=outreach.fmt_datetime(now), why=note, edits=cur.edits))
        cur.edits = []
        cur.findings = list(research.findings)
        if framework is not None:
            cur.framework = framework.id
        fallback = not any(f.usable for f in research.findings)
        outreach._apply_draft(cur, draft, fallback, now)
        if cur.channel == "email":
            cur.body = _with_opt_out(store, cur)
        changed = [cur]
        matched: dict[str, bool] = {}
        first = _first_email_run(fresh)
        if first is not None and first.n == step and cur.subject != old_subject:
            changed += _rewrite_re(store, fresh, old_subject, cur.subject, matched)
        _save_changed(store, fresh, changed, matched,
                      f"sequence: {e.id} step {step} regenerated")
    return cur


def earliest_dates(e: Enrolment, today: date, days: tuple[int, ...]) -> dict[int, date]:
    """Step number -> its day: the due day of a step that came due, else the
    earliest it can come due (the engine's rule: its wait counts from the latest
    closed step before it, or the approval; a step not closed yet closes today
    at the earliest). Skipped steps have none unless they were due."""
    out: dict[int, date] = {}
    last: date | None = e.approved.date() if e.approved else None
    for s in e.steps:
        if s.is_closed:
            if s.due is not None:
                out[s.n] = s.due
            if s.done is not None:
                last = max(last, s.done.date()) if last else s.done.date()
            continue
        if s.state == "due" and s.due is not None:
            out[s.n] = s.due
            last = max(s.due, today)
            continue
        start = add_working_days(last if last else today, s.wait_days, days)
        out[s.n] = add_working_days(max(start, today), 0, days)
        last = out[s.n]
    return out


def _day(d: date) -> str:
    return f"{d:%a} {d.day} {d:%b}"


def status_line(store: Store, e: Enrolment, *, today: date | None = None,
                days: tuple[int, ...] | None = None) -> str:
    """Where an open enrolment stands, in one line for a contact or company page:
    `In sequence <name>: step 2 of 6, next: call on Tue 8 Dec`."""
    name = e.name or e.sequence
    if e.state == "preparing":
        return _("In sequence %(name)s: being prepared") % {"name": name}
    if e.state == "review":
        return _("In sequence %(name)s: in review") % {"name": name}
    of = len(e.steps)
    at = _("step %(step)s of %(of)s") % {"step": min(e.step, of), "of": of}
    if e.state == "paused":
        if _ooo_paused(e):
            return _("In sequence %(name)s: %(step)s, paused until %(day)s "
                     "(out of office)") % {"name": name, "step": at,
                                           "day": _day(e.paused_until)}
        return _("In sequence %(name)s: %(step)s, paused: %(why)s") % {
            "name": name, "step": at, "why": e.stop_note or _("by you")}
    nxt = next((s for s in e.steps if not s.is_closed), None)
    if nxt is None:
        return _("In sequence %(name)s: %(step)s, nothing left to do") % {
            "name": name, "step": at}
    if days is None:
        days = _send_settings(load_config(store.root)).days
    when = earliest_dates(e, today or store.today(), days).get(nxt.n)
    kind = nxt.type + (f" {nxt.action}" if nxt.action else "")
    if when:
        return _("In sequence %(name)s: %(step)s, next: %(kind)s on %(day)s") % {
            "name": name, "step": at, "kind": kind, "day": _day(when)}
    return _("In sequence %(name)s: %(step)s, next: %(kind)s") % {
        "name": name, "step": at, "kind": kind}


def record_lines(store: Store, company: str, contact: str = "") -> list[dict]:
    """The open enrolments of a company (or one of its contacts) with their
    status lines, for the record pages: [{"e", "line", "ooo"}]."""
    found = enrolments.open_for(store.root, company, contact) if contact \
        else enrolments.open_for(store.root, company)
    if not found:
        return []
    days = _send_settings(load_config(store.root)).days
    return [{"e": e, "line": status_line(store, e, days=days), "ooo": _ooo_paused(e)}
            for e in found]

# ------------------------------------------------------------------ facts


def facts(store: Store, e: Enrolment, now: datetime, config: dict) -> seqengine.Facts:
    """What the engine needs to know about this enrolment's contact at `now`.
    Reads only; a suppression list that cannot be read raises (the caller holds
    or skips, never guesses)."""
    from . import bcc, calendar_sync, suppress
    from .models import do_not_contact
    root = Path(store.root)
    settings = _send_settings(config)
    company = store.get(e.company, refresh=True)     # from disk: another process may have logged a reply
    contact = company.contacts.get(e.contact) if company is not None else None
    items: dict[str, seqengine.ItemFact] = {}
    for s in e.steps:
        if s.item:
            item = outreach.get_item(root, s.item)
            if item is not None:
                items[s.item] = seqengine.ItemFact(item.state, item.sent, item.sent_with,
                                                   item.send_error or item.send_note,
                                                   accepted=item.accepted is not None)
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
        raise sequences.SequenceError(_("no enrolment %(id)r (or its file cannot be read: "
                                        "hermitcrm check)") % {"id": enrolment_id})
    return e


def _need(e: Enrolment, *states: str, doing: str) -> None:
    if e.state not in states:
        raise sequences.SequenceError(
            _("%(id)s is %(state)s; only an enrolment that is %(states)s can be "
              "%(doing)s") % {"id": e.id, "state": e.state, "states": " or ".join(states),
                              "doing": doing})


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
    longer matches: what someone changed after approval (a hand edit, an agent). An
    email whose mailbox is gone from the list is not in it: it waits on its mailbox
    (`mailbox_wait`), and is approved again only once it has one."""
    from . import mailboxes
    from .send import approval_matches, box_gone
    e = _get(store, enrolment_id)
    roster = mailboxes.load(load_config(store.root))
    return [i for i in _items(store, e)
            if i.state in UNSENT and not approval_matches(store, i, roster)
            and not box_gone(store, i, roster)]


def _gone_refusal(store: Store, items, roster=None) -> str:
    """"not approved: <why>" when an email of these has a mailbox that is gone from the
    list (`send.box_gone`): a stamp then would lose its From address. "" else."""
    from . import mailboxes
    from .send import box_gone
    roster = roster if roster is not None else mailboxes.load(load_config(store.root))
    for item in items:
        why = box_gone(store, item, roster)
        if why:
            return _("not approved: %(why)s") % {"why": why}
    return ""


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


def approve(store: Store, enrolment_id: str, *, now: datetime | None = None,
            shown: str | None = None) -> Enrolment:
    """The person approves the enrolment and its texts. People reply, bounce and
    get disqualified while a batch waits in review, so it looks again first: an
    exit rule stops the enrolment instead; a rule of the preview that cannot be
    lifted, or a text that fails its checks now, refuses and changes nothing.
    Nothing is released here: the next run does that (`run(only=...)`).
    `shown`: the `review_code` of the texts the person read (the page passes
    it; the command line does not), refused when they changed since."""
    from . import mailboxes
    from .send import approval_hash
    now = now or store.now()
    config = load_config(store.root)
    with store.lock:
        e = _get(store, enrolment_id)
        _need(e, "review", doing=_("approved"))
        if shown is not None and review_code(store, e) != shown:
            raise sequences.SequenceError(_("not approved: the texts changed since you read "
                                            "them; look again"))
        missing_text = _no_text_yet(e)
        if missing_text:
            raise sequences.SequenceError(_("not approved: %(why)s") % {"why": missing_text})
        trial = copy.deepcopy(e)
        trial.state, trial.approved = "active", now
        event = seqengine.exit_event(trial, facts(store, trial, now, config))
        if event is not None and event[0] == "stop":
            stop(store, e.id, event[1], now=now)
            raise sequences.SequenceError(_("not approved: %(why)s") % {"why": event[1]})
        if event is not None:
            raise sequences.SequenceError(_("not approved: %(why)s") % {"why": event[1]})
        why = _rules_refusal(store, e, config, now)
        if why:
            raise sequences.SequenceError(_("not approved: %(why)s") % {"why": why})
        items = _items(store, e)
        missing = [s.item for s in e.steps if s.item and s.item not in {i.id for i in items}]
        if missing:
            raise sequences.SequenceError(_("not approved: item %(id)s is missing")
                                          % {"id": missing[0]})
        problems = [f"{k}: {p}" for k, v in review_problems(store, e, items).items()
                    for p in v]
        if problems:
            raise sequences.SequenceError(_("not approved, a check fails:\n%(problems)s")
                                          % {"problems": "\n".join(problems)})
        wrong = [i for i in items if i.state != "drafted"]
        if wrong:
            raise sequences.SequenceError(_("not approved: %(id)s is %(state)s")
                                          % {"id": wrong[0].id, "state": wrong[0].state})
        box = _pick_box(store, e, config, now)
        if box:                 # a mailboxes list: the company's mailbox, on every email
            e.mailbox = box
            for item in items:
                if item.channel == "email":
                    item.mailbox = box
        roster = mailboxes.load(config)
        why = _gone_refusal(store, items, roster)
        if why:
            raise sequences.SequenceError(why)
        for item in items:
            item.state, item.ready, item.checks = "planned", now, []
            item.send_hash = approval_hash(store, item, roster)
        e.state, e.approved = "active", now
        _commit(store, f"sequence: {e.id} approved", e, items)
    return e


def _pick_box(store: Store, e: Enrolment, config: dict, now: datetime) -> str:
    """The mailbox the enrolment is pinned to at approval (`mailboxes.pick`); "" without
    a mailboxes list (nothing is written then, as before)."""
    from . import mailboxes
    from .send import SendState
    roster = mailboxes.load(config, _send_settings(config))
    if roster.implicit:
        return ""
    box = mailboxes.pick(store, roster, SendState.load(store.root), e.pool, e.company, now,
                         mailboxes.sent_map(store), exclude=e.id,
                         days=_send_settings(config).days)
    if box is None:
        raise sequences.SequenceError(
            _("not approved: no mailbox in pool '%(pool)s' (Settings > Sending > Mailboxes)")
            % {"pool": e.pool})
    return box.id


def shown_code(store: Store, changed: list[outreach.Item]) -> str:
    """A short code for exactly these texts and addresses as they are now: the
    person reads them, then confirms with this code, so a text changed again in
    between is never approved unseen."""
    import hashlib
    from . import mailboxes
    from .send import approval_hash
    roster = mailboxes.load(load_config(store.root))
    parts = sorted(f"{i.id}\n{approval_hash(store, i, roster)}" for i in changed)
    return hashlib.sha256("\n\n".join(parts).encode("utf-8")).hexdigest()[:8]


def reapprove(store: Store, enrolment_id: str, *, now: datetime | None = None,
              shown: str | None = None) -> Enrolment:
    """Approve again the texts that changed after approval (`changed_items`), and
    no other. The caller shows them to the person first: nothing is approved
    that nobody was shown. `shown`: the `shown_code` of what the person read; a
    text that changed again since is refused. Nothing changed: nothing is written.

    A paused enrolment becomes active only when its pause was for these very
    texts (its note is one of the fingerprint reasons the send path gives) and
    nothing else stands in the way (`_crm_refusal`, which then becomes its note);
    the due step then restarts as for Resume. Paused for anything else (by the
    person, `pause --all`, an out-of-office) it stays paused with its note."""
    from . import mailboxes
    from .send import CHANGED_AFTER_APPROVAL, NEVER_APPROVED, approval_hash
    now = now or store.now()
    with store.lock:
        e = _get(store, enrolment_id)
        _need(e, "paused", "active", doing=_("approved again"))
        changed = changed_items(store, e.id)
        if not changed:
            return e
        # Only the texts it stamps: an email elsewhere in the enrolment whose mailbox is
        # gone does not block a changed LinkedIn or WhatsApp text (`changed_items`
        # leaves gone emails out, so this is a guard, not a filter).
        roster = mailboxes.load(load_config(store.root))
        why = _gone_refusal(store, changed, roster)
        if why:
            raise sequences.SequenceError(why)
        if shown is not None and changed and shown_code(store, changed) != shown:
            raise sequences.SequenceError(
                _("the texts changed again since you read them: run hermitcrm sequence "
                  "reapprove %(id)s to read them again") % {"id": e.id})
        problems = [f"{i.id}: {p}" for i in changed for p in check(store, i)]
        if problems:
            raise sequences.SequenceError(_("not approved, a check fails:\n%(problems)s")
                                          % {"problems": "\n".join(problems)})
        for item in changed:
            item.send_hash = approval_hash(store, item, roster)
            item.checks, item.send_error, item.send_note = [], "", ""
        if e.state == "paused" and (e.stop_note in (NEVER_APPROVED, CHANGED_AFTER_APPROVAL)
                                    or _moved_note(e.stop_note)):
            with english():             # saved in the file
                why = _crm_refusal(store, e)
            if why:
                e.stop_note = why
            else:
                stamped = {i.id: i for i in changed}
                for item in _resumed(store, e, now):
                    if item.id in stamped:      # keep the new stamp; reset its tries
                        stamped[item.id].send_tries = 0
                    else:
                        changed.append(item)
        _commit(store, f"sequence: {e.id} approved again", e, changed)
    return e


def decline(store: Store, enrolment_id: str, reason: str, note: str = "") -> Enrolment:
    """Not this contact after all: the reason counts once, on the first item."""
    if reason not in outreach.MANUAL_SKIP_REASONS:
        raise sequences.SequenceError(_("say why with one of: %(reasons)s")
                                      % {"reasons": ", ".join(outreach.MANUAL_SKIP_REASONS)})
    now = store.now()
    note = " ".join((note or "").split())
    with store.lock:
        e = _get(store, enrolment_id)
        _need(e, "preparing", "review", doing=_("declined"))
        e.state, e.stop_reason, e.decline_reason = "stopped", "declined", reason
        e.stop_note, e.finished = note, now
        message = f"sequence: {e.id} declined"
        with store.batch(message):
            skip_items(store, e, first_reason=reason, note=note, now=now)
            _commit(store, message, e)
    return e


def _ooo_paused(e: Enrolment) -> bool:
    """Paused by an out-of-office mail: it resumes by itself on `paused_until`."""
    return e.state == "paused" and e.paused_until is not None


def pause(store: Store, enrolment_id: str, note: str = "") -> Enrolment:
    """Hold the enrolment. A mail of it in the send queue goes back to `planned`
    with its approval kept, so nothing of a paused enrolment waits to go out.
    An out-of-office pause becomes the person's: it no longer ends by itself."""
    with store.lock:
        e = _get(store, enrolment_id)
        if not _ooo_paused(e):
            _need(e, "active", doing=_("paused"))
        items = _unqueue(store, e)
        e.state, e.stop_note, e.paused_until = "paused", note or N_("paused by you"), None
        _commit(store, f"sequence: {e.id} paused", e, items)
    return e


OOO_LEFT_NOTE = "out of office: they may have left the company"


@english()
def pause_for_auto_reply(store: Store, enrolment_id: str, message_id: str,
                         until: date | None, *, note: str = "",
                         now: datetime | None = None) -> Enrolment | None:
    """An out-of-office mail (`message_id`) pauses an active enrolment until
    `until`, when the engine resumes it; `until=None` (the person has left) is a
    pause with no end. None, and nothing written, when this mail paused it
    before or the enrolment is not active (a pause by the person stays theirs).
    The unsent items lose any held note, so nothing old pauses it again on the
    return day."""
    with store.lock:
        e = _get(store, enrolment_id)
        if message_id in e.auto_replies or e.state != "active":
            return None
        items = _unqueue(store, e)
        queued = {i.id for i in items}
        for item in _items(store, e):
            if item.state in UNSENT and (item.send_error or item.send_note):
                fresh = next((i for i in items if i.id == item.id), item)
                fresh.send_error = fresh.send_note = ""
                if fresh.id not in queued:
                    items.append(fresh)
        e.state, e.paused_until = "paused", until
        e.stop_note = note or (
            _("out of office until %(day)s") % {"day": f"{until:%a %d %b}"} if until
            else _("out of office: they may have left the company"))
        e.auto_replies = [*e.auto_replies, message_id]
        what = f"until {until:%Y-%m-%d}" if until else "they may have left"
        _commit(store, f"sequence: {e.id} paused (out of office {what})", e, items)
    return e


def _unqueue(store: Store, e: Enrolment) -> list[outreach.Item]:
    out = []
    for item in _items(store, e):
        if item.state == "queued":
            item.state, item.queued, item.send_at = "planned", None, None
            out.append(item)
    return out


def _crm_refusal(store: Store, e: Enrolment) -> str:
    company = store.get(e.company)
    if company is None or e.contact not in company.contacts:
        return _("%(record)s is not in the CRM any more") % {"record": e.record}
    if not store.stages.is_open(company.stage):
        return _("the company is %(stage)s now") % {"stage": company.stage}
    return ""


def _resume_refusal(store: Store, e: Enrolment) -> str:
    why = _crm_refusal(store, e)
    if why:
        return why
    changed = changed_items(store, e.id)
    if changed:
        n = len(changed)
        return ngettext(
            "%(count)s text changed outside the app: read and approve it again (Needs you "
            "on the Sequences page, or hermitcrm sequence reapprove %(id)s)",
            "%(count)s texts changed outside the app: read and approve them again (Needs "
            "you on the Sequences page, or hermitcrm sequence reapprove %(id)s)",
            n) % {"count": n, "id": e.id}
    return ""


def _resumed(store: Store, e: Enrolment, now: datetime) -> list[outreach.Item]:
    """Set `e` active; the current step's item loses the note of what held it,
    and a due step counts its days from today (the next working day on a day
    off). Returns the items to write."""
    e.state, e.stop_note, e.paused_until = "active", "", None
    out = []
    current = e.current
    if current is not None and current.state == "due":
        days = _send_settings(load_config(store.root)).days
        current.due = add_working_days(now.date(), 0, days)
    if current is not None and current.item:
        item = outreach.get_item(store.root, current.item)
        if item is not None and (item.send_error or item.send_note or item.send_tries):
            item.send_error = item.send_note = ""
            item.send_tries = 0         # as Retry does: the tries start again
            out.append(item)
    return out


def resume(store: Store, enrolment_id: str) -> Enrolment:
    now = store.now()
    with store.lock:
        e = _get(store, enrolment_id)
        _need(e, "paused", doing=_("resumed"))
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
        every = [e for e in enrolments.every(store.root)
                 if e.state == "active" or _ooo_paused(e)]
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
        raise sequences.SequenceError(_("the reason is one of %(reasons)s")
                                      % {"reasons": ", ".join(enrolments.STOP_REASONS)})
    now = now or store.now()
    with store.lock:
        e = _get(store, enrolment_id)
        if not e.is_open:
            raise sequences.SequenceError(_("%(id)s is %(state)s already")
                                          % {"id": e.id, "state": e.state})
        e.state, e.stop_reason, e.finished, e.paused_until = "stopped", reason, now, None
        e.stop_note = " ".join((note or "").split())
        message = f"sequence: {e.id} stopped ({reason})"
        with store.batch(message):
            skip_items(store, e, now=now)
            _commit(store, message, e)
    return e


def problems(root: Path | str) -> list[str]:
    """For `hermitcrm check`: an open outreach item whose enrolment is missing
    or over, and an open enrolment that names an item that does not exist."""
    root = Path(root)
    known = {e.id: e for e in enrolments.every(root)}
    out: list[str] = []
    for item in outreach.items(root):
        if not item.enrolment or not item.is_open:
            continue
        e = known.get(item.enrolment)
        if e is None:
            out.append(f"outreach/{item.id}.md: its sequence {item.enrolment} is missing")
        elif not e.is_open:
            out.append(f"outreach/{item.id}.md: its sequence {item.enrolment} is {e.state}")
    for e in known.values():
        if not e.is_open:
            continue
        for s in e.steps:
            if s.item and outreach.get_item(root, s.item) is None:
                out.append(f"{e.path}: step {s.n} names {s.item}, which does not exist")
    return out


@english()
def stop_for_stage(store: Store, slug: str, stage: str, keep_drafts: bool) -> list[str]:
    """The company moved to a closed or parked stage: its open enrolments stop
    (reason `stage`), or with `keep_drafts` its active ones pause, the same
    note on each. Part of `Store.update_company`'s commit. The items are not
    skipped here: without keep_drafts `skip_open_for_company` already did that;
    with it a queued mail goes back to `planned`, its approval kept, so a paused
    enrolment has nothing waiting to go out. Returns the enrolment ids changed."""
    now = store.now()
    note = _("the company is %(stage)s now") % {"stage": stage}
    done: list[str] = []
    with store.lock:
        every = [e for e in enrolments.open_for(store.root, slug)
                 if (e.state == "active" if keep_drafts else e.is_open)]
        if not every:
            return []
        word = "paused" if keep_drafts else "stopped"
        message = f"sequence: {len(every)} {word} ({slug} is {stage})"
        with store.batch(message):
            for e in every:
                if keep_drafts:
                    items = _unqueue(store, e)
                    e.state, e.stop_note, e.paused_until = "paused", note, None
                else:
                    items = []
                    e.state, e.stop_reason, e.finished, e.paused_until = "stopped", "stage", now, None
                    e.stop_note = note
                _commit(store, message, e, items)
                done.append(e.id)
        company = store.get(slug)
        name = company.name if company is not None else slug
        n = len(done)
        store.notices.append(
            ngettext("%(count)s sequence %(word)s (%(name)s is %(stage)s)",
                     "%(count)s sequences %(word)s (%(name)s is %(stage)s)", n) % {
                "count": n, "word": _("paused") if keep_drafts else _("stopped"),
                "name": name, "stage": stage})
    return done


STEP_LOCK_WAIT = 10.0      # seconds an action waits for a send or run (send.SEND_NOW_WAIT)
_YOURS = {"call": "", "task": "",
          "email": "is an email: send it (Send now) or log the mail you sent, or skip the step",
          "linkedin": "is a linkedin step: mark it on the LinkedIn session, or skip the step",
          "whatsapp": "is a whatsapp step: open WhatsApp, send it and press Sent, or skip the step"}


_HELD = threading.local()


@contextmanager
def held(store: Store):
    """The send lock, then the store lock: the order every send and run takes
    them, so an action never lands between a send's checks and its write.
    Re-entrant in one thread (a LinkedIn action that skips its step)."""
    from .send import SendBusy, SendLock
    roots = _HELD.__dict__.setdefault("roots", set())
    key = str(Path(store.root).resolve())
    if key in roots:
        with store.lock:
            yield
        return
    lock = SendLock(store.root, wait=STEP_LOCK_WAIT)
    try:
        lock.__enter__()
    except SendBusy:
        raise sequences.SequenceError("a send is running; try again in a moment") from None
    roots.add(key)
    try:
        with store.lock:
            yield
    finally:
        roots.discard(key)
        lock.__exit__(None, None, None)


def _not_stale(e: Enrolment, n: int | None) -> None:
    """A page left open (or a second click) names a step that is behind."""
    asked = e.step_at(n) if n is not None else None
    if asked is not None and asked.state in ("done", "skipped"):
        raise sequences.SequenceError(_("step %(step)s is already done or skipped")
                                      % {"step": n})


def _due_step(e: Enrolment, n: int | None) -> StepRun:
    """The current step, which must be due; `n` (from a page that may be old)
    must name it."""
    step = e.current
    if n is not None and (step is None or step.n != n):
        _not_stale(e, n)
        raise sequences.SequenceError(_("step %(step)s is not the step that is due")
                                      % {"step": n})
    if step is None or step.state != "due":
        raise sequences.SequenceError(_("step %(step)s is not a step you can tick off")
                                      % {"step": e.step})
    return step


def step_done(store: Store, enrolment_id: str, *, step: int | None = None,
              skipped: bool = False, note: str = "") -> Enrolment:
    """Tick off (Done) or skip the current step. Done is for a call or a task;
    the other steps are done when their message is sent (an email by Send now,
    the send worker or a logged mail; WhatsApp by Sent; LinkedIn on the LinkedIn
    session). Any due step can be skipped, except an automatic email that is not
    yours to send (pause or stop the enrolment instead). `step`: the step number
    the page showed; a stale one changes nothing."""
    now = store.now()
    with held(store):
        e = _get(store, enrolment_id)
        _not_stale(e, step)
        _need(e, "active", doing=_("skipped") if skipped else _("ticked off"))
        current = _due_step(e, step)
        item = outreach.get_item(store.root, current.item) if current.item else None
        if (current.type == "email" and current.mode != "manual"
                and not (item is not None and yours_to_send(store.root, item))):
            raise sequences.SequenceError(_("step %(step)s is not a step you can tick off")
                                          % {"step": current.n})
        if not skipped and _YOURS.get(current.type, "x"):
            why = {
                "email": _("is an email: send it (Send now) or log the mail you sent, "
                           "or skip the step"),
                "linkedin": _("is a linkedin step: mark it on the LinkedIn session, "
                              "or skip the step"),
                "whatsapp": _("is a whatsapp step: open WhatsApp, send it and press Sent, "
                              "or skip the step")}.get(current.type) or _(
                "cannot be ticked off")
            raise sequences.SequenceError(f"step {current.n} " + why)
        items = []
        if item is not None and item.is_open:
            _skip(item, outreach.SEQUENCE_STOPPED, note if skipped else "", now)
            items.append(item)
        current.state, current.done = ("skipped" if skipped else "done"), now
        current.note = " ".join((note or "").split()) or (
            N_("skipped by you") if skipped else "")
        e.step = current.n + 1
        _commit(store, f"sequence: {e.id} step {current.n} "
                       f"{'skipped' if skipped else 'done'}", e, items)
    return e


def skip_step(store: Store, enrolment_id: str, step: int, note: str = "") -> Enrolment:
    """Skip step `step` (it must be the one that is due); its open item is skipped."""
    return step_done(store, enrolment_id, step=step, skipped=True, note=note)


SENT_ANYWAY = "; if you sent it anyway, log it on their page"


def hand_over_check(store: Store, item: outreach.Item, now: datetime) -> str:
    """Read-only: "" when a sequence's text may be handed to you now (to WhatsApp,
    the LinkedIn session or your mail program), else why not. The checks a send
    makes: the fingerprint (text and address as approved) and `send_check` on
    fresh facts. Never raises: a check that cannot be done is a reason."""
    from . import mailboxes
    from .send import CHANGED_AFTER_APPROVAL, _sequence_check, approval_matches, box_gone
    try:
        roster = mailboxes.load(load_config(store.root))
        gone = box_gone(store, item, roster)
    except Exception as exc:
        return _("its mailbox could not be checked (%(error)s)") % {"error": exc}
    if gone:
        return gone
    if not approval_matches(store, item, roster):
        return CHANGED_AFTER_APPROVAL
    why = _sequence_check(store, item, now)
    if why:
        return why
    try:
        now_problems = [p for p in check(store, item) if p not in item.checks]
    except Exception as exc:
        return _("the checks could not run: %(error)s") % {"error": exc}
    if now_problems:
        return _("a check fails now that did not when it was approved: %(problem)s") % {
            "problem": now_problems[0]}
    return ""


def whatsapp_sent(store: Store, enrolment_id: str, step: int, *,
                  now: datetime | None = None) -> outreach.Item:
    """You sent the step's WhatsApp message from the link: one outbound WhatsApp
    interaction with the exact approved text, and the item `sent`, in one commit.
    The next run closes the step. Held like a mail: the enrolment must be active
    and at this step, nothing may stop it now, and the text and number must be the
    ones you approved."""
    now = now or store.now()
    with held(store):
        e = _get(store, enrolment_id)
        _not_stale(e, step)
        _need(e, "active", doing=_("marked sent"))
        current = _due_step(e, step)
        if current.type != "whatsapp":
            raise sequences.SequenceError(_("step %(step)s is not a WhatsApp step")
                                          % {"step": current.n})
        item = outreach.get_item(store.root, current.item) if current.item else None
        if item is None or item.state != "ready":
            raise sequences.SequenceError(_("step %(step)s has no WhatsApp message ready")
                                          % {"step": current.n})
        why = hand_over_check(store, item, now)
        if why:
            raise sequences.SequenceError(_("not logged: %(why)s%(extra)s") % {
                "why": why, "extra": _("; if you sent it anyway, log it on their page")})
        message = f"outreach: sent WhatsApp to {item.record} (sequence {e.id} step {current.n})"
        with store.batch(message):
            it = store.create_interaction(item.company, "whatsapp", "out", contact=item.contact,
                                          date=now, body=item.body, source="outreach",
                                          approach=item.approach)
            item = outreach.get_item(store.root, item.id)   # the log may have marked it sent
            if item.state != "sent":
                item.state, item.sent, item.sent_with = "sent", now, it.id
            outreach.write_item(store.root, item)
            store.notify(message, [item.path])
    return item


def yours_to_send(root: Path | str, item: outreach.Item) -> bool:
    """The `ready` item of the current, due email or WhatsApp step of an active
    enrolment: the step was handed to the person (a manual email, an automatic
    one while sending was off, any WhatsApp step), so a message you send
    yourself and log completes it, and Send now may send an email."""
    e = enrolments.get(root, item.enrolment)
    step = e.current if e is not None else None
    return (item.state == "ready" and e is not None and e.state == "active"
            and step is not None and step.item == item.id and step.state == "due"
            and step.type in ("email", "whatsapp"))


def may_send_now(store: Store, item: outreach.Item) -> bool:
    """Send now on a sequence's mail: only an email that is yours to send (the
    send path checks it again)."""
    return item.channel == "email" and yours_to_send(store.root, item)


def sequence_card_ok(store: Store, item: outreach.Item, kind: str,
                     now: datetime | None = None) -> bool:
    """May the LinkedIn session show this card of a sequence's item now? Never
    for a contact who is do-not-contact or on the suppression list, nor for a
    text or profile changed after approval. A connection note or a message: only
    the item of the current, due step of an active enrolment, and only while the
    exit rules on fresh facts let it go (`hand_over_check`: a reply logged a
    minute ago counts). The message after they accepted (`pitch`): while the
    enrolment is active or finished and no exit rule applies on fresh facts,
    never when it stopped or is paused. True for an item outside a sequence."""
    if not item.enrolment:
        return True
    from . import suppress
    from .models import do_not_contact
    from .send import approval_matches
    now = now or store.now()
    e = enrolments.get(store.root, item.enrolment)
    company = store.get(item.company)
    contact = company.contacts.get(item.contact) if company is not None else None
    if e is None or contact is None or do_not_contact(company, contact):
        return False
    try:
        if contact.email and suppress.lookup(store.root, contact.email) is not None:
            return False
    except suppress.SuppressError:
        return False
    if kind != "pitch":
        return hand_over_check(store, item, now) == ""
    if not approval_matches(store, item):
        return False
    if e.state not in ("active", "finished"):
        return False
    try:
        # A finished enrolment is never run again: ask the exit rules here.
        return seqengine.exit_event(e, facts(store, e, now, load_config(store.root))) is None
    except Exception:
        return False


def step_due(root: Path | str, item: outreach.Item) -> date | None:
    """The day the step of a sequence's item fell due (None outside a sequence)."""
    e = enrolments.get(root, item.enrolment) if item.enrolment else None
    step = e.step_at(item.step) if e is not None and item.step else None
    return step.due if step is not None else None


# ------------------------------------------------------------------ the runner
#
# `run` is called by the 3-minute tick (`hermitcrm send due`), after Approve and
# Resume, and on a page view when `due_now` says something may have changed. It
# takes the send lock, so two runs never overlap and a run never overlaps a send.

STATE_FILE = "hermitcrm-sequences.json"         # in send.runtime_dir(root), never committed
_OWN_COMMITS = ("sequence: ", "outreach: schedule ", "outreach: plan ")


def _state_path(root: Path) -> Path:
    from .send import runtime_dir
    return runtime_dir(root) / STATE_FILE


def _read_state(root: Path) -> dict | None:
    import json
    try:
        data = json.loads(_state_path(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def write_state(root: Path, **values) -> None:
    """Update some keys of the state file and keep the others (it has two writers)."""
    import json
    from . import safewrite
    data = _read_state(root) or {}
    for key, value in values.items():
        if value is None:
            data.pop(key, None)
        else:
            data[key] = value
    safewrite.write_text(_state_path(root), json.dumps(data, indent=1, sort_keys=True) + "\n")


def _head(root: Path) -> str:
    from .gitops import GitOps
    try:
        return GitOps(root).head() or ""
    except Exception:       # a folder without git: nothing to compare
        return ""


def _upcoming_mtime(root: Path) -> float:
    try:
        return (root / "inbox" / "upcoming.json").stat().st_mtime
    except OSError:
        return 0.0


def _only_own_commits(root: Path, start: str, end: str) -> bool:
    """Were all commits from `start` to `end` made by a run (so the next tick need
    not look again)? Any other commit, from the web app or the person, means it
    must: an interaction logged meanwhile may stop an enrolment."""
    import subprocess
    if not start or not end:
        return False
    try:
        out = subprocess.run(["git", "log", "--format=%s", f"{start}..{end}"], cwd=root,
                             capture_output=True, text=True, timeout=10, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return all(line.startswith(_OWN_COMMITS) for line in out.splitlines() if line)


def _next_moment(root: Path, settings) -> datetime | None:
    """The earliest moment an open enrolment can change by time alone: the day a
    pending step comes due, the day after a skip deadline, a pause's end; at the
    start of the sending window."""
    days: list[date] = []
    for e in enrolments.every(root):
        if e.state == "paused" and e.paused_until is not None:
            days.append(e.paused_until)
        if e.state != "active":
            continue
        step = e.current
        if step is None:
            continue
        if step.state == "pending":
            anchor = seqengine._anchor(e, step)
            if anchor is not None:
                days.append(add_working_days(anchor, step.wait_days, settings.days))
        elif (step.state == "due" and step.skip_after_days and step.due is not None
              and not seqengine._is_auto_email(step)):
            deadline = add_working_days(step.due, step.skip_after_days, settings.days)
            days.append(deadline + timedelta(days=1))
    if not days:
        return None
    first = min(days)
    return datetime(first.year, first.month, first.day) + timedelta(minutes=settings.window[0])


def due_now(root: Path | str, now: datetime) -> bool:
    """Cheap: should a page view run the sequences now? Only when an enrolment is
    open and something may have changed since the last run (time, a commit, the
    calendar's upcoming meetings)."""
    root = Path(root)
    if not enrolments.any_open(root):
        return False
    state = _read_state(root)
    if state is None:
        return True
    nxt = state.get("next")
    if nxt:
        try:
            if now >= datetime.strptime(str(nxt), "%Y-%m-%dT%H:%M"):
                return True
        except ValueError:
            return True
    if state.get("head", "") != _head(root):
        return True
    return state.get("upcoming", 0.0) != _upcoming_mtime(root)


def _release(store: Store, e: Enrolment, item_id: str, queue: bool, now: datetime,
             lines: list[str]) -> str:
    """Put one approved item on its way: into the send queue (`queue`) or ready
    for the person. Returns why it could not go, or ""."""
    from . import sendqueue
    root = Path(store.root)
    item = outreach.get_item(root, item_id)
    if item is None or item.state not in ("planned", "ready"):
        return _("%(id)s is not waiting to go out (%(state)s)") % {
            "id": item_id, "state": item.state if item else _("missing")}
    if not item.send_hash:
        from .send import NEVER_APPROVED
        return NEVER_APPROVED
    step = next((s for s in e.steps if s.item == item_id), None)
    if step is not None and step.type == "email" and step.thread == "reply":
        sent = [outreach.get_item(root, s.item) for s in e.steps
                if s.item and s.n < step.n and s.type == "email"]
        sent = [i for i in sent if i is not None and i.state == "sent" and i.sent_with]
        if sent:
            item.follows = max(sent, key=lambda i: (i.sent or datetime.min, i.id)).sent_with
    item.state = "ready"
    outreach.write_item(root, item)
    store.notify(f"sequence: {e.id} step {item.step} released", [item.path])
    if not queue:
        lines.append(f"step {item.step} is yours to send")
        return ""
    try:
        result = sendqueue.schedule(store, [item_id], now=now, keep_hash=True)
        why = result.refused.get(item_id, "")
    except outreach.OutreachError as exc:
        why = str(exc)
    if why:
        back = outreach.get_item(root, item_id)
        if back is not None and back.state in ("ready", "queued"):
            back.state, back.queued, back.send_at = "planned", None, None
            back.send_error = why
            outreach.write_item(root, back)
            store.notify(f"sequence: {e.id} step {item.step} held", [back.path])
        return why
    at = result.times.get(item_id)
    lines.append(f"step {item.step} queued" + (f" for {at:%a %d %b %H:%M}" if at else ""))
    return ""


def _apply(store: Store, e: Enrolment, effects, now: datetime, lines: list[str]) -> None:
    """Write the enrolment and carry out the effects; part of the caller's batch."""
    root = Path(store.root)
    store.notify("", [enrolments.write(root, e)])
    # Skips first: a release that is held returns early, and a skipped step's
    # item must never stay open behind it (the next run would not see it again).
    effects = sorted(effects, key=lambda effect: effect.kind in ("queue", "ready"))
    for effect in effects:
        if effect.kind == "skip-items":
            skip_items(store, e, now=now)
            continue
        if effect.kind == "skip-step-item":
            # Read again: a logged message may have marked it sent since the facts.
            item = outreach.get_item(root, effect.item)
            if item is not None and item.is_open:
                _skip(item, outreach.SEQUENCE_STOPPED, effect.note, now)
                outreach.write_item(root, item)
                store.notify(f"sequence: {e.id} step {item.step} item skipped", [item.path])
            continue
        if effect.kind not in ("queue", "ready"):
            raise ValueError(f"unknown effect {effect.kind!r}")
        why = _release(store, e, effect.item, effect.kind == "queue", now, lines)
        if why:
            e.state, e.stop_note, e.paused_until = "paused", why, None
            lines.append(f"paused: {why}")
            store.notify("", [enrolments.write(root, e)])
            return


@english()
def run(root: Path | str, *, now: datetime | None = None, dry_run: bool = False,
        store: Store | None = None, only: str = "") -> list[str]:
    """One run over the open enrolments: what changed, one line each,
    "<enrolment id>: <line>". One commit per enrolment that changed. `only`: one
    enrolment (after Approve or Resume). `dry_run` writes nothing."""
    import logging
    from .send import SendBusy, SendLock
    root = Path(root)
    if not enrolments.any_open(root):
        return []
    config = load_config(root)
    settings = _send_settings(config)
    start = _head(root)
    pusher = None
    out: list[str] = []
    try:
        with SendLock(root):
            if store is None:
                from . import sendqueue
                store, pusher = sendqueue.open_store(root, config)
            now = now or store.now()
            try:
                every = sorted((e for e in enrolments.every(root)
                                if e.state in ("active", "paused") and (not only or e.id == only)),
                               key=lambda e: (e.created or datetime.min, e.id))
                for e in every:
                    try:
                        out += _one(store, e, now, config, dry_run)
                    except Exception as exc:        # one enrolment never stops the others
                        logging.getLogger(__name__).exception("sequence run: %s", e.id)
                        out.append(f"error: {e.id}: {exc}")
                if not dry_run:
                    end = _head(root)
                    head = end if end == start or _only_own_commits(root, start, end) else start
                    nxt = _next_moment(root, settings)
                    write_state(root, head=head, upcoming=_upcoming_mtime(root),
                                next=f"{nxt:%Y-%m-%dT%H:%M}" if nxt else None)
            finally:
                if pusher is not None:
                    pusher.push()
    except SendBusy:
        return ["another run is in progress; this one does nothing"]
    return out


def _one(store: Store, e: Enrolment, now: datetime, config: dict, dry_run: bool) -> list[str]:
    new, effects, lines = seqengine.advance(e, facts(store, e, now, config))
    if new is e and not effects:
        return []
    if dry_run:
        return [f"would: {e.id}: {line}" for line in lines]
    with store.lock:
        fresh = enrolments.get(store.root, e.id)
        if fresh != e:      # the person (or another page) changed it since it was read
            return [f"{e.id}: changed meanwhile; next run"]
        lines = list(lines)
        first = lines[0] if lines else "updated"
        with store.batch(f"sequence: {e.id} {first}") as ctx:
            _apply(store, new, effects, now, lines)
            rest = [line for line in lines if line != first]
            ctx["message"] = f"sequence: {e.id} {first}" + (
                "\n\n" + "\n".join(rest) if rest else "")
    return [f"{e.id}: {line}" for line in lines]


# ---------------------------------------------------------- at the moment of sending


def send_check(store: Store, item: outreach.Item, now: datetime) -> str:
    """Read-only: "" when this sequence mail may go out now, else why not, in
    plain words. Whatever released it, a mail of a sequence is never sent on the
    strength of an earlier decision: the enrolment is read again, and the exit
    rules run again on fresh facts (a reply logged a minute ago counts)."""
    e = enrolments.get(store.root, item.enrolment)
    if e is None:
        return _("its sequence %(id)s is missing") % {"id": item.enrolment}
    if e.state != "active":
        return _("its sequence is %(state)s") % {"state": e.state}
    step = e.current
    if step is None or step.item != item.id or step.state != "due":
        return _("it is not this step's turn in its sequence")
    new, _effects, _lines = seqengine.advance(
        e, facts(store, e, now, load_config(store.root)))
    if new.state == "stopped":
        return _("its sequence stopped (%(reason)s)") % {"reason": new.stop_reason}
    if new.state == "paused":
        return new.stop_note or _("its sequence is paused")
    after = new.step_at(step.n)
    if after is None or after.state != "due":
        # The run that would have closed it has not come yet: a manual step past
        # its skip_after_days, sent from a page left open.
        return _("step %(step)s of its sequence is %(state)s now") % {
            "step": step.n, "state": after.state if after else _("gone")}
    return ""


@english()
def after_hold(store: Store, item_id: str, reason: str, now: datetime, *,
               replied: bool = False) -> None:
    """A sequence mail was held or failed (it is back to `planned` already): stop
    its enrolment when an exit rule says so, else pause it with the reason. One
    commit. Never raises: the send path never does."""
    import logging
    try:
        with store.lock:
            item = outreach.get_item(store.root, item_id)
            e = enrolments.get(store.root, item.enrolment) if item is not None else None
            if e is None or not e.is_open:
                return          # `hermitcrm check` names a planned item without an open enrolment
            if replied:
                stop(store, e.id, "replied", note=_("found in the sending mailbox"), now=now)
                return
            if e.state == "active":
                new, _effects, _lines = seqengine.advance(
                    e, facts(store, e, now, load_config(store.root)))
                if new.state == "stopped":
                    stop(store, e.id, new.stop_reason, now=now)
                    return
                pause(store, e.id, reason)
            # A paused enrolment keeps its own note (resume --all matches on it);
            # the item's send_error says why the mail was held.
    except Exception:
        logging.getLogger(__name__).exception("after a held sequence mail: %s", item_id)


def put_back(store: Store, item, reason: str) -> outreach.Item:
    """A held or failed sequence mail back to `planned`, its approval kept, the
    reason in `send_error`. One commit."""
    with store.lock:
        fresh = outreach.get_item(store.root, item.id) or item
        fresh.state, fresh.send_error = "planned", reason
        fresh.queued = fresh.send_at = None
        outreach.write_item(store.root, fresh)
        store.notify(f"outreach: hold {fresh.record}: {reason}", [fresh.path])
    return fresh


# ---------------------------------------------------------------- mailboxes (spec 6.8)
#
# With a mailboxes list an enrolment is pinned to one mailbox when it is approved
# (`approve`, `mailboxes.pick`). If that mailbox cannot send, the enrolment waits and
# shows under Needs you (`mailbox_wait`); it is never moved by itself, because a
# follow-up from another address breaks the thread. The person moves it
# (`move_mailbox`): its next email starts a new thread and its texts are read and
# approved again (the mailbox is in the fingerprint).

MOVE_CHECK = "check Sent in %(box)s yourself, then Move with I checked"


def _next_email(store: Store, e: Enrolment) -> outreach.Item | None:
    mails = [i for i in _items(store, e)
             if i.channel == "email" and i.state in UNSENT and i.state != "drafted"]
    return min(mails, key=lambda i: (i.step, i.id)) if mails else None


def mailbox_wait(store: Store, e: Enrolment, roster, state, now: datetime, *,
                 sent_map: dict | None = None) -> str:
    """"" or "waiting on mailbox <id>: <why>": the mailbox the enrolment's next email
    goes from is paused (in config.toml, a refused login, its quota) or no longer in
    the list. Without a list, or with a problem in it (nothing is sent then at all),
    "". `sent_map`: `mailboxes.sent_map`, when the caller has it."""
    from . import mailboxes
    if roster.implicit or roster.problems or e.state not in ("active", "paused"):
        return ""
    item = _next_email(store, e)
    if item is None:
        return ""
    if sent_map is None:
        sent_map = mailboxes.sent_map(store) if not str(item.mailbox or "").strip() else {}
    box = mailboxes.item_box(roster, item, sent_map, store)
    if box is None:
        name = mailboxes.wanted(item, sent_map, store, roster) or mailboxes.DEFAULT_ID
        return _("waiting on mailbox %(box)s: it is not in config.toml any more") % {
            "box": name}
    why = mailboxes.usable(box, state, now)
    return _("waiting on mailbox %(box)s: %(why)s") % {"box": box.id, "why": why} if why else ""


class _Unreadable(Exception):
    def __init__(self, where: str, why: str):
        super().__init__(why)
        self.where, self.why = where, why


def _in_sent(store: Store, item: outreach.Item, roster, base, state, now: datetime,
             imap_factory) -> tuple[bool, str]:
    """(is the item's open try in Sent, the address asked) in the mailbox that tried
    it. A try with no mailbox (or `default`) was made before the list existed, from
    the `send_*` account, which need not be a box of the list. Raises _Unreadable."""
    import imaplib
    from . import mailboxes
    from .send import Mailbox, SendError, get_password
    name = str(item.mailbox or "").strip()
    if name in ("", mailboxes.DEFAULT_ID):
        settings, where = base, base.from_addr or _("the send_from mailbox")
    else:
        box = roster.get(name)
        if box is None:
            raise _Unreadable(f"{_('mailbox')} {name}",
                              _("it is not in config.toml any more"))
        settings, where = mailboxes.settings_for(base, box), box.from_addr
        if mailboxes.login_paused(state, box.id, now):   # no login with a refused password
            raise _Unreadable(where, _("its login is paused: %(why)s")
                              % {"why": state.box_paused(box.id, now)})
    if not settings.imap_host:
        raise _Unreadable(where, _("no incoming mail server is set for it"))
    try:
        with Mailbox(settings, get_password(settings, store.root), imap_factory) as mbox:
            return mbox.has_sent(item.message_id), where
    except (SendError, OSError, imaplib.IMAP4.error) as exc:
        raise _Unreadable(where, str(exc)) from None


MOVED_NOTE = "moved to mailbox {}; read and approve its texts again"


def _moved_note(note: str) -> bool:
    return note.startswith(MOVED_NOTE.split("{}")[0]) and note.endswith(
        MOVED_NOTE.split("{}")[1])


def _mailbox_note(note: str) -> bool:
    """Was the enrolment paused because its mail's mailbox could not be used?"""
    from . import mailboxes
    return note.startswith(tuple(t.split("{}")[0] for t in (
        mailboxes.GONE, mailboxes.GONE_TRIED, mailboxes.SENT_ELSEWHERE)))


def open_tries(store: Store, enrolment_id: str) -> list[outreach.Item]:
    """The enrolment's emails with a try to send them open (a Message-ID, not sent)."""
    e = _get(store, enrolment_id)
    return [i for i in _items(store, e)
            if i.channel == "email" and i.message_id and i.state in UNSENT]


def tries_code(tries: list[outreach.Item]) -> str:
    """A short code for exactly these open tries: `sequence move --checked CODE` puts
    back only what the person was shown."""
    import hashlib
    parts = sorted(f"{i.id}\n{i.message_id}\n{i.mailbox}" for i in tries)
    return hashlib.sha256("\n\n".join(parts).encode("utf-8")).hexdigest()[:8]


def move_mailbox(store: Store, enrolment_id: str, box_id: str, *, checked: bool = False,
                 now: datetime | None = None, imap_factory=None, report: list | None = None,
                 shown: str | None = None) -> Enrolment:
    """Move an active or paused enrolment to another mailbox of its pool (spec 6.8).

    A mail of it with a try open (a Message-ID, no result) is looked up first in the
    Sent folder of the mailbox that tried it: found, it is logged as sent; not found,
    the try is put back. When that mailbox cannot be read (or is gone) nothing is done
    and the person is asked to look themselves; `checked` (they did) puts the try back.
    Then the enrolment and its unsent emails get the new mailbox. When the mail before
    went from another mailbox, the next email starts a new thread: no In-Reply-To, and
    a subject `Re: <first subject>` loses its `Re: `. Their fingerprints change, so
    they are read and approved again before anything is sent: the enrolment pauses
    with a note that names the move, and Approve again resumes it. With nothing left
    to approve (every open try was in Sent) a pause for its mailbox is lifted. One
    commit. `report` gets what was done, a line each. `shown` (the command line):
    `checked` counts only when it is the `tries_code` of the tries as they are now.
    `imap_factory`: for tests."""
    from . import mailboxes
    from .send import CHANGED_AFTER_APPROVAL, NEVER_APPROVED, OutreachLogger, SendState
    from .send import approval_matches
    now = now or store.now()
    lines = report if report is not None else []
    with held(store):
        config = load_config(store.root)
        base = _send_settings(config)
        roster = mailboxes.load(config, base)
        state = SendState.load(store.root)
        e = _get(store, enrolment_id)
        _need(e, "active", "paused", doing=_("moved to another mailbox"))
        if roster.implicit:
            raise sequences.SequenceError(_("there is no mailboxes list in config.toml, so "
                                            "there is no other mailbox to move it to"))
        box = roster.get(box_id)
        if box is None:
            raise sequences.SequenceError(
                _("no mailbox %(id)r in config.toml (there are: %(ids)s)") % {
                    "id": box_id, "ids": ", ".join(roster.ids) or "none"})
        if box.pool != e.pool:
            raise sequences.SequenceError(
                _("mailbox %(box)s is in pool '%(box_pool)s'; %(id)s goes from pool "
                  "'%(pool)s'") % {"box": box.id, "box_pool": box.pool, "id": e.id,
                                   "pool": e.pool})
        items = _items(store, e)
        tried = [i for i in items if i.channel == "email" and i.message_id and i.state in UNSENT]
        if checked and shown is not None and tries_code(tried) != shown:
            raise sequences.SequenceError(_("not moved: its open tries changed since you "
                                            "read them; look again"))
        found: dict[str, tuple[bool, str]] = {}
        you_checked: set[str] = set()
        for item in tried:
            try:
                found[item.id] = _in_sent(store, item, roster, base, state, now, imap_factory)
            except _Unreadable as exc:
                if not checked:
                    raise sequences.SequenceError(_(
                        "not moved: step %(step)s may have gone out from %(where)s, and its "
                        "Sent folder could not be read (%(why)s); %(check)s") % {
                            "step": item.step, "where": exc.where, "why": exc.why,
                            "check": _("check Sent in %(box)s yourself, then Move with "
                                       "I checked") % {"box": exc.where}}) from None
                found[item.id] = (False, exc.where)
                you_checked.add(item.id)
        unsent = [i for i in items if i.channel == "email" and i.state in UNSENT]
        if not tried and e.mailbox == box.id and all(i.mailbox == box.id for i in unsent):
            raise sequences.SequenceError(_("%(id)s already goes from mailbox %(box)s")
                                          % {"id": e.id, "box": box.id})
        message = f"sequence: {e.id} moved to mailbox {box.id}"
        with store.batch(message):
            for item in tried:
                was_sent, where = found[item.id]
                if not was_sent:
                    lines.append(_("step %(step)s: %(where)s; it was not sent") % {
                        "step": item.step,
                        "where": (_("you checked Sent in %(where)s")
                                  if item.id in you_checked
                                  else _("its earlier try is not in Sent in %(where)s"))
                                 % {"where": where}})
                    continue
                # So the log marks this very item sent (outreach.sent_by_interaction).
                if item.state not in ("ready", "queued", "failed"):
                    item.state = "queued"
                if item.ready is None or item.ready > now:
                    item.ready = now
                outreach.write_item(store.root, item)
                OutreachLogger(store, now).log(item, outreach.SendResult(True, "in Sent"))
                lines.append(_("step %(step)s was in Sent in %(where)s: logged as sent")
                             % {"step": item.step, "where": where})
            put_back = {i.id for i in tried if not found[i.id][0]}
            in_sent = {i.id for i in tried if found[i.id][0]}
            fresh = _items(store, e)
            smap = mailboxes.sent_map(store)
            sent = [i for i in fresh if i.channel == "email" and i.state == "sent" and i.sent_with]
            last = max(sent, key=lambda i: (i.sent or datetime.min, i.id)) if sent else None
            last_box = (roster.get(mailboxes.sent_by(roster, smap.get(last.sent_with, "")))
                        if last is not None else None)
            new_thread = last is not None and (last_box is None or last_box.id != box.id)
            first_run = _first_email_run(e)
            first_item = next((i for i in fresh if first_run is not None
                               and i.step == first_run.n), None)
            first_subject = first_item.subject if first_item is not None else ""
            # A try found in Sent never moves, even if its log did not mark it sent: the
            # send path finds it in its own Sent folder again.
            changed = sorted((i for i in fresh if i.channel == "email" and i.state in UNSENT
                              and i.id not in in_sent), key=lambda i: (i.step, i.id))
            for n, item in enumerate(changed):
                item.mailbox = box.id
                if item.id in put_back:
                    item.message_id = ""
                if item.state == "queued":
                    item.state, item.queued, item.send_at = "planned", None, None
                if n or not new_thread:
                    continue
                run_ = e.step_at(item.step)
                item.follows = ""
                text = _("step %(step)s starts a new thread from %(addr)s (no In-Reply-To") % {
                    "step": item.step, "addr": box.from_addr}
                if run_ is not None and run_.thread != "new":
                    run_.thread = "new"
                    if first_subject and item.subject in ("", f"Re: {first_subject}"):
                        if item.subject:
                            text += _("; its subject loses its 'Re: '")
                        item.subject = first_subject
                lines.append(text + ")")
            e.mailbox = box.id
            unapproved = [i for i in changed if not approval_matches(store, i, roster)]
            ours = e.state == "active" or (e.state == "paused" and (
                _mailbox_note(e.stop_note) or _moved_note(e.stop_note)
                or e.stop_note in (NEVER_APPROVED, CHANGED_AFTER_APPROVAL)))
            if unapproved and ours:
                # Approve again resumes it (`reapprove`); a pause by the person stays theirs.
                e.state, e.stop_note, e.paused_until = "paused", MOVED_NOTE.format(box.id), None
            elif not unapproved and e.state == "paused" and _mailbox_note(e.stop_note) \
                    and not _crm_refusal(store, e):
                for back in _resumed(store, e, now):
                    mine = next((i for i in changed if i.id == back.id), None)
                    if mine is None:
                        changed.append(back)
                    else:           # keep this copy's changes; reset what held it
                        mine.send_error = mine.send_note = ""
                        mine.send_tries = 0
                lines.append(_("resumed: nothing of it needs approving again"))
            lines.insert(0, _("moved to mailbox %(box)s (%(addr)s)")
                         % {"box": box.id, "addr": box.from_addr})
            if unapproved:
                lines.append(_("read and approve its texts again (Needs you); nothing of it "
                               "is sent before you do"))
            paths = [enrolments.write(store.root, e)]
            paths += [outreach.write_item(store.root, i) for i in changed]
            store.notify(message, paths)
    return e


VIEW_EVERY_MINUTES = 5


def run_on_view(store: Store, config: dict, now: datetime | None = None) -> None:
    """A page view runs the sequences at most every few minutes, and only when
    something may have changed (`due_now`): so a laptop that sleeps through the
    launchd tick still moves on when the person opens the app. Never raises."""
    import logging
    try:
        root = Path(store.root)
        now = now or store.now()
        viewed = (_read_state(root) or {}).get("viewed")
        if viewed:
            try:
                last = datetime.strptime(str(viewed), "%Y-%m-%dT%H:%M")
                if timedelta(0) <= now - last < timedelta(minutes=VIEW_EVERY_MINUTES):
                    return
            except ValueError:
                pass
        if not enrolments.any_open(root):
            return
        write_state(root, viewed=f"{now:%Y-%m-%dT%H:%M}")
        if due_now(root, now):
            run(root, now=now, store=store)
    except Exception:
        logging.getLogger(__name__).exception("running the sequences on a page view failed")
