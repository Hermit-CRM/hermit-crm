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


"""Sequences in the app: the Sequences page (Due, Review, Active, Needs you,
Finished, Library), one enrolment's card, enrolling from a preview, and every
action on an enrolment or a step. Importing this module puts the sequence rows
on Today (seqtoday).

Every action that changes an enrolment takes `seqrun.held` (the send lock,
then the store lock) so it never lands between a send's checks and its write,
and runs the enrolment's next step (`seqrun.run(only=...)`) after letting go."""

from __future__ import annotations

import re
from datetime import date
from urllib.parse import quote

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.datastructures import QueryParams

from .. import enrolments, messaging, outreach, seqrun, seqtoday, sequences, suppress  # noqa: F401  (seqtoday registers)
from .. import tracking
from .. import mailboxes, seqedit
from .. import i18n
from ..i18n import gettext as _, ngettext
from ..store import load_config
from ._ctx import ctx

router = APIRouter()

TABS = (("due", "Due"), ("review", "Review"), ("active", "Active"), ("needs", "Needs you"),
        ("finished", "Finished"), ("library", "Library"))
PER_PAGE = 25               # review cards on one page
FINISHED_PER_PAGE = 50


def _flashed(path: str, message: str):
    from ..web import flashed  # web imports this package
    return flashed(path, message)


def _back(back: str, default: str = "/today") -> str:
    from ..web import safe_back  # web imports this package
    return safe_back(back, default)


def _step(step: str) -> int:
    try:
        n = int(step)
    except (TypeError, ValueError):
        n = 0
    if n < 1:
        raise HTTPException(status_code=400, detail="say which step (the form sends it)")
    return n


# ------------------------------------------------------------------ enrol
#
# The preview is a GET and writes nothing; Enrol is a POST that carries the
# contacts the preview resolved (never the filter again), so what is enrolled
# is what was shown. Enrolments with AI steps are prepared in one background job.

MAX_ENROL = 100       # the preview form carries them in its URL (16 KB at most)


def _refs(c, params, defs) -> tuple[list[str], int]:
    """The contacts a preview is for ("company/contact"), in order, at most
    MAX_ENROL; and how many were asked for in all."""
    refs = list(params.getlist("contact"))
    slug = params.get("company", "")
    company = c.store.get(slug) if slug else None
    if company is not None:
        refs += [f"{company.slug}/{p}" for p in company.contacts]
    if params.get("from") == "contacts":
        from ..web import contact_listing  # web imports this package
        found = contact_listing(c.store, params, defs=defs, q=params.get("q", ""))
        refs += [f"{r.company.slug}/{r.slug}" for r in found.rows]
    seen: list[str] = []
    for ref in refs:
        if ref and ref not in seen:
            seen.append(ref)
    return seen[:MAX_ENROL], len(seen)


def _names(store, refs) -> dict[str, tuple[str, str]]:
    out = {}
    for ref in refs:
        cslug, _sep, pslug = ref.partition("/")
        company = store.get(cslug)
        contact = company.contacts.get(pslug) if company is not None else None
        out[ref] = ((contact.name if contact is not None else pslug),
                    (company.name if company is not None else cslug))
    return out


def _opt_out_missing(root, plan) -> bool:
    """An email step goes out without an opt-out line: the playbook has none."""
    if not any(s.type == "email" for s in plan.sequence.steps):
        return False
    rules = outreach.channel_rules("email", messaging.load_messages(root))
    langs = {r.language or "en" for r in plan.rows} or {"en"}
    return any(not outreach.opt_out_line(root, outreach.FIRST_TOUCH, "email", lang, rules)
               for lang in langs)


def ai_tools(request: Request):
    """(researcher, drafter) for preparing, as the Outreach page builds them, or
    (None, why the AI cannot draft now)."""
    from .. import routines
    c = ctx(request)
    app = request.app
    enricher = app.state.enricher.with_tier("medium")
    if not enricher.available:
        return None, _("The AI CLI is not available: %(why)s") % {
            "why": enricher.unavailable_reason()}
    problem = routines.ai_problem(enricher)
    if problem:
        return None, problem
    level = str(c.config.get("outreach_research") or "").strip().lower()
    level = level if level in outreach.LEVELS else "scrape"
    if level == "ai-web" and enricher.web_only_problem():
        return None, enricher.web_only_problem()
    researcher = outreach.researcher_for(
        level, enricher, fetcher=getattr(app.state, "outreach_fetcher", None),
        today=c.store.today(), timeout=float(c.config.get("fetch_timeout", 10)),
        escalate=True)
    return (researcher, outreach.AIDrafter(c.store, enricher, c.config)), ""


def preparing_job(request: Request, eid: str):
    """The running prepare job that holds this enrolment, or None."""
    return next((j for j in request.app.state.jobs.active()
                 if j.active and j.kind == seqrun.PREPARE_KIND
                 and eid in (j.params or {}).get("ids", [])), None)


def _start_prepare(request: Request, ids: list[str], batch: str):
    """One job that prepares `ids`; (job, "") or (None, why not)."""
    tools, problem = ai_tools(request)
    if tools is None:
        return None, problem
    store = ctx(request).store
    researcher, drafter = tools
    n = len(ids)
    job = request.app.state.jobs.start(
        seqrun.PREPARE_KIND,
        ngettext("Prepare %(count)s enrolment", "Prepare %(count)s enrolments", n)
        % {"count": n},
        lambda report: seqrun.prepare_all(store, ids, researcher, drafter, report),
        back="/sequences?tab=review", params={"ids": list(ids), "batch": batch})
    return job, ""


