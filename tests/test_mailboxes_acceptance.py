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

"""Sequences phase 5 acceptance (roadmap, "Phase 5: Mailboxes"), one test per line:
no key sends as before; three mailboxes at 35 a day share 90 sequence mails to 30
companies, each company on one mailbox; a failed login pauses one mailbox only and
its enrolments wait under Needs you; a list added to a folder that sent before keeps
the ramp and the running thread's address; two entries with one login stop sending
with a plain message; a follow-up outside a sequence goes from the mailbox that sent
the first mail. And: with a list, send_from is not needed.

Enrolment, approval, the sequence runner and the send tick run as they do for real;
SMTP and IMAP are the in-memory fakes of send_fakes.py (a failed login is a per-user
login error), so no mail leaves and no password is real. Every company, person and
address is made up, on example.com or example.org."""

from __future__ import annotations

import imaplib
import json
import smtplib
import socket
from collections import Counter, defaultdict
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from outreach_fakes import git
from send_fakes import (GOOD_PASSWORD, MARA, FakeImap, FakeSmtp, auth_error, make_folder,
                        ready_item)
from sequence_fakes import prepare, write_trial

from hermitcrm import enrolments, mailboxes, outreach, send, sendqueue, seqrun, seqtoday
from hermitcrm import setup as st
from hermitcrm.setup import set_config_values
from hermitcrm.store import load_config
from hermitcrm.web import create_app

MON = datetime(2026, 10, 19, 8, 0)         # a Monday, before the send window
WHO = "/".join(MARA)
ADDRESSES = ["sam@example.com", "sam@mail.example.com", "kim@example.com", "lee@example.com",
             "ash@example.org"]
B_PASSWORD = "bbbb cccc dddd eeee"
C_PASSWORD = "cccc dddd eeee ffff"

# One email, so an enrolment ends once it is sent and the company's next contact
# can be enrolled the same day.
HELLO = '''
[[sequence]]
id = "hello"
name = "Hello: one email"

  [[sequence.step]]
  type = "email"
  wait_days = 0
  text = "template"
  subject = "A question about {company}"
  body = "Hi {first},\\n\\nHow does {company} handle onboarding today?\\n\\n{owner_first_name}\\n"
'''


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("a test reached for the network")
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    for module, name in ((smtplib, "SMTP"), (smtplib, "SMTP_SSL"), (imaplib, "IMAP4_SSL")):
        monkeypatch.setattr(module, name, refuse)
    monkeypatch.setenv("HERMITCRM_SEND_PASSWORD", GOOD_PASSWORD)
    monkeypatch.setenv("HERMITCRM_SEND_PASSWORD_A", GOOD_PASSWORD)
    monkeypatch.setenv("HERMITCRM_SEND_PASSWORD_B", B_PASSWORD)
    monkeypatch.setenv("HERMITCRM_SEND_PASSWORD_C", C_PASSWORD)
    monkeypatch.setattr(seqrun, "STEP_LOCK_WAIT", 0.0)


def commit(root, message):
    git(root, "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", message)


def folder(tmp_path, boxes=None, name="crm", sequence=None, **config):
    cfg = {"my_addresses": ADDRESSES, **config}
    if boxes is not None:
        cfg["mailboxes"] = boxes
    root, store, settings = make_folder(tmp_path, cfg, name=name)
    prepare(root, store)
    write_trial(root, *([sequence] if sequence else []))
    commit(root, "setup")
    store.load()
    return root, store, settings


def configure(root, store, **values):
    set_config_values(root / "config.toml", values)
    commit(root, "config")
    store.load()


def two(**b):
    """a: the heir, the same account as send_from; b: another mailbox."""
    return [{"id": "a", "from": "sam@mail.example.com", "heir": True},
            {"id": "b", "from": "kim@example.com", **b}]


def companies(root, store, n, contacts=1, prefix="Fernhollow Works"):
    """`n` new open-stage companies, each on its own domain, with `contacts` emailable
    people each. Returns {company slug: [contact slug, ...]}. One commit."""
    saved, store.on_write = store.on_write, None
    made = {}
    try:
        for k in range(1, n + 1):
            company = store.create_company(f"{prefix} {k:02d}", stage="prospect",
                                           website=f"https://fern{k:02d}.example.com")
            made[company.slug] = []
            for j in range(contacts):
                first = ("Alex", "Bo", "Cato", "Dana")[j]
                person = store.create_contact(company.slug, first, f"Example{k:02d}",
                                              title="Head of Sales", language="en",
                                              email=f"{first.lower()}@fern{k:02d}.example.com")
                made[company.slug].append(person.slug)
    finally:
        store.on_write = saved
    commit(root, "companies")
    store.load()
    return made


