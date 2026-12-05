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

"""The send path knows about enrolments (sequences phase 1, task 9): a mail of a
sequence is checked against its enrolment at the moment of sending, by the
scheduled path and Send now alike, and a held or failed one keeps its approval
and goes back to `planned`."""
import json
from datetime import timedelta

import pytest

from hermitcrm import enrolments, mailscan, outreach, send, sendqueue, sequences, seqrun
from send_fakes import (GOOD_PASSWORD, MARA, NOW, FakeImap, FakeSmtp, data_error, make_folder,
                        raw_mail, recipients_refused)
from sequence_fakes import TRIAL, prepare, write_trial

WHO = "/".join(MARA)
TEMPORARY = data_error(451, b"4.3.0 Temporary server error, try again later")


def started(tmp_path, config=None, text=TRIAL):
    root, store, settings = make_folder(tmp_path, config)
    prepare(root, store)
    write_trial(root, text)
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    e = seqrun.approve(store, e.id, now=NOW)
    seqrun.run(root, now=NOW, store=store)
    return root, store, e


def tick(root, store, when, smtp, imap):
    return sendqueue.due(root, now=when, store=store, smtp_factory=smtp.factory,
                         imap_factory=imap.factory, password=GOOD_PASSWORD)


def first(root, e):
    return outreach.get_item(root, e.steps[0].item)


def test_step_one_goes_out_and_the_follow_up_stays_planned(tmp_path):
    root, store, e = started(tmp_path)
    smtp, imap = FakeSmtp(), FakeImap()
    when = first(root, e).send_at
    tick(root, store, when, smtp, imap)
    assert len(smtp.sent) == 1 and smtp.sent[0]["Subject"] == "A question about Lindenhof Data"
    assert first(root, e).state == "sent"
    seqrun.run(root, now=when + timedelta(minutes=3), store=store)
    e = enrolments.get(root, e.id)
    assert (e.steps[0].state, e.step) == ("done", 2) and e.steps[0].by
    assert outreach.get_item(root, e.steps[2].item).state == "planned"


def test_the_follow_up_answers_the_first_mail(tmp_path):
    root, store, e = started(tmp_path)
    smtp, imap = FakeSmtp(), FakeImap()
    when = first(root, e).send_at
    tick(root, store, when, smtp, imap)
    clock = when
    for _ in range(16):                     # walk the days forward; the call is skipped on the way
        clock += timedelta(days=1)
        seqrun.run(root, now=clock, store=store)
        item = outreach.get_item(root, e.steps[2].item)
        if item.state == "queued":
            tick(root, store, item.send_at, smtp, imap)
            seqrun.run(root, now=item.send_at + timedelta(minutes=3), store=store)
    assert len(smtp.sent) == 2
    assert smtp.sent[1]["In-Reply-To"] == smtp.sent[0]["Message-ID"]
    assert smtp.sent[1]["Subject"] == "Re: A question about Lindenhof Data"
    e = enrolments.get(root, e.id)
    assert e.steps[1].state == "skipped" and e.steps[2].state == "done"


def test_a_file_changed_by_hand_is_held_keeps_its_place_and_needs_reapproving(tmp_path):
    root, store, e = started(tmp_path)
    smtp, imap = FakeSmtp(), FakeImap()
    approved_hash = first(root, e).send_hash
    when = first(root, e).send_at
    path = root / "outreach" / f"{e.steps[0].item}.md"
    path.write_text(path.read_text(encoding="utf-8").replace("handle onboarding",
                                                             "handle billing"), encoding="utf-8")
    tick(root, store, when, smtp, imap)
    assert smtp.sent == []
    item = first(root, e)
    assert (item.state, item.send_at, item.send_hash) == ("planned", None, approved_hash)
    assert "changed" in item.send_error
    e2 = enrolments.get(root, e.id)
    assert e2.state == "paused" and "changed" in e2.stop_note
    with pytest.raises(sequences.SequenceError, match="reapprove"):
        seqrun.resume(store, e.id)
    seqrun.reapprove(store, e.id, now=when)
    seqrun.run(root, now=when, store=store)
    item = first(root, e)
    assert item.state == "queued"
    tick(root, store, item.send_at, smtp, imap)
    assert len(smtp.sent) == 1 and "handle billing" in smtp.sent[0].get_content()


