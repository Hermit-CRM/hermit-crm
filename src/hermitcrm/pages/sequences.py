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
from fastapi.responses import HTMLResponse

from .. import enrolments, outreach, seqrun, seqtoday, sequences, suppress  # noqa: F401  (seqtoday registers)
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
