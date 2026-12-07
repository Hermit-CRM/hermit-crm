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

"""Task 4 of sequences phase 5 (spec 6.8): a company is pinned to one mailbox when its
enrolment is approved; mail approved before the list existed is pinned on the first
tick; an enrolment whose mailbox cannot send waits under Needs you; Move takes it to
another mailbox (a new thread, read and approve again). SMTP and IMAP are the
in-memory fakes; every address is on example.com or example.org."""

from __future__ import annotations

import imaplib
import smtplib
import socket
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from outreach_fakes import git
from send_fakes import (GOOD_PASSWORD, MARA, NOW, FakeImap, FakeSmtp, imap_error, make_folder,
                        raw_mail)
from sequence_fakes import prepare, write_trial
from starlette.datastructures import URL, QueryParams

from hermitcrm import (cli, enrolments, mailboxes, outreach, send, sendqueue, seqrun, seqtoday,
                       sequences)
from hermitcrm.enrolments import Enrolment
from hermitcrm.setup import set_config_values
from hermitcrm.store import load_config
from hermitcrm.web import create_app

WHO = "/".join(MARA)
DAAN = "kestrel-metrics/daan-visser"
ADDRESSES = ["sam@example.com", "sam@mail.example.com", "kim@example.com", "lee@example.com"]
B_PASSWORD = "bbbb cccc dddd eeee"
C_PASSWORD = "cccc dddd eeee ffff"
SUBJECT = "A question about Lindenhof Data"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("a test reached for the network")
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    for module, name in ((smtplib, "SMTP"), (smtplib, "SMTP_SSL"), (imaplib, "IMAP4_SSL")):
        monkeypatch.setattr(module, name, refuse)
    monkeypatch.setenv("HERMITCRM_SEND_PASSWORD", GOOD_PASSWORD)
    monkeypatch.setenv("HERMITCRM_SEND_PASSWORD_A", GOOD_PASSWORD)   # a, once not the heir
    monkeypatch.setenv("HERMITCRM_SEND_PASSWORD_B", B_PASSWORD)
    monkeypatch.setenv("HERMITCRM_SEND_PASSWORD_C", C_PASSWORD)
    monkeypatch.setattr(seqrun, "STEP_LOCK_WAIT", 0.0)


def two(a=None, **b):
    """a: the heir, the same account as send_from; b: another mailbox."""
    return [{"id": "a", "from": "sam@mail.example.com", "heir": True, **(a or {})},
            {"id": "b", "from": "kim@example.com", **b}]


def folder(tmp_path, boxes=None, name="crm"):
    cfg = {"my_addresses": ADDRESSES}
    if boxes is not None:
        cfg["mailboxes"] = boxes
    root, store, settings = make_folder(tmp_path, cfg, name=name)
    prepare(root, store)
    write_trial(root)
    return root, store, settings


def configure(root, store, **values):
    set_config_values(root / "config.toml", values)
    store.load()


def enrol(store, who=WHO):
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [who], now=NOW), now=NOW)
    return e


def approved(store, who=WHO, when=NOW):
    e = seqrun.approve(store, enrol(store, who).id, now=when)
    seqrun.run(store.root, now=when, store=store)
    return enrolments.get(store.root, e.id)


def item(root, e, n):
    return outreach.get_item(root, enrolments.get(root, e.id).step_at(n).item)


def tick(root, store, when, smtp, imap):
    return sendqueue.due(root, now=when, store=store, smtp_factory=smtp.factory,
                         imap_factory=imap.factory)


def froms(smtp):
    return [str(m["From"]) for m in smtp.sent]


def walk_to_step_3(root, store, e, smtp, imap, start):
    """Days forward until step 3 goes (or is held); the call step is skipped on the way."""
    clock = start
    for _ in range(16):
        clock += timedelta(days=1)
        seqrun.run(root, now=clock, store=store)
        third = item(root, e, 3)
        if third.state == "queued":
            when = third.send_at or clock
            tick(root, store, when, smtp, imap)
            seqrun.run(root, now=when + timedelta(minutes=3), store=store)
        if item(root, e, 3).state == "sent" or enrolments.get(root, e.id).state != "active":
            return clock
    return clock


def sent_before(root, store, company, contact, when, mailbox, item_id, email=""):
    """An email the app sent from `mailbox` on `when`: the interaction and its item."""
    saved, store.on_write = store.on_write, None
    try:
        if contact not in store.get(company).contacts:
            store.create_contact(company, "Jonas", "Weber", email=email)
        it = store.create_interaction(company, "email", "out", "Hello", contact=contact,
                                      date=when, source="outreach", body="Hi\n")
        outreach.write_item(root, outreach.Item(
            id=item_id, state="sent", channel="email", company=company, contact=contact,
            subject="Hello", body="Hi\n", mailbox=mailbox, sent=when, sent_with=it.id,
            created=when))
    finally:
        store.on_write = saved
    store.load()
    return it


def queued_for(root, store, company_slug, box, n, when):
    """`n` queued items of another company going from `box` at `when`."""
    for k in range(n):
        outreach.write_item(root, outreach.Item(
            id=f"q-{box}-{company_slug}-{k}-{when:%d}", state="queued", channel="email",
            company=company_slug, contact=next(iter(store.get(company_slug).contacts)),
            subject="Hi", body="Hi\n", mailbox=box, created=NOW, ready=NOW, queued=NOW,
            send_at=when, send_hash="x"))


