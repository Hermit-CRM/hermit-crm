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

"""Task 2 of sequences phase 5 (spec 6.8): the sent history and the planner per
mailbox. Cap, ramp and minimum gap count per mailbox; the company spread is shared.
Nothing here sends mail. Monday 19 October 2026 is the day the tests start on."""

from __future__ import annotations

import dataclasses
import json
import socket
from collections import Counter
from datetime import datetime, timedelta

import pytest
from outreach_fakes import git
from send_fakes import GOOD_PASSWORD, make_folder, ready_item

from hermitcrm import mailboxes, outreach, send, sendplan, sendqueue, setup
from hermitcrm.sendplan import PlanConfig, Sent, Slot
from hermitcrm.store import load_config

MON = datetime(2026, 10, 19, 8, 0)       # a Monday
TUE = MON + timedelta(days=1)
CFG = PlanConfig()
OPT_OUT = "If this is not for you, tell me and I will not write again."
BODY = ("Hi Pat,\n\nThe second office this autumn caught my eye. Where does it hurt most "
        "right now: pipeline, conversion or deal size?\n\nSam\n\n" + OPT_OUT + "\n")
ADDRESSES = ["sam@example.com", "sam@mail.example.com", "kim@example.com", "lee@example.com"]


def cap(n, ramp=()):
    return dataclasses.replace(CFG, daily_cap=n, ramp=tuple(ramp))


def slots(n, boxes, start=0, **kw):
    """n slots, each for its own company, shared round robin over `boxes`."""
    return [Slot(id=f"i{k:03d}", company=f"co{k}", queued=MON + timedelta(seconds=k),
                 mailbox=boxes[(k - start) % len(boxes)], **kw)
            for k in range(start, start + n)]


def per_box_day(plan, queue):
    box = {s.id: s.mailbox for s in queue}
    return Counter((box[i], t.date()) for i, t in plan.items())


# ------------------------------------------------------------------ the planner


def test_three_boxes_at_35_plan_at_most_35_each_a_day():
    boxes = {b: cap(35) for b in "abc"}
    queue = slots(90, "abc")
    plan = sendplan.plan(queue, [], MON, CFG, boxes)
    assert len(plan) == 90
    assert {t.date() for t in plan.values()} == {MON.date()}
    assert all(n <= 35 for n in per_box_day(plan, queue).values())
    # 40 a box: 35 each on Monday, the rest on Tuesday
    queue = slots(120, "abc")
    counts = per_box_day(sendplan.plan(queue, [], MON, CFG, boxes), queue)
    assert {k: v for k, v in counts.items() if k[1] == MON.date()} == \
        {(b, MON.date()): 35 for b in "abc"}
    assert {k: v for k, v in counts.items() if k[1] == TUE.date()} == \
        {(b, TUE.date()): 5 for b in "abc"}


def test_the_company_spread_is_shared_across_boxes():
    boxes = {"a": cap(35), "b": cap(35)}
    queue = [Slot("x1", "acme", queued=MON, mailbox="a"),
             Slot("x2", "acme", queued=MON + timedelta(seconds=1), mailbox="b"),
             Slot("y1", "other", domain="shared.example.org", queued=MON, mailbox="a"),
             Slot("y2", "else", domain="shared.example.org", queued=MON, mailbox="b")]
    plan = sendplan.plan(queue, [], MON, CFG, boxes)
    assert abs(plan["x2"] - plan["x1"]) >= timedelta(hours=24)
    assert abs(plan["y2"] - plan["y1"]) >= timedelta(hours=24)
    # a mail box b sent an hour ago holds box a's next mail to that company
    sent = [Sent(MON - timedelta(hours=1), "acme", mailbox="b")]
    plan = sendplan.plan([Slot("z", "acme", queued=MON, mailbox="a")], sent, MON, CFG, boxes)
    assert plan["z"] >= MON - timedelta(hours=1) + timedelta(hours=24)


def test_a_full_box_does_not_hold_up_another():
    boxes = {"a": cap(5), "b": cap(5)}
    queue = slots(15, "a") + slots(3, "b", start=15)
    # and a kept time of box a on Wednesday does not push box b's new mail either
    wed = datetime(2026, 10, 21, 10, 0)
    queue.insert(0, Slot("kept", "keepco", queued=MON - timedelta(days=1), send_at=wed,
                         mailbox="a"))
    plan = sendplan.plan(queue, [], MON, CFG, boxes)
    assert plan["kept"] == wed
    assert [plan[f"i{k:03d}"].date() for k in (15, 16, 17)] == [MON.date()] * 3
    assert max(plan[f"i{k:03d}"] for k in range(15)).date() > MON.date() + timedelta(days=1)


