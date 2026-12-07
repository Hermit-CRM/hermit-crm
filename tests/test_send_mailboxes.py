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

"""Task 3 of sequences phase 5 (spec 6.8): the worker, delivery, the pauses and the
mailbox scan per mailbox. One mail per mailbox per tick, each from its own address
with its own password; a failed login pauses that mailbox only; an item whose mailbox
is gone is held, never sent from another address. SMTP and IMAP are the in-memory
fakes; every address is on example.com or example.org. Monday 19 October 2026."""

from __future__ import annotations

import imaplib
import json
import smtplib
import socket
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from outreach_fakes import NOW, git
from send_fakes import (GOOD_PASSWORD, MARA, FakeImap, FakeSmtp, auth_error, data_error, imap_error,
                        make_folder, raw_mail, ready_item)

from hermitcrm import cli, mailboxes, outreach, send, sendqueue, seqrun
from hermitcrm.setup import set_config_values
from hermitcrm.store import load_config

MON = datetime(2026, 10, 19, 8, 0)
AT = datetime(2026, 10, 19, 10, 0)            # inside the window
TUE = datetime(2026, 10, 20, 8, 30)           # the next window
OPT_OUT = "If this is not for you, tell me and I will not write again."
BODY = ("Hi Pat,\n\nThe second office this autumn caught my eye. Where does it hurt most "
        "right now: pipeline, conversion or deal size?\n\nSam\n\n" + OPT_OUT + "\n")
ADDRESSES = ["sam@example.com", "sam@mail.example.com", "kim@example.com", "lee@example.com"]
A_PASSWORD = "aaaa bbbb cccc dddd"
B_PASSWORD = "bbbb cccc dddd eeee"
GONE = ("its mailbox {} is not in config.toml any more; move it to another mailbox or add "
        "that one back")


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("a test reached for the network")
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    for module, name in ((smtplib, "SMTP"), (smtplib, "SMTP_SSL"), (imaplib, "IMAP4_SSL")):
        monkeypatch.setattr(module, name, refuse)
    monkeypatch.setenv("HERMITCRM_SEND_PASSWORD", GOOD_PASSWORD)
    monkeypatch.setenv("HERMITCRM_SEND_PASSWORD_B", B_PASSWORD)


def two(**b):
    """a: the heir, the same account as send_from; b: another mailbox."""
    return [{"id": "a", "from": "sam@mail.example.com", "heir": True},
            {"id": "b", "from": "kim@example.com", **b}]


def folder(tmp_path, boxes=None, name="crm", **config):
    cfg = {"my_addresses": ADDRESSES, **config}
    if boxes is not None:
        cfg["mailboxes"] = boxes
    root, store, settings = make_folder(tmp_path, cfg, name=name)
    path = root / "MESSAGING.md"
    path.write_text(path.read_text(encoding="utf-8").replace(
        "approaches:", f"opt_out: {OPT_OUT}\napproaches:", 1), encoding="utf-8")
    commit(root, "setup")
    return root, store, settings


def commit(root, message):
    git(root, "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", message)


def configure(root, store, **values):
    set_config_values(root / "config.toml", values)
    commit(root, "config")
    store.load()


def many(root, store, boxes, start=0, **kw):
    """One ready email item per company, the mailbox ids taken in order."""
    saved, store.on_write = store.on_write, None
    ids = []
    try:
        for n, k in enumerate(range(start, start + len(boxes))):
            company = store.create_company(f"Co {k:02d}", country="NL")
            contact = store.create_contact(company.slug, "Pat", f"N{k:02d}",
                                           email=f"pat{k:02d}@co{k:02d}.example.org")
            item = ready_item(root, store, item_id=f"i{k:02d}", company=company.slug,
                              contact=contact.slug, body=BODY, mailbox=boxes[n], **kw)
            ids.append(item.id)
    finally:
        store.on_write = saved
    commit(root, "items")
    return ids


def due_at(root, ids, when):
    """Give queued items this send time, as if the planner had."""
    for i in ids:
        item = outreach.get_item(root, i)
        item.send_at = when
        outreach.write_item(root, item)
    commit(root, "times")


def queued(root, store, boxes, when=AT - timedelta(minutes=1), **kw):
    ids = many(root, store, boxes, **kw)
    sendqueue.schedule(store, ids, None, MON)
    due_at(root, ids, when)
    return ids


def tick(root, store, now, smtp, imap, **kw):
    return sendqueue.due(root, now=now, store=store, smtp_factory=smtp.factory,
                         imap_factory=imap.factory, **kw)


def froms(smtp):
    return [str(m["From"]) for m in smtp.sent]


def logins(server, user):
    return sum(1 for entry in server.logins if user in entry)


def sent_mail(root, store, company, contact, when, mailbox, item_id, message_id=""):
    """An email the app sent from `mailbox`: the interaction and its sent item."""
    saved, store.on_write = store.on_write, None
    try:
        it = store.create_interaction(company, "email", "out", "Hello", contact=contact,
                                      date=when, source="outreach", body="Hi\n",
                                      message_id=message_id)
        outreach.write_item(root, outreach.Item(
            id=item_id, state="sent", channel="email", company=company, contact=contact,
            subject="Hello", body="Hi\n", mailbox=mailbox, sent=when, sent_with=it.id,
            created=when, message_id=message_id))
    finally:
        store.on_write = saved
    commit(root, "sent before")
    store.load()
    return it


# ------------------------------------------------------------------ the worker


