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

"""Task 5 of sequences phase 5 (spec 6.8): Settings > Sending > Mailboxes. Add, edit,
pause, resume, test and remove a mailbox with its app password; the Sending form
with a list. The Keychain is a fake runner; SMTP and IMAP are the in-memory fakes;
no password is ever real."""

from __future__ import annotations

import html
import imaplib
import re
import shlex
import smtplib
import socket
import subprocess
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from outreach_fakes import NOW, git
from send_fakes import FakeImap, FakeSmtp, make_folder, ready_item
from starlette.datastructures import URL, QueryParams

from hermitcrm import enrolments, mailboxes, outreach, secrets
from hermitcrm import setup as st
from hermitcrm.enrolments import Enrolment
from hermitcrm.store import load_config
from hermitcrm.web import create_app

ADDRESSES = ["sam@example.com", "sam@mail.example.com", "kim@example.com", "lee@example.com"]
PASSWORD = "abcd efgh ijkl mnop"
OTHER_PASSWORD = "qrst uvwx yzab cdef"
FIRST_LINE = ('mailboxes = [{id = "a", from = "kim@example.com", smtp_user = "kim@example.com", '
              'smtp_host = "smtp.gmail.com", imap_host = "imap.gmail.com", heir = true}]')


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


class FakeKeychain:
    """subprocess.run for `security`: saves what `security -i` is given on stdin and
    answers `find-generic-password` from it. Never the real Keychain."""

    def __init__(self):
        self.saved: dict[tuple[str, str], str] = {}
        self.calls: list = []

    def __call__(self, args, **kw):
        args = list(args)
        self.calls.append(args)
        if args[:2] == ["security", "-i"]:
            words = shlex.split(kw["input"])
            svc, acct = words[words.index("-s") + 1], words[words.index("-a") + 1]
            self.saved[(svc, acct)] = bytes.fromhex(words[words.index("-X") + 1]).decode()
            return subprocess.CompletedProcess(args, 0, "", "")
        if args[:2] == ["security", "find-generic-password"]:
            value = self.saved.get((args[args.index("-s") + 1], args[args.index("-a") + 1]))
            return subprocess.CompletedProcess(args, 0 if value else 44, value or "", "")
        return subprocess.CompletedProcess(args, 0, "", "")


def commit(root, message="setup"):
    git(root, "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", message)


@pytest.fixture
def folder(tmp_path):
    root, store, _ = make_folder(tmp_path, {"my_addresses": ADDRESSES})
    commit(root)
    return root, store


def seams(keychain=None):
    return {"runner": keychain or FakeKeychain(), "platform": "darwin", "env": {}}


def save(root, form, password="", keychain=False, editing="", kc=None, **kw):
    return st.save_mailbox(root, form, password, use_keychain=keychain, editing=editing,
                           **seams(kc), **kw)


def box_form(id, frm, **kw):
    return {"id": id, "from_addr": frm, "smtp_host": "smtp.gmail.com",
            "imap_host": "imap.gmail.com", **kw}


def line(root, key="mailboxes"):
    text = (root / "config.toml").read_text(encoding="utf-8")
    return next(l for l in text.splitlines() if l.startswith(f"{key} ="))


def two_boxes(root):
    assert save(root, box_form("a", "kim@example.com")).ok
    assert save(root, box_form("b", "lee@example.com")).ok


# ------------------------------------------------------------------ save


def test_the_first_box_is_the_heir_and_its_password_goes_to_the_keychain(folder):
    root, store = folder
    kc = FakeKeychain()
    result = save(root, box_form("a", "Kim@Example.COM"), PASSWORD, keychain=True, kc=kc)
    assert result.ok, result.errors
    assert line(root) == FIRST_LINE
    assert "kim@example.com" in load_config(root)["my_addresses"]
    assert kc.saved == {("hermitcrm-send", "kim@example.com"): PASSWORD}
    assert "abcd" not in (root / "config.toml").read_text(encoding="utf-8")
    assert not secrets.get("send_password_a", root, {}, env={})
    assert "Keychain" in result.text() and "kim@example.com" in result.text()
    # The first box is a different account from send_from: the person is told.
    assert "sam@mail.example.com" in " ".join(result.warnings)
    roster = mailboxes.load(load_config(root))
    assert roster.problems == () and roster.heir == "a"