def test_ramp_is_per_box():
    boxes = {"a": cap(50, (10, 20, 30, 40)), "b": cap(50, (10, 20, 30, 40))}
    sent = [Sent(MON - timedelta(days=21), "old", mailbox="a")]      # a is in week 4
    queue = slots(120, "ab")
    counts = per_box_day(sendplan.plan(queue, sent, MON, CFG, boxes), queue)
    assert counts[("a", MON.date())] == 40
    assert counts[("b", MON.date())] == 10


def test_a_box_cap_is_counted_per_local_day():
    boxes = {"a": cap(5), "b": cap(5)}
    mon_late, tue_early = datetime(2026, 10, 19, 23, 59), datetime(2026, 10, 20, 0, 1)
    sent = ([Sent(mon_late, f"s{k}", mailbox="a") for k in range(5)]
            + [Sent(tue_early, f"t{k}", mailbox="b") for k in range(5)])
    queue = slots(10, "ab")
    counts = per_box_day(sendplan.plan(queue, sent, TUE, CFG, boxes), queue)
    assert counts[("a", TUE.date())] == 5            # Monday's 23:59 is Monday's
    assert counts[("b", TUE.date())] == 0            # Tuesday's 00:01 fills Tuesday
    assert counts[("b", TUE.date() + timedelta(days=1))] == 5


def test_a_slot_of_an_unknown_box_is_not_planned():
    boxes = {"a": cap(35)}
    queue = [Slot("x", "c1", mailbox="a"), Slot("y", "c2", mailbox="zz"),
             Slot("z", "c3", mailbox="")]
    assert set(sendplan.plan(queue, [], MON, CFG, boxes)) == {"x"}


def test_no_mailboxes_plans_as_before():
    queue = [Slot(f"i{k}", f"co{k % 7}", queued=MON + timedelta(seconds=k)) for k in range(40)]
    sent = [Sent(MON - timedelta(days=9, hours=k), f"co{k}") for k in range(6)]
    plain = sendplan.plan(queue, sent, MON, CFG)
    assert sendplan.plan(queue, sent, MON, CFG, None) == plain
    # a mailbox on the slots or the history changes nothing without `boxes`
    tagged = [dataclasses.replace(s, mailbox="a") for s in queue]
    assert sendplan.plan(tagged, [dataclasses.replace(s, mailbox="b") for s in sent],
                         MON, CFG) == plain


# ---------------------------------------------------------------- the folder


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("a test reached for the network")
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setenv("HERMITCRM_SEND_PASSWORD", GOOD_PASSWORD)


def two(**b):
    return [{"id": "a", "from": "sam@mail.example.com", "heir": True},
            {"id": "b", "from": "kim@example.com", **b}]


def folder(tmp_path, boxes=None, **config):
    cfg = {"my_addresses": ADDRESSES, **config}
    if boxes is not None:
        cfg["mailboxes"] = boxes
    root, store, settings = make_folder(tmp_path, cfg)
    path = root / "MESSAGING.md"
    path.write_text(path.read_text(encoding="utf-8").replace(
        "approaches:", f"opt_out: {OPT_OUT}\napproaches:", 1), encoding="utf-8")
    commit(root, "setup")
    return root, store, settings


def commit(root, message):
    git(root, "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", message)


def commits(root) -> int:
    return int(git(root, "rev-list", "--count", "HEAD"))


def many(root, store, boxes, start=0, **kw):
    """One ready email item per company, the mailbox ids taken round robin."""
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


def sent_mail(root, store, company, contact, when, mailbox=None, item_id=None):
    """An email the app sent: the interaction, and (with `mailbox`) the sent item
    whose `sent_with` it is."""
    saved, store.on_write = store.on_write, None
    try:
        it = store.create_interaction(company, "email", "out", "Hello", contact=contact,
                                      date=when, source="outreach", body="Hi\n")
        if mailbox is not None:
            outreach.write_item(root, outreach.Item(
                id=item_id or f"sent-{it.id}", state="sent", channel="email",
                company=company, contact=contact, subject="Hello", body="Hi\n",
                mailbox=mailbox, sent=when, sent_with=it.id, created=when))
    finally:
        store.on_write = saved
    return it


