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

"""The approval fingerprint of a sequence's mail covers the From address of its
mailbox (sequences loose ends, item 1). A hand edit of a box's `from` in config.toml
after approval holds its mail; a stamp made before this change still sends; folders
without a mailboxes list, and LinkedIn and WhatsApp items, keep exactly the old hashes.
Every address is on example.com or example.org."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from send_fakes import MARA, NOW, FakeImap, FakeSmtp
from sequence_fakes import prepare_social
from test_seqrun_mailboxes import (configure, enrol, folder, item, no_network,  # noqa: F401
                                   tick, two)

from hermitcrm import enrolments, mailboxes, outreach, send, seqrun, sequences  # noqa: F401
from hermitcrm.store import load_config

ADDRESS = "mara@lindenhof-data.example.com"


def approved(store):
    return seqrun.approve(store, enrol(store).id, now=NOW)


def old_formula(store, it):
    """The fingerprint as every release before this one stamped it."""
    return send.item_hash(it, send._channel_address(store, it) if it.enrolment else "")


def test_the_fingerprint_names_the_from_address_of_the_box(tmp_path):
    root, store, settings = folder(tmp_path, two())
    e = approved(store)
    first = item(root, e, 1)
    assert first.mailbox == "a"
    assert first.send_hash == send.item_hash(first, ADDRESS, "sam@mail.example.com")
    assert first.send_hash != old_formula(store, first)
    assert send.approval_sender(store, first) == "sam@mail.example.com"
    # the sender is lowercased, and nothing is added when it is empty
    assert send.item_hash(first, ADDRESS, "SAM@mail.example.com") == first.send_hash
    assert send.item_hash(first, ADDRESS, "") == old_formula(store, first)


def test_a_hand_edit_of_the_from_address_after_approval_holds_the_mail(tmp_path):
    root, store, settings = folder(tmp_path, two())
    e = approved(store)
    # a's from changes by hand (its login stays the same account)
    configure(root, store, mailboxes=two(a={"from": "sam@example.com",
                                             "smtp_user": "sam@mail.example.com"}))
    first = item(root, e, 1)
    assert not send.approval_matches(store, first)
    assert {i.id for i in seqrun.changed_items(store, e.id)} == {
        item(root, e, 1).id, item(root, e, 3).id}
    assert seqrun.hand_over_check(store, first, NOW) == send.CHANGED_AFTER_APPROVAL
    seqrun.run(root, now=NOW, store=store)
    smtp, imap = FakeSmtp(), FakeImap()
    tick(root, store, item(root, e, 1).send_at or NOW, smtp, imap)
    assert smtp.sent == []
    held = item(root, e, 1)
    assert held.state != "sent"
    assert enrolments.get(root, e.id).stop_note == send.CHANGED_AFTER_APPROVAL
    # read and approved again: it goes, from the new address
    seqrun.reapprove(store, e.id, now=NOW)
    assert send.approval_matches(store, item(root, e, 1))
    assert item(root, e, 1).send_hash == send.item_hash(item(root, e, 1), ADDRESS,
                                                        "sam@example.com")


def test_a_stamp_from_before_the_change_still_sends(tmp_path):
    root, store, settings = folder(tmp_path, two())
    e = approved(store)
    seqrun.run(root, now=NOW, store=store)
    for n in (1, 3):                 # stamped as release 1.6.0 did: no From in it
        it = item(root, e, n)
        it.send_hash = old_formula(store, it)
        outreach.write_item(root, it)
        assert send.approval_matches(store, it)
    assert seqrun.changed_items(store, e.id) == []
    smtp, imap = FakeSmtp(), FakeImap()
    first = item(root, e, 1)
    lines = tick(root, store, first.send_at, smtp, imap)
    assert item(root, e, 1).state == "sent", lines
    assert [str(m["From"]) for m in smtp.sent] == ["Sam Example <sam@mail.example.com>"]


def test_pin_box_upgrades_an_old_stamp(tmp_path):
    root, store, settings = folder(tmp_path)          # approved before the list
    e = approved(store)
    third = item(root, e, 3)
    assert third.mailbox == "" and third.send_hash == old_formula(store, third)
    configure(root, store, mailboxes=two())
    third = item(root, e, 3)
    assert send.approval_matches(store, third)
    send.pin_box(store, third, "a")
    assert third.send_hash == send.item_hash(third, ADDRESS, "sam@mail.example.com")
    assert send.approval_matches(store, third)
    # an old stamp that already names its box gains the From address too
    root, store, settings = folder(tmp_path, two(), name="named")
    e = approved(store)
    it = item(root, e, 3)
    it.send_hash = old_formula(store, it)
    send.pin_box(store, it, "a")
    assert it.send_hash == send.item_hash(it, ADDRESS, "sam@mail.example.com")
    # one that did not match stays unapproved
    it.body += "changed by hand\n"
    stale = it.send_hash
    send.pin_box(store, it, "a")
    assert it.send_hash == stale and not send.approval_matches(store, it)


def test_move_still_needs_a_new_approval(tmp_path):
    root, store, settings = folder(tmp_path, two())
    e = approved(store)
    seqrun.move_mailbox(store, e.id, "b", now=NOW)
    for n in (1, 3):
        assert not send.approval_matches(store, item(root, e, n))
    assert len(seqrun.changed_items(store, e.id)) == 2
    seqrun.reapprove(store, e.id, now=NOW)
    third = item(root, e, 3)
    assert third.send_hash == send.item_hash(third, ADDRESS, "kim@example.com")


def test_without_a_list_every_hash_is_the_old_formula(tmp_path):
    root, store, settings = folder(tmp_path)
    e = approved(store)
    for n in (1, 3):
        it = item(root, e, n)
        assert send.approval_sender(store, it) == ""
        assert it.send_hash == send.approval_hash(store, it) == old_formula(store, it)
    # an item that names a box while there is no list: still no sender
    it = item(root, e, 3)
    it.mailbox = "a"
    assert send.approval_hash(store, it) == old_formula(store, it)
    # outside a sequence: the text and the address, whatever the list says
    configure(root, store, mailboxes=two())
    plain = outreach.Item(id="x", state="ready", channel="email", company=MARA[0],
                          contact=MARA[1], subject="Hi", body="Hi\n", mailbox="a")
    boxed = send.approval_hash(store, plain)
    plain.mailbox = "b"
    assert boxed == send.approval_hash(store, plain) == send.item_hash(plain, ADDRESS)
    assert boxed != send.text_hash("Hi", "Hi\n") == send.item_hash(plain)


def test_linkedin_and_whatsapp_hashes_are_unchanged_with_a_list(tmp_path):
    root, store, settings = folder(tmp_path, two())
    prepare_social(root, store)
    e = seqrun.approve(store, seqrun.enrol(store, seqrun.preview(
        store, "social", ["/".join(MARA)], now=NOW), now=NOW)[0].id, now=NOW)
    items = [outreach.get_item(root, s.item) for s in enrolments.get(root, e.id).steps
             if s.item]
    assert [i.channel for i in items] == ["email", "linkedin", "whatsapp", "linkedin"]
    for it in items[1:]:
        it.mailbox = it.mailbox or "a"       # even a box written by hand counts for nothing
        assert send.approval_sender(store, it) == ""
        assert send.approval_hash(store, it) == old_formula(store, it)
    assert items[0].send_hash == send.item_hash(items[0], ADDRESS, "sam@mail.example.com")


def test_a_gone_box_is_named_first_and_never_restamped(tmp_path):
    root, store, settings = folder(tmp_path, two())
    e = approved(store)
    seqrun.run(root, now=NOW, store=store)
    configure(root, store, mailboxes=[{"id": "b", "from": "kim@example.com", "heir": True}])
    third = item(root, e, 3)
    # not "changed after approval": its mailbox is gone, and that is what it says
    assert seqrun.changed_items(store, e.id) == []
    assert seqrun.hand_over_check(store, third, NOW) == mailboxes.GONE.format("a")
    # approve and approve again refuse to stamp it
    assert seqrun._gone_refusal(store, [third]) == "not approved: " + mailboxes.GONE.format("a")
    # nothing changed: approve again is the no-op it always was, and stamps nothing
    before = enrolments.get(root, e.id)
    assert seqrun.reapprove(store, e.id, now=NOW).state == before.state
    assert item(root, e, 3).send_hash == third.send_hash
    # back in the list: approved as it was
    configure(root, store, mailboxes=two())
    assert seqrun.changed_items(store, e.id) == []
    assert send.approval_matches(store, item(root, e, 3))


def test_a_problem_in_the_list_is_named_not_a_move(tmp_path):
    root, store, settings = folder(tmp_path, two())
    e = approved(store)
    # a's entry has a mistake: a is left out, and the mistake is what the person fixes
    configure(root, store, mailboxes=two(a={"heir": False, "smtp_port": 0}, heir=True))
    third = item(root, e, 3)
    roster = mailboxes.load(load_config(root))
    assert roster.problems and roster.get("a") is None
    why = seqrun.hand_over_check(store, third, NOW)
    assert why == mailboxes.problem_line(roster) and "smtp_port" in why
    assert "move it" not in why
    assert send.box_gone(store, third) == why
    assert seqrun.changed_items(store, e.id) == []
    assert seqrun._gone_refusal(store, [third]) == "not approved: " + why


def test_a_gone_mailbox_does_not_block_approving_a_changed_linkedin_text(tmp_path):
    root, store, settings = folder(tmp_path, two())
    prepare_social(root, store)
    e = seqrun.approve(store, seqrun.enrol(store, seqrun.preview(
        store, "social", ["/".join(MARA)], now=NOW), now=NOW)[0].id, now=NOW)
    steps = enrolments.get(root, e.id).steps
    email, connect = (outreach.get_item(root, steps[n].item) for n in (0, 1))
    assert (email.channel, email.mailbox, connect.channel) == ("email", "a", "linkedin")
    path = root / "outreach" / f"{connect.id}.md"
    path.write_text(path.read_text(encoding="utf-8").replace("glad to connect",
                                                             "happy to connect"),
                    encoding="utf-8")
    configure(root, store, mailboxes=[{"id": "b", "from": "kim@example.com", "heir": True}])
    assert [i.id for i in seqrun.changed_items(store, e.id)] == [connect.id]
    seqrun.reapprove(store, e.id, now=NOW)
    assert send.approval_matches(store, outreach.get_item(root, connect.id))
    assert outreach.get_item(root, email.id).send_hash == email.send_hash   # not stamped
    assert seqrun.changed_items(store, e.id) == []


def test_an_edit_while_the_box_is_gone_needs_a_new_approval(tmp_path):
    root, store, settings = folder(tmp_path, two())
    e = approved(store)
    configure(root, store, mailboxes=[{"id": "b", "from": "kim@example.com", "heir": True}])
    third = item(root, e, 3)
    assert not seqrun._matches(store, third)       # a restamp would lose the sender


def test_every_comparison_goes_through_approval_matches():
    """No stamp is compared by hand: any `send_hash ==` / `!=` (either side), or a
    comparison with `approval_hash(...)`, outside `approval_matches` and the one
    meanwhile check in `_write_attempt` (stamp against stamp, same file read twice)."""
    src = Path(__file__).resolve().parents[1] / "src" / "hermitcrm"
    meanwhile = "fresh.send_hash != item.send_hash"
    patterns = (r"send_hash\s*[=!]=", r"[=!]=\s*[\w.()\[\]]*send_hash",
                r"[=!]=\s*approval_hash\(", r"approval_hash\([^)]*\)\s*[=!]=",
                r"\bin\s*[{(\[]?\s*approval_hash\(")
    found = []
    for path in sorted(src.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        body = re.sub(r"\ndef approval_matches\(.*?(?=\n(?:def |class |\S))", "\n", text,
                      flags=re.S)
        for line in body.splitlines():
            if any(re.search(p, line) for p in patterns) and meanwhile not in line:
                found.append(f"{path.name}: {line.strip()}")
    assert found == []
    # the guard itself sees each way of writing it
    for bad in ("if item.send_hash != approval_hash(store, item):",
                "if approval_hash(store, item) == item.send_hash:",
                "ok = x == it.send_hash", "if h in {approval_hash(store, i)}:"):
        assert any(re.search(p, bad) for p in patterns), bad


def test_a_problem_in_the_list_never_turns_an_approval_into_a_change(tmp_path):
    root, store, settings = folder(tmp_path, two())
    e = approved(store)
    # a's entry gets a mistake: a is left out of the list, and nothing is sent
    configure(root, store, mailboxes=two(a={"heir": False, "smtp_port": 0}, heir=True))
    seqrun.run(root, now=NOW, store=store)
    first = item(root, e, 1)
    assert first.state == "queued" and first.send_error == ""
    assert enrolments.get(root, e.id).state == "active"
    smtp, imap = FakeSmtp(), FakeImap()
    tick(root, store, first.send_at or NOW, smtp, imap)
    assert smtp.sent == [] and item(root, e, 1).state == "queued"
    # the mistake fixed: it goes
    configure(root, store, mailboxes=two())
    lines = tick(root, store, item(root, e, 1).send_at, smtp, imap)
    if item(root, e, 1).state == "queued":            # overdue meanwhile: planned again
        lines += tick(root, store, item(root, e, 1).send_at, smtp, imap)
    assert item(root, e, 1).state == "sent", lines