def enrol_all(store, sequence, refs, when):
    plan = seqrun.preview(store, sequence, refs, now=when)
    assert not plan.left_out, [(r.company, r.contact, r.reason) for r in plan.left_out]
    return seqrun.enrol(store, plan, now=when)


def approve_and_run(store, made, when):
    for e in made:
        seqrun.approve(store, e.id, now=when)
    seqrun.run(store.root, now=when, store=store)
    return [enrolments.get(store.root, e.id) for e in made]


def item(root, e, n):
    return outreach.get_item(root, enrolments.get(root, e.id).step_at(n).item)


def tick(root, store, when, smtp, imap):
    return sendqueue.due(root, now=when, store=store, smtp_factory=smtp.factory,
                         imap_factory=imap.factory)


def send_queue(root, store, smtp, imap, until, rounds=5):
    """Tick at each queued mail's planned time, in order, until nothing is queued
    before `until` (the planner keeps a time once given, so the times are read once
    a round)."""
    for _ in range(rounds):
        times = sorted({i.send_at for i in sendqueue.queued_items(root)
                        if i.send_at is not None and i.send_at <= until})
        if not times:
            return
        for when in times:
            tick(root, store, when, smtp, imap)
    raise AssertionError("the queue did not empty")


def address(msg) -> str:
    return str(msg["From"]).rpartition("<")[2].rstrip(">")


def froms(smtp):
    return [str(m["From"]) for m in smtp.sent]


# ------------------------------------------------------------------ no key


def test_no_key_plans_and_sends_as_before(tmp_path):
    root, store, settings = folder(tmp_path)
    e = approve_and_run(store, enrol_all(store, "trial", [WHO], MON), MON)[0]
    first = item(root, e, 1)
    assert first.state == "queued" and first.send_at is not None and first.mailbox == ""
    # the plan is the one-mailbox plan of before: no roster, no per-box configs
    result = sendqueue.plan_now(store, settings, MON)
    assert result.roster.implicit and result.boxes is None and result.sent_map == {}
    smtp, imap = FakeSmtp(), FakeImap()
    lines = tick(root, store, first.send_at, smtp, imap)
    assert any(line.startswith("sent: ") for line in lines), lines       # no "mailbox x: "
    assert froms(smtp) == ["Sam Example <sam@mail.example.com>"]
    assert [entry[2] for entry in smtp.logins] == ["sam@mail.example.com"]
    # nothing about mailboxes is written anywhere
    assert e.mailbox == "" and item(root, e, 1).mailbox == ""
    for n in (1, 3):
        text = (root / "outreach" / f"{item(root, e, n).id}.md").read_text(encoding="utf-8")
        assert "mailbox" not in text
    state = root / ".git" / "hermitcrm-send.json"
    assert not state.exists() or "boxes" not in json.loads(state.read_text(encoding="utf-8"))
    assert "boxes" not in sendqueue.status(store, settings, first.send_at)
    subjects = git(root, "log", "--format=%s")
    assert "pinned" not in subjects and "mailbox" not in subjects


# ------------------------------------------------------------------ 90 mails, three boxes