def _goto(path: str) -> RedirectResponse:
    return RedirectResponse(path, status_code=303)


@router.get("/sequences/enrol", response_class=HTMLResponse)
def enrol_page(request: Request):
    c = ctx(request)
    params = request.query_params
    refs, asked = _refs(c, params, getattr(request.app.state, "custom_fields", None))
    library = sequences.load(c.root, c.config)
    choices = sorted(library.sequences.values(), key=lambda s: s.name.lower())
    chosen = params.get("sequence", "") or (choices[0].id if len(choices) == 1 else "")
    anyway = [a for a in params.getlist("anyway") if a in refs]
    plan, error = None, ""
    if chosen and refs:
        try:
            plan = seqrun.preview(c.store, chosen, refs, anyway=anyway, config=c.config)
        except (sequences.SequenceError, outreach.OutreachError) as exc:
            error = str(exc)
    outlook = seqrun.connect_outlook(c.store, plan, c.config, c.store.now()) if plan else ""
    return c.render(request, "sequences_enrol.html", {
        "refs": refs, "cut": asked - len(refs), "max_enrol": MAX_ENROL,
        "names": _names(c.store, refs), "choices": choices, "chosen": chosen,
        "anyway": anyway, "plan": plan, "error": error, "outlook": outlook,
        "library_problems": library.problems,
        "no_opt_out": bool(plan and plan.rows and _opt_out_missing(c.root, plan)),
    })


@router.post("/sequences/enrol")
async def enrol_post(request: Request, csrf_token: str = Form(""), sequence: str = Form(""),
                     contact: list[str] = Form([]), anyway: list[str] = Form([])):
    c = ctx(request)
    c.check_csrf(csrf_token)
    again = "/sequences/enrol?" + str(QueryParams(
        [("sequence", sequence)] + [("contact", r) for r in contact]
        + [("anyway", a) for a in anyway]))
    refs = list(dict.fromkeys(contact))[:MAX_ENROL]

    @i18n.english()         # the rows' reasons and warnings are saved with the enrolment
    def work():
        plan = seqrun.preview(c.store, sequence, refs, anyway=anyway, config=c.config)
        return plan, (seqrun.enrol(c.store, plan) if plan.rows else [])

    try:
        plan, made = await run_in_threadpool(work)
    except (sequences.SequenceError, outreach.OutreachError) as exc:
        return _flashed(again, _("Not enrolled: %(why)s") % {"why": exc})
    if not made:
        names = _names(c.store, [r.record for r in plan.left_out])
        why = "; ".join(f"{names[r.record][0]}: {i18n.stored(r.reason)}" for r in plan.left_out[:5])
        return _flashed(again, (_("Nobody enrolled. %(why)s") % {"why": why}).rstrip())
    done = _("Enrolled %(count)s") % {"count": len(made)}
    left = _(" (%(count)s left out)") % {"count": len(plan.left_out)} if plan.left_out else ""
    preparing = [e.id for e in made if e.state == "preparing"]
    if not preparing:
        return _flashed("/sequences?tab=review",
                        _("%(done)s%(left)s: they wait in Review.") % {"done": done, "left": left})
    job, problem = _start_prepare(request, preparing, made[0].batch)
    if job is None:
        return _flashed("/sequences?tab=review",
                        _("%(done)s%(left)s. %(count)s wait to be prepared: %(problem)s. "
                          "Prepare them again here when the AI is available.")
                        % {"done": done, "left": left, "count": len(preparing),
                           "problem": problem})
    return _goto(f"/jobs/{job.id}")


@router.post("/sequences/{eid}/prepare")
async def prepare_again(request: Request, eid: str, csrf_token: str = Form("")):
    c = ctx(request)
    c.check_csrf(csrf_token)
    e = enrolments.get(c.root, eid)
    if e is None:
        raise HTTPException(status_code=404, detail=f"unknown enrolment {eid!r}")
    back = "/sequences?tab=review"
    if e.state != "preparing":
        return _flashed(back, _("Not done: %(eid)s is %(state)s; only an enrolment that is "
                                "preparing can be prepared")
                        % {"eid": eid, "state": e.state})
    running = preparing_job(request, eid)
    if running is not None:
        return _goto(f"/jobs/{running.id}")
    job, problem = _start_prepare(request, [eid], e.batch)
    if job is None:
        return _flashed(back, _("Not done: %(why)s") % {"why": problem})
    return _goto(f"/jobs/{job.id}")


ACTION_ERRORS = (sequences.SequenceError, outreach.OutreachError, suppress.SuppressError)


async def _act(request: Request, eid: str, back: str, work, done, *,
               default: str = "/today", hold: bool = True):
    """Run `work(store)` for one enrolment under `held`, then its next step.
    `done`: the flash, or a function of what `work` returned."""
    c = ctx(request)
    if enrolments.get(c.root, eid) is None:
        raise HTTPException(status_code=404, detail=f"unknown enrolment {eid!r}")
    back = _back(back, default)

    def held_work():
        if not hold:
            return work(c.store)
        with seqrun.held(c.store):
            return work(c.store)

    try:
        result = await run_in_threadpool(held_work)
    except ACTION_ERRORS as exc:
        return _flashed(back, _("Not done: %(why)s") % {"why": exc})
    await run_in_threadpool(lambda: seqrun.run(c.root, store=c.store, only=eid))
    return _flashed(back, done(result) if callable(done) else done)