def test_a_hand_edit_of_the_addressee_is_held_too(tmp_path):
    root, store, e = started(tmp_path)
    smtp, imap = FakeSmtp(), FakeImap()
    store.create_contact(MARA[0], "Jonas", "Weber", email="jonas@lindenhof-data.example.com")
    path = root / "outreach" / f"{e.steps[0].item}.md"
    path.write_text(path.read_text(encoding="utf-8").replace("contact: mara-keller",
                                                             "contact: jonas-weber"),
                    encoding="utf-8")
    tick(root, store, first(root, e).send_at, smtp, imap)
    assert smtp.sent == [] and first(root, e).state == "planned"


def test_mail_from_the_contact_in_the_mailbox_stops_it_as_replied(tmp_path):
    root, store, e = started(tmp_path)
    smtp, imap = FakeSmtp(), FakeImap()
    imap.deliver("[Gmail]/All Mail",
                 raw_mail("mara@lindenhof-data.example.com", "sam@mail.example.com",
                          "Re: A question"), NOW)
    when = first(root, e).send_at
    # The scan has just run (phase 2): this is the send-time guard on its own.
    (send.runtime_dir(root) / mailscan.CURSOR_FILE).write_text(json.dumps(
        {"sam@mail.example.com": {"tried": f"{when:%Y-%m-%dT%H:%M}",
                                  "scan": f"{when:%Y-%m-%dT%H:%M}"}}))
    tick(root, store, when, smtp, imap)
    assert smtp.sent == []
    e = enrolments.get(root, e.id)
    assert (e.state, e.stop_reason, e.stop_note) == ("stopped", "replied",
                                                     "found in the sending mailbox")
    assert all(outreach.get_item(root, s.item).state == "skipped" for s in e.steps if s.item)


def test_a_reply_logged_after_the_release_holds_the_mail_with_no_run_in_between(tmp_path):
    root, store, e = started(tmp_path)
    smtp, imap = FakeSmtp(), FakeImap()
    when = first(root, e).send_at
    store.create_interaction(MARA[0], "email", "in", contact=MARA[1], body="Call me instead.\n",
                             date=when - timedelta(minutes=5))
    tick(root, store, when, smtp, imap)                   # no seqrun.run since the reply
    assert smtp.sent == []
    e = enrolments.get(root, e.id)
    assert (e.state, e.stop_reason) == ("stopped", "replied")
    assert first(root, e).state == "skipped"


def test_pause_takes_the_mail_out_of_the_queue_and_resume_puts_it_back(tmp_path):
    root, store, e = started(tmp_path)
    smtp, imap = FakeSmtp(), FakeImap()
    when = first(root, e).send_at
    approved_hash = first(root, e).send_hash
    seqrun.pause(store, e.id, "they asked to wait")
    assert (first(root, e).state, first(root, e).send_hash) == ("planned", approved_hash)
    assert sendqueue.queued_items(root) == []
    tick(root, store, when, smtp, imap)
    assert smtp.sent == []
    seqrun.resume(store, e.id)
    seqrun.run(root, now=when, store=store)
    assert first(root, e).state == "queued"


@pytest.mark.parametrize("how", ["paused", "stopped", "deleted", "not-its-turn"])
def test_a_queued_mail_is_held_when_its_enrolment_says_no(tmp_path, how):
    # the enrolment file changed behind the queue's back (a hand edit, a restore, a merge)
    root, store, e = started(tmp_path)
    smtp, imap = FakeSmtp(), FakeImap()
    when = first(root, e).send_at
    approved_hash = first(root, e).send_hash
    current = enrolments.get(root, e.id)
    if how == "deleted":
        (root / current.path).unlink()
    else:
        if how == "not-its-turn":
            current.step = 2
        else:
            current.state = how
        enrolments.write(root, current)
    tick(root, store, when, smtp, imap)
    assert smtp.sent == []
    item = first(root, e)
    assert item.state == "planned" and item.send_hash == approved_hash
    assert item.send_error


