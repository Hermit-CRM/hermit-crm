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

"""Settings > Sending > Mailboxes (sequences design 6.8): the mailboxes list, one row
per mailbox (today's count and cap, the ramp week, paused or not, its password), and
add, edit, pause, resume, test and remove. The writes are setup.save_mailbox,
set_mailbox_paused and remove_mailbox; every POST checks the form token first, and
every save goes through config_saved, which commits config.toml (never a password:
that goes to the OS store or .secrets.toml). A saved password is never shown again.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Form, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse

from .. import mailboxes, secrets, send
from .. import setup as setup_steps
from ..i18n import gettext as _
from ._ctx import ctx

router = APIRouter()
logger = logging.getLogger("hermitcrm.web")

PAGE = "/settings/mailboxes"


def _flashed(message: str):
    from ..web import flashed  # web imports this package
    return flashed(PAGE, message)


def _rows(request: Request, roster, config: dict) -> list[dict]:
    """The table: one row per box that loaded, with why it cannot be removed."""
    c = ctx(request)
    state = request.app.state
    base = send.settings_from_config(config)
    now = c.store.now()
    smap = mailboxes.sent_map(c.store)
    found = mailboxes.health(c.store, roster, base, send.SendState.load(c.root), now, smap)
    rows = []
    for box, row in zip(roster.boxes, found):
        settings = mailboxes.settings_for(base, box)
        row.update(box=box, stored=send.password_stored(
            settings, c.root, runner=state.setup_runner, platform=state.setup_platform),
            remove=mailboxes.removal_problem(c.store, roster, box.id, smap, now,
                                             row["last_sent"], base=base))
        rows.append(row)
    return rows


def page(request: Request, status_code: int = 200, **extra):
    c = ctx(request)
    state = request.app.state
    config = c.config
    roster = mailboxes.load(config)
    editing = extra.pop("editing", None)
    if editing is None:
        editing = request.query_params.get("edit", "")
        editing = editing if editing in roster.ids else ""
    try:
        rows = [] if roster.implicit else _rows(request, roster, config)
    except Exception as exc:   # a damaged record must not take the page down
        logger.exception("mailboxes status failed")
        rows, extra["status_error"] = [], f"{type(exc).__name__}: {exc}"
    form = extra.pop("form", None) or setup_steps.mailbox_form_values(config, editing)
    stored = next((r["stored"] for r in rows if r["id"] == editing), False)
    found = state.find_os_store()
    context = {
        "roster": roster, "rows": rows, "problems": list(roster.problems),
        "form": form, "editing": editing, "edit_stored": stored,
        "form_errors": {}, "os_store": found,
        "os_store_label": secrets.STORE_LABELS.get(found or "", ""),
        "base": send.settings_from_config(config),
    }
    context.update(extra)
    return c.render(request, "mailboxes.html", context, status_code=status_code)


@router.get(PAGE, response_class=HTMLResponse)
def mailboxes_page(request: Request):
    return page(request)


@router.post(PAGE + "/save")
def mailbox_save(request: Request, csrf_token: str = Form(""), editing: str = Form(""),
                 id: str = Form(""), from_addr: str = Form(""), name: str = Form(""),
                 smtp_user: str = Form(""), smtp_host: str = Form(""),
                 smtp_port: str = Form(""), imap_host: str = Form(""), pool: str = Form(""),
                 daily_cap: str = Form(""), ramp: str = Form(""), heir: str = Form(""),
                 password: str = Form(""), keychain: str = Form("")):
    c = ctx(request)
    c.check_csrf(csrf_token)
    state = request.app.state
    form = {"id": id, "from_addr": from_addr, "name": name, "smtp_user": smtp_user,
            "smtp_host": smtp_host, "smtp_port": smtp_port, "imap_host": imap_host,
            "pool": pool, "daily_cap": daily_cap, "ramp": ramp, "heir": bool(heir)}
    result = setup_steps.save_mailbox(c.root, form, password, use_keychain=bool(keychain),
                                      editing=editing.strip(), runner=state.setup_runner,
                                      platform=state.setup_platform, store=c.store)
    if not result.ok:
        # What was typed comes back, never the password.
        return page(request, status_code=400, form={**form, "id": editing or id},
                    editing=editing.strip(), form_errors=result.errors)
    state.config_saved()
    return _flashed(result.text())


@router.post(PAGE + "/{box_id}/pause")
def mailbox_pause(request: Request, box_id: str, csrf_token: str = Form("")):
    c = ctx(request)
    c.check_csrf(csrf_token)
    result = setup_steps.set_mailbox_paused(c.root, box_id, True)
    if result.ok:
        request.app.state.config_saved()
    return _flashed(result.text())


@router.post(PAGE + "/{box_id}/resume")
def mailbox_resume(request: Request, box_id: str, csrf_token: str = Form("")):
    c = ctx(request)
    c.check_csrf(csrf_token)
    result = setup_steps.set_mailbox_paused(c.root, box_id, False)
    if result.ok:
        request.app.state.config_saved()
    return _flashed(result.text())


@router.post(PAGE + "/{box_id}/test")
async def mailbox_test(request: Request, box_id: str, csrf_token: str = Form("")):
    """Log in and send one line to myself from this mailbox: the server's exact reply
    on failure; a pass ends the mailbox's login pause."""
    c = ctx(request)
    c.check_csrf(csrf_token)
    state = request.app.state
    if box_id not in mailboxes.load(c.config).ids:
        return _flashed(_("There is no mailbox %(box_id)s.") % {"box_id": box_id})
    result = await run_in_threadpool(
        lambda: send.send_test(c.root, dict(c.config), smtp_factory=state.send_smtp,
                               imap_factory=state.send_imap, box_id=box_id))
    return _flashed(result.text())


@router.post(PAGE + "/{box_id}/remove")
def mailbox_remove(request: Request, box_id: str, csrf_token: str = Form("")):
    c = ctx(request)
    c.check_csrf(csrf_token)
    result = setup_steps.remove_mailbox(c.root, box_id, store=c.store, now=c.store.now())
    if result.ok:
        request.app.state.config_saved()
    return _flashed(result.text())