def test_three_boxes_at_35_share_90_mails_and_keep_a_company_on_one(tmp_path):
    boxes = [{"id": "a", "from": "sam@mail.example.com", "heir": True, "daily_cap": 35,
              "ramp": []},
             {"id": "b", "from": "kim@example.com", "daily_cap": 35, "ramp": []},
             {"id": "c", "from": "lee@example.com", "daily_cap": 35, "ramp": []}]
    root, store, settings = folder(tmp_path, boxes, sequence=HELLO,
                                   send_company_gap_hours=0)
    made = companies(root, store, 30, contacts=4)
    slugs = sorted(made)
    # Two months ago a wrote to 20 of the companies (to their fourth person), so the
    # company rule sends those from a: 60 mails, more than a's 35 a day.
    saved, store.on_write = store.on_write, None
    long_ago = MON - timedelta(days=60)
    for n, slug in enumerate(slugs[:20]):
        it = store.create_interaction(slug, "email", "out", "Hello", contact=made[slug][3],
                                      date=long_ago, source="outreach", body="Hi\n")
        outreach.write_item(root, outreach.Item(
            id=f"old-{n:02d}", state="sent", channel="email", company=slug,
            contact=made[slug][3], subject="Hello", body="Hi\n", mailbox="a", sent=long_ago,
            sent_with=it.id, created=long_ago))
    store.on_write = saved
    commit(root, "sent before")
    store.load()

    # The send job's day, event by event: tick at the next planned time, let the
    # runner finish what went out, and enrol the next person of each company that
    # has no open enrolment any more (a company is in one sequence at a time).
    smtp, imap = FakeSmtp(), FakeImap()
    taken = {slug: 0 for slug in slugs}

    def enrol_free(when):
        busy = {e.company for e in enrolments.every(root) if e.is_open}
        refs = [f"{s}/{made[s][taken[s]]}" for s in slugs if s not in busy and taken[s] < 3]
        if not refs:
            return
        for e in approve_and_run(store, enrol_all(store, "hello", refs, when), when):
            assert e.state == "active" and item(root, e, 1).state == "queued", e.id
            taken[e.company] += 1

    enrol_free(MON)
    clock = MON
    for _ in range(200):
        times = [i.send_at for i in sendqueue.queued_items(root) if i.send_at is not None]
        if not times:
            break
        clock = min(times)
        tick(root, store, clock, smtp, imap)
        clock += timedelta(minutes=1)
        seqrun.run(root, now=clock, store=store)
        enrol_free(clock)
    assert not [e for e in enrolments.every(root) if e.is_open]
    assert set(taken.values()) == {3}

    assert len(smtp.sent) == 90
    sent = [i for i in outreach.items(root) if i.state == "sent" and i.enrolment]
    assert len(sent) == 90
    per_box_day = Counter((i.mailbox, i.sent.date()) for i in sent)
    assert max(per_box_day.values()) <= 35, per_box_day
    # a had 60 to send, enough to fill Monday: the cap held it at 35, the rest Tuesday
    assert per_box_day[("a", MON.date())] == 35
    assert sum(n for (box, _), n in per_box_day.items() if box == "a") == 60
    # the contacts of one company on one mailbox, the same address in every From
    by_company = defaultdict(set)
    for msg in smtp.sent:
        to = str(msg["To"])
        by_company[to.rpartition("@")[2].rstrip(">")].add(address(msg))
    assert len(by_company) == 30 and all(len(v) == 1 for v in by_company.values()), by_company
    by_box = defaultdict(set)
    for i in sent:
        by_box[i.company].add(i.mailbox)
    assert all(by_box[s] == {"a"} for s in slugs[:20])
    assert {next(iter(by_box[s])) for s in slugs[20:]} == {"b", "c"}
    # each box logged in as itself
    users = {entry[2] for entry in smtp.logins}
    assert users == {"sam@mail.example.com", "kim@example.com", "lee@example.com"}


# ------------------------------------------------------------------ one login fails


def client_for(root):
    app = create_app(root, {**load_config(root), "push_enabled": False}, clock=lambda: MON)
    app.state.setup_redirected = True
    return TestClient(app, follow_redirects=False)


def test_a_failed_login_pauses_one_mailbox_and_its_enrolments_wait_under_needs_you(tmp_path):
    root, store, settings = folder(tmp_path, two(), sequence=HELLO)
    made = companies(root, store, 3)
    refs = [f"{slug}/{people[0]}" for slug, people in sorted(made.items())]
    es = approve_and_run(store, enrol_all(store, "hello", refs[:2], MON), MON)
    on_a, on_b = sorted(es, key=lambda e: e.mailbox)
    assert (on_a.mailbox, on_b.mailbox) == ("a", "b")             # the lower load each time
    smtp = FakeSmtp(login_errors={"kim@example.com": auth_error()})
    imap = FakeImap()
    when = max(item(root, e, 1).send_at for e in es)
    lines = tick(root, store, when, smtp, imap)
    state = send.SendState.load(root)
    assert not state.paused                                       # sending as a whole goes on
    assert state.boxes["b"]["kind"] == send.AUTH
    assert any(line.startswith("mailbox b: paused: ") for line in lines), lines
    assert froms(smtp) == ["Sam Example <sam@mail.example.com>"]
    assert item(root, on_a, 1).state == "sent" and item(root, on_b, 1).state == "queued"
    # b's enrolment waits under Needs you, with Move; a's does not
    config = load_config(root)
    needs = [r for r in seqtoday.items(store, config, when.date()) if r.kind == seqtoday.SEQ_NEEDS]
    assert needs and needs[0].count == 1
    client = client_for(root)
    page = client.get("/sequences?tab=needs").text
    assert on_b.id in page and on_a.id not in page
    assert "waiting on mailbox b: " in page and "Username and Password not accepted" in page
    assert f'action="/sequences/{on_b.id}/move"' in page
    banner = send.send_banner(root, config, when)
    assert banner["box"] == "b" and banner["message"].startswith("kim@example.com: ")
    # the others send: the next company goes to a (b may not send) and goes out
    third = approve_and_run(store, enrol_all(store, "hello", refs[2:], when), when)[0]
    assert third.mailbox == "a"
    tick(root, store, item(root, third, 1).send_at, smtp, imap)
    assert froms(smtp) == ["Sam Example <sam@mail.example.com>"] * 2
    assert item(root, third, 1).state == "sent"
    assert item(root, on_b, 1).state == "queued"                  # held back, not dropped
    assert sum(1 for entry in smtp.logins if entry[2] == "kim@example.com") == 1