def test_send_now_checks_the_fingerprint_too(tmp_path):
    manual = TRIAL.replace('wait_days = 0\n  text = "template"',
                           'wait_days = 0\n  mode = "manual"\n  text = "template"')
    root, store, e = started(tmp_path, text=manual)
    smtp, imap = FakeSmtp(), FakeImap()
    assert first(root, e).state == "ready"                 # a manual step on its day
    path = root / "outreach" / f"{e.steps[0].item}.md"
    path.write_text(path.read_text(encoding="utf-8").replace("handle onboarding",
                                                             "handle billing"), encoding="utf-8")
    outcome = send.send_now(store, e.steps[0].item, smtp_factory=smtp.factory,
                            imap_factory=imap.factory, password=GOOD_PASSWORD, now=NOW)
    assert smtp.sent == [] and outcome.kind == "held"
    assert enrolments.get(root, e.id).state == "paused"
    assert first(root, e).state == "planned"


def _other_process(root):
    """A second Store on the same folder, as the send job or a BCC import has: what
    it commits is on disk, not in the first Store's memory."""
    from hermitcrm.store import Store, load_config
    from outreach_fakes import _writer
    other = Store(root, clock=lambda: NOW)
    other.load()
    other.on_write = _writer(other, root, {**load_config(root), "push_enabled": False})
    return other


def test_send_now_sees_a_reply_another_process_logged(tmp_path):
    manual = TRIAL.replace('wait_days = 0\n  text = "template"',
                           'wait_days = 0\n  mode = "manual"\n  text = "template"')
    root, store, e = started(tmp_path, text=manual)       # `store` is the web page's
    smtp, imap = FakeSmtp(), FakeImap()
    _other_process(root).create_interaction(MARA[0], "email", "in", contact=MARA[1],
                                            body="Not now, thanks.\n",
                                            date=NOW + timedelta(minutes=1))
    outcome = send.send_now(store, e.steps[0].item, smtp_factory=smtp.factory,
                            imap_factory=imap.factory, password=GOOD_PASSWORD,
                            now=NOW + timedelta(minutes=2))
    assert smtp.sent == [] and outcome.kind == "held"
    e = enrolments.get(root, e.id)
    assert (e.state, e.stop_reason) == ("stopped", "replied")


def test_the_runner_sees_a_reply_another_process_logged(tmp_path):
    root, store, e = started(tmp_path)                   # step 1 queued; `store` is this process's
    _other_process(root).create_interaction(MARA[0], "email", "in", contact=MARA[1],
                                            body="Not now, thanks.\n",
                                            date=NOW + timedelta(minutes=1))
    seqrun.run(root, now=NOW + timedelta(minutes=2), store=store)
    e = enrolments.get(root, e.id)
    assert (e.state, e.stop_reason) == ("stopped", "replied")
    assert first(root, e).state == "skipped"


def test_a_company_that_no_longer_reads_holds_the_mail(tmp_path):
    from send_fakes import ready_item
    root, store, settings = make_folder(tmp_path)
    item = ready_item(root, store)
    (root / "companies" / MARA[0] / "company.md").write_text("---\n- not a mapping\n---\n",
                                                             encoding="utf-8")
    why = send.local_hold(store, outreach.get_item(root, item.id), settings, scheduled=False,
                          now=NOW + timedelta(minutes=2))
    assert why == "the contact is not in the CRM any more"