def settings_of(root, box_id):
    config = load_config(root)
    base = send.settings_from_config(config)
    return mailboxes.settings_for(base, mailboxes.load(config, base).get(box_id))


def test_move_to_front_keeps_the_mailbox(tmp_path):
    root, store, settings = folder(tmp_path, two())
    ids = many(root, store, ["a", "a", "b", "b", "b"])
    sendqueue.schedule(store, ids, settings, MON)
    assert all(outreach.get_item(root, i).send_at for i in ids)
    sendqueue.move_to_front(store, ids[-1], settings, MON)
    b_times = {i: outreach.get_item(root, i).send_at for i in ids[2:]}
    assert all(b_times.values())                     # planned in box b, not dropped
    assert min(b_times, key=b_times.get) == ids[-1]


def test_the_dry_run_plans_like_replan(tmp_path):
    root, store, settings = folder(tmp_path, two(daily_cap=2, ramp=[]))
    first = many(root, store, ["b"])
    sendqueue.schedule(store, first, settings, MON)
    late = outreach.get_item(root, first[0])          # shown at 16:00: new mail queues after it
    late.send_at = datetime(2026, 10, 19, 16, 0)
    outreach.write_item(root, late)
    commit(root, "a later time")
    ids = many(root, store, ["a", "b", "a", "b", "b", ""], start=1)
    dry = sendqueue.schedule(store, ids, settings, MON, dry_run=True)
    real = sendqueue.schedule(store, ids, settings, MON)
    assert dry.times == real.times and len(real.times) == 6
    b_days = Counter(real.times[i].date() for i in ids if outreach.get_item(root, i).mailbox
                     == "b")
    assert b_days[MON.date()] == 1                   # box b already had one of its two today
    assert min(real.times[i] for i in ids if outreach.get_item(root, i).mailbox == "b") > \
        late.send_at
    res = sendqueue.plan_now(store, settings, MON)
    assert res.boxes is not None and set(res.boxes) == {"a", "b"}
    assert {i: res.times.get(i) for i in ids} == real.times


def test_the_heir_keeps_the_old_history(tmp_path):
    root, store, settings = folder(tmp_path)
    co = store.create_company("Old Co", country="NL")
    pat = store.create_contact(co.slug, "Pat", "Old", email="pat@oldco.example.org")
    sent_mail(root, store, co.slug, pat.slug, MON - timedelta(days=14))
    for k in range(11):          # sent before the list existed: no mailbox on the items
        sent_mail(root, store, co.slug, pat.slug, MON + timedelta(minutes=k),
                  mailbox="" if k % 2 else None)
    commit(root, "old sends")
    later = MON + timedelta(hours=2)
    assert send.cap_status(store, settings, later) == (11, 30)          # as before
    setup.set_config_values(root / "config.toml", {"mailboxes": two()})
    commit(root, "mailboxes")
    store.load()
    assert send.cap_status(store, settings_of(root, "a"), later) == (11, 30)
    assert send.cap_status(store, settings_of(root, "b"), later) == (0, 10)
    sent_mail(root, store, co.slug, pat.slug, MON + timedelta(minutes=30), mailbox="b")
    commit(root, "b sent")
    store.load()
    assert send.cap_status(store, settings_of(root, "a"), later) == (11, 30)
    assert send.cap_status(store, settings_of(root, "b"), later) == (1, 10)
    info = sendqueue.status(store, settings, later)
    assert [(b["id"], b["count"], b["cap"], b["paused"]) for b in info["boxes"]] == \
        [("a", 11, 30, ""), ("b", 1, 10, "")]


def _old_sends(root, store, n, start):
    """`n` mails the app sent before the list (no mailbox on them), to one company."""
    co = store.create_company("Old Co", country="NL")
    pat = store.create_contact(co.slug, "Pat", "Old", email="pat@oldco.example.org")
    sent_mail(root, store, co.slug, pat.slug, start - timedelta(days=14))
    for k in range(n):
        sent_mail(root, store, co.slug, pat.slug, start + timedelta(minutes=k),
                  mailbox="" if k % 2 else None)
    commit(root, "old sends")
    return co, pat