def hand_enrolment(root, company, contact, state="active", mailbox=""):
    e = Enrolment(id=enrolments.new_id(root, NOW, "trial", company, contact), state=state,
                  sequence="trial", company=company, contact=contact, mailbox=mailbox,
                  created=NOW, approved=NOW if state in ("active", "paused") else None)
    enrolments.write(root, e)
    return e


class ByHost:
    """Two IMAP servers: the one for `host`, and the default for every other host."""

    def __init__(self, host, other, default):
        self.host, self.other, self.default = host, other, default

    def factory(self, host, port=993, timeout=None):
        server = self.other if host == self.host else self.default
        return server.factory(host, port, timeout)


# ------------------------------------------------------------------ pick at approval


def test_two_contacts_of_one_company_get_the_same_mailbox(tmp_path):
    root, store, settings = folder(tmp_path, two())
    # b last wrote to Lindenhof a month ago (another contact): Mara's enrolment goes from b
    sent_before(root, store, MARA[0], "jonas-weber", NOW - timedelta(days=31), "b", "old-b",
                email="jonas@lindenhof-data.example.com")
    e = seqrun.approve(store, enrol(store).id, now=NOW)
    assert e.mailbox == "b"
    assert [item(root, e, n).mailbox for n in (1, 3)] == ["b", "b"]
    for n in (1, 3):                    # stamped with the box: still approved
        it = item(root, e, n)
        assert it.send_hash == send.approval_hash(store, it)
    roster = mailboxes.load(load_config(root))
    state = send.SendState.load(root)
    smap = mailboxes.sent_map(store)
    # an open enrolment of the company decides first: Mara's (b), for Jonas
    assert mailboxes.pick(store, roster, state, "main", MARA[0], NOW, smap).id == "b"
    # an open enrolment with an empty mailbox counts as the heir's, over the last sender
    root2, store2, _ = folder(tmp_path, two(), name="heir")
    sent_before(root2, store2, MARA[0], "jonas-weber", NOW - timedelta(days=31), "b", "old-b",
                email="jonas@lindenhof-data.example.com")
    hand_enrolment(root2, MARA[0], MARA[1], mailbox="")
    pick = mailboxes.pick(store2, mailboxes.load(load_config(root2)),
                          send.SendState.load(root2), "main", MARA[0], NOW,
                          mailboxes.sent_map(store2))
    assert pick.id == "a"
    # two open enrolments of the company: the one approved last decides
    older = hand_enrolment(root2, MARA[0], "jonas-weber", mailbox="b")
    older.approved = NOW - timedelta(days=3)
    enrolments.write(root2, older)
    newer = enrolments.every(root2)
    assert {e.mailbox for e in newer} == {"", "b"}
    assert mailboxes.pick(store2, mailboxes.load(load_config(root2)),
                          send.SendState.load(root2), "main", MARA[0], NOW,
                          mailboxes.sent_map(store2)).id == "a"      # "" (the heir), newer
    # the company's box paused: the lowest load of the boxes that may send instead
    state.pause_box("b", send.AUTH, "535 b refused", NOW)
    assert mailboxes.pick(store, roster, send.SendState.load(root), "main", MARA[0],
                          NOW, smap).id == "a"


def test_the_lowest_load_box_is_picked(tmp_path):
    boxes = [*two(), {"id": "c", "from": "lee@example.com"},
             {"id": "d", "from": "sam@example.com", "pool": "other"}]
    root, store, settings = folder(tmp_path, boxes)
    soon, later = NOW + timedelta(days=1), NOW + timedelta(days=10)
    queued_for(root, store, "bluefin-analytics", "a", 2, soon)
    queued_for(root, store, "copperleaf-studio", "b", 1, soon)
    queued_for(root, store, "driftwood-media", "b", 3, later)        # past seven days
    send.SendState.load(root).pause_box("c", send.AUTH, "535 c refused", NOW)
    roster = mailboxes.load(load_config(root))
    smap = mailboxes.sent_map(store)

    def pick():
        return mailboxes.pick(store, roster, send.SendState.load(root), "main",
                              "kestrel-metrics", NOW, smap).id

    assert pick() == "b"                                 # c (empty) is paused, d is another pool
    send.SendState.load(root).resume_box("c")
    assert pick() == "c"
    for box in ("a", "b", "c"):                          # none usable: the lowest load anyway
        send.SendState.load(root).pause_box(box, send.AUTH, f"535 {box} refused", NOW)
    assert pick() == "c"
    assert mailboxes.pick(store, roster, send.SendState.load(root), "nowhere",
                          "kestrel-metrics", NOW, smap) is None
    # an approved enrolment's planned mail counts: the next company goes elsewhere
    root, store, settings = folder(tmp_path, two(), name="planned")
    first = approved(store)
    assert first.mailbox == "a"                          # a tie: by id
    second = seqrun.approve(store, enrol(store, DAAN).id, now=NOW)
    assert second.mailbox == "b"