def test_the_guard_sees_a_reply_another_process_logged_outside_a_sequence(tmp_path):
    from send_fakes import ready_item
    root, store, settings = make_folder(tmp_path)
    item = ready_item(root, store)
    _other_process(root).create_interaction(MARA[0], "email", "in", contact=MARA[1],
                                            body="Not now, thanks.\n",
                                            date=NOW + timedelta(minutes=1))
    why = send.local_hold(store, outreach.get_item(root, item.id), settings, scheduled=False,
                          now=NOW + timedelta(minutes=2))
    assert why.startswith("they wrote to you on")


def test_send_now_sends_the_manual_step_and_it_is_done(tmp_path):
    manual = TRIAL.replace('wait_days = 0\n  text = "template"',
                           'wait_days = 0\n  mode = "manual"\n  text = "template"')
    root, store, e = started(tmp_path, text=manual)
    smtp, imap = FakeSmtp(), FakeImap()
    outcome = send.send_now(store, e.steps[0].item, smtp_factory=smtp.factory,
                            imap_factory=imap.factory, password=GOOD_PASSWORD, now=NOW)
    assert outcome.kind == "sent" and len(smtp.sent) == 1
    seqrun.run(root, now=NOW + timedelta(minutes=3), store=store)
    assert enrolments.get(root, e.id).steps[0].state == "done"


def test_a_failed_send_pauses_and_resume_sends_it_with_the_same_approval(tmp_path):
    root, store, e = started(tmp_path)
    imap = FakeImap()
    failing = FakeSmtp(send_errors=[TEMPORARY] * send.MAX_TRIES)   # gives up, then accepts
    approved_hash = first(root, e).send_hash
    when = first(root, e).send_at
    for _ in range(send.MAX_TRIES):
        tick(root, store, when, failing, imap)
        item = first(root, e)
        when = item.send_at or when
    item = first(root, e)
    assert (item.state, item.send_hash) == ("planned", approved_hash) and item.send_error
    assert enrolments.get(root, e.id).state == "paused"
    seqrun.resume(store, e.id)
    seqrun.run(root, now=when + timedelta(hours=1), store=store)
    item = first(root, e)
    assert item.state == "queued"
    tick(root, store, item.send_at, failing, imap)
    assert len(failing.sent) == 1


def test_a_hard_bounce_stops_the_enrolment(tmp_path):
    root, store, e = started(tmp_path)
    smtp = FakeSmtp(send_errors=[recipients_refused("mara@lindenhof-data.example.com")])
    tick(root, store, first(root, e).send_at, smtp, FakeImap())
    e = enrolments.get(root, e.id)
    assert (e.state, e.stop_reason) == ("stopped", "bounced")
    assert first(root, e).state == "skipped"


def test_an_item_outside_a_sequence_is_held_exactly_as_before(tmp_path):
    from send_fakes import ready_item
    root, store, settings = make_folder(tmp_path)
    prepare(root, store)
    item = ready_item(root, store)
    result = sendqueue.schedule(store, [item.id], now=NOW)
    queued = result.scheduled[0]
    path = root / "outreach" / f"{item.id}.md"
    path.write_text(path.read_text(encoding="utf-8").replace("second office", "third office"),
                    encoding="utf-8")
    tick(root, store, queued.send_at, FakeSmtp(), FakeImap())
    held = outreach.get_item(root, item.id)
    assert (held.state, held.send_hash) == ("ready", "")


# --- review fixes: what changes while a send is being checked ---------------------

def test_a_stop_while_the_mailbox_is_checked_sends_nothing(tmp_path, monkeypatch):
    root, store, e = started(tmp_path)
    smtp, imap = FakeSmtp(), FakeImap()
    real = send.mailbox_hold

    def slow_mailbox(*args, **kwargs):          # the person stops it meanwhile
        seqrun.stop(store, e.id)
        return real(*args, **kwargs)

    monkeypatch.setattr(send, "mailbox_hold", slow_mailbox)
    tick(root, store, first(root, e).send_at, smtp, imap)
    assert smtp.sent == []
    assert (first(root, e).state, first(root, e).skip_reason) == ("skipped", "sequence-stopped")
    assert enrolments.get(root, e.id).state == "stopped"