def test_a_second_box_writes_only_what_is_not_a_default(folder):
    root, store = folder
    assert save(root, box_form("a", "kim@example.com")).ok
    result = save(root, box_form("b", "lee@example.com", name="Lee Example", pool="warm",
                                 daily_cap="35", ramp="5, 10", smtp_port="587"), OTHER_PASSWORD)
    assert result.ok, result.errors
    assert line(root) == FIRST_LINE[:-1] + (
        ', {id = "b", from = "lee@example.com", name = "Lee Example", smtp_user = '
        '"lee@example.com", smtp_host = "smtp.gmail.com", imap_host = "imap.gmail.com", '
        'pool = "warm", daily_cap = 35, ramp = [5, 10]}]')
    assert secrets.get("send_password_b", root, {}, env={}) == OTHER_PASSWORD
    assert "qrst" not in (root / "config.toml").read_text(encoding="utf-8")


def test_the_first_box_takes_the_send_settings_when_the_form_leaves_them_empty(folder):
    root, store = folder
    st.set_config_values(root / "config.toml", {"send_smtp_host": "smtp.example.org",
                                                "send_imap_host": "imap.example.org"})
    assert save(root, {"id": "a", "from_addr": "sam@mail.example.com"}).ok
    box = mailboxes.load(load_config(root)).get("a")
    assert (box.smtp_host, box.imap_host, box.heir) == ("smtp.example.org", "imap.example.org",
                                                        True)
    assert 'smtp_host = "smtp.example.org"' in line(root)


@pytest.mark.parametrize("form, field", [
    (box_form("a", "lee@example.com"), "id"),                       # the id is taken
    (box_form("b", "kim@example.com"), "from_addr"),                # the address is taken
    (box_form("b", "lee@example.com", smtp_user="KIM@example.com"), "smtp_user"),
    (box_form("default", "lee@example.com"), "id"),
    (box_form("B", "lee@example.com"), "id"),
    (box_form("1b", "lee@example.com"), "id"),
    (box_form("b", "not an address"), "from_addr"),
    (box_form("b", "lee@example.com", daily_cap="lots"), "daily_cap"),
    (box_form("b", "lee@example.com", ramp="1, x"), "ramp"),
    (box_form("b", "lee@example.com", smtp_port="70000"), "smtp_port"),
])
def test_a_wrong_box_is_refused_and_nothing_is_written(folder, form, field):
    root, store = folder
    assert save(root, box_form("a", "kim@example.com")).ok
    before = (root / "config.toml").read_text(encoding="utf-8")
    result = save(root, form, PASSWORD)
    assert not result.ok and field in result.errors, result.errors
    assert (root / "config.toml").read_text(encoding="utf-8") == before
    assert not secrets.get("send_password_b", root, {}, env={})


def test_an_edit_keeps_the_identity_and_the_password(folder):
    root, store = folder
    two_boxes(root)
    secrets.set("send_password_b", OTHER_PASSWORD, root)
    result = save(root, box_form("ignored", "lee@example.com", daily_cap="20"), editing="b")
    assert result.ok, result.errors
    assert ('{id = "b", from = "lee@example.com", smtp_user = "lee@example.com", '
            'smtp_host = "smtp.gmail.com", imap_host = "imap.gmail.com", daily_cap = 20}') \
        in line(root)
    assert secrets.get("send_password_b", root, {}, env={}) == OTHER_PASSWORD
    assert not save(root, box_form("c", "lee@example.com"), editing="c").ok   # no such box


def queue_for(root, box, item_id="q-1"):
    return ready_item(root, None, item_id=item_id, state="queued", mailbox=box,
                      send_at=NOW + timedelta(hours=1), queued=NOW)


def test_an_identity_change_with_open_work_is_refused(folder):
    root, store = folder
    two_boxes(root)
    secrets.set("send_password_b", OTHER_PASSWORD, root)
    queue_for(root, "b")
    before = (root / "config.toml").read_text(encoding="utf-8")
    result = save(root, box_form("b", "lee@example.com", smtp_user="kim@mail.example.com"),
                  editing="b", store=store)
    assert not result.ok and "q-1" in result.text() and "Move" in result.text()
    assert (root / "config.toml").read_text(encoding="utf-8") == before
    assert secrets.get("send_password_b", root, {}, env={}) == OTHER_PASSWORD