def test_an_empty_pool_refuses_approval(tmp_path):
    root, store, settings = folder(tmp_path, two(a={"pool": "other"}, pool="other"))
    e = enrol(store)
    before = {p: p.read_bytes() for p in (root / "outreach").glob("*.md")}
    with pytest.raises(sequences.SequenceError) as caught:
        seqrun.approve(store, e.id, now=NOW)
    assert str(caught.value) == ("not approved: no mailbox in pool 'main' "
                                 "(Settings > Sending > Mailboxes)")
    assert enrolments.get(root, e.id).state == "review"
    assert {p: p.read_bytes() for p in (root / "outreach").glob("*.md")} == before


def test_approve_without_mailboxes_writes_no_mailbox(tmp_path, monkeypatch):
    def never(*args, **kwargs):
        raise AssertionError("no mailbox is picked without a mailboxes list")
    monkeypatch.setattr(mailboxes, "pick", never)
    root, store, settings = folder(tmp_path)
    e = seqrun.approve(store, enrol(store).id, now=NOW)
    assert e.mailbox == ""
    for n in (1, 3):
        text = (root / "outreach" / f"{item(root, e, n).id}.md").read_text(encoding="utf-8")
        assert "mailbox" not in text
        it = item(root, e, n)
        assert it.send_hash == send.item_hash(it, "mara@lindenhof-data.example.com")
    assert "\nmailbox:\n" in (root / enrolments.get(root, e.id).path).read_text(encoding="utf-8")
    # the first tick pins nothing and writes no send state
    smtp, imap = FakeSmtp(), FakeImap()
    tick(root, store, item(root, e, 1).send_at, smtp, imap)
    assert "pinned" not in git(root, "log", "--format=%s")
    assert "mailbox" not in (root / "outreach" / f"{item(root, e, 3).id}.md").read_text(
        encoding="utf-8")


# ------------------------------------------------------------------ the heir moves


def test_a_change_of_heir_after_approval_never_sends_from_the_new_heir(tmp_path):
    root, store, settings = folder(tmp_path, two())
    e = approved(store)
    daan = approved(store, DAAN)
    assert (e.mailbox, item(root, e, 1).mailbox, item(root, e, 3).mailbox) == ("a", "a", "a")
    assert daan.mailbox == "b"
    configure(root, store, mailboxes=[{"id": "a", "from": "sam@mail.example.com"},
                                      {"id": "b", "from": "kim@example.com", "heir": True}])
    smtp, imap = FakeSmtp(), FakeImap()
    first = item(root, e, 1)
    lines = tick(root, store, first.send_at, smtp, imap)
    assert item(root, e, 1).state == "sent", lines
    assert froms(smtp)[0] == "Sam Example <sam@mail.example.com>"
    # a leaves the list: Mara's step 3 is held, never sent from b (the heir)
    configure(root, store, mailboxes=[{"id": "b", "from": "kim@example.com", "heir": True}])
    walk_to_step_3(root, store, e, smtp, imap, first.send_at)
    mara = [m for m in smtp.sent if "mara@" in str(m["To"])]
    assert froms(smtp).count("Sam Example <sam@mail.example.com>") == len(mara) == 1
    third = item(root, e, 3)
    assert third.state == "planned" and third.mailbox == "a"
    assert third.send_error == mailboxes.GONE.format("a")
    assert enrolments.get(root, e.id).state == "paused"


def test_mail_approved_before_the_list_is_pinned_on_the_first_tick(tmp_path):
    root, store, settings = folder(tmp_path)
    e = approved(store)
    daan = approved(store, DAAN)
    assert item(root, e, 1).mailbox == "" and item(root, e, 3).mailbox == ""
    # Daan's first mail was changed by hand after approval: it must stay unapproved
    edited = item(root, daan, 1)
    old_hash = edited.send_hash
    path = root / "outreach" / f"{edited.id}.md"
    path.write_text(path.read_text(encoding="utf-8").replace("handle onboarding",
                                                             "handle billing"), encoding="utf-8")
    configure(root, store, mailboxes=two())
    smtp, imap = FakeSmtp(), FakeImap()
    first = item(root, e, 1)
    tick(root, store, first.send_at, smtp, imap)
    subjects = git(root, "log", "--format=%s").splitlines()
    pins = [s for s in subjects if s.startswith("send: pinned")]
    assert pins == ["send: pinned 4 queued mails to their mailbox"], subjects
    third = item(root, e, 3)
    assert third.mailbox == "a" and third.send_hash == send.approval_hash(store, third)
    assert enrolments.get(root, e.id).mailbox == "a"
    assert item(root, e, 1).state == "sent" and item(root, e, 1).mailbox == "a"
    daan1 = item(root, daan, 1)
    assert daan1.mailbox == "a" and daan1.send_hash == old_hash
    assert daan1.send_hash != send.approval_hash(store, daan1)          # still unapproved
    # the heir moves to b: Mara's step 3 still goes from a
    configure(root, store, mailboxes=[{"id": "a", "from": "sam@mail.example.com"},
                                      {"id": "b", "from": "kim@example.com", "heir": True}])
    walk_to_step_3(root, store, e, smtp, imap, first.send_at)
    mara = [str(m["From"]) for m in smtp.sent if "mara@" in str(m["To"])]
    assert mara == ["Sam Example <sam@mail.example.com>"] * 2