def test_a_pause_while_the_mailbox_is_checked_sends_nothing(tmp_path, monkeypatch):
    root, store, e = started(tmp_path)
    smtp, imap = FakeSmtp(), FakeImap()
    real = send.mailbox_hold

    def slow_mailbox(*args, **kwargs):
        seqrun.pause(store, e.id, "holiday")
        return real(*args, **kwargs)

    monkeypatch.setattr(send, "mailbox_hold", slow_mailbox)
    tick(root, store, first(root, e).send_at, smtp, imap)
    assert smtp.sent == []
    assert first(root, e).state == "planned" and first(root, e).send_hash
    e = enrolments.get(root, e.id)
    assert (e.state, e.stop_note) == ("paused", "holiday")


def test_a_reply_logged_while_the_mailbox_is_checked_sends_nothing(tmp_path, monkeypatch):
    root, store, e = started(tmp_path)
    smtp, imap = FakeSmtp(), FakeImap()
    real = send.mailbox_hold

    def slow_mailbox(*args, **kwargs):
        store.create_interaction(MARA[0], "email", "in", contact=MARA[1], body="No thanks\n",
                                 date=NOW + timedelta(minutes=5))
        return real(*args, **kwargs)

    monkeypatch.setattr(send, "mailbox_hold", slow_mailbox)
    tick(root, store, first(root, e).send_at, smtp, imap)
    assert smtp.sent == []
    assert enrolments.get(root, e.id).state == "stopped"


def test_a_changed_address_after_approval_is_held(tmp_path):
    root, store, e = started(tmp_path)
    smtp, imap = FakeSmtp(), FakeImap()
    store.update_contact(*MARA, email="someone-else@example.org")
    tick(root, store, first(root, e).send_at, smtp, imap)
    assert smtp.sent == []
    item = first(root, e)
    assert item.state == "planned" and "changed after it was approved" in item.send_error
    assert enrolments.get(root, e.id).state == "paused"


def test_with_sending_off_the_step_is_yours_and_logging_it_is_never_sent_again(tmp_path):
    from hermitcrm.setup import set_config_values
    root, store, settings = make_folder(tmp_path, {"send_enabled": False})
    prepare(root, store)
    write_trial(root)
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    seqrun.approve(store, e.id, now=NOW)
    seqrun.run(root, now=NOW, store=store)
    assert first(root, e).state == "ready"                      # yours to send
    assert seqrun.may_send_now(store, first(root, e))
    # sent from their own mail program, and logged
    store.create_interaction(MARA[0], "email", "out", contact=MARA[1],
                             body="Hi Mara,\n", date=NOW + timedelta(minutes=30))
    assert first(root, e).state == "sent"
    set_config_values(root / "config.toml", {"send_enabled": True})
    seqrun.run(root, now=NOW + timedelta(hours=1), store=store)
    e = enrolments.get(root, e.id)
    assert e.steps[0].state == "done" and first(root, e).state == "sent"


def test_a_hold_leaves_a_paused_enrolments_own_note(tmp_path):
    root, store, e = started(tmp_path)
    seqrun.pause(store, e.id, "holiday")
    seqrun.after_hold(store, e.steps[0].item, "its sequence is paused", NOW)
    assert enrolments.get(root, e.id).stop_note == "holiday"


def test_an_unreadable_opt_out_list_holds_the_mail(tmp_path):
    from hermitcrm import suppress
    root, store, e = started(tmp_path)
    smtp, imap = FakeSmtp(), FakeImap()
    (root / suppress.FILE).parent.mkdir(parents=True, exist_ok=True)
    (root / suppress.FILE).write_text("[[entry]\nnot toml", encoding="utf-8")
    tick(root, store, first(root, e).send_at, smtp, imap)
    assert smtp.sent == []
    assert first(root, e).state == "planned"