@router.post("/sequences/{eid}/done")
async def step_done(request: Request, eid: str, csrf_token: str = Form(""),
                    step: str = Form(""), note: str = Form(""), back: str = Form("")):
    ctx(request).check_csrf(csrf_token)
    n = _step(step)
    return await _act(request, eid, back,
                      lambda store: seqrun.step_done(store, eid, step=n, note=note),
                      _("Step %(n)s done.") % {"n": n})


@router.post("/sequences/{eid}/skip")
async def step_skip(request: Request, eid: str, csrf_token: str = Form(""),
                    step: str = Form(""), note: str = Form(""), back: str = Form("")):
    ctx(request).check_csrf(csrf_token)
    n = _step(step)
    return await _act(request, eid, back,
                      lambda store: seqrun.skip_step(store, eid, n, note),
                      _("Step %(n)s skipped.") % {"n": n})


@router.post("/sequences/{eid}/whatsapp-sent")
async def whatsapp_sent(request: Request, eid: str, csrf_token: str = Form(""),
                        step: str = Form(""), back: str = Form("")):
    ctx(request).check_csrf(csrf_token)
    n = _step(step)
    return await _act(request, eid, back,
                      lambda store: seqrun.whatsapp_sent(store, eid, n),
                      _("Logged: the WhatsApp message is on their page exactly as approved."))




# ------------------------------------------------------------------- page

def _who(store, e: enrolments.Enrolment):
    company = store.companies.get(e.company)
    contact = company.contacts.get(e.contact) if company is not None else None
    return company, contact


def _created(e: enrolments.Enrolment):
    return (e.created.isoformat() if e.created else "", e.id)


def _preparing_state(request: Request, e: enrolments.Enrolment) -> dict:
    """Derived on every view, nothing written: a job holds it, it failed, or
    nothing is preparing it (interrupted, or the AI was not available)."""
    job = preparing_job(request, e.id)
    if job is not None:
        return {"state": "running", "job": job, "text": _("being prepared")}
    if e.stop_note:
        return {"state": "failed", "job": None, "text": i18n.stored(e.stop_note)}
    return {"state": "idle", "job": None,
            "text": _("not prepared (interrupted, or the AI was not available)")}


def _findings(items) -> list:
    """The usable findings the AI texts were written from, once each."""
    seen, out = set(), []
    for item in items:
        if not item.ai_body:
            continue
        for f in item.findings:
            if f.usable and f.text not in seen:
                seen.add(f.text)
                out.append(f)
    return out


def card(request: Request, e: enrolments.Enrolment) -> dict:
    """What one enrolment's card shows: who, every step with its text, its day
    and problems, the code of the texts shown, and what can be done now."""
    from ..send import _channel_address
    c = ctx(request)
    company, contact = _who(c.store, e)
    try:
        items = {s.n: i for s in e.steps if s.item
                 for i in [outreach.get_item(c.root, s.item)] if i is not None}
        problems = seqrun.review_problems(c.store, e, list(items.values())) \
            if e.state == "review" else {}
        changed = seqrun.changed_items(c.store, e.id) if e.state in ("active", "paused") else []
    except Exception as exc:          # a file broken by hand: say so, keep the page up
        return _broken_card(c, e, company, contact, exc)
    days = seqrun._send_settings(c.config).days
    dates = seqrun.earliest_dates(e, c.store.today(), days)
    no_text = seqrun._no_text_yet(e) if e.state == "review" else ""
    review_pool = (e.pool or mailboxes.DEFAULT_POOL) if e.state == "review" else None
    try:
        # config.toml as on disk, the source an approval stamps the From address from:
        # the app keeps its earlier settings while the file has a blocking problem.
        on_disk = load_config(c.root)
    except Exception:              # a file that does not parse: the banner says so
        on_disk = {}

    def mail_from(item) -> str:
        """Where an email not sent yet goes from (`mailboxes.from_line`); "" without
        a list."""
        if item is None or item.state not in seqrun.UNSENT:
            return ""
        try:
            return mailboxes.from_line(on_disk, item, review_pool=review_pool)
        except Exception:          # a broken list: the card says so elsewhere
            return ""

    steps = []
    today_ = c.store.today()
    for s in e.steps:
        item = items.get(s.n)
        editable = (item is not None and e.state in ("review", "active", "paused")
                    and not s.is_closed and item.state in seqrun.UNSENT and not item.message_id)
        steps.append({"run": s, "item": item, "date": dates.get(s.n), "editable": editable,
                      "problems": problems.get(item.id, []) if item is not None else [],
                      "ai": bool(item is not None and item.ai_body),
                      "flags": list(item.flags) if item is not None else [],
                      "from": mail_from(item),
                      "opens": tracking.opens_line([item], today_)
                      if s.type == "email" else ""})
    blocked = no_text or (_("fix the problems first") if problems else "")
    try:
        move = _move(c, e, items)
    except Exception as exc:          # a broken list or file: the card stays up
        move = {"boxes": [], "checked": False,
                "wait": _("the mailboxes cannot be read (%(why)s)") % {"why": exc}}
    return {
        "e": e, "company": company, "contact": contact, "steps": steps,
        "problems": problems, "blocked": blocked,
        # the code of exactly the texts this card shows, not of a second read
        "code": seqrun.shown_code(c.store, list(items.values())) if e.state == "review" else "",
        "findings": _findings(items.values()),
        "preparing": _preparing_state(request, e) if e.state == "preparing" else None,
        "changed": [{"item": i, "address": _channel_address(c.store, i), "from": mail_from(i)}
                    for i in changed],
        "changed_code": seqrun.shown_code(c.store, changed) if changed else "",
        "ooo": seqrun._ooo_paused(e),
        "move": move,
    }