# ------------------------------------------------------------------ move


def test_move_needs_a_reapproval_and_starts_a_new_thread(tmp_path):
    root, store, settings = folder(tmp_path, two())
    e = approved(store)
    smtp, imap = FakeSmtp(), FakeImap()
    first = item(root, e, 1)
    tick(root, store, first.send_at, smtp, imap)
    seqrun.run(root, now=first.send_at + timedelta(minutes=3), store=store)
    assert froms(smtp) == ["Sam Example <sam@mail.example.com>"]
    assert item(root, e, 3).subject == f"Re: {SUBJECT}"
    lines: list[str] = []
    moved = seqrun.move_mailbox(store, e.id, "b", now=NOW + timedelta(hours=1), report=lines)
    assert moved.mailbox == "b" and enrolments.get(root, e.id).mailbox == "b"
    third = item(root, e, 3)
    assert third.mailbox == "b" and third.subject == SUBJECT and not third.follows
    assert enrolments.get(root, e.id).step_at(3).thread == "new"
    assert item(root, e, 1).mailbox == "a"                       # what went out stays
    assert [i.id for i in seqrun.changed_items(store, e.id)] == [third.id]
    assert any("new thread" in line and "Re: " in line for line in lines), lines
    paused = enrolments.get(root, e.id)               # the note names the move
    assert (paused.state, paused.stop_note) == ("paused", seqrun.MOVED_NOTE.format("b"))
    assert git(root, "log", "-1", "--format=%s").strip() == f"sequence: {e.id} moved to mailbox b"
    seqrun.reapprove(store, e.id, now=NOW + timedelta(hours=1))
    assert enrolments.get(root, e.id).state == "active"      # Approve again resumes it
    walk_to_step_3(root, store, e, smtp, imap, first.send_at)
    assert froms(smtp) == ["Sam Example <sam@mail.example.com>", "Sam Example <kim@example.com>"]
    second = smtp.sent[1]
    assert second["In-Reply-To"] is None and second["References"] is None
    assert second["Subject"] == SUBJECT


def _attempt(root, e, n, message_id, mailbox=None):
    """Step n was being sent when Hermit stopped: a Message-ID on disk, no result."""
    it = item(root, e, n)
    it.message_id, it.send_tries = message_id, 1
    if mailbox is not None:
        it.mailbox = mailbox
    outreach.write_item(root, it)
    return it


def test_move_checks_sent_in_the_old_box_first(tmp_path):
    # found in a's Sent: logged as sent; the rest moves
    root, store, settings = folder(tmp_path, two())
    e = approved(store)
    tried = _attempt(root, e, 1, "<tried@mail.example.com>")
    imap = FakeImap()
    imap.deliver("[Gmail]/Sent Mail", raw_mail("sam@mail.example.com",
                                               "mara@lindenhof-data.example.com", SUBJECT,
                                               message_id=tried.message_id), NOW)
    lines: list[str] = []
    seqrun.move_mailbox(store, e.id, "b", now=NOW, imap_factory=imap.factory, report=lines)
    assert imap.logins[0][0] == "sam@mail.example.com"
    one = item(root, e, 1)
    assert one.state == "sent" and one.mailbox == "a"
    assert any(i.message_id == tried.message_id
               for i in store.get(MARA[0]).interactions)
    third = item(root, e, 3)
    assert third.mailbox == "b" and third.subject == SUBJECT
    assert any("in Sent" in line for line in lines), lines
    # not found: the attempt is put back and the first mail itself moves
    root, store, settings = folder(tmp_path, two(), name="notfound")
    e = approved(store)
    _attempt(root, e, 1, "<lost@mail.example.com>")
    seqrun.move_mailbox(store, e.id, "b", now=NOW, imap_factory=FakeImap().factory)
    one = item(root, e, 1)
    assert (one.state, one.message_id, one.mailbox) == ("planned", "", "b")
    assert one.subject == SUBJECT and not one.queued and not one.send_at
    assert one.id in [i.id for i in seqrun.changed_items(store, e.id)]
    # tried before the list existed (mailbox ""): looked up with send_* (the base account)
    root, store, settings = folder(tmp_path, name="before")
    e = approved(store)
    tried = _attempt(root, e, 1, "<old@mail.example.com>")
    configure(root, store, mailboxes=[{"id": "a", "from": "kim@example.com", "heir": True},
                                      {"id": "b", "from": "lee@example.com"}])
    imap = FakeImap()
    imap.deliver("[Gmail]/Sent Mail", raw_mail("sam@mail.example.com",
                                               "mara@lindenhof-data.example.com", SUBJECT,
                                               message_id=tried.message_id), NOW)
    seqrun.move_mailbox(store, e.id, "b", now=NOW, imap_factory=imap.factory)
    assert [user for user, _ in imap.logins] == ["sam@mail.example.com"]
    assert item(root, e, 1).state == "sent"


