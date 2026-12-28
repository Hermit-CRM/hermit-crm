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


"""Today's "Sequence steps due" (sequences phase 3): one row for each active
enrolment whose current step is due and is yours to do (a call, a task, a
WhatsApp message, a LinkedIn step, a manual email), plus one row each for the
enrolments waiting for your review and the sequences that need you (paused).
Read-only: every action posts to an existing route (pages/sequences.py,
the outreach Send now) or links to a page."""

from __future__ import annotations

import urllib.parse
from datetime import date

from . import calling, enrolments, outreach, send, today
from .i18n import N_, gettext as _, ngettext, stored
from .models import fmt_date

SEQ_STEP = "sequence-step"
SEQ_REVIEW = "sequence-review"
SEQ_NEEDS = "sequence-needs"
HEADING = N_("Sequence steps due")


def _sending_on(config: dict) -> bool:
    from .send import settings_from_config
    settings = settings_from_config(config)
    return settings.enabled and not settings.missing and not settings.paused


def _mailto(address: str, item: outreach.Item) -> str:
    query = urllib.parse.urlencode({"subject": item.subject, "body": item.body},
                                   quote_via=urllib.parse.quote)
    return f"mailto:{urllib.parse.quote(address, safe='@')}?{query}"


def _held(store, e: enrolments.Enrolment, item: outreach.Item | None) -> str:
    """Why this step's text may not be handed over now ("" when it may): the
    checks of a send, so a link never carries a text, number or address you did
    not approve, nor goes to someone who replied a minute ago."""
    from . import seqrun
    if item is None or item.state != "ready":
        return ""                    # no row for it anyway
    why = seqrun.hand_over_check(store, item, store.now())
    if why == send.CHANGED_AFTER_APPROVAL:
        why = _("%(why)s: read it and approve it again on %(url)s") % {
            "why": stored(why), "url": f"/sequences/{e.id}"}
    return _("; held: %(why)s") % {"why": why} if why else ""


def _step_row(store, config: dict, e: enrolments.Enrolment, today_: date,
              sending: bool) -> today.Item | None:
    step = e.current
    if step is None or step.state != "due":
        return None
    company = store.companies.get(e.company)
    contact = company.contacts.get(e.contact) if company is not None else None
    if company is None or contact is None:
        return None
    item = outreach.get_item(store.root, step.item) if step.item else None
    base = f"/sequences/{e.id}"
    held = _held(store, e, item) if step.type in ("whatsapp", "linkedin", "email") else ""
    skip = today.Action(_("Skip"), f"{base}/skip", "post", (("step", str(step.n)),),
                        secondary=True)
    record = f"/companies/{company.slug}/contacts/{contact.slug}"
    title, actions, extra, rank = "", [], "", 0
    if step.type == "call":
        title = step.title or _("Call")
        actions = [today.Action(_("Call"), f"{record}?call=1"), skip]
        opened = _opened(store, e, today_)
        if opened:                  # open tracking: shown, and first among the calls
            extra, rank = f"; {opened} ({_('unreliable')})", -1
    elif step.type == "task":
        title = step.title or _("Task")
        actions = [today.Action(_("Done"), f"{base}/done", "post", (("step", str(step.n)),)), skip]
    elif step.type == "whatsapp":
        title = _("WhatsApp message")
        number = calling.whatsapp_number(contact.phone or "")
        if item is None or item.state != "ready":
            return None
        if number is None:
            extra = _("; no phone number with a country code")
            actions = [skip]
        elif held:
            extra, actions = held, [skip]
        else:
            actions = [today.Action(_("Open WhatsApp"), calling.whatsapp_link(number, item.body),
                                    new_tab=True),
                       today.Action(_("Sent"), f"{base}/whatsapp-sent", "post",
                                    (("step", str(step.n)),)),
                       skip]
    elif step.type == "linkedin":
        if item is None or item.state != "ready":
            return None
        title = (_("LinkedIn connection request") if step.action == "connect"
                 else _("LinkedIn message"))
        actions = [skip] if held else [today.Action(_("LinkedIn session"), "/outreach/linkedin"),
                                       skip]
        extra = held
    elif step.type == "email":
        from . import seqrun
        if item is None or not seqrun.yours_to_send(store.root, item):
            return None            # an automatic email: the send worker sends it
        title = (_("Email: %(subject)s") % {"subject": item.subject} if item.subject
                 else _("Email"))
        if held:
            extra, actions = held, [skip]
        elif sending:
            actions = [today.Action(_("Send now"), f"/outreach/{item.id}/send-now", "post"), skip]
        else:
            address = send._address(store, item)      # the one the approval covers
            mail = _mailto(address, item) if address else ""
            actions = ([today.Action(_("Open in mail"), mail, new_tab=True)] if mail else []) + [
                today.Action(_("Log it"), f"/companies/{company.slug}/interactions/new"
                                       f"?contact={contact.slug}"),
                skip]
    else:
        return None
    due = step.due or today_
    reason = _("Step %(n)s of %(total)s of %(name)s") % {
        "n": step.n, "total": len(e.steps), "name": e.name or e.sequence}
    if due < today_:
        reason += _(", due since %(date)s") % {"date": fmt_date(due)}
    return today.Item(kind=SEQ_STEP, company=company, contact=contact, title=title,
                      reason=reason + extra, due=due, href=record, actions=tuple(actions),
                      key=f"sequence-{e.id}", rank=rank)


