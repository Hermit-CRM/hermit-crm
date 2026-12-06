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


"""Sequences in the app (phase 3): Done, Skip and WhatsApp Sent on a step,
and a read-only `/sequences` page that lists the open enrolments. The full
Sequences page (enrol, review, edit) comes in phase 4; the command line does
the rest until then. Importing this module puts the sequence rows on Today
(seqtoday)."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.datastructures import QueryParams

from .. import enrolments, messaging, outreach, seqrun, seqtoday, sequences, suppress  # noqa: F401  (seqtoday registers)
from ._ctx import ctx

router = APIRouter()

GROUPS = (("due", "Due today"), ("review", "Waiting for your review"),
          ("needs", "Need you (paused)"), ("active", "Running"))


def _flashed(path: str, message: str):
    from ..web import flashed  # web imports this package
    return flashed(path, message)


def _back(back: str) -> str:
    from ..web import safe_back  # web imports this package
    return safe_back(back, "/today")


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

MAX_ENROL = 200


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


async def _act(request: Request, eid: str, back: str, work, done: str):
    c = ctx(request)
    if enrolments.get(c.root, eid) is None:
        raise HTTPException(status_code=404, detail=f"unknown enrolment {eid!r}")
    back = _back(back)
    try:
        await run_in_threadpool(work, c.store)
    except (sequences.SequenceError, outreach.OutreachError, suppress.SuppressError) as exc:
        return _flashed(back, f"Not done: {exc}")
    await run_in_threadpool(lambda: seqrun.run(c.root, store=c.store, only=eid))
    return _flashed(back, done)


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


def _group(e: enrolments.Enrolment) -> str:
    if e.state == "review":
        return "review"
    if e.state == "paused":
        return "needs"
    step = e.current
    return "due" if step is not None and step.state == "due" else "active"


def _row(store, e: enrolments.Enrolment) -> dict:
    company = store.companies.get(e.company)
    contact = company.contacts.get(e.contact) if company is not None else None
    step = e.current
    if e.state == "review":
        todo = f"hermitcrm sequence approve {e.id}"
    elif e.state == "paused":
        todo = f"hermitcrm sequence resume {e.id}"
    else:
        todo = f"hermitcrm sequence show {e.id}"
    return {"e": e, "company": company, "contact": contact, "step": step,
            "of": len(e.steps), "todo": todo}


@router.get("/sequences", response_class=HTMLResponse)
def sequences_page(request: Request):
    c = ctx(request)
    rows: dict[str, list[dict]] = {key: [] for key, _ in GROUPS}
    for e in enrolments.every(c.root):
        if e.state in ("review", "active", "paused"):
            rows[_group(e)].append(_row(c.store, e))
    def when(r: dict) -> date:
        if r["step"] is not None and r["step"].due is not None:
            return r["step"].due
        return r["e"].created.date() if r["e"].created else date.min
    for key in rows:
        rows[key].sort(key=lambda r: (when(r), r["e"].id))
    return c.render(request, "sequences_status.html",
                    {"groups": [(key, title, rows[key]) for key, title in GROUPS],
                     "total": sum(len(v) for v in rows.values())})