def test_move_of_an_unreadable_old_box_needs_i_checked(tmp_path):
    root, store, settings = folder(tmp_path, two())
    e = approved(store)
    tried = _attempt(root, e, 1, "<tried@mail.example.com>")
    head = git(root, "rev-parse", "HEAD")
    # a's login is paused: its Sent is not asked (no login with a refused password)
    send.SendState.load(root).pause_box("a", send.AUTH, "535 a refused", NOW)
    quiet = FakeImap()
    with pytest.raises(sequences.SequenceError, match="its login is paused.*Move with I checked"):
        seqrun.move_mailbox(store, e.id, "b", now=NOW, imap_factory=quiet.factory)
    assert quiet.logins == [] and git(root, "rev-parse", "HEAD") == head
    send.SendState.load(root).resume_box("a")
    bad = FakeImap(login_errors={"sam@mail.example.com": imap_error()})
    with pytest.raises(sequences.SequenceError) as caught:
        seqrun.move_mailbox(store, e.id, "b", now=NOW, imap_factory=bad.factory)
    assert "check Sent in sam@mail.example.com yourself, then Move with I checked" in str(
        caught.value)
    assert git(root, "rev-parse", "HEAD") == head
    assert (item(root, e, 1).message_id, item(root, e, 1).mailbox) == (tried.message_id, "a")
    seqrun.move_mailbox(store, e.id, "b", checked=True, now=NOW, imap_factory=bad.factory)
    one = item(root, e, 1)
    assert (one.state, one.message_id, one.mailbox) == ("planned", "", "b")
    # the box that tried it is gone from the list: the same
    root, store, settings = folder(tmp_path, [*two(), {"id": "c", "from": "lee@example.com"}],
                                   name="gone")
    e = approved(store)
    _attempt(root, e, 1, "<gone@example.com>", mailbox="c")
    configure(root, store, mailboxes=two())
    with pytest.raises(sequences.SequenceError, match="Move with I checked"):
        seqrun.move_mailbox(store, e.id, "b", now=NOW, imap_factory=FakeImap().factory)
    seqrun.move_mailbox(store, e.id, "b", checked=True, now=NOW)
    assert (item(root, e, 1).message_id, item(root, e, 1).mailbox) == ("", "b")
    # refusals: an unknown box, another pool, a closed enrolment
    with pytest.raises(sequences.SequenceError, match="no mailbox 'z'"):
        seqrun.move_mailbox(store, e.id, "z", now=NOW)
    seqrun.stop(store, e.id)
    with pytest.raises(sequences.SequenceError, match="stopped"):
        seqrun.move_mailbox(store, e.id, "a", now=NOW)
    root, store, settings = folder(tmp_path, two(pool="other"), name="pool")
    e = approved(store)
    with pytest.raises(sequences.SequenceError, match="pool"):
        seqrun.move_mailbox(store, e.id, "b", now=NOW)


def test_a_reply_in_an_earlier_box_holds_the_next_step(tmp_path):
    root, store, settings = folder(tmp_path, two(imap_host="imap.example.org"))
    sent_before(root, store, MARA[0], "jonas-weber", NOW - timedelta(days=31), "b", "old-b",
                email="jonas@lindenhof-data.example.com")
    e = approved(store)
    assert e.mailbox == "b"
    imap_a, imap_b = FakeImap(), FakeImap()
    imap = ByHost("imap.example.org", imap_b, imap_a)
    smtp = FakeSmtp()
    first = item(root, e, 1)
    tick(root, store, first.send_at, smtp, imap)
    seqrun.run(root, now=first.send_at + timedelta(minutes=3), store=store)
    assert froms(smtp) == ["Sam Example <kim@example.com>"]
    seqrun.move_mailbox(store, e.id, "a", now=first.send_at + timedelta(hours=1),
                        imap_factory=imap.factory)
    seqrun.reapprove(store, e.id, now=first.send_at + timedelta(hours=1))
    clock = first.send_at
    while item(root, e, 3).state != "queued":
        clock += timedelta(days=1)
        seqrun.run(root, now=clock, store=store)
        assert clock < first.send_at + timedelta(days=16)
    third = item(root, e, 3)
    assert third.mailbox == "a"
    # Mara answered step 1 in b's mailbox; a's is empty: asking a alone would send
    imap_b.deliver("[Gmail]/All Mail", raw_mail("mara@lindenhof-data.example.com",
                                                "kim@example.com", f"Re: {SUBJECT}"),
                   clock.date())
    bad_b = ByHost("imap.example.org", FakeImap(login_error=imap_error()), imap_a)
    out = send.deliver(store, third.id, settings=settings, now=third.send_at,
                       smtp_factory=smtp.factory, imap_factory=bad_b.factory)
    assert out.kind == "held" and out.detail.startswith("could not read mailbox b for replies")
    assert len(smtp.sent) == 1
    assert enrolments.get(root, e.id).state == "paused"
    seqrun.resume(store, e.id)
    seqrun.run(root, now=clock, store=store)
    third = item(root, e, 3)
    out = send.deliver(store, third.id, settings=settings, now=third.send_at or clock,
                       smtp_factory=smtp.factory, imap_factory=imap.factory)
    assert out.kind == "held" and "they wrote to you" in out.detail, out
    assert len(smtp.sent) == 1
    e = enrolments.get(root, e.id)
    assert (e.state, e.stop_reason) == ("stopped", "replied")


# ------------------------------------------------------------------ the page and the CLI


def client_for(root):
    app = create_app(root, {**load_config(root), "push_enabled": False})
    app.state.setup_redirected = True
    app.state.store.clock = lambda: NOW
    return TestClient(app, follow_redirects=False)