def test_an_identity_change_without_open_work_drops_the_old_password(folder):
    root, store = folder
    two_boxes(root)
    secrets.set("send_password_b", OTHER_PASSWORD, root)
    result = save(root, box_form("b", "lee@example.com", smtp_host="smtp.example.org"),
                  editing="b", store=store)
    assert result.ok, result.errors
    assert not secrets.get("send_password_b", root, {}, env={})
    assert "save the app password" in result.text()
    # A non-identity change (the cap) keeps it.
    secrets.set("send_password_b", OTHER_PASSWORD, root)
    assert save(root, box_form("b", "lee@example.com", smtp_host="smtp.example.org",
                               daily_cap="12"), editing="b", store=store).ok
    assert secrets.get("send_password_b", root, {}, env={}) == OTHER_PASSWORD


def enrol(root, state, mailbox="", company="lindenhof-data", contact="mara-keller"):
    e = Enrolment(id=enrolments.new_id(root, NOW, "trial", company, contact), state=state,
                  sequence="trial", company=company, contact=contact, mailbox=mailbox,
                  created=NOW, approved=NOW if state in ("active", "paused") else None)
    enrolments.write(root, e)
    return e


def test_the_heir_moves_only_when_no_mail_names_no_mailbox(folder):
    root, store = folder
    two_boxes(root)
    enrol(root, "review")                         # gets its box at approval: does not count
    item = ready_item(root, None, item_id="r-1")   # approved, names no mailbox: the heir's
    result = save(root, box_form("b", "lee@example.com", heir="1"), editing="b", store=store)
    assert not result.ok and "heir" in result.errors and "r-1" in result.text()
    assert mailboxes.load(load_config(root)).heir == "a"
    item.mailbox = "a"
    outreach.write_item(root, item)
    active = enrol(root, "active", company="bluefin-analytics", contact="joris-veldkamp")
    result = save(root, box_form("b", "lee@example.com", heir="1"), editing="b", store=store)
    assert not result.ok and active.id in result.text()
    active.mailbox = "a"
    enrolments.write(root, active)
    result = save(root, box_form("b", "lee@example.com", heir="1"), editing="b", store=store)
    assert result.ok, result.errors
    roster = mailboxes.load(load_config(root))
    assert roster.heir == "b" and not roster.get("a").heir


def test_the_heir_move_with_an_open_try_says_the_mail_waits_on_it(folder):
    root, store = folder
    two_boxes(root)
    ready_item(root, None, item_id="t-1", message_id="<t-1@mail.example.com>")
    result = save(root, box_form("b", "lee@example.com", heir="1"), editing="b", store=store)
    text = result.text()
    assert not result.ok and "t-1" in text and "has a try to send it open" in text
    # The send job never pins mail with a try open: no "try again after its next run".
    assert "next run" not in text
    assert "checked in the Sent folder" in text and "Move" in text
    assert mailboxes.load(load_config(root)).heir == "a"


def test_a_new_id_already_named_by_earlier_mail_is_warned_about(folder):
    root, store = folder
    assert save(root, box_form("a", "kim@example.com")).ok
    queue_for(root, "b")
    result = save(root, box_form("b", "lee@example.com"), store=store)
    assert result.ok and "mailbox b" in " ".join(result.warnings)


def test_pause_and_resume_write_the_flag(folder):
    root, store = folder
    two_boxes(root)
    assert st.set_mailbox_paused(root, "b", True).ok
    assert '{id = "b", from = "lee@example.com", smtp_user = "lee@example.com", smtp_host = ' \
           '"smtp.gmail.com", imap_host = "imap.gmail.com", paused = true}' in line(root)
    assert mailboxes.load(load_config(root)).get("b").paused
    assert st.set_mailbox_paused(root, "b", False).ok
    assert "paused" not in line(root)
    assert not st.set_mailbox_paused(root, "zz", True).ok


# ------------------------------------------------------------------ remove


def test_remove_refuses_the_heir_open_work_and_a_recent_sender(folder):
    root, store = folder
    two_boxes(root)
    result = st.remove_mailbox(root, "a", store=store, now=NOW)
    assert not result.ok and "heir" in result.text()
    queue_for(root, "b")
    result = st.remove_mailbox(root, "b", store=store, now=NOW)
    assert not result.ok and "q-1" in result.text()
    sent = outreach.get_item(root, "q-1")
    it = store.create_interaction("lindenhof-data", "email", "out", "Hello", contact="mara-keller",
                                  date=NOW - timedelta(days=29), source="outreach", body="Hi\n")
    sent.state, sent.sent, sent.sent_with = "sent", NOW - timedelta(days=29), it.id
    outreach.write_item(root, sent)
    store.load()
    result = st.remove_mailbox(root, "b", store=store, now=NOW)
    assert not result.ok and "Pause" in result.text()
    assert "b" in mailboxes.load(load_config(root)).ids
    result = st.remove_mailbox(root, "b", store=store, now=NOW + timedelta(days=2))
    assert result.ok, result.errors


