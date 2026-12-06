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

"""A folder without a `mailboxes` list sees what it saw before Settings > Sending >
Mailboxes existed (sequences phase 5, task 5), but for one line in the Sending section
that links to the new page.

The files in tests/fixtures/mailboxes/ were rendered by the code from before the
mailboxes page (commit aa3893f) from the folders `build` makes here. When a later
change to the Sending section or to doctor's sending rows is meant, render them again
(the link is left out) with `.venv/bin/python tests/test_mailboxes_unchanged.py` from
tests/ on the path, and read the diff."""

from __future__ import annotations

import imaplib
import json
import re
import smtplib
import socket
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from outreach_fakes import NOW
from send_fakes import GOOD_PASSWORD, FakeImap, FakeSmtp, make_folder, ready_item

from hermitcrm import doctor, secrets
from hermitcrm.store import load_config
from hermitcrm.web import create_app

FIXTURES = Path(__file__).parent / "fixtures" / "mailboxes"
LINK = ('\n  <p class="meta">Send from more than one mailbox: '
        '<a href="/settings/mailboxes">Mailboxes</a></p>')
CASES = ("off", "on")


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("a test reached for the network")
    monkeypatch.setattr(socket, "create_connection", refuse)
    for module, name in ((smtplib, "SMTP"), (smtplib, "SMTP_SSL"), (imaplib, "IMAP4"),
                         (imaplib, "IMAP4_SSL")):
        monkeypatch.setattr(module, name, refuse)
    for key in list(__import__("os").environ):
        if key.startswith("HERMITCRM_SEND_PASSWORD"):
            monkeypatch.delenv(key)


def build(tmp_path: Path, case: str) -> Path:
    """A demo folder without a list: sending off, or on with its app password in
    .secrets.toml and one ready email."""
    root, store, _ = make_folder(tmp_path, {"send_enabled": case == "on"})
    if case == "on":
        secrets.set("send_password", GOOD_PASSWORD, root)
        ready_item(root, store)
    return root


def _plain(text: str, root: Path) -> str:
    text = text.replace(str(root), "<ROOT>").replace(str(root.parent), "<TMP>")
    return re.sub(r'name="csrf_token" value="[^"]*"', 'name="csrf_token" value="TOKEN"', text)


def send_section(root: Path) -> str:
    app = create_app(root, {**load_config(root), "push_enabled": False}, clock=lambda: NOW)
    app.state.setup_redirected = True
    app.state.schedule_home = root.parent / "home"
    app.state.setup_platform = "linux"
    app.state.setup_runner = lambda args, **kw: subprocess.CompletedProcess(args, 1, "", "")
    page = TestClient(app, follow_redirects=False).get("/settings")
    assert page.status_code == 200
    found = re.search(r'<section class="setup-step" id="send">.*?</section>', page.text, re.S)
    return _plain(found.group(0), root)


def doctor_rows(root: Path, online: bool) -> list[list[str]]:
    """doctor's sending rows (and the reply scan's), offline or online with the fakes."""
    def runner(args, **kw):
        return subprocess.CompletedProcess(list(args), 1 if args[:1] == ["git"] else 0, "", "")
    found = doctor.run_checks(root, platform="linux", runner=runner, now=NOW, env={},
                              which=lambda n: "/usr/bin/" + n, home=root.parent / "home",
                              update_fetcher=lambda: "0.0.1",
                              update_cache=root.parent / "update.json", online=online,
                              send_smtp=FakeSmtp().factory, send_imap=FakeImap().factory)
    wanted = ("send", "smtp", "imap", "sequence replies", "mac sleep", "mailbox", "dns")
    return [[c.name, c.status, _plain(c.detail, root)] for c in found
            if c.name.startswith(wanted)]


def test_without_a_list_the_sending_section_links_to_mailboxes(tmp_path):
    root = build(tmp_path, "on")
    assert LINK in send_section(root)


@pytest.mark.parametrize("case", CASES)
def test_without_a_list_the_sending_section_is_as_before_but_the_link(tmp_path, case):
    now = send_section(build(tmp_path, case))
    before = (FIXTURES / f"settings-send-{case}.html").read_text(encoding="utf-8")
    assert now.count(LINK) == 1
    assert now.replace(LINK, "", 1) == before


@pytest.mark.parametrize("online", [False, True], ids=["offline", "online"])
def test_without_a_list_doctor_is_as_before(tmp_path, online):
    rows = doctor_rows(build(tmp_path, "on"), online)
    name = f"doctor-{'online' if online else 'offline'}.json"
    assert rows == json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    assert not [r for r in rows if r[0].startswith(("mailbox", "dns"))]


def render(out: Path) -> None:
    """Write the fixtures from the code that is imported (see the module text)."""
    import tempfile

    from hermitcrm import web
    web.EXTRA_HOST_NAMES.add("testserver")    # what conftest does for the tests
    out.mkdir(parents=True, exist_ok=True)
    for case in CASES:
        with tempfile.TemporaryDirectory() as tmp:
            text = send_section(build(Path(tmp), case)).replace(LINK, "", 1)
            (out / f"settings-send-{case}.html").write_text(text, encoding="utf-8")
    for online in (False, True):
        with tempfile.TemporaryDirectory() as tmp:
            rows = doctor_rows(build(Path(tmp), "on"), online)
            name = f"doctor-{'online' if online else 'offline'}.json"
            (out / name).write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    render(Path(sys.argv[1]) if len(sys.argv) > 1 else FIXTURES)