def flash(response) -> str:
    return QueryParams(URL(response.headers["location"]).query).get("flash", "")


def test_needs_you_lists_an_enrolment_waiting_on_its_mailbox(tmp_path, capsys):
    root, store, settings = folder(tmp_path, two())
    e = approved(store)
    send.SendState.load(root).pause_box("a", send.AUTH, "535 a refused", NOW)
    roster = mailboxes.load(load_config(root))
    assert seqrun.mailbox_wait(store, e, roster, send.SendState.load(root), NOW) == (
        "waiting on mailbox a: 535 a refused")
    rows = seqtoday.items(store, load_config(root), NOW.date())
    needs = [r for r in rows if r.kind == seqtoday.SEQ_NEEDS]
    assert needs and needs[0].count == 1
    client = client_for(root)
    page = client.get("/sequences?tab=needs").text
    assert "waiting on mailbox a: 535 a refused" in page
    assert f'action="/sequences/{e.id}/move"' in page
    assert '<option value="b">' in page and '<option value="a">' not in page
    tabs = client.get("/sequences?tab=active").text
    assert "Mailbox" in tabs and ">a<" in tabs
    # without the CSRF token nothing moves
    refused = client.post(f"/sequences/{e.id}/move", data={"mailbox": "b"})
    assert refused.status_code == 403
    assert enrolments.get(root, e.id).mailbox == "a"
    done = client.post(f"/sequences/{e.id}/move",
                       data={"csrf_token": client.app.state.csrf_token, "mailbox": "b",
                             "back": "/sequences?tab=needs"})
    assert done.status_code == 303 and flash(done).startswith("Moved to mailbox b"), flash(done)
    assert enrolments.get(root, e.id).mailbox == "b" and item(root, e, 1).mailbox == "b"
    page = client.get("/sequences?tab=needs").text
    assert "Read and approve again" in page
    # the CLI: the same move back
    assert cli.main(["--data", str(root), "sequence", "move", e.id, "--mailbox", "c"]) == 1
    assert "no mailbox 'c'" in capsys.readouterr().err
    send.SendState.load(root).resume_box("a")
    code = cli.main(["--data", str(root), "sequence", "move", e.id, "--mailbox", "a"])
    out = capsys.readouterr().out
    assert code == 0 and out.startswith(f"moved: {e.id} to mailbox a"), out
    assert enrolments.get(root, e.id).mailbox == "a"


def test_without_a_list_there_is_nothing_to_move_or_wait_for(tmp_path):
    root, store, settings = folder(tmp_path)
    e = approved(store)
    roster = mailboxes.load(load_config(root))
    assert seqrun.mailbox_wait(store, e, roster, send.SendState.load(root), NOW) == ""
    with pytest.raises(sequences.SequenceError, match="no mailboxes list"):
        seqrun.move_mailbox(store, e.id, "b", now=NOW)


def test_open_work_names_what_a_box_still_has(tmp_path):
    root, store, settings = folder(tmp_path, two())
    e = approved(store)
    roster = mailboxes.load(load_config(root))
    lines = mailboxes.open_work(store, roster, "a", mailboxes.sent_map(store))
    assert any(e.id in line for line in lines), lines
    assert any(item(root, e, 1).id in line for line in lines), lines
    assert mailboxes.open_work(store, roster, "b", mailboxes.sent_map(store)) == []


def test_a_list_pins_on_the_first_tick_with_nothing_due_or_sending_paused(tmp_path):
    for name, extra in (("idle", {}), ("paused", {"send_paused": True})):
        root, store, settings = folder(tmp_path, name=name)
        e = approved(store)
        first = item(root, e, 1)
        configure(root, store, mailboxes=two(), **extra)
        imap = FakeImap()
        lines = tick(root, store, first.send_at - timedelta(minutes=30), FakeSmtp(), imap)
        assert not any(line.startswith("sent") for line in lines), lines
        pins = [m for m in git(root, "log", "--format=%s").splitlines()
                if m.startswith("send: pinned")]
        assert pins == ["send: pinned 2 queued mails to their mailbox"], (name, lines)
        assert [item(root, e, n).mailbox for n in (1, 3)] == ["a", "a"]
        assert enrolments.get(root, e.id).mailbox == "a"
        third = item(root, e, 3)
        assert third.send_hash == send.approval_hash(store, third)
        tick(root, store, first.send_at - timedelta(minutes=27), FakeSmtp(), imap)
        assert git(root, "log", "--format=%s").count("send: pinned") == 1   # once