def _move(c, e: enrolments.Enrolment, items: dict) -> dict | None:
    """With a mailboxes list, for an active or paused enrolment: why it waits on its
    mailbox (`seqrun.mailbox_wait`, "" when it does not), the other mailboxes of its
    pool it can be moved to, and whether a try of one of its mails is open (Move then
    offers "I checked"). None without a list."""
    from .. import mailboxes, send
    if e.state not in ("active", "paused") or "mailboxes" not in c.config:
        return None
    roster = mailboxes.load(c.config)
    if roster.implicit:
        return None
    current = roster.resolve(e.mailbox)
    tries = [i for i in items.values()
             if i.channel == "email" and i.message_id and i.state in seqrun.UNSENT]
    return {
        "boxes": [b for b in sorted(roster.pool(e.pool), key=lambda b: b.id)
                  if current is None or b.id != current.id],
        "checked": bool(tries),
        # the code of the open tries this card shows: "I checked" covers only those
        "code": seqrun.tries_code(tries) if tries else "",
        "wait": seqrun.mailbox_wait(c.store, e, roster, send.SendState.load(c.root),
                                    c.store.now()),
    }


def _broken_card(c, e, company, contact, exc) -> dict:
    """The card of an enrolment one of whose files cannot be read: no texts and
    no Approve, the problem named, Pause and Stop still there."""
    return {"e": e, "company": company, "contact": contact, "steps": [], "problems": {},
            "blocked": _("a file of it cannot be read (%(why)s); fix the file") % {"why": exc},
            "code": "",
            "findings": [], "preparing": None, "changed": [], "changed_code": "",
            "ooo": seqrun._ooo_paused(e), "broken": str(exc), "move": None}


def _changed_safe(store, e) -> list:
    """`changed_items`, or one entry when a file cannot be read: it needs you."""
    try:
        return seqrun.changed_items(store, e.id)
    except Exception:
        return [None]


def _row(store, e: enrolments.Enrolment, today_, days) -> dict:
    """One line of the Active, Needs you and Finished tables."""
    company, contact = _who(store, e)
    nxt = next((s for s in e.steps if not s.is_closed), None)
    when = seqrun.earliest_dates(e, today_, days).get(nxt.n) if nxt is not None else None
    return {"e": e, "company": company, "contact": contact, "next": nxt, "when": when,
            "of": len(e.steps)}


def _page_number(page: str) -> int:
    try:
        return max(1, int(page))
    except (TypeError, ValueError):
        return 1


