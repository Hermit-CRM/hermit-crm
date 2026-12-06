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

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.datastructures import QueryParams

from .. import enrolments, messaging, outreach, seqrun, seqtoday, sequences, suppress  # noqa: F401  (seqtoday registers)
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
        cslug, _, pslug = ref.partition("/")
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
        return None, f"The AI CLI is not available: {enricher.unavailable_reason()}"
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
        seqrun.PREPARE_KIND, f"Prepare {n} enrolment{'s' if n != 1 else ''}",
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

    def work():
        plan = seqrun.preview(c.store, sequence, refs, anyway=anyway, config=c.config)
        return plan, (seqrun.enrol(c.store, plan) if plan.rows else [])

    try:
        plan, made = await run_in_threadpool(work)
    except (sequences.SequenceError, outreach.OutreachError) as exc:
        return _flashed(again, f"Not enrolled: {exc}")
    if not made:
        names = _names(c.store, [r.record for r in plan.left_out])
        why = "; ".join(f"{names[r.record][0]}: {r.reason}" for r in plan.left_out[:5])
        return _flashed(again, f"Nobody enrolled. {why}".rstrip())
    done = f"Enrolled {len(made)}"
    left = f" ({len(plan.left_out)} left out)" if plan.left_out else ""
    preparing = [e.id for e in made if e.state == "preparing"]
    if not preparing:
        return _flashed("/sequences?tab=review", f"{done}{left}: they wait in Review.")
    job, problem = _start_prepare(request, preparing, made[0].batch)
    if job is None:
        return _flashed("/sequences?tab=review",
                        f"{done}{left}. {len(preparing)} wait to be prepared: {problem}. "
                        "Prepare them again here when the AI is available.")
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
        return _flashed(back, f"Not done: {eid} is {e.state}; only an enrolment that is "
                              "preparing can be prepared")
    running = preparing_job(request, eid)
    if running is not None:
        return _goto(f"/jobs/{running.id}")
    job, problem = _start_prepare(request, [eid], e.batch)
    if job is None:
        return _flashed(back, f"Not done: {problem}")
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
        return _flashed(back, f"Not done: {exc}")
    await run_in_threadpool(lambda: seqrun.run(c.root, store=c.store, only=eid))
    return _flashed(back, done(result) if callable(done) else done)


@router.post("/sequences/{eid}/done")
async def step_done(request: Request, eid: str, csrf_token: str = Form(""),
                    step: str = Form(""), note: str = Form(""), back: str = Form("")):
    ctx(request).check_csrf(csrf_token)
    n = _step(step)
    return await _act(request, eid, back,
                      lambda store: seqrun.step_done(store, eid, step=n, note=note),
                      f"Step {n} done.")


@router.post("/sequences/{eid}/skip")
async def step_skip(request: Request, eid: str, csrf_token: str = Form(""),
                    step: str = Form(""), note: str = Form(""), back: str = Form("")):
    ctx(request).check_csrf(csrf_token)
    n = _step(step)
    return await _act(request, eid, back,
                      lambda store: seqrun.skip_step(store, eid, n, note),
                      f"Step {n} skipped.")