def test_a_box_without_an_incoming_server_still_asks_the_others(tmp_path):
    from send_fakes import ready_item
    root, store, settings = folder(tmp_path, two(a={"imap_host": ""},
                                                 imap_host="imap.example.org"))
    sent_before(root, store, *MARA, NOW - timedelta(days=31), "b", "old-b")
    ready_item(root, store, item_id="fresh", mailbox="a", ready=NOW)
    sendqueue.schedule(store, ["fresh"], None, NOW)
    when = outreach.get_item(root, "fresh").send_at or NOW
    smtp = FakeSmtp()
    bad = ByHost("imap.example.org", FakeImap(login_error=imap_error()), FakeImap())
    out = send.deliver(store, "fresh", settings=settings, now=when, smtp_factory=smtp.factory,
                       imap_factory=bad.factory)
    assert out.kind == "held" and out.detail.startswith("could not read mailbox b"), out
    sendqueue.schedule(store, ["fresh"], None, NOW)
    imap_b = FakeImap()
    imap_b.deliver("[Gmail]/All Mail", raw_mail("mara@lindenhof-data.example.com",
                                                "kim@example.com", "Re: Hello"), NOW)
    out = send.deliver(store, "fresh", settings=settings, now=when, smtp_factory=smtp.factory,
                       imap_factory=ByHost("imap.example.org", imap_b, FakeImap()).factory)
    assert out.kind == "held" and "they wrote to you" in out.detail, out
    assert smtp.sent == []


def test_a_move_with_every_try_in_sent_needs_no_approval(tmp_path):
    root, store, settings = folder(tmp_path, two())
    e = approved(store)
    one = item(root, e, 1)                       # step 1 was skipped by hand earlier
    one.state = "skipped"
    outreach.write_item(root, one)
    tried = _attempt(root, e, 3, "<third@mail.example.com>")
    seqrun.pause(store, e.id, mailboxes.SENT_ELSEWHERE.format("sam@mail.example.com"))
    imap = FakeImap()
    imap.deliver("[Gmail]/Sent Mail", raw_mail("sam@mail.example.com",
                                               "mara@lindenhof-data.example.com", "Re: x",
                                               message_id=tried.message_id), NOW)
    lines: list[str] = []
    moved = seqrun.move_mailbox(store, e.id, "b", now=NOW, imap_factory=imap.factory,
                                report=lines)
    assert item(root, e, 3).state == "sent"
    assert (moved.state, moved.stop_note) == ("active", ""), lines
    assert seqrun.changed_items(store, e.id) == []
    assert any("resumed" in line for line in lines), lines


def test_i_checked_needs_the_code_on_the_command_line_and_a_tick_on_the_page(tmp_path, capsys):
    root, store, settings = folder(tmp_path, two())
    e = approved(store)
    tried = _attempt(root, e, 1, "<tried@mail.example.com>")
    send.SendState.load(root).pause_box("a", send.AUTH, "535 a refused", NOW)
    head = git(root, "rev-parse", "HEAD")
    args = ["--data", str(root), "sequence", "move", e.id, "--mailbox", "b", "--checked"]
    assert cli.main(args) == 1
    printed = capsys.readouterr()
    out = printed.out + printed.err
    code = seqrun.tries_code([item(root, e, 1)])
    assert tried.message_id in out and f"--checked {code}" in out, out
    assert git(root, "rev-parse", "HEAD") == head and item(root, e, 1).message_id
    assert cli.main([*args[:-1], "--checked", "wrong123"]) == 1
    assert git(root, "rev-parse", "HEAD") == head
    capsys.readouterr()
    assert cli.main([*args, code]) == 0, capsys.readouterr()
    assert (item(root, e, 1).message_id, item(root, e, 1).mailbox) == ("", "b")
    # the page: a person ticks "I checked" (with the CSRF token)
    root, store, settings = folder(tmp_path, two(), name="page")
    e = approved(store)
    _attempt(root, e, 1, "<page@mail.example.com>")
    send.SendState.load(root).pause_box("a", send.AUTH, "535 a refused", NOW)
    client = client_for(root)
    page = client.get(f"/sequences/{e.id}").text
    assert 'name="checked"' in page
    shown = seqrun.tries_code([item(root, e, 1)])
    assert f'name="shown" value="{shown}"' in page        # the code of the tries shown
    token = client.app.state.csrf_token
    refused = client.post(f"/sequences/{e.id}/move", data={"csrf_token": token, "mailbox": "b"})
    assert "Move with I checked" in flash(refused) and item(root, e, 1).message_id
    done = client.post(f"/sequences/{e.id}/move",
                       data={"csrf_token": token, "mailbox": "b", "checked": "1",
                             "shown": shown})
    assert flash(done).startswith("Moved to mailbox b"), flash(done)
    assert (item(root, e, 1).message_id, item(root, e, 1).mailbox) == ("", "b")


def test_i_checked_on_the_page_covers_only_the_tries_it_showed(tmp_path):
    root, store, settings = folder(tmp_path, two())
    e = approved(store)
    _attempt(root, e, 1, "<shown@mail.example.com>")
    send.SendState.load(root).pause_box("a", send.AUTH, "535 a refused", NOW)
    client = client_for(root)
    page = client.get(f"/sequences/{e.id}").text
    shown = seqrun.tries_code([item(root, e, 1)])
    assert f'name="shown" value="{shown}"' in page
    token = client.app.state.csrf_token
    _attempt(root, e, 1, "<later@mail.example.com>")      # a new try after the page was shown
    head = git(root, "rev-parse", "HEAD")
    refused = client.post(f"/sequences/{e.id}/move",
                          data={"csrf_token": token, "mailbox": "b", "checked": "1",
                                "shown": shown})
    assert "changed since you read them" in flash(refused), flash(refused)
    assert item(root, e, 1).message_id == "<later@mail.example.com>"
    assert item(root, e, 1).mailbox != "b" and git(root, "rev-parse", "HEAD") == head
    # no code at all (a form from before this field, or made up): refused too
    bare = client.post(f"/sequences/{e.id}/move",
                       data={"csrf_token": token, "mailbox": "b", "checked": "1"})
    assert "changed since you read them" in flash(bare), flash(bare)