@router.get("/sequences", response_class=HTMLResponse)
def sequences_page(request: Request, tab: str = "", page: str = "1"):
    c = ctx(request)
    today_ = c.store.today()
    days = seqrun._send_settings(c.config).days
    every = enrolments.every(c.root)
    review = sorted((e for e in every if e.state == "review"), key=_created)
    preparing = sorted((e for e in every if e.state == "preparing"), key=_created)
    active = sorted((e for e in every if e.state == "active"), key=_created)
    paused = sorted((e for e in every if e.state == "paused"), key=_created)
    changed = [e for e in active if _changed_safe(c.store, e)]
    waits = seqtoday.waiting(c.store, c.config, active)
    needs = [e for e in paused if not seqrun._ooo_paused(e)] + changed + [
        e for e in active if e.id in waits and e not in changed]
    ooo = [e for e in paused if seqrun._ooo_paused(e)]
    finished = sorted((e for e in every if e.state in ("finished", "stopped")),
                      key=lambda e: (e.finished.isoformat() if e.finished else "", e.id),
                      reverse=True)
    sending = seqtoday._sending_on(c.config)
    due = [r for r in (seqtoday._step_row(c.store, c.config, e, today_, sending)
                       for e in active) if r is not None]
    due.sort(key=lambda r: r.rank)          # a call whose mail was opened first (stable)
    library = sequences.load(c.root, c.config)
    counts = {"due": len(due), "review": len(review) + len(preparing), "active": len(active),
              "needs": len(needs), "finished": len(finished),
              "library": len(library.sequences)}
    tab = tab if tab in dict(TABS) else ("review" if counts["review"] else "due")
    n = _page_number(page)
    names = {"due": _("Due"), "review": _("Review"), "active": _("Active"),
             "needs": _("Needs you"), "finished": _("Finished"), "library": _("Library")}
    out: dict = {"tab": tab, "tabs": [(k, names[k], counts[k]) for k, _label in TABS],
                 "page": n, "pages": 1, "total": len(every), "rows": [], "cards": []}
    if tab == "due":
        out["due"] = due
    elif tab == "review":
        size = PER_PAGE
        out["pages"] = max(1, -(-len(review) // size))
        n = out["page"] = min(n, out["pages"])
        out["cards"] = [card(request, e) for e in review[(n - 1) * size:n * size]]
        out["preparing"] = [card(request, e) for e in preparing] if n == 1 else []
        out["ready"] = len(seqrun.ready_to_approve(c.store))
    elif tab == "active":
        out["rows"] = [_row(c.store, e, today_, days) for e in active]
        if "mailboxes" in c.config:         # which mailbox each goes from
            from .. import mailboxes
            heir = mailboxes.load(c.config).heir
            out["mailbox_column"] = True
            for r in out["rows"]:
                r["mailbox"] = r["e"].mailbox or heir
    elif tab == "needs":
        out["cards"] = [card(request, e) for e in needs]
        out["ooo"] = [_row(c.store, e, today_, days) for e in ooo]
    elif tab == "finished":
        size = FINISHED_PER_PAGE
        out["pages"] = max(1, -(-len(finished) // size))
        n = out["page"] = min(n, out["pages"])
        out["rows"] = [_row(c.store, e, today_, days)
                       for e in finished[(n - 1) * size:n * size]]
    else:
        in_use: dict[str, int] = {}
        for e in every:
            if e.is_open:
                in_use[e.sequence] = in_use.get(e.sequence, 0) + 1
        out["library"] = sorted(library.sequences.values(), key=lambda s: s.name.lower())
        out["problems"] = library.problems
        out["in_use"] = in_use
        out["origins"] = {s.id: sequences.origin(c.root, s.id) for s in out["library"]}
        out["base"] = sequences.fingerprint(c.root)
        saved = request.query_params.get("saved", "")
        out["saved_waiting"] = sum(1 for e in review if e.sequence == saved) if saved else 0
    out["paused_all"] = any(e.stop_note == seqrun.PAUSE_ALL_NOTE for e in paused)
    out["skip_reasons"] = outreach.MANUAL_SKIP_REASONS
    return c.render(request, "sequences.html", out)


@router.get("/sequences/approve-ready", response_class=HTMLResponse)
def approve_ready_page(request: Request):
    c = ctx(request)
    ready = []
    for e in seqrun.ready_to_approve(c.store):
        company, contact = _who(c.store, e)
        ready.append({"e": e, "company": company, "contact": contact,
                      "code": seqrun.review_code(c.store, e)})
    return c.render(request, "sequences_approve_ready.html", {"ready": ready})


@router.post("/sequences/approve-ready")
async def approve_ready_post(request: Request, csrf_token: str = Form(""),
                             pick: list[str] = Form([])):
    c = ctx(request)
    c.check_csrf(csrf_token)
    wanted = {}
    for value in pick:
        eid, _sep, code = value.partition(":")
        if eid:
            wanted[eid] = code
    try:
        done, not_done = await run_in_threadpool(seqrun.approve_ready, c.store, wanted)
    except ACTION_ERRORS as exc:
        return _flashed("/sequences?tab=review", _("Not done: %(why)s") % {"why": exc})
    text = _("Approved %(count)s.") % {"count": len(done)}
    if not_done:
        text += _(" Not approved: %(why)s") % {"why": "; ".join(not_done[:5])}
        text += _(" (and %(count)s more)") % {"count": len(not_done) - 5} \
            if len(not_done) > 5 else ""
    return _flashed("/sequences?tab=review", text)


async def _all(request: Request, csrf_token: str, work, done: str):
    c = ctx(request)
    c.check_csrf(csrf_token)

    def held_work():
        with seqrun.held(c.store):
            return work(c.store)

    try:
        ids = await run_in_threadpool(held_work)
    except ACTION_ERRORS as exc:
        return _flashed("/sequences?tab=active", _("Not done: %(why)s") % {"why": exc})
    for eid in ids:
        await run_in_threadpool(lambda e=eid: seqrun.run(c.root, store=c.store, only=e))
    return _flashed("/sequences?tab=active", done % {"count": len(ids)})


@router.post("/sequences/pause-all")
async def pause_all(request: Request, csrf_token: str = Form("")):
    return await _all(request, csrf_token, lambda store: seqrun.pause_all(store),
                      _("Paused %(count)s. Resume all picks them up again."))


@router.post("/sequences/resume-all")
async def resume_all(request: Request, csrf_token: str = Form("")):
    return await _all(request, csrf_token, lambda store: seqrun.resume_all(store),
                      _("Resumed %(count)s."))


# ------------------------------------------------------------------ library
#
# The Library editor (seqedit, via `sequences`): a form for one sequence of the
# folder's sequences.toml. Add, Remove, Up and Update re-render the form from
# what was posted and write nothing; only Save writes. These routes come before
# /sequences/{eid}, which would take "library" for an enrolment id.

NEW_STEP = {"type": "email", "wait_days": 2, "mode": "auto", "text": "template"}
_AT_STEP = re.compile(r"^step (\d+)\b")


def _new_table() -> dict:
    return {"id": "", "name": "", "pool": "main", "call_stops": ["conversation"],
            "step": [{"type": "email", "wait_days": 0, "mode": "auto", "text": "template"}]}


def _of_sequence(root, sid: str) -> dict[str, int]:
    """Open enrolments of sequence `sid`, by state."""
    out: dict[str, int] = {}
    for e in enrolments.every(root):
        if e.sequence == sid and e.is_open:
            out[e.state] = out.get(e.state, 0) + 1
    return out


def _step_view(step: dict, n: int, first_email: bool) -> dict:
    """One step of the table as the form shows it: every text split into the
    text for every language and the texts by language."""
    one, per = {}, {}
    for key in sequences.TEXT_FIELDS:
        value = step.get(key)
        if isinstance(value, dict):
            one[key] = value.get("", "")
            per[key] = {lang: value.get(lang, "") for lang in sequences.LANGUAGES}
        else:
            one[key] = value if isinstance(value, str) else ""
            per[key] = {lang: "" for lang in sequences.LANGUAGES}
    kind = step.get("type", "")
    shown = list(seqedit.text_fields(kind))
    if kind == "linkedin" and step.get("action", "connect") != "connect":
        shown.remove("pitch")
    if step.get("text") == "ai":
        shown = []
    return {"n": n, "step": step, "type": kind, "one": one, "per": per, "shown": shown,
            "carried": [k for k in sequences.TEXT_FIELDS if k not in shown],
            "first_email": first_email}


def _editor(request: Request, table: dict, *, old_id: str, base: str,
            problems: list[str] | tuple = (), rename_ask: bool = False, blocked: str = "",
            status_code: int = 200):
    c = ctx(request)
    from .. import frameworks, playbook
    approaches = [a.name for a in playbook.load(c.root).approaches]
    if table.get("approach") and table["approach"] not in approaches:
        approaches.append(table["approach"])
    try:
        framework_ids = list(frameworks.load(c.root).ids)
    except Exception:           # a broken frameworks file is `check`'s to report
        framework_ids = []
    outcomes, _ignored = sequences.parse_args(c.root, c.config)
    steps, seen_email = [], False
    for n, step in enumerate(table.get("step", []), start=1):
        if not isinstance(step, dict):
            continue
        steps.append(_step_view(step, n, step.get("type") == "email" and not seen_email))
        seen_email = seen_email or step.get("type") == "email"
    by_step: dict[int, list[str]] = {}
    for p in problems:
        m = _AT_STEP.match(p)
        if m:
            by_step.setdefault(int(m.group(1)), []).append(p)
    origin = sequences.origin(c.root, old_id) if old_id else ""
    return c.render(request, "sequence_edit.html", {
        "table": table, "steps": steps, "old_id": old_id, "base": base,
        "problems": list(problems), "by_step": by_step, "rename_ask": rename_ask,
        "blocked": blocked, "origin": origin, "open": _of_sequence(c.root, old_id) if old_id
        else {}, "approaches": approaches, "frameworks": framework_ids,
        "outcomes": [o for o in outcomes] + [s for s in table.get("call_stops", [])
                                             if s not in outcomes],
        "types": sequences.STEP_TYPES, "modes": sequences.MODES, "texts": sequences.TEXTS,
        "threads": sequences.THREADS, "actions": sequences.ACTIONS,
        "languages": sequences.LANGUAGES, "max_steps": sequences.MAX_STEPS,
    }, status_code=status_code)


@router.get("/sequences/library/new", response_class=HTMLResponse)
def library_new(request: Request):
    c = ctx(request)
    return _editor(request, _new_table(), old_id="", base=sequences.fingerprint(c.root))


@router.get("/sequences/library/{sid}/edit", response_class=HTMLResponse)
def library_edit(request: Request, sid: str):
    c = ctx(request)
    why = sequences.editable(c.root, sid)
    if why.startswith("no sequence"):
        raise HTTPException(status_code=404, detail=why)
    base = sequences.fingerprint(c.root)
    if why:
        return _editor(request, {"id": sid, "name": "", "step": []}, old_id=sid, base=base,
                       blocked=why)
    seq = sequences.load(c.root, c.config).get(sid)
    if seq is None:
        raise HTTPException(status_code=404, detail=f"no sequence '{sid}'")
    return _editor(request, sequences.table_of(seq), old_id=sid, base=base)


@router.post("/sequences/library/save")
async def library_save(request: Request, csrf_token: str = Form("")):
    c = ctx(request)
    c.check_csrf(csrf_token)
    form = await request.form()
    action = str(form.get("action") or "save")
    old_id, base = str(form.get("old_id") or ""), str(form.get("base") or "")
    table, problems = sequences.table_from_form(form)
    steps = table["step"]
    kind, _sep, arg = action.partition(":")
    at = int(arg) if re.fullmatch(r"[0-9]{1,3}", arg) else 0
    if kind != "save":
        if kind == "add":
            if len(steps) >= sequences.MAX_STEPS:
                problems.append(_("a sequence has at most %(max)s steps")
                                % {"max": sequences.MAX_STEPS})
            else:
                steps.append(dict(NEW_STEP))
        elif kind == "remove" and 1 <= at <= len(steps):
            del steps[at - 1]
        elif kind == "up" and 2 <= at <= len(steps):
            steps[at - 2], steps[at - 1] = steps[at - 1], steps[at - 2]
        # "refresh" and anything else: the form again, with what was typed
        return _editor(request, table, old_id=old_id, base=base, problems=problems)
    if problems:
        return _editor(request, table, old_id=old_id, base=base, problems=problems)
    new_id = table["id"]
    renamed = bool(old_id) and new_id != old_id
    if renamed and form.get("rename_ok") != "1":
        asks = []
        open_ = sum(_of_sequence(c.root, old_id).values())
        if open_:
            asks.append(ngettext(
                "%(count)s open enrolment of '%(id)s' keep running from their own copy of "
                "the steps, under the old id.",
                "%(count)s open enrolments of '%(id)s' keep running from their own copy of "
                "the steps, under the old id.", open_) % {"count": open_, "id": old_id})
        if sequences.origin(c.root, old_id) == "override":
            asks.append(_("The shipped %(id)s comes back in the Library under its own id.")
                        % {"id": old_id})
        if asks:
            return _editor(request, table, old_id=old_id, base=base, rename_ask=True,
                           problems=asks + [_("Tick Rename anyway and save again to rename it.")])
    try:
        message = await run_in_threadpool(sequences.save, c.store, table, old_id=old_id,
                                          base=base)
    except sequences.SequenceProblems as exc:
        return _editor(request, table, old_id=old_id, base=base, problems=exc.problems)
    if not message:
        return _flashed("/sequences?tab=library", _("Nothing changed: the sequence reads the "
                        "same as before."))
    # The enrolments waiting in Review carry the id they were enrolled under.
    return _flashed(f"/sequences?tab=library&saved={quote(old_id if renamed else new_id)}",
                    _("Saved %(name)s. It applies to new enrolments.")
                    % {"name": table["name"] or new_id})


@router.post("/sequences/library/{sid}/remove")
async def library_remove(request: Request, sid: str, csrf_token: str = Form(""),
                         base: str = Form(""), remove_ok: str = Form("")):
    c = ctx(request)
    c.check_csrf(csrf_token)
    open_ = sum(_of_sequence(c.root, sid).values())
    if open_ and remove_ok != "1":
        return _flashed("/sequences?tab=library",
                        ngettext("Not removed: %(count)s open enrolment of %(id)s keep running "
                                 "from their own copy of the steps. Tick Remove anyway and "
                                 "remove it again.",
                                 "Not removed: %(count)s open enrolments of %(id)s keep running "
                                 "from their own copy of the steps. Tick Remove anyway and "
                                 "remove it again.", open_) % {"count": open_, "id": sid})
    override = sequences.origin(c.root, sid) == "override"
    try:
        await run_in_threadpool(lambda: sequences.remove(c.store, sid, base=base))
    except sequences.SequenceProblems as exc:
        return _flashed("/sequences?tab=library", _("Not removed: %(why)s") % {"why": exc})
    if override:
        return _flashed("/sequences?tab=library",
                        _("Back to the shipped version of %(id)s.") % {"id": sid})
    return _flashed("/sequences?tab=library", _("Removed %(id)s. Open enrolments of it keep "
                    "running from their own copy of the steps.") % {"id": sid})


@router.get("/sequences/{eid}", response_class=HTMLResponse)
def enrolment_page(request: Request, eid: str):
    c = ctx(request)
    e = enrolments.get(c.root, eid)
    if e is None:
        raise HTTPException(status_code=404, detail=f"unknown enrolment {eid!r}")
    return c.render(request, "sequence_page.html", {
        "c": card(request, e), "skip_reasons": outreach.MANUAL_SKIP_REASONS})


def _tab_of(state: str) -> str:
    return {"review": "review", "preparing": "review", "active": "active",
            "paused": "needs"}.get(state, "finished")


def _here(request: Request, eid: str) -> str:
    e = enrolments.get(ctx(request).root, eid)
    return f"/sequences?tab={_tab_of(e.state) if e is not None else 'review'}"


TYPED = re.compile(r"(subject|body|pitch|note)_(\d{1,3})")


def _typed(form) -> dict[int, dict]:
    """The text fields a card posts, by step: `body_2` is step 2's text."""
    out: dict[int, dict] = {}
    for key, value in form.multi_items():
        m = TYPED.fullmatch(key)
        if m and isinstance(value, str):
            out.setdefault(int(m.group(2)), {})[m.group(1)] = value
    return out


def _approved(result) -> str:
    _ignored, saved = result
    text = _("Approved: the first step goes out when it is due.")
    if saved:
        text += _(" Your change to step %(steps)s was saved first.") % {
            "steps": ", ".join(str(n) for n in saved)}
    return text


@router.post("/sequences/{eid}/approve")
async def approve(request: Request, eid: str, csrf_token: str = Form(""),
                  shown: str = Form(""), back: str = Form("")):
    ctx(request).check_csrf(csrf_token)
    typed = _typed(await request.form())
    return await _act(request, eid, back,
                      lambda store: seqrun.approve_typed(store, eid, typed, shown or "-"),
                      _approved, default="/sequences?tab=review", hold=False)


@router.post("/sequences/{eid}/reapprove")
async def reapprove(request: Request, eid: str, csrf_token: str = Form(""),
                    shown: str = Form(""), back: str = Form("")):
    ctx(request).check_csrf(csrf_token)
    return await _act(request, eid, back,
                      lambda store: seqrun.reapprove(store, eid, shown=shown or "-"),
                      _("Approved again."), default="/sequences?tab=needs")


@router.post("/sequences/{eid}/decline")
async def decline(request: Request, eid: str, csrf_token: str = Form(""),
                  reason: str = Form(""), note: str = Form(""), back: str = Form("")):
    ctx(request).check_csrf(csrf_token)
    return await _act(request, eid, back,
                      lambda store: seqrun.decline(store, eid, reason, note),
                      _("Declined: nothing of it is sent."), default="/sequences?tab=review")


@router.post("/sequences/{eid}/pause")
async def pause(request: Request, eid: str, csrf_token: str = Form(""),
                note: str = Form(""), back: str = Form("")):
    ctx(request).check_csrf(csrf_token)
    return await _act(request, eid, back,
                      lambda store: seqrun.pause(store, eid, note or "paused by you"),
                      _("Paused."), default=_here(request, eid))


@router.post("/sequences/{eid}/resume")
async def resume(request: Request, eid: str, csrf_token: str = Form(""),
                 back: str = Form("")):
    ctx(request).check_csrf(csrf_token)
    return await _act(request, eid, back, lambda store: seqrun.resume(store, eid),
                      _("Resumed."), default=_here(request, eid))


@router.post("/sequences/{eid}/stop")
async def stop(request: Request, eid: str, csrf_token: str = Form(""),
               note: str = Form(""), back: str = Form("")):
    ctx(request).check_csrf(csrf_token)
    return await _act(request, eid, back,
                      lambda store: seqrun.stop(store, eid, "manual", note),
                      _("Stopped: nothing more of it is sent."), default=_here(request, eid))


@router.post("/sequences/{eid}/move")
async def move(request: Request, eid: str, csrf_token: str = Form(""),
               mailbox: str = Form(""), checked: str = Form(""), shown: str = Form(""),
               back: str = Form("")):
    ctx(request).check_csrf(csrf_token)
    lines: list[str] = []

    def done(_result) -> str:
        return " ".join(line[:1].upper() + line[1:] + "." for line in lines)

    # `shown`: the tries_code of the open tries the card showed; a try that appeared
    # after it was shown is not covered by "I checked".
    return await _act(request, eid, back,
                      lambda store: seqrun.move_mailbox(store, eid, mailbox,
                                                        checked=bool(checked), shown=shown,
                                                        report=lines),
                      done, default="/sequences?tab=needs", hold=False)


def _edited(result) -> str:
    _ignored, rewritten = result
    text = _("Saved.")
    if rewritten:
        steps = ", ".join(str(n) for n in rewritten)
        text += ngettext(" The subject of step %(steps)s follows it.",
                         " The subjects of steps %(steps)s follow it.",
                         len(rewritten)) % {"steps": steps}
    return text


def _saved(result) -> str:
    saved, followed = result
    if not saved:
        return _("Nothing changed.")
    text = _("Saved step %(steps)s.") % {"steps": ", ".join(str(n) for n in saved)}
    if followed:
        text += ngettext(" The subject of step %(steps)s follows it.",
                         " The subjects of steps %(steps)s follow it.",
                         len(followed)) % {"steps": ", ".join(str(n) for n in followed)}
    return text


@router.post("/sequences/{eid}/edit/{step}")
async def edit(request: Request, eid: str, step: int, csrf_token: str = Form(""),
               subject: str | None = Form(None), body: str | None = Form(None),
               pitch: str | None = Form(None), note: str = Form(""), back: str = Form("")):
    c = ctx(request)
    c.check_csrf(csrf_token)
    e = enrolments.get(c.root, eid)
    if e is None:
        raise HTTPException(status_code=404, detail=f"unknown enrolment {eid!r}")
    default = f"/sequences/{eid}"
    typed = _typed(await request.form())
    if typed:                    # the card's fields: save every step that changed
        return await _act(request, eid, back,
                          lambda store: seqrun.save_typed(store, eid, typed),
                          _saved, default=default, hold=False)
    run_ = e.step_at(step)
    if run_ is None or not run_.item:
        return _flashed(_back(back, default),
                        _("Not done: step %(step)s has no text to edit") % {"step": step})
    item_id = run_.item
    return await _act(request, eid, back,
                      lambda store: seqrun.edit_text(store, item_id, subject=subject,
                                                     body=body, pitch=pitch, note=note),
                      _edited, default=default, hold=False)


@router.post("/sequences/{eid}/regenerate/{step}")
async def regenerate(request: Request, eid: str, step: int, csrf_token: str = Form(""),
                     note: str = Form(""), back: str = Form("")):
    c = ctx(request)
    c.check_csrf(csrf_token)
    if enrolments.get(c.root, eid) is None:
        raise HTTPException(status_code=404, detail=f"unknown enrolment {eid!r}")
    default = f"/sequences/{eid}"
    tools, problem = ai_tools(request)
    if tools is None:
        return _flashed(_back(back, default), _("Not done: %(why)s") % {"why": problem})
    drafter = tools[1]
    return await _act(request, eid, back,
                      lambda store: seqrun.regenerate(store, eid, step, drafter, note),
                      _("Step %(step)s regenerated: the old text is under Earlier versions.")
                      % {"step": step},
                      default=default, hold=False)