@router.post("/sequences/{eid}/whatsapp-sent")
async def whatsapp_sent(request: Request, eid: str, csrf_token: str = Form(""),
                        step: str = Form(""), back: str = Form("")):
    ctx(request).check_csrf(csrf_token)
    n = _step(step)
    return await _act(request, eid, back,
                      lambda store: seqrun.whatsapp_sent(store, eid, n),
                      "Logged: the WhatsApp message is on their page exactly as approved.")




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
        return {"state": "running", "job": job, "text": "being prepared"}
    if e.stop_note:
        return {"state": "failed", "job": None, "text": e.stop_note}
    return {"state": "idle", "job": None,
            "text": "not prepared (interrupted, or the AI was not available)"}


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
    steps = []
    for s in e.steps:
        item = items.get(s.n)
        editable = (item is not None and e.state in ("review", "active", "paused")
                    and not s.is_closed and item.state in seqrun.UNSENT and not item.message_id)
        steps.append({"run": s, "item": item, "date": dates.get(s.n), "editable": editable,
                      "problems": problems.get(item.id, []) if item is not None else [],
                      "ai": bool(item is not None and item.ai_body),
                      "flags": list(item.flags) if item is not None else []})
    blocked = no_text or ("fix the problems first" if problems else "")
    try:
        move = _move(c, e, items)
    except Exception as exc:          # a broken list or file: the card stays up
        move = {"boxes": [], "checked": False, "wait": f"the mailboxes cannot be read ({exc})"}
    return {
        "e": e, "company": company, "contact": contact, "steps": steps,
        "problems": problems, "blocked": blocked,
        # the code of exactly the texts this card shows, not of a second read
        "code": seqrun.shown_code(c.store, list(items.values())) if e.state == "review" else "",
        "findings": _findings(items.values()),
        "preparing": _preparing_state(request, e) if e.state == "preparing" else None,
        "changed": [{"item": i, "address": _channel_address(c.store, i)} for i in changed],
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
            "blocked": f"a file of it cannot be read ({exc}); fix the file", "code": "",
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
    library = sequences.load(c.root, c.config)
    counts = {"due": len(due), "review": len(review) + len(preparing), "active": len(active),
              "needs": len(needs), "finished": len(finished),
              "library": len(library.sequences)}
    tab = tab if tab in dict(TABS) else ("review" if counts["review"] else "due")
    n = _page_number(page)
    out: dict = {"tab": tab, "tabs": [(k, label, counts[k]) for k, label in TABS],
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
        eid, _, code = value.partition(":")
        if eid:
            wanted[eid] = code
    try:
        done, not_done = await run_in_threadpool(seqrun.approve_ready, c.store, wanted)
    except ACTION_ERRORS as exc:
        return _flashed("/sequences?tab=review", f"Not done: {exc}")
    text = f"Approved {len(done)}."
    if not_done:
        text += " Not approved: " + "; ".join(not_done[:5])
        text += f" (and {len(not_done) - 5} more)" if len(not_done) > 5 else ""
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
        return _flashed("/sequences?tab=active", f"Not done: {exc}")
    for eid in ids:
        await run_in_threadpool(lambda e=eid: seqrun.run(c.root, store=c.store, only=e))
    return _flashed("/sequences?tab=active", done.format(n=len(ids)))


@router.post("/sequences/pause-all")
async def pause_all(request: Request, csrf_token: str = Form("")):
    return await _all(request, csrf_token, lambda store: seqrun.pause_all(store),
                      "Paused {n}. Resume all picks them up again.")


@router.post("/sequences/resume-all")
async def resume_all(request: Request, csrf_token: str = Form("")):
    return await _all(request, csrf_token, lambda store: seqrun.resume_all(store),
                      "Resumed {n}.")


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
    _, saved = result
    text = "Approved: the first step goes out when it is due."
    if saved:
        text += f" Your change to step {', '.join(str(n) for n in saved)} was saved first."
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
                      "Approved again.", default="/sequences?tab=needs")


@router.post("/sequences/{eid}/decline")
async def decline(request: Request, eid: str, csrf_token: str = Form(""),
                  reason: str = Form(""), note: str = Form(""), back: str = Form("")):
    ctx(request).check_csrf(csrf_token)
    return await _act(request, eid, back,
                      lambda store: seqrun.decline(store, eid, reason, note),
                      "Declined: nothing of it is sent.", default="/sequences?tab=review")


@router.post("/sequences/{eid}/pause")
async def pause(request: Request, eid: str, csrf_token: str = Form(""),
                note: str = Form(""), back: str = Form("")):
    ctx(request).check_csrf(csrf_token)
    return await _act(request, eid, back,
                      lambda store: seqrun.pause(store, eid, note or "paused by you"),
                      "Paused.", default=_here(request, eid))


@router.post("/sequences/{eid}/resume")
async def resume(request: Request, eid: str, csrf_token: str = Form(""),
                 back: str = Form("")):
    ctx(request).check_csrf(csrf_token)
    return await _act(request, eid, back, lambda store: seqrun.resume(store, eid),
                      "Resumed.", default=_here(request, eid))


@router.post("/sequences/{eid}/stop")
async def stop(request: Request, eid: str, csrf_token: str = Form(""),
               note: str = Form(""), back: str = Form("")):
    ctx(request).check_csrf(csrf_token)
    return await _act(request, eid, back,
                      lambda store: seqrun.stop(store, eid, "manual", note),
                      "Stopped: nothing more of it is sent.", default=_here(request, eid))


@router.post("/sequences/{eid}/move")
async def move(request: Request, eid: str, csrf_token: str = Form(""),
               mailbox: str = Form(""), checked: str = Form(""), shown: str = Form(""),
               back: str = Form("")):
    ctx(request).check_csrf(csrf_token)
    lines: list[str] = []

    def done(_) -> str:
        return " ".join(line[:1].upper() + line[1:] + "." for line in lines)

    # `shown`: the tries_code of the open tries the card showed; a try that appeared
    # after it was shown is not covered by "I checked".
    return await _act(request, eid, back,
                      lambda store: seqrun.move_mailbox(store, eid, mailbox,
                                                        checked=bool(checked), shown=shown,
                                                        report=lines),
                      done, default="/sequences?tab=needs", hold=False)


def _edited(result) -> str:
    _, rewritten = result
    text = "Saved."
    if rewritten:
        steps = ", ".join(str(n) for n in rewritten)
        text += f" The subject of step{'s' if len(rewritten) != 1 else ''} {steps} follows it."
    return text


def _saved(result) -> str:
    saved, followed = result
    if not saved:
        return "Nothing changed."
    text = f"Saved step {', '.join(str(n) for n in saved)}."
    if followed:
        text += (f" The subject of step{'s' if len(followed) != 1 else ''} "
                 f"{', '.join(str(n) for n in followed)} follows it.")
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
        return _flashed(_back(back, default), f"Not done: step {step} has no text to edit")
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
        return _flashed(_back(back, default), f"Not done: {problem}")
    drafter = tools[1]
    return await _act(request, eid, back,
                      lambda store: seqrun.regenerate(store, eid, step, drafter, note),
                      f"Step {step} regenerated: the old text is under Earlier versions.",
                      default=default, hold=False)