# ------------------------------------------------------------------ the final review


def test_an_enrolment_in_review_has_no_mailbox_for_its_company_yet(tmp_path):
    root, store, settings = folder(tmp_path, two())
    sent_before(root, store, MARA[0], "jonas-weber", NOW - timedelta(days=31), "b", "old-b",
                email="jonas@lindenhof-data.example.com")
    roster = mailboxes.load(load_config(root))

    def pick():
        return mailboxes.pick(store, roster, send.SendState.load(root), "main", MARA[0], NOW,
                              mailboxes.sent_map(store)).id

    # in review or preparing (mailbox still empty): not "the heir's"; b, the last sender
    for state in ("review", "preparing"):
        e = hand_enrolment(root, MARA[0], MARA[1], state=state, mailbox="")
        assert pick() == "b", state
        (root / "sequences" / f"{e.id}.md").unlink()
    hand_enrolment(root, MARA[0], MARA[1], state="paused", mailbox="")
    assert pick() == "a"                                 # a running one still counts


def _reply_guard(tmp_path, name, boxes, reply_in):
    """Mara was written to before the list (no mailbox on that mail); now a mail to
    her goes from b. `reply_in`: which IMAP server ("gmail", "example") holds her
    reply. Returns (outcome, the IMAP logins per host)."""
    from send_fakes import ready_item
    root, store, settings = folder(tmp_path, boxes, name=name)
    sent_before(root, store, *MARA, NOW - timedelta(days=31), "", "old")
    ready_item(root, store, item_id="fresh", mailbox="b", ready=NOW)
    sendqueue.schedule(store, ["fresh"], None, NOW)
    when = outreach.get_item(root, "fresh").send_at or NOW
    gmail, other = FakeImap(), FakeImap()
    held = gmail if reply_in == "gmail" else other
    held.deliver("[Gmail]/All Mail", raw_mail("mara@lindenhof-data.example.com",
                                              "sam@mail.example.com", "Re: Hello"), NOW)
    out = send.deliver(store, "fresh", settings=settings, now=when, smtp_factory=FakeSmtp().factory,
                       imap_factory=ByHost("imap.example.org", other, gmail).factory)
    return out, [u for u, _ in gmail.logins], [u for u, _ in other.logins]


def test_the_reply_guard_for_mail_from_before_the_list_asks_the_box_on_its_account(tmp_path):
    # a is the send_* account, not the heir; b (the heir) sends now: a is asked too
    out, gmail, other = _reply_guard(
        tmp_path, "same", [{"id": "a", "from": "sam@mail.example.com"},
                           {"id": "b", "from": "kim@example.com", "heir": True,
                            "imap_host": "imap.example.org"}], "gmail")
    assert out.kind == "held" and "they wrote to you" in out.detail, out
    assert "sam@mail.example.com" in gmail
    # no box is the send_* account: the old mail is no box's, and nobody else is asked
    out, gmail, other = _reply_guard(
        tmp_path, "none", [{"id": "a", "from": "lee@example.com", "heir": True,
                            "imap_host": "imap.example.org"},
                           {"id": "b", "from": "kim@example.com"}], "example")
    assert out.kind == "sent", out
    assert other == [] and gmail == ["kim@example.com"]


def test_a_box_that_wrote_to_them_but_is_not_read_is_skipped(tmp_path):
    from send_fakes import ready_item
    # b has no incoming server: not read, so it does not hold a's mail
    root, store, settings = folder(tmp_path, two(imap_host=""))
    sent_before(root, store, *MARA, NOW - timedelta(days=31), "b", "old-b")
    ready_item(root, store, item_id="fresh", mailbox="a", ready=NOW)
    sendqueue.schedule(store, ["fresh"], None, NOW)
    when = outreach.get_item(root, "fresh").send_at or NOW
    imap = FakeImap()
    out = send.deliver(store, "fresh", settings=settings, now=when,
                       smtp_factory=FakeSmtp().factory, imap_factory=imap.factory)
    assert out.kind == "sent", out
    assert [u for u, _ in imap.logins] == ["sam@mail.example.com"]
    # a box whose login is paused is read again later: it holds the mail meanwhile
    root, store, settings = folder(tmp_path, two(imap_host="imap.example.org"), name="paused")
    sent_before(root, store, *MARA, NOW - timedelta(days=31), "b", "old-b")
    ready_item(root, store, item_id="fresh", mailbox="a", ready=NOW)
    sendqueue.schedule(store, ["fresh"], None, NOW)
    when = outreach.get_item(root, "fresh").send_at or NOW
    send.SendState.load(root).pause_box("b", send.AUTH, "535 b refused", NOW)
    out = send.deliver(store, "fresh", settings=settings, now=when,
                       smtp_factory=FakeSmtp().factory, imap_factory=FakeImap().factory)
    assert out.kind == "held" and out.detail.startswith("could not read mailbox b"), out