def test_the_old_history_stays_with_the_box_on_its_account_not_a_new_heir(tmp_path):
    # a is the send_* account (sam@mail.example.com) but no longer the heir; b is a
    # brand-new box made the heir: a keeps the old count and ramp, b starts at week 1
    root, store, settings = folder(tmp_path)
    _old_sends(root, store, 11, MON)
    setup.set_config_values(root / "config.toml", {"mailboxes": [
        {"id": "a", "from": "sam@mail.example.com"},
        {"id": "b", "from": "kim@example.com", "heir": True}]})
    commit(root, "mailboxes")
    store.load()
    later = MON + timedelta(hours=2)
    roster = mailboxes.load(load_config(root))
    assert (roster.heir, roster.pre_list) == ("b", "a")
    assert send.cap_status(store, settings_of(root, "a"), later) == (11, 30)    # week 3
    assert send.cap_status(store, settings_of(root, "b"), later) == (0, 10)     # week 1
    info = sendqueue.status(store, settings, later)
    assert [(b["id"], b["count"], b["cap"]) for b in info["boxes"]] == \
        [("a", 11, 30), ("b", 0, 10)]
    rows = mailboxes.health(store, roster, settings, send.SendState.load(root), later)
    assert [(r["id"], r["count"], r["week"]) for r in rows] == [("a", 11, 3), ("b", 0, 1)]


def test_old_history_of_an_account_no_box_has_counts_for_no_box_but_spreads(tmp_path):
    root, store, settings = folder(tmp_path)
    co, _ = _old_sends(root, store, 11, MON)
    setup.set_config_values(root / "config.toml", {"mailboxes": [
        {"id": "a", "from": "kim@example.com", "heir": True},
        {"id": "b", "from": "lee@example.com"}]})
    commit(root, "mailboxes")
    store.load()
    later = MON + timedelta(hours=2)
    roster = mailboxes.load(load_config(root))
    assert roster.pre_list == ""
    hist = mailboxes.history_for(roster, send.sent_history(store, mailboxes.sent_map(store)))
    assert {s.mailbox for s in hist} == {mailboxes.NO_BOX}
    # no box's cap or ramp: both at week 1 with nothing sent
    assert send.cap_status(store, settings_of(root, "a"), later) == (0, 10)
    assert send.cap_status(store, settings_of(root, "b"), later) == (0, 10)
    # the company the old account wrote to an hour ago is still spread (24 hours)
    kim = store.create_contact(co.slug, "Kim", "Old", email="kim@oldco.example.org")
    ready_item(root, store, item_id="again", company=co.slug, contact=kim.slug, body=BODY,
               mailbox="a")
    other = many(root, store, ["a"], start=50)
    sendqueue.schedule(store, ["again", *other], settings, later)
    last_old = MON + timedelta(minutes=10)
    again = outreach.get_item(root, "again").send_at
    assert again is not None and again >= last_old + timedelta(hours=24)
    assert outreach.get_item(root, other[0]).send_at.date() == MON.date()


def test_a_paused_box_is_planned_once_not_every_tick(tmp_path):
    root, store, settings = folder(tmp_path, two())
    ids = many(root, store, ["a", "b", "a", "b"])
    sendqueue.schedule(store, ids, settings, MON)
    assert all(outreach.get_item(root, i).send_at for i in ids)
    setup.set_config_values(root / "config.toml", {"mailboxes": two(paused=True)})
    commit(root, "pause b")
    before = commits(root)
    sendqueue.replan(store, settings, MON + timedelta(minutes=3))
    assert commits(root) == before + 1
    assert [outreach.get_item(root, i).send_at is None for i in ids] == \
        [False, True, False, True]
    sendqueue.replan(store, settings, MON + timedelta(minutes=6))
    assert commits(root) == before + 1               # nothing changed, nothing written
    info = sendqueue.status(store, settings, MON)
    assert [b["paused"] for b in info["boxes"]] == ["", "paused in config.toml"]


def test_no_mailboxes_plans_as_before_in_a_folder(tmp_path):
    root, store, settings = folder(tmp_path)
    ids = many(root, store, ["", "", ""])
    sendqueue.schedule(store, ids, settings, MON)
    res = sendqueue.plan_now(store, settings, MON)
    assert res.boxes is None and res.roster.implicit and res.sent_map == {}
    queue = [i for i in outreach.items(root) if i.state == "queued"]
    slots_ = [sendqueue._slot(store, i, i.send_at) for i in queue]
    assert res.times == sendplan.plan(slots_, send.sent_history(store), MON, settings.plan)
    assert "boxes" not in sendqueue.status(store, settings, MON)
    # the state file is written as before: no boxes key
    state = send.SendState.load(root)
    state.mark_scan(MON)
    assert "boxes" not in json.loads(state.path.read_text(encoding="utf-8"))