def test_one_mail_per_box_per_tick(tmp_path):
    root, store, settings = folder(tmp_path, two())
    ids = queued(root, store, ["a", "b", "a", "b"])
    smtp, imap = FakeSmtp(), FakeImap()
    lines = tick(root, store, AT, smtp, imap)
    assert froms(smtp) == ["Sam Example <sam@mail.example.com>", "Sam Example <kim@example.com>"]
    assert [(user, pw) for _, _, user, pw in smtp.logins] == [
        ("sam@mail.example.com", GOOD_PASSWORD.replace(" ", "")),
        ("kim@example.com", B_PASSWORD.replace(" ", ""))]
    assert any(line.startswith("mailbox a: sent: i00") for line in lines), lines
    assert any(line.startswith("mailbox b: sent: i01") for line in lines), lines
    # each box waits its own minimum gap
    lines = tick(root, store, AT + timedelta(minutes=1), smtp, imap)
    assert len(smtp.sent) == 2
    assert "mailbox a: the last send was less than 3 minutes ago; waiting" in lines
    assert "mailbox b: the last send was less than 3 minutes ago; waiting" in lines
    tick(root, store, AT + timedelta(minutes=3), smtp, imap)
    assert froms(smtp)[2:] == ["Sam Example <sam@mail.example.com>",
                               "Sam Example <kim@example.com>"]
    assert [outreach.get_item(root, i).state for i in ids] == ["sent"] * 4
    assert [outreach.get_item(root, i).mailbox for i in ids] == ["a", "b", "a", "b"]


def test_a_failed_login_pauses_that_box_only(tmp_path):
    root, store, settings = folder(tmp_path, two())
    ids = queued(root, store, ["a", "b", "a", "b"])
    smtp, imap = FakeSmtp(login_errors={"kim@example.com": auth_error()}), FakeImap()
    lines = tick(root, store, AT, smtp, imap)
    state = send.SendState.load(root)
    assert not state.paused
    assert state.boxes["b"]["kind"] == send.AUTH
    assert "Username and Password not accepted" in state.boxes["b"]["message"]
    assert froms(smtp) == ["Sam Example <sam@mail.example.com>"]
    assert any(line.startswith("mailbox b: paused: i01") for line in lines), lines
    # a goes on; b waits, and its mail is not planned again every tick
    for k in range(1, 12):                          # past the overdue limit
        lines = tick(root, store, AT + timedelta(minutes=3 * k), smtp, imap)
        assert not any("overdue" in line for line in lines), lines
    assert [outreach.get_item(root, i).state for i in ids] == ["sent", "queued", "sent", "queued"]
    assert logins(smtp, "kim@example.com") == 1      # b was not tried again
    assert outreach.get_item(root, ids[3]).send_at == AT - timedelta(minutes=1)


def test_a_refused_read_pauses_that_box_only(tmp_path):
    root, store, settings = folder(tmp_path, two())
    ids = queued(root, store, ["a", "b"])
    smtp, imap = FakeSmtp(), FakeImap(login_errors={"kim@example.com": imap_error()})
    lines = tick(root, store, AT, smtp, imap)
    state = send.SendState.load(root)
    assert not state.paused and state.boxes["b"]["kind"] == send.AUTH
    assert any(line.startswith("mailbox b: paused: ") for line in lines), lines
    assert froms(smtp) == ["Sam Example <sam@mail.example.com>"]
    for k in range(1, 12):
        tick(root, store, AT + timedelta(minutes=3 * k), smtp, imap)
    assert logins(imap, "kim@example.com") == 1      # a box paused for its login is not read
    assert logins(imap, "sam@mail.example.com") > 1   # the other one still is
    assert outreach.get_item(root, ids[1]).state == "queued"


def test_the_test_of_a_box_ends_its_pause(tmp_path):
    root, store, settings = folder(tmp_path, two())
    state = send.SendState.load(root)
    state.pause_box("a", send.AUTH, "535 a refused", MON)
    state.pause_box("b", send.AUTH, "535 b refused", MON)
    smtp, imap = FakeSmtp(), FakeImap()
    result = send.send_test(root, smtp_factory=smtp.factory, imap_factory=imap.factory,
                            now=MON, box_id="b")
    assert result.ok, result.text()
    assert froms(smtp) == ["Sam Example <kim@example.com>"]
    assert smtp.logins[0][2] == "kim@example.com" and imap.logins[0][0] == "kim@example.com"
    assert "mailbox b" in result.text().lower()
    assert set(send.SendState.load(root).boxes) == {"a"}
    # by default the heir
    result = send.send_test(root, smtp_factory=smtp.factory, imap_factory=imap.factory, now=MON)
    assert result.ok and froms(smtp)[1] == "Sam Example <sam@mail.example.com>"
    assert send.SendState.load(root).boxes == {}
    result = send.send_test(root, smtp_factory=smtp.factory, imap_factory=imap.factory,
                            now=MON, box_id="zz")
    assert not result.ok and "zz" in result.text()
    # a quota pause is not a login problem: a test leaves it
    send.SendState.load(root).pause_box("b", send.QUOTA, "quota", MON, until=TUE)
    send.send_test(root, smtp_factory=smtp.factory, imap_factory=imap.factory, now=MON,
                   box_id="b")
    assert send.SendState.load(root).boxes["b"]["kind"] == send.QUOTA
    rows = send.login_check(root, smtp_factory=smtp.factory, imap_factory=imap.factory,
                            box_id="b")
    assert [r[1] for r in rows] == ["ok", "ok"] and "kim@example.com" in rows[0][2]