# ------------------------------------------------------------------ a list arrives later


def walk_to_step_3(root, store, e, smtp, imap, start):
    """Days forward until step 3 of the trial goes; the call step is skipped on the way."""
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


class NoKeychain:
    """subprocess.run for the Settings functions: nothing is ever stored."""

    def __call__(self, args, **kw):
        raise AssertionError(f"no password is saved in this test: {args}")


def add_box(root, store, form):
    result = st.save_mailbox(root, form, "", runner=NoKeychain(), platform="linux", env={},
                             store=store)
    assert result.ok, result.errors
    store.load()
    return result


def test_a_list_on_a_folder_that_sent_before_keeps_the_ramp_and_the_thread(tmp_path,
                                                                           monkeypatch):
    monkeypatch.delenv("HERMITCRM_SEND_PASSWORD_A")       # the heir uses the old password
    root, store, settings = folder(tmp_path)
    [slug] = companies(root, store, 1)
    first_send = MON - timedelta(days=15)                  # ramp week 3: 30 a day
    saved, store.on_write = store.on_write, None
    for n in range(3):
        when = first_send + timedelta(days=n)
        it = store.create_interaction(slug, "email", "out", "Hello",
                                      contact=next(iter(store.get(slug).contacts)),
                                      date=when, source="outreach", body="Hi\n")
        outreach.write_item(root, outreach.Item(
            id=f"before-{n}", state="sent", channel="email", company=slug,
            contact=it.contact, subject="Hello", body="Hi\n", sent=when, sent_with=it.id,
            created=when))
    store.on_write = saved
    commit(root, "sent before")
    store.load()
    e = approve_and_run(store, enrol_all(store, "trial", [WHO], MON), MON)[0]
    smtp, imap = FakeSmtp(), FakeImap()
    first = item(root, e, 1)
    tick(root, store, first.send_at, smtp, imap)
    first = item(root, e, 1)
    assert first.state == "sent" and froms(smtp) == ["Sam Example <sam@mail.example.com>"]
    assert send.cap_status(store, settings, first.send_at) == (1, 30)

    # the list, made in Settings: the first mailbox is the Sending account, the heir
    add_box(root, store, {"id": "a", "from_addr": "sam@mail.example.com"})
    add_box(root, store, {"id": "b", "from_addr": "kim@example.com"})
    roster = mailboxes.load(load_config(root))
    assert roster.heir == "a" and not roster.problems
    rows = {r["id"]: r for r in mailboxes.health(
        store, roster, send.settings_from_config(load_config(root)), send.SendState.load(root),
        first.send_at)}
    assert (rows["a"]["week"], rows["a"]["count"], rows["a"]["cap"]) == (3, 1, 30)
    assert (rows["b"]["week"], rows["b"]["count"], rows["b"]["cap"]) == (1, 0, 10)

    # the running thread's next email goes from the address that started it
    walk_to_step_3(root, store, e, smtp, imap, first.send_at)
    third = item(root, e, 3)
    assert third.state == "sent" and third.mailbox == "a"
    assert froms(smtp) == ["Sam Example <sam@mail.example.com>"] * 2
    assert smtp.sent[1]["In-Reply-To"] == first.message_id
    assert enrolments.get(root, e.id).mailbox == "a"
    assert {(user, pw) for _, _, user, pw in smtp.logins} == {
        ("sam@mail.example.com", GOOD_PASSWORD.replace(" ", ""))}


# ------------------------------------------------------------------ one login, two entries