@pytest.mark.parametrize("state, tried", [("planned", False), ("ready", False),
                                          ("failed", False), ("ready", True)])
def test_remove_refuses_while_unsent_mail_goes_from_it(folder, state, tried):
    root, store = folder
    two_boxes(root)
    extra = {"message_id": "<u-1@example.com>"} if tried else {}
    item = ready_item(root, None, item_id="u-1", state=state, mailbox="b", **extra)
    result = st.remove_mailbox(root, "b", store=store, now=NOW)
    text = result.text()
    assert not result.ok and "1 email not sent yet" in text and "u-1" in text
    # mail of no enrolment cannot be moved: it is sent or skipped
    assert text.endswith("Wait until the mail is sent, or skip it.") and "Move" not in text
    assert "b" in mailboxes.load(load_config(root)).ids
    item.state = "skipped"
    outreach.write_item(root, item)
    assert st.remove_mailbox(root, "b", store=store, now=NOW).ok


def test_the_last_box_is_not_removed_while_mail_would_be_held(folder):
    root, store = folder
    assert save(root, box_form("a", "kim@example.com")).ok
    ready_item(root, None, item_id="p-1", mailbox="a")      # held "gone" without the list
    ready_item(root, None, item_id="p-2")                  # names none: the heir's
    result = st.remove_mailbox(root, "a", store=store, now=NOW)
    assert not result.ok and "2 emails not sent yet" in result.text()
    assert "mailboxes" in load_config(root)


def test_the_remove_advice_fits_the_case(folder):
    root, store = folder
    two_boxes(root)
    e = Enrolment(id=enrolments.new_id(root, NOW, "trial", "lindenhof-data", "mara-keller"),
                  state="active", sequence="trial", company="lindenhof-data",
                  contact="mara-keller", mailbox="b", created=NOW, approved=NOW)
    enrolments.write(root, e)
    ready_item(root, None, item_id="e-1", state="planned", mailbox="b", enrolment=e.id, step=1)
    # an enrolment and its own mail: Move takes both
    text = st.remove_mailbox(root, "b", store=store, now=NOW).text()
    assert "enrolment " + e.id in text and "1 email not sent yet" in text
    assert text.endswith("Move the enrolments to another mailbox."), text
    # and a mail of no enrolment besides: that one waits or is skipped
    ready_item(root, None, item_id="u-1", mailbox="b")
    text = st.remove_mailbox(root, "b", store=store, now=NOW).text()
    assert text.endswith("Move the enrolments to another mailbox; wait until the mail is "
                         "sent, or skip it."), text
    # no other mailbox in its pool: nowhere to move to yet
    assert st.save_mailbox(root, {**box_form("b", "lee@example.com"), "pool": "solo"}, "",
                           editing="b", store=store, **seams()).ok
    loose = outreach.get_item(root, "u-1")
    loose.state = "skipped"
    outreach.write_item(root, loose)
    text = st.remove_mailbox(root, "b", store=store, now=NOW).text()
    assert text.endswith("Add the mailbox that takes over to pool 'solo' first and Move the "
                         "enrolments to it, or stop them."), text


def test_the_last_box_with_an_enrolment_has_nowhere_to_move_it(folder):
    root, store = folder
    assert save(root, box_form("a", "kim@example.com")).ok
    e = Enrolment(id=enrolments.new_id(root, NOW, "trial", "lindenhof-data", "mara-keller"),
                  state="active", sequence="trial", company="lindenhof-data",
                  contact="mara-keller", mailbox="a", created=NOW, approved=NOW)
    enrolments.write(root, e)
    text = st.remove_mailbox(root, "a", store=store, now=NOW).text()
    assert text.endswith("Add the mailbox that takes over first and Move the enrolments to "
                         "it, or stop them."), text
    assert "mailboxes" in load_config(root)