def test_an_old_queued_mail_goes_from_the_heir(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMITCRM_SEND_PASSWORD_A", A_PASSWORD)
    root, store, settings = folder(tmp_path)
    ids = queued(root, store, [""])
    # the list arrives later; its heir is another account than send_from
    configure(root, store, mailboxes=[{"id": "a", "from": "kim@example.com", "heir": True},
                                      {"id": "b", "from": "lee@example.com"}])
    smtp, imap = FakeSmtp(), FakeImap()
    tick(root, store, AT, smtp, imap)
    assert froms(smtp) == ["Sam Example <kim@example.com>"]
    assert [(user, pw) for _, _, user, pw in smtp.logins] == \
        [("kim@example.com", A_PASSWORD.replace(" ", ""))]
    item = outreach.get_item(root, ids[0])
    assert item.state == "sent" and item.mailbox == "a"
    assert mailboxes.sent_map(store)[item.sent_with] == "a"


def test_an_item_of_a_removed_mailbox_is_held(tmp_path):
    root, store, settings = folder(tmp_path, two())
    ids = queued(root, store, ["c", "a"])
    smtp, imap = FakeSmtp(), FakeImap()
    lines = tick(root, store, AT, smtp, imap)
    item = outreach.get_item(root, ids[0])
    assert (item.state, item.send_note) == ("ready", GONE.format("c"))
    assert f"held: {ids[0]} ({GONE.format('c')})" in lines
    assert froms(smtp) == ["Sam Example <sam@mail.example.com>"]       # a's own went out
    assert not any("overdue" in line for line in lines)
    lines = tick(root, store, AT + timedelta(minutes=3), smtp, imap)
    assert not any(ids[0] in line for line in lines)                  # held once
    assert len(smtp.sent) == 1


def test_without_a_list_an_item_naming_a_mailbox_is_held(tmp_path):
    root, store, settings = folder(tmp_path)
    ids = queued(root, store, ["b"])
    smtp, imap = FakeSmtp(), FakeImap()
    send.SendState.load(root).mark_scan(AT)
    lines = tick(root, store, AT, smtp, imap)
    # Without a list there is no other mailbox to move it to: the no-list wording.
    why = mailboxes.GONE_NO_LIST.format("b")
    assert "move it to another mailbox" not in why
    assert outreach.get_item(root, ids[0]).send_note == why
    assert smtp.connections == 0 and lines == [f"held: {ids[0]} ({why})"]


def test_send_now_respects_a_box_pause_and_cap(tmp_path):
    root, store, settings = folder(tmp_path, two(daily_cap=1, ramp=[]))
    ids = many(root, store, ["b", "b", "a", "b"])
    smtp, imap = FakeSmtp(), FakeImap()

    def now_(i):
        return send.send_now(store, i, now=AT, smtp_factory=smtp.factory,
                             imap_factory=imap.factory)

    send.SendState.load(root).pause_box("b", send.AUTH, "535 b refused", AT)
    with pytest.raises(outreach.OutreachError, match=r"mailbox b .*535 b refused"):
        now_(ids[0])
    assert smtp.connections == 0
    assert send.SendState.load(root).resume_box("b") is True
    assert now_(ids[0]).kind == "sent" and froms(smtp) == ["Sam Example <kim@example.com>"]
    with pytest.raises(outreach.OutreachError, match="mailbox b: today's cap of 1 is reached"):
        now_(ids[1])
    assert now_(ids[2]).kind == "sent"                 # a's cap is its own
    # the cap is checked again inside the lock, where nothing can send in between
    out = send.deliver(store, ids[1], settings=settings, now=AT, scheduled=False,
                       smtp_factory=smtp.factory, imap_factory=imap.factory)
    assert out.kind == "paused" and "cap of 1" in out.detail
    assert len(smtp.sent) == 2 and outreach.get_item(root, ids[1]).state == "ready"
    configure(root, store, mailboxes=two(paused=True))
    with pytest.raises(outreach.OutreachError, match="mailbox b .*paused in config.toml"):
        now_(ids[3])
    configure(root, store, mailboxes=[*two(), {"id": "c", "from": "lee@example.com",
                                               "smtp_user": "kim@example.com"}])
    with pytest.raises(outreach.OutreachError, match="the mailboxes in config.toml have a "
                       "problem"):
        now_(ids[3])


def test_duplicate_smtp_user_stops_sending_but_not_reading(tmp_path):
    boxes = [*two(), {"id": "c", "from": "lee@example.com", "smtp_user": "kim@example.com"}]
    root, store, settings = folder(tmp_path, boxes)
    ids = queued(root, store, ["a"])
    sent_mail(root, store, *MARA, AT - timedelta(days=1), "b", "old-b",      # to watch
              message_id="<old-b@example.com>")
    smtp, imap = FakeSmtp(), FakeImap()
    lines = tick(root, store, AT, smtp, imap)
    assert lines[-1] == ("the mailboxes in config.toml have a problem: entry 3 ('c'): the "
                         "smtp_user kim@example.com is used by 'b' too")
    assert smtp.connections == 0
    assert logins(imap, "sam@mail.example.com") == 1 and logins(imap, "kim@example.com") == 1
    assert outreach.get_item(root, ids[0]).state == "queued"
    info = sendqueue.status(store, settings, AT)
    assert "problem" in sendqueue.strip_line(info) or info["problems"]


def _follow_up(tmp_path, name):
    """A mail sent from b five days ago and a scheduled follow-up of it with no
    mailbox of its own: it goes from b."""
    root, store, settings = folder(tmp_path, two(), name=name)
    saved, store.on_write = store.on_write, None
    co = store.create_company("Thread Co", country="NL")
    pat = store.create_contact(co.slug, "Pat", "Thread", email="pat@thread.example.org")
    store.on_write = saved
    commit(root, "thread co")
    first = sent_mail(root, store, co.slug, pat.slug, MON - timedelta(days=5), "b", "first",
                      message_id="<first@example.com>")
    ready_item(root, store, item_id="fu", kind="follow-up", follows=first.id, company=co.slug,
               contact=pat.slug, subject="Re: Hello",
               body="Hi Pat,\n\nDid my note reach you?\n\nSam\n")
    commit(root, "follow-up")
    result = sendqueue.schedule(store, ["fu"], settings, MON)
    assert result.scheduled, result.refused
    due_at(root, ["fu"], AT - timedelta(minutes=1))
    return root, store, settings


def test_a_follow_up_goes_from_the_mailbox_that_sent_the_first(tmp_path):
    root, store, settings = _follow_up(tmp_path, "crm")
    smtp, imap = FakeSmtp(), FakeImap()
    tick(root, store, AT, smtp, imap)
    assert froms(smtp) == ["Sam Example <kim@example.com>"]
    assert smtp.sent[0]["In-Reply-To"] == "<first@example.com>"
    item = outreach.get_item(root, "fu")
    assert item.state == "sent" and item.mailbox == "b"          # stamped: the history knows
    assert mailboxes.sent_map(store)[item.sent_with] == "b"


class WhoAsks(FakeImap):
    """A FakeImap that remembers which user ran each search."""

    def __init__(self):
        super().__init__()
        self.asked = []

    def factory(self, host, port=993, timeout=None):
        conn = super().factory(host, port, timeout)
        login, search = conn.login, conn.search

        def as_user(user, password):
            conn.user = user
            return login(user, password)

        def remember(charset, *criteria):
            self.asked.append((getattr(conn, "user", ""), criteria))
            return search(charset, *criteria)

        conn.login, conn.search = as_user, remember
        return conn


def _crash(root, store, monkeypatch):
    def crash(self, item):
        raise KeyboardInterrupt("the Mac went to sleep")
    with monkeypatch.context() as m:
        m.setattr(send.SmtpSender, "send", crash)
        with pytest.raises(KeyboardInterrupt):
            tick(root, store, AT, FakeSmtp(), FakeImap())
    item = outreach.get_item(root, "fu")
    assert item.state == "queued" and item.message_id and item.mailbox == "b"
    return item


def test_an_interrupted_attempt_is_checked_in_its_own_box(tmp_path, monkeypatch):
    # b removed after the crash: held, not sent again from a
    root, store, settings = _follow_up(tmp_path, "gone")
    _crash(root, store, monkeypatch)
    configure(root, store, mailboxes=[two()[0]])
    smtp, imap = FakeSmtp(), WhoAsks()
    lines = tick(root, store, AT + timedelta(minutes=3), smtp, imap)
    item = outreach.get_item(root, "fu")
    assert (item.state, item.send_note) == ("ready", mailboxes.GONE_TRIED.format("b")), lines
    assert "may already have gone out" in item.send_note and "Sent" in item.send_note
    assert smtp.connections == 0
    assert not any("Message-ID" in criteria for _, criteria in imap.asked)
    # b still there: its own Sent folder is asked, as b's user
    root, store, settings = _follow_up(tmp_path, "kept")
    item = _crash(root, store, monkeypatch)
    smtp, imap = FakeSmtp(), WhoAsks()
    imap.deliver("[Gmail]/Sent Mail", raw_mail("kim@example.com", "pat@thread.example.org",
                                               "Re: Hello", message_id=item.message_id), AT)
    lines = tick(root, store, AT + timedelta(minutes=3), smtp, imap)
    assert outreach.get_item(root, "fu").state == "sent"
    assert any(line.startswith("mailbox b: recovered: fu") for line in lines), lines
    asked = [user for user, criteria in imap.asked if "Message-ID" in criteria]
    assert asked == ["kim@example.com"] and smtp.connections == 0


def test_box_pauses_from_two_writers_are_both_kept(tmp_path):
    root, store, settings = folder(tmp_path, two())
    one, other = send.SendState.load(root), send.SendState.load(root)
    one.pause_box("a", send.AUTH, "a refused", MON)
    other.pause_box("b", send.QUOTA, "b quota", MON, until=TUE)
    fresh = send.SendState.load(root)
    assert set(fresh.boxes) == {"a", "b"}
    assert fresh.boxes["b"] == {"kind": send.QUOTA, "message": "b quota",
                                "since": "2026-10-19T08:00", "until": "2026-10-20T08:30"}
    other.pause(send.REFUSED, "the global one", MON)       # a global pause keeps the boxes
    assert one.resume_box("a") is True                      # and a stale writer keeps it
    fresh = send.SendState.load(root)
    assert fresh.paused and fresh.kind == send.REFUSED and set(fresh.boxes) == {"b"}
    one.mark_scan(MON)
    fresh = send.SendState.load(root)
    assert fresh.paused and set(fresh.boxes) == {"b"} and fresh.bounce_scan
    assert one.resume_box("zz") is False
    assert one.paused and set(one.boxes) == {"b"}          # the writer sees what is on disk


def test_a_damaged_state_file_reads_as_every_box_paused(tmp_path):
    root, store, settings = folder(tmp_path, two())
    ids = queued(root, store, ["a", "b"])
    send.SendState.load(root).path.write_text("{not json", encoding="utf-8")
    smtp, imap = FakeSmtp(), FakeImap()
    lines = tick(root, store, AT, smtp, imap)
    assert smtp.connections == 0 and imap.logins == []
    assert lines[-1].startswith("paused (state)")
    with pytest.raises(outreach.OutreachError, match="paused"):
        send.send_now(store, ids[0], now=AT, smtp_factory=smtp.factory,
                      imap_factory=imap.factory)


def test_a_quota_pause_ends_at_its_until(tmp_path):
    root, store, settings = folder(tmp_path, two())
    ids = queued(root, store, ["a", "b"])
    quota = data_error(550, b"5.4.5 Daily user sending quota exceeded.")
    smtp, imap = FakeSmtp(send_errors=[None, quota]), FakeImap()
    tick(root, store, AT, smtp, imap)
    state = send.SendState.load(root)
    assert not state.paused
    assert (state.boxes["b"]["kind"], state.boxes["b"]["until"]) == (send.QUOTA,
                                                                     "2026-10-20T08:30")
    assert state.box_paused("b", TUE - timedelta(minutes=1))
    assert state.box_paused("b", TUE) == ""
    before = logins(imap, "kim@example.com")
    lines = tick(root, store, AT + timedelta(minutes=30), smtp, imap)
    assert not any("overdue" in line for line in lines), lines
    assert logins(imap, "kim@example.com") > before       # a quota-paused box is still read
    assert len(smtp.sent) == 1
    clock = TUE
    while outreach.get_item(root, ids[1]).state != "sent" and clock < TUE + timedelta(hours=1):
        tick(root, store, clock, smtp, imap)
        clock += timedelta(minutes=3)
    assert froms(smtp) == ["Sam Example <sam@mail.example.com>", "Sam Example <kim@example.com>"]


def test_the_banner_names_a_paused_box(tmp_path):
    from hermitcrm.web import create_app
    root, store, settings = folder(tmp_path, two())
    send.SendState.load(root).pause_box("b", send.AUTH, "535 5.7.8 Username and Password not "
                                        "accepted", NOW)
    banner = send.send_banner(root, load_config(root), NOW)
    assert banner["box"] == "b"
    assert "kim@example.com" in banner["message"] and "535 5.7.8" in banner["message"]
    assert "Send a test" in banner["way"]
    app = create_app(root, {**load_config(root), "push_enabled": False}, clock=lambda: NOW)
    app.state.setup_redirected = True
    client = TestClient(app, follow_redirects=False)
    page = client.get("/outreach").text
    assert 'class="send-banner"' in page and "Mailbox b is paused." in page
    assert 'name="mailbox" value="b"' in page                 # its own Resume
    resp = client.post("/outreach/send/resume", data={"csrf_token": app.state.csrf_token,
                                                      "mailbox": "b"})
    assert resp.status_code in (302, 303)
    assert send.SendState.load(root).boxes == {}
    assert 'class="send-banner"' not in client.get("/outreach").text
    # without a list the banner is today's
    assert send.send_banner(root, {"send_enabled": True}, NOW) is None


def test_status_and_the_cli_per_box(tmp_path, capsys):
    root, store, settings = folder(tmp_path, two())
    send.SendState.load(root).pause_box("b", send.AUTH, "535 b refused", MON)
    info = sendqueue.status(store, settings, MON)
    assert [b["paused"] for b in info["boxes"]] == ["", "535 b refused"]
    assert "mailbox b paused: 535 b refused" in sendqueue.strip_line(info)
    assert cli.main(["--data", str(root), "send", "status"]) == 0
    assert "mailbox b paused: 535 b refused" in capsys.readouterr().out
    assert cli.main(["--data", str(root), "send", "resume", "--mailbox", "zz"]) == 1
    assert "zz" in capsys.readouterr().err
    assert cli.main(["--data", str(root), "send", "resume", "--mailbox", "b"]) == 0
    assert "mailbox b" in capsys.readouterr().out.lower()
    assert send.SendState.load(root).boxes == {}
    # the plain Resume lifts every box's pause too
    send.SendState.load(root).pause_box("a", send.AUTH, "535 a refused", MON)
    assert cli.main(["--data", str(root), "send", "resume"]) == 0
    assert send.SendState.load(root).boxes == {}
    # send test --mailbox: the wall clock and the real transport are monkeypatched away
    assert cli.main(["--data", str(root), "send", "test", "--mailbox", "zz"]) == 1
    assert "zz" in capsys.readouterr().err


def test_a_sequence_mail_keeps_its_approval_when_its_box_is_stamped(tmp_path):
    from sequence_fakes import TRIAL, prepare, write_trial
    root, store, settings = make_folder(tmp_path, {
        "mailboxes": [{"id": "a", "from": "sam@mail.example.com", "heir": True}]})
    prepare(root, store)
    write_trial(root, TRIAL)
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", ["/".join(MARA)], now=NOW), now=NOW)
    e = seqrun.approve(store, e.id, now=NOW)
    seqrun.run(root, now=NOW, store=store)
    item = outreach.get_item(root, e.steps[0].item)
    assert item.state == "queued" and item.mailbox == "a"         # pinned at approval (task 4)
    temporary = data_error(451, b"4.3.0 Temporary server error, try again later")
    smtp, imap = FakeSmtp(send_errors=[temporary]), FakeImap()
    tick(root, store, item.send_at, smtp, imap)
    item = outreach.get_item(root, e.steps[0].item)
    assert item.state == "queued" and item.mailbox == "a"
    assert item.send_hash == send.approval_hash(store, item)   # still approved, as stamped
    tick(root, store, item.send_at, smtp, imap)
    item = outreach.get_item(root, e.steps[0].item)
    assert item.state == "sent" and froms(smtp) == ["Sam Example <sam@mail.example.com>"]


# ------------------------------------------------------------------ no list


def test_no_mailboxes_sends_as_before(tmp_path):
    root, store, settings = folder(tmp_path)
    ids = queued(root, store, ["", ""])
    bad, imap = FakeSmtp(login_error=auth_error()), FakeImap()
    send.SendState.load(root).mark_scan(AT)
    lines = tick(root, store, AT, bad, imap)
    assert lines == [f"paused: {ids[0]} (sending is paused: 535 5.7.8 Username and Password "
                     "not accepted. For more information, go to "
                     "https://support.google.com/mail/?p=BadCredentials x)"]
    state = json.loads(send.SendState.load(root).path.read_text(encoding="utf-8"))
    assert state["paused"] and state["kind"] == send.AUTH and "boxes" not in state
    sendqueue.resume(store)
    good = FakeSmtp()
    lines = tick(root, store, AT + timedelta(minutes=3), good, imap)
    assert lines == [f"sent: {ids[0]} (sent to pat00@co00.example.org as "
                     f"{outreach.get_item(root, ids[0]).message_id})"]
    assert froms(good) == ["Sam Example <sam@mail.example.com>"]
    for i in ids:
        assert "mailbox" not in (root / "outreach" / f"{i}.md").read_text(encoding="utf-8")
    assert "boxes" not in json.loads(send.SendState.load(root).path.read_text(encoding="utf-8"))


# ------------------------------------------------------------------ review fixes


def _crash_plain(root, store, monkeypatch, item_id):
    def crash(self, item):
        raise KeyboardInterrupt("the Mac went to sleep")
    with monkeypatch.context() as m:
        m.setattr(send.SmtpSender, "send", crash)
        with pytest.raises(KeyboardInterrupt):
            tick(root, store, AT, FakeSmtp(), FakeImap())
    item = outreach.get_item(root, item_id)
    assert item.state == "queued" and item.message_id and item.mailbox == ""
    return item


def test_a_try_from_before_the_list_is_not_sent_again_from_another_account(tmp_path,
                                                                            monkeypatch):
    monkeypatch.setenv("HERMITCRM_SEND_PASSWORD_A", A_PASSWORD)
    root, store, settings = folder(tmp_path, name="other")
    ids = queued(root, store, [""])
    _crash_plain(root, store, monkeypatch, ids[0])
    configure(root, store, mailboxes=[{"id": "a", "from": "kim@example.com", "heir": True}])
    smtp, imap = FakeSmtp(), WhoAsks()
    lines = tick(root, store, AT + timedelta(minutes=3), smtp, imap)
    item = outreach.get_item(root, ids[0])
    assert item.state == "ready", lines
    assert item.send_note == mailboxes.SENT_ELSEWHERE.format("sam@mail.example.com")
    assert smtp.connections == 0
    assert not any("Message-ID" in criteria for _, criteria in imap.asked)
    # the heir is the same account as send_from: its Sent folder is the right one to ask
    root, store, settings = folder(tmp_path, name="same")
    ids = queued(root, store, [""])
    item = _crash_plain(root, store, monkeypatch, ids[0])
    configure(root, store, mailboxes=two())
    smtp, imap = FakeSmtp(), WhoAsks()
    imap.deliver("[Gmail]/Sent Mail", raw_mail("sam@mail.example.com", "pat00@co00.example.org",
                                               "Your second office",
                                               message_id=item.message_id), AT)
    lines = tick(root, store, AT + timedelta(minutes=3), smtp, imap)
    assert outreach.get_item(root, ids[0]).state == "sent", lines
    assert [u for u, c in imap.asked if "Message-ID" in c] == ["sam@mail.example.com"]
    assert smtp.connections == 0


def test_send_now_reads_the_box_pause_inside_the_lock(tmp_path, monkeypatch):
    root, store, settings = folder(tmp_path, two())
    ids = many(root, store, ["b"])
    enter = send.SendLock.__enter__

    def paused_meanwhile(self):
        got = enter(self)
        send.SendState.load(root).pause_box("b", send.AUTH, "535 b refused meanwhile", AT)
        return got

    monkeypatch.setattr(send.SendLock, "__enter__", paused_meanwhile)
    smtp, imap = FakeSmtp(), FakeImap()
    out = send.send_now(store, ids[0], now=AT, smtp_factory=smtp.factory,
                        imap_factory=imap.factory)
    assert out.kind == "paused" and "535 b refused meanwhile" in out.detail
    assert smtp.connections == 0 and outreach.get_item(root, ids[0]).state == "ready"


def test_a_resume_decides_on_the_file_as_it_is_now(tmp_path):
    root, store, settings = folder(tmp_path, two())
    stale = send.SendState.load(root)
    stale.pause(send.QUOTA, "quota", MON, until=MON + timedelta(hours=1))
    send.SendState.load(root).pause(send.AUTH, "535 refused since", MON)   # another writer
    assert stale.is_paused(MON + timedelta(hours=2)) is True           # not the quota now
    assert send.SendState.load(root).kind == send.AUTH
    state = send.SendState.load(root)
    state.pause_box("b", send.QUOTA, "b quota", MON, until=TUE)
    assert state.resume_box("b", kinds=(send.AUTH, send.REFUSED)) is False
    assert send.SendState.load(root).boxes["b"]["kind"] == send.QUOTA
    assert state.resume(kinds=(send.QUOTA,)) is False and send.SendState.load(root).paused


def test_a_move_while_the_mailbox_is_checked_sends_nothing(tmp_path, monkeypatch):
    root, store, settings = folder(tmp_path, two())
    ids = queued(root, store, ["b"])
    real = send.mailbox_hold

    def moved(item, address, box, root_=None, *, others=()):
        found = outreach.get_item(root, item.id)
        found.mailbox = "a"
        outreach.write_item(root, found)
        return real(item, address, box, root_, others=others)

    monkeypatch.setattr(send, "mailbox_hold", moved)
    smtp, imap = FakeSmtp(), FakeImap()
    send.SendState.load(root).mark_scan(AT)
    tick(root, store, AT, smtp, imap)
    item = outreach.get_item(root, ids[0])
    assert smtp.sent == [] and item.mailbox == "a" and not item.message_id


def test_a_global_pause_stops_the_other_boxes_in_the_same_tick(tmp_path, monkeypatch):
    root, store, settings = folder(tmp_path, two())
    ids = queued(root, store, ["a", "b"])
    real, asked = send.local_hold, []

    def unreadable(store_, item, *args, **kwargs):     # a's mail: the list cannot be read
        asked.append(item.id)
        if item.id == ids[0]:
            raise send.SendError(send.REFUSED, "the suppression list cannot be read")
        return real(store_, item, *args, **kwargs)

    monkeypatch.setattr(send, "local_hold", unreadable)
    send.SendState.load(root).mark_scan(AT)
    smtp, imap = FakeSmtp(), FakeImap()
    lines = tick(root, store, AT, smtp, imap)
    state = send.SendState.load(root)
    assert state.paused and state.kind == send.REFUSED and not state.boxes   # everyone's
    assert asked == [ids[0]], lines                 # b's mail was not even checked
    assert any(line.startswith(f"mailbox a: paused: {ids[0]}") for line in lines), lines
    assert any(line.startswith(f"mailbox b: paused: {ids[1]}") and "suppression list" in line
               for line in lines), lines
    assert smtp.connections == 0
    assert [outreach.get_item(root, i).state for i in ids] == ["queued", "queued"]


def test_a_state_change_that_changes_nothing_writes_no_file(tmp_path):
    root, store, settings = folder(tmp_path)
    state = send.SendState.load(root)
    assert state.resume() is False and not state.path.exists()
    assert state.resume_box("b") is False and not state.path.exists()
    smtp, imap = FakeSmtp(), FakeImap()
    result = send.send_test(root, smtp_factory=smtp.factory, imap_factory=imap.factory, now=MON)
    assert result.ok and len(smtp.sent) == 1
    assert not state.path.exists()                  # byte for byte as before: no file


def test_resuming_a_box_also_paused_in_config_says_so(tmp_path):
    root, store, settings = folder(tmp_path, two(paused=True))
    send.SendState.load(root).pause_box("b", send.AUTH, "535 b refused", MON)
    lifted = sendqueue.resume(store, "b")
    assert len(lifted) == 1 and "stays paused in config.toml" in lifted[0]
    with pytest.raises(outreach.OutreachError, match="paused in config.toml"):
        sendqueue.resume(store, "b")


# ------------------------------------------------------------------ the final review


def _pre_list_follow_up(tmp_path, name, boxes):
    """A mail the app sent five days ago before the list existed (no mailbox on it),
    the list in `boxes` added since, and a scheduled follow-up of it."""
    root, store, settings = folder(tmp_path, name=name)
    saved, store.on_write = store.on_write, None
    co = store.create_company("Thread Co", country="NL")
    pat = store.create_contact(co.slug, "Pat", "Thread", email="pat@thread.example.org")
    store.on_write = saved
    commit(root, "thread co")
    first = sent_mail(root, store, co.slug, pat.slug, MON - timedelta(days=5), "", "first",
                      message_id="<first@example.com>")
    configure(root, store, mailboxes=boxes)
    ready_item(root, store, item_id="fu", kind="follow-up", follows=first.id, company=co.slug,
               contact=pat.slug, subject="Re: Hello",
               body="Hi Pat,\n\nDid my note reach you?\n\nSam\n")
    commit(root, "follow-up")
    result = sendqueue.schedule(store, ["fu"], settings, MON)
    assert result.scheduled, result.refused
    due_at(root, ["fu"], AT - timedelta(minutes=1))
    return root, store, settings


def test_a_follow_up_to_mail_from_before_the_list(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMITCRM_SEND_PASSWORD_A", A_PASSWORD)
    # no box is the send_* account: it goes from the heir, as a new thread
    root, store, settings = _pre_list_follow_up(
        tmp_path, "elsewhere", [{"id": "a", "from": "kim@example.com", "heir": True},
                                {"id": "b", "from": "lee@example.com"}])
    smtp, imap = FakeSmtp(), FakeImap()
    tick(root, store, AT, smtp, imap)
    assert froms(smtp) == ["Sam Example <kim@example.com>"]
    assert smtp.sent[0]["In-Reply-To"] is None and smtp.sent[0]["References"] is None
    assert outreach.get_item(root, "fu").mailbox == "a"
    # the box on the send_* account (not the heir) sent it: the follow-up goes from it,
    # in the thread
    root, store, settings = _pre_list_follow_up(
        tmp_path, "same", [{"id": "a", "from": "sam@mail.example.com"},
                           {"id": "b", "from": "kim@example.com", "heir": True}])
    smtp, imap = FakeSmtp(), FakeImap()
    tick(root, store, AT, smtp, imap)
    assert froms(smtp) == ["Sam Example <sam@mail.example.com>"]
    assert smtp.sent[0]["In-Reply-To"] == "<first@example.com>"
    assert outreach.get_item(root, "fu").mailbox == "a"


def test_the_strip_sums_the_boxes(tmp_path):
    root, store, settings = folder(tmp_path, [
        {"id": "a", "from": "sam@mail.example.com", "heir": True, "daily_cap": 5, "ramp": []},
        {"id": "b", "from": "kim@example.com", "daily_cap": 7, "ramp": [3]},
        {"id": "c", "from": "lee@example.com", "daily_cap": 9, "ramp": [], "paused": True}])
    saved, store.on_write = store.on_write, None
    co = store.create_company("Sum Co", country="NL")
    pat = store.create_contact(co.slug, "Pat", "Sum", email="pat@sum.example.org")
    store.on_write = saved
    commit(root, "sum co")
    for n, box in enumerate(["a", "a", "b", "c"]):
        sent_mail(root, store, co.slug, pat.slug, AT - timedelta(minutes=30 - n), box, f"s{n}")
    info = sendqueue.status(store, settings, AT)
    assert [(b["id"], b["count"], b["cap"]) for b in info["boxes"]] == \
        [("a", 2, 5), ("b", 1, 3), ("c", 1, 9)]
    # the strip: the boxes' counts over their caps after the ramp, the paused one too
    assert (info["sent_today"], info["cap"]) == (4, 17)
    assert "4/17 today" in sendqueue.strip_line(info)
    assert "mailbox c paused: paused in config.toml" in sendqueue.strip_line(info)
    page = TestClient(_app(root, AT)).get("/outreach").text
    assert "4/17 today" in page


def _app(root, now):
    from hermitcrm.web import create_app
    app = create_app(root, {**load_config(root), "push_enabled": False})
    app.state.setup_redirected = True
    app.state.store.clock = lambda: now
    return app


def test_one_company_gets_one_mail_a_tick_across_boxes(tmp_path):
    root, store, settings = folder(tmp_path, two())
    saved, store.on_write = store.on_write, None
    co = store.create_company("Twice Co", country="NL")
    pat = store.create_contact(co.slug, "Pat", "Twice", email="pat@twice.example.org")
    kim = store.create_contact(co.slug, "Kim", "Twice", email="kim@twice.example.org")
    other = store.create_company("Same Domain", country="NL")
    lee = store.create_contact(other.slug, "Lee", "Domain", email="lee@twice.example.org")
    store.on_write = saved
    for item_id, contact, box, company in (("x1", pat, "a", co), ("x2", kim, "b", co)):
        ready_item(root, store, item_id=item_id, company=company.slug, contact=contact.slug,
                   body=BODY, mailbox=box)
    commit(root, "two for one company")
    sendqueue.schedule(store, ["x1", "x2"], None, MON)
    due_at(root, ["x1", "x2"], AT - timedelta(minutes=1))
    smtp, imap = FakeSmtp(), FakeImap()
    lines = tick(root, store, AT, smtp, imap)
    assert froms(smtp) == ["Sam Example <sam@mail.example.com>"]
    assert ("mailbox b: x2 waits: mail to the same company went out from another mailbox "
            "this tick") in lines, lines
    assert outreach.get_item(root, "x2").state == "queued"
    tick(root, store, AT + timedelta(minutes=1), smtp, imap)       # the next tick: it goes
    assert outreach.get_item(root, "x2").state == "sent"
    # another company on the same email domain waits the same way
    ready_item(root, store, item_id="y1", company=co.slug, contact=pat.slug, body=BODY,
               mailbox="a")
    ready_item(root, store, item_id="y2", company=other.slug, contact=lee.slug, body=BODY,
               mailbox="b")
    commit(root, "two for one domain")
    sendqueue.schedule(store, ["y1", "y2"], None, MON)
    due_at(root, ["y1", "y2"], AT + timedelta(minutes=9))
    lines = tick(root, store, AT + timedelta(minutes=10), smtp, imap)
    assert sum(1 for line in lines if "sent: y" in line) == 1, lines
    assert any("waits: mail to the same company" in line for line in lines), lines


def test_a_list_problem_stops_sending_with_its_own_words_without_send_from(tmp_path):
    root, store, settings = folder(tmp_path, [{"id": "a", "from": "kim@example.com"}],
                                   send_from="", owner_email="")
    ids = many(root, store, ["a"])
    item = outreach.get_item(root, ids[0])
    item.state, item.queued, item.send_at = "queued", MON, AT - timedelta(minutes=1)
    item.send_hash = send.text_hash(item.subject, item.body, item.attachments)
    outreach.write_item(root, item)
    commit(root, "queued by hand")
    config = load_config(root)
    assert send.settings_from_config(config).missing == ""      # a list needs no send_from
    smtp, imap = FakeSmtp(), FakeImap()
    lines = tick(root, store, AT, smtp, imap)
    problem = mailboxes.problem_line(mailboxes.load(config))
    assert problem.startswith("the mailboxes in config.toml have a problem: no mailbox is "
                              "marked heir"), problem
    assert lines[-1] == problem, lines
    assert not any("send_from" in line for line in lines) and smtp.connections == 0