# ------------------------------------------------------ the box of an item


def test_the_box_of_an_item(tmp_path):
    root, store, settings = folder(tmp_path, two())
    roster = mailboxes.load(load_config(root))
    co = store.create_company("Thread Co", country="NL")
    pat = store.create_contact(co.slug, "Pat", "Thread", email="pat@thread.example.org")
    kim = store.create_contact(co.slug, "Kim", "Other", email="kim@thread.example.org")
    first = sent_mail(root, store, co.slug, pat.slug, MON - timedelta(days=5), mailbox="b")
    store.load()
    smap = mailboxes.sent_map(store)
    assert smap[first.id] == "b"
    hist = send.sent_history(store, smap)
    assert [s.mailbox for s in hist if s.company == co.slug] == ["b"]
    assert [s.mailbox for s in mailboxes.history_for(roster, [Sent(MON, "x"),
            Sent(MON, "y", mailbox="default"), Sent(MON, "z", mailbox="b")])] == ["a", "a", "b"]

    def box(**kw):
        found = mailboxes.item_box(roster, outreach.Item(id="x", company=co.slug, **kw),
                                   smap, store)
        return found.id if found else None

    assert box(mailbox="b") == "b" and box(mailbox="zz") is None
    assert box() == "a" and box(mailbox="default") == "a"
    assert box(kind="follow-up", follows=first.id) == "b"           # the box that sent it
    assert box(kind="follow-up", follows="unknown-id") == "a"
    assert box(kind="reply-to-interest", reply_to="r1", contact=pat.slug) == "b"
    assert box(kind="reply-to-interest", reply_to="r1", contact=kim.slug) == "b"   # company
    assert mailboxes.item_box(roster, outreach.Item(id="x", company="nobody", reply_to="r1"),
                              smap, store).id == "a"                 # nobody wrote: the heir


def test_usable_and_the_box_pause_in_the_state_file(tmp_path):
    root, store, settings = folder(tmp_path, two(paused=True))
    roster = mailboxes.load(load_config(root))
    state = send.SendState.load(root)
    assert state.boxes == {}
    assert mailboxes.usable(roster.get("a"), state, MON) == ""
    assert mailboxes.usable(roster.get("b"), state, MON) == "paused in config.toml"
    state.path.write_text(json.dumps({"paused": False, "boxes": {
        "a": {"kind": "auth", "message": "the login of a was refused", "since": "",
              "until": ""},
        "c": {"kind": "quota", "message": "c hit its quota", "since": "",
              "until": "2026-10-19T09:00"}}}), encoding="utf-8")
    state = send.SendState.load(root)
    assert state.box_paused("a", MON) == "the login of a was refused"
    assert state.box_paused("c", MON) == "c hit its quota"
    assert state.box_paused("c", MON + timedelta(hours=1)) == ""          # its until passed
    assert state.box_paused("b", MON) == ""
    assert mailboxes.usable(roster.get("a"), state, MON) == "the login of a was refused"
    configs = mailboxes.plan_configs(roster, settings, state, MON)
    assert configs == {}                            # a paused in the state, b in config
    state.save()                                    # the read side keeps what it read
    assert set(json.loads(state.path.read_text(encoding="utf-8"))["boxes"]) == {"a", "c"}
    # the implicit box mirrors the global Pause button; that is not a box pause
    without = {k: v for k, v in load_config(root).items() if k != "mailboxes"}
    plain = mailboxes.load({**without, "send_paused": True})
    assert plain.implicit and plain.boxes[0].paused
    assert mailboxes.usable(plain.boxes[0], send.SendState(root=root), MON) == ""
    assert mailboxes.plan_configs(plain, settings, state, MON) is None
    full = mailboxes.plan_configs(mailboxes.load(load_config(root) | {"mailboxes": two(
        daily_cap=7, ramp=[1])}), settings, send.SendState(root=root), MON)
    assert full["b"] == dataclasses.replace(settings.plan, daily_cap=7, ramp=(1,))
    assert full["a"] == settings.plan