def sent_from(root, store, box, when, item_id="s-1"):
    it = store.create_interaction("lindenhof-data", "email", "out", "Hello", contact="mara-keller",
                                  date=when, source="outreach", body="Hi\n")
    outreach.write_item(root, outreach.Item(
        id=item_id, state="sent", channel="email", company="lindenhof-data",
        contact="mara-keller", subject="Hello", body="Hi\n", mailbox=box, sent=when,
        sent_with=it.id, created=when))
    store.load()


def test_the_last_box_on_the_send_account_goes_despite_a_recent_send(folder):
    root, store = folder
    # The Sending settings' own account: removing it sends from that same mailbox again.
    assert save(root, box_form("a", "sam@mail.example.com")).ok
    sent_from(root, store, "a", NOW - timedelta(days=1))
    ready_item(root, None, item_id="w-1", mailbox="a")
    result = st.remove_mailbox(root, "a", store=store, now=NOW)
    assert not result.ok and "not sent yet" in result.text()    # other refusals still apply
    item = outreach.get_item(root, "w-1")
    item.state = "skipped"
    outreach.write_item(root, item)
    result = st.remove_mailbox(root, "a", store=store, now=NOW)
    assert result.ok, result.errors
    assert "mailboxes" not in load_config(root)


def test_the_last_box_on_another_account_keeps_the_thirty_days(folder):
    root, store = folder
    assert save(root, box_form("a", "kim@example.com")).ok
    sent_from(root, store, "a", NOW - timedelta(days=1))
    result = st.remove_mailbox(root, "a", store=store, now=NOW)
    assert not result.ok and "Pause it instead" in result.text()


def test_remove_drops_the_box_and_its_password(folder):
    root, store = folder
    two_boxes(root)
    secrets.set("send_password_b", OTHER_PASSWORD, root)
    result = st.remove_mailbox(root, "b", store=store, now=NOW)
    assert result.ok, result.errors
    assert line(root) == FIRST_LINE
    assert not secrets.get("send_password_b", root, {}, env={})
    # The last box goes with the key: sending is back on the Sending settings.
    result = st.remove_mailbox(root, "a", store=store, now=NOW)
    assert result.ok, result.errors
    assert "mailboxes" not in load_config(root)
    assert not st.remove_mailbox(root, "a", store=store, now=NOW).ok


# ------------------------------------------------------------------ the page


@pytest.fixture
def env(folder, tmp_path):
    root, store = folder
    smtp, imap, kc = FakeSmtp(), FakeImap(), FakeKeychain()
    app = create_app(root, {**load_config(root), "push_enabled": False}, clock=lambda: NOW)
    app.state.setup_redirected = True
    app.state.send_smtp = smtp.factory
    app.state.send_imap = imap.factory
    app.state.schedule_home = tmp_path / "home"
    app.state.setup_platform = "darwin"
    app.state.setup_runner = kc
    client = TestClient(app, follow_redirects=False)
    return root, store, client, smtp, kc


def post(client, path, **data):
    return client.post(path, data={"csrf_token": client.app.state.csrf_token, **data})


def flash(response) -> str:
    return QueryParams(URL(response.headers["location"]).query).get("flash", "")


def text_of(page: str) -> str:
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page)))


ROUTES = ("/settings/mailboxes/save", "/settings/mailboxes/a/pause",
          "/settings/mailboxes/a/resume", "/settings/mailboxes/a/test",
          "/settings/mailboxes/a/remove")


def test_every_post_wants_the_form_token(env):
    root, store, client, smtp, kc = env
    before = (root / "config.toml").read_text(encoding="utf-8")
    for path in ROUTES:
        assert client.post(path, data={**box_form("a", "kim@example.com"),
                                       "password": PASSWORD}).status_code == 403, path
    assert (root / "config.toml").read_text(encoding="utf-8") == before
    assert not kc.saved and not smtp.sent


def test_without_a_list_the_page_offers_the_first_box_from_the_send_settings(env):
    root, store, client, smtp, kc = env
    page = client.get("/settings/mailboxes")
    assert page.status_code == 200
    body = text_of(page.text)
    assert 'name="from_addr" value="sam@mail.example.com"' in page.text
    assert "heir" in body and 'name="csrf_token"' in page.text
    assert 'action="/settings/mailboxes/save"' in page.text