def _opened(store, e: enrolments.Enrolment, today_: date) -> str:
    """"Opened 3 times, last today 10:12" over the enrolment's emails ('' without
    opens: open tracking off, or nothing opened). Shown only; it changes nothing."""
    from . import tracking
    mails = [outreach.get_item(store.root, s.item) for s in e.steps
             if s.type == "email" and s.item]
    return tracking.opens_line(mails, today_)


def waiting(store, config: dict, active: list) -> dict[str, str]:
    """{enrolment id: why} for the active enrolments whose mailbox cannot send now
    (`seqrun.mailbox_wait`); empty without a mailboxes list. Never raises."""
    import logging
    from . import mailboxes, send, seqrun
    if not active or "mailboxes" not in (config or {}):
        return {}
    try:
        roster = mailboxes.load(config)
        state = send.SendState.load(store.root)
        now = store.now()
        smap = mailboxes.sent_map(store)
        out = {}
        for e in active:
            why = seqrun.mailbox_wait(store, e, roster, state, now, sent_map=smap)
            if why:
                out[e.id] = why
        return out
    except Exception:
        logging.getLogger(__name__).exception("reading the mailbox waits failed")
        return {}


def items(store, config: dict, today_: date) -> list[today.Item]:
    """The rows for Today: due steps, then the review and needs-you counts."""
    from . import seqrun
    every = [e for e in enrolments.every(store.root) if e.is_open]
    if not every:
        return []
    sending = _sending_on(config)
    out = [row for row in (_step_row(store, config, e, today_, sending)
                           for e in every if e.state == "active") if row is not None]
    review = sum(1 for e in every if e.state == "review")
    needs = sum(1 for e in every if e.state == "paused" and not seqrun._ooo_paused(e))
    waits = len(waiting(store, config, [e for e in every if e.state == "active"]))
    needs += waits
    if review:
        out.append(today.Item(
            kind=SEQ_REVIEW, company=None, contact=None,
            title=ngettext("%(count)s enrolment to review", "%(count)s enrolments to review",
                           review) % {"count": review},
            reason=_("Read the texts and approve them; nothing goes out before you do"),
            due=today_, href="/sequences?tab=review", count=review, key="sequence-review",
            actions=(today.Action(_("Review"), "/sequences?tab=review"),)))
    if needs:
        out.append(today.Item(
            kind=SEQ_NEEDS, company=None, contact=None,
            title=ngettext("%(count)s sequence needs you", "%(count)s sequences need you",
                           needs) % {"count": needs},
            reason=(_("Paused, or waiting on a mailbox that cannot send: resume, move to "
                      "another mailbox or stop it") if waits else
                    _("Paused: a mail was held, or you paused it; resume or stop it")),
            due=today_, href="/sequences?tab=needs", count=needs, key="sequence-needs",
            actions=(today.Action(_("See them"), "/sequences?tab=needs"),)))
    return out


def _register() -> None:
    today.register(items, SEQ_STEP, HEADING, before=today.DRAFT)
    today.register(items, SEQ_REVIEW, HEADING, before=today.DRAFT)
    today.register(items, SEQ_NEEDS, HEADING, before=today.DRAFT)


_register()