def test_two_entries_with_one_login_stop_sending_with_a_plain_message(tmp_path):
    root, store, settings = folder(tmp_path, two(), sequence=HELLO)
    e = approve_and_run(store, enrol_all(store, "hello", [WHO], MON), MON)[0]
    assert e.mailbox == "a"
    # a hand edit of config.toml: c logs in as b does
    configure(root, store, mailboxes=[*two(), {"id": "c", "from": "lee@example.com",
                                               "smtp_user": "kim@example.com"}])
    problem = ("the mailboxes in config.toml have a problem: entry 3 ('c'): the smtp_user "
               "kim@example.com is used by 'b' too")
    smtp, imap = FakeSmtp(), FakeImap()
    when = item(root, e, 1).send_at
    lines = tick(root, store, when, smtp, imap)
    assert lines[-1] == problem, lines
    assert smtp.connections == 0 and item(root, e, 1).state == "queued"
    # reading is not stopped: the boxes that load cleanly are still read for replies
    assert {user for user, _ in imap.logins} == {"sam@mail.example.com", "kim@example.com"}
    info = sendqueue.status(store, send.settings_from_config(load_config(root)), when)
    assert ("mailboxes: entry 3 ('c'): the smtp_user kim@example.com is used by 'b' too"
            in info["problems"])
    # fixed: the mail goes
    configure(root, store, mailboxes=two())
    tick(root, store, when + timedelta(minutes=3), smtp, imap)
    assert froms(smtp) == ["Sam Example <sam@mail.example.com>"]


# ------------------------------------------------------------------ a follow-up outside


def test_a_follow_up_outside_a_sequence_goes_from_the_box_that_sent_the_first(tmp_path):
    root, store, settings = folder(tmp_path, two(), sequence=HELLO)
    made = companies(root, store, 2)
    refs = [f"{slug}/{people[0]}" for slug, people in sorted(made.items())]
    es = approve_and_run(store, enrol_all(store, "hello", refs, MON), MON)
    on_b = next(e for e in es if e.mailbox == "b")
    smtp, imap = FakeSmtp(), FakeImap()
    send_queue(root, store, smtp, imap, until=MON + timedelta(days=1))
    first = item(root, on_b, 1)
    assert first.state == "sent"
    seqrun.run(root, now=MON + timedelta(days=1), store=store)
    assert enrolments.get(root, on_b.id).state != "active"
    # days later a follow-up is drafted by hand, outside any sequence: it names no mailbox
    later = MON + timedelta(days=5)
    ready_item(root, store, item_id="fu", kind="follow-up", follows=first.sent_with,
               company=on_b.company, contact=on_b.contact, subject=f"Re: {first.subject}",
               body="Hi Alex,\n\nDid my note reach you?\n\nSam\n", ready=later)
    commit(root, "follow-up")
    result = sendqueue.schedule(store, ["fu"], None, later)
    assert result.scheduled, result.refused
    fu = outreach.get_item(root, "fu")
    assert fu.mailbox == "b"                    # pinned to its thread's mailbox in the queue
    tick(root, store, fu.send_at, smtp, imap)
    fu = outreach.get_item(root, "fu")
    assert fu.state == "sent" and fu.mailbox == "b"
    assert str(smtp.sent[-1]["From"]) == "Sam Example <kim@example.com>"
    assert smtp.sent[-1]["In-Reply-To"] == first.message_id


# ------------------------------------------------------------------ send_from with a list


def test_a_list_sends_without_send_from_and_no_list_still_needs_it(tmp_path):
    root, store, settings = folder(tmp_path, two(), sequence=HELLO)
    configure(root, store, send_from="", owner_email="")
    settings = send.settings_from_config(load_config(root))
    assert settings.from_addr == "" and settings.missing == ""
    e = approve_and_run(store, enrol_all(store, "hello", [WHO], MON), MON)[0]
    first = item(root, e, 1)
    assert first.state == "queued" and first.mailbox == "a"
    smtp, imap = FakeSmtp(), FakeImap()
    tick(root, store, first.send_at, smtp, imap)
    assert item(root, e, 1).state == "sent"
    assert froms(smtp) == ["Sam Example <sam@mail.example.com>"]
    assert sendqueue.status(store, settings, first.send_at)["missing"] == ""
    assert send.send_test(root, smtp_factory=smtp.factory, imap_factory=imap.factory,
                          now=first.send_at, box_id="b").ok
    # without the list the same settings are refused, as before
    root, store, _ = folder(tmp_path, name="nolist")
    configure(root, store, send_from="", owner_email="")
    missing = "no sending address: set send_from (or owner_email) in Settings > Sending"
    assert send.settings_from_config(load_config(root)).missing == missing
    ready_item(root, store, item_id="r-1")
    commit(root, "ready")
    with pytest.raises(outreach.OutreachError, match="no sending address"):
        sendqueue.schedule(store, ["r-1"], None, MON)
    assert tick(root, store, MON + timedelta(hours=2), FakeSmtp(), FakeImap())[-1] == missing