def test_add_a_box_on_the_page(env):
    root, store, client, smtp, kc = env
    resp = post(client, "/settings/mailboxes/save", **box_form("a", "kim@example.com"),
                password=PASSWORD, keychain="1")
    assert resp.status_code == 303 and "Mailbox a saved" in flash(resp)
    assert line(root) == FIRST_LINE
    assert git(root, "log", "--format=%s", "-1").startswith("settings:")
    assert PASSWORD not in git(root, "log", "-p", "-1")
    assert kc.saved[("hermitcrm-send", "kim@example.com")] == PASSWORD
    page = client.get("/settings/mailboxes?edit=a")
    assert PASSWORD not in page.text and "abcd" not in page.text
    assert 'class="table-scroll"' in page.text and "kim@example.com" in page.text
    assert "stored; leave empty to keep it" in page.text
    # The Sending section of Settings now says the account is per mailbox.
    settings = client.get("/settings").text
    assert 'href="/settings/mailboxes"' in settings
    sending = settings[settings.index('id="send"'):settings.index('id="calendar"')]
    assert 'name="from_addr"' not in sending and "per mailbox" in text_of(sending)


def test_a_refused_box_shows_the_form_again_without_the_password(env):
    root, store, client, smtp, kc = env
    resp = post(client, "/settings/mailboxes/save", **box_form("Bad Id", "kim@example.com"),
                password=PASSWORD)
    assert resp.status_code == 400
    assert 'value="kim@example.com"' in resp.text and PASSWORD not in resp.text
    assert "mailboxes" not in load_config(root)


def test_pause_resume_test_and_remove_on_the_page(env):
    root, store, client, smtp, kc = env
    two_boxes(root)
    commit(root, "boxes")
    secrets.set("send_password_b", OTHER_PASSWORD, root)
    resp = post(client, "/settings/mailboxes/b/pause")
    assert "Mailbox b is paused" in flash(resp)
    assert mailboxes.load(load_config(root)).get("b").paused
    page = text_of(client.get("/settings/mailboxes").text)
    assert "paused in config.toml" in page
    resp = post(client, "/settings/mailboxes/b/resume")
    assert "Mailbox b can send again" in flash(resp)
    assert not mailboxes.load(load_config(root)).get("b").paused
    resp = post(client, "/settings/mailboxes/b/test")
    assert flash(resp).startswith("Mailbox b (lee@example.com): Test mail sent")
    assert smtp.logins[-1][2] == "lee@example.com"
    resp = post(client, "/settings/mailboxes/a/remove")
    assert "heir" in flash(resp) and "a" in mailboxes.load(load_config(root)).ids
    resp = post(client, "/settings/mailboxes/b/remove")
    assert "Mailbox b removed" in flash(resp)
    assert mailboxes.load(load_config(root)).ids == ("a",)


def test_a_first_box_on_the_send_account_shows_its_password_stored(env):
    root, store, client, smtp, kc = env
    secrets.set("send_password", PASSWORD, root)      # saved before the list
    form = {"id": "a", "from_addr": "sam@mail.example.com"}
    assert st.save_mailbox(root, form, "", runner=kc, platform="darwin", env={}).ok
    commit(root, "first box")
    assert not secrets.get("send_password_a", root, {}, env={})
    page = client.get("/settings/mailboxes").text
    row = re.search(r"<tbody>.*?</tbody>", page, re.S).group(0)
    assert "<td>stored</td>" in row and ">none<" not in row
    assert PASSWORD not in page


def test_the_page_says_why_a_box_cannot_be_removed(env):
    root, store, client, smtp, kc = env
    two_boxes(root)
    commit(root, "boxes")
    page = text_of(client.get("/settings/mailboxes").text)
    assert "make another mailbox the heir first" in page


def test_the_sending_form_with_a_list_leaves_the_account_alone(env):
    root, store, client, smtp, kc = env
    two_boxes(root)
    commit(root, "boxes")
    before = {k: load_config(root).get(k) for k in ("send_from", "send_smtp_host",
                                                    "send_smtp_user", "send_imap_host")}
    resp = post(client, "/settings/send", enabled="1", from_addr="other@example.org",
                smtp_host="smtp.example.org", smtp_user="x@example.org", imap_host="",
                window="09:00-16:00", days=["mon", "tue"], daily_cap="40", ramp="10, 20",
                min_gap="5", company_gap_hours="24", countries="", password=PASSWORD)
    assert resp.status_code == 303, resp.text
    config = load_config(root)
    assert {k: config.get(k) for k in before} == before
    assert config["send_window"] == "09:00-16:00" and config["send_daily_cap"] == 40
    assert "other@example.org" not in config["my_addresses"]
    assert not secrets.get("send_password", root, {}, env={})
