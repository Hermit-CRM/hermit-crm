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

"""Approve, decline, pause, resume, stop, step done; the generic item actions
leave a sequence's items alone (sequences phase 1, task 7)."""
from datetime import timedelta

import pytest

from hermitcrm import enrolments, outreach, send, sendqueue, sequences, seqrun
from send_fakes import MARA, NOW, make_folder
from sequence_fakes import TRIAL, prepare, write_trial

WHO = "/".join(MARA)


@pytest.fixture
def enrolled(tmp_path):
    root, store, _ = make_folder(tmp_path)
    prepare(root, store)
    write_trial(root)
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    return root, store, e


def items_of(root, e):
    return [outreach.get_item(root, s.item) for s in e.steps if s.item]


def test_approve_plans_every_item_and_stamps_the_fingerprint(enrolled):
    root, store, e = enrolled
    e = seqrun.approve(store, e.id, now=NOW)
    assert (e.state, e.approved) == ("active", NOW)
    assert enrolments.get(root, e.id) == e
    for item in items_of(root, e):
        assert (item.state, item.ready, item.checks) == ("planned", NOW, [])
        assert item.send_hash == send.approval_hash(store, item)
        assert item.send_hash != send.text_hash(item.subject, item.body, item.attachments)
    with pytest.raises(sequences.SequenceError, match="active"):
        seqrun.approve(store, e.id, now=NOW)


def test_the_fingerprint_covers_who_it_goes_to(enrolled):
    root, store, e = enrolled
    seqrun.approve(store, e.id, now=NOW)
    item = items_of(root, e)[0]
    before = send.item_hash(item)
    item.contact = "someone-else"
    assert send.item_hash(item) != before
    plain = outreach.Item(id="x", state="ready", company="acme", contact="kim", subject="S",
                          body="B\n")
    assert send.item_hash(plain) == send.text_hash("S", "B\n", plain.attachments)


def test_a_reply_while_it_waited_in_review_stops_it_instead_of_approving(enrolled):
    root, store, e = enrolled
    store.create_interaction(MARA[0], "email", "in", contact=MARA[1], body="Not for us.\n",
                             date=NOW + timedelta(hours=3))
    with pytest.raises(sequences.SequenceError, match="replied"):
        seqrun.approve(store, e.id, now=NOW + timedelta(days=1))
    e = enrolments.get(root, e.id)
    assert (e.state, e.stop_reason) == ("stopped", "replied")
    assert all(i.state == "skipped" for i in items_of(root, e))


def test_a_closed_company_refuses_approval_and_leaves_it_in_review(enrolled):
    root, store, e = enrolled
    # keep_drafts: the stage cascade leaves a review enrolment as it is (without
    # it the enrolment stops: tests/test_sequences_stage.py)
    store.update_company(MARA[0], stage="disqualified", lost_reason="too small",
                         keep_drafts=True)
    with pytest.raises(sequences.SequenceError, match="disqualified"):
        seqrun.approve(store, e.id, now=NOW)
    assert enrolments.get(root, e.id).state == "review"


def test_a_rule_that_cannot_be_lifted_refuses_approval(enrolled):
    root, store, e = enrolled
    store.update_company(MARA[0], tags=["do-not-contact"])
    with pytest.raises(sequences.SequenceError, match="do-not-contact"):
        seqrun.approve(store, e.id, now=NOW)
    e = enrolments.get(root, e.id)
    # do-not-contact is also an exit rule: the enrolment stops
    assert (e.state, e.stop_reason) == ("stopped", "do-not-contact")


def test_its_own_items_do_not_count_as_an_open_item_at_approval(enrolled):
    root, store, e = enrolled
    assert seqrun.approve(store, e.id, now=NOW).state == "active"


def test_a_failing_check_blocks_approval_and_changes_nothing(enrolled):
    root, store, e = enrolled
    item = items_of(root, e)[0]
    item.subject = "A subject that is far too long to pass the limit of sixty characters, surely"
    outreach.write_item(root, item)
    with pytest.raises(sequences.SequenceError, match=item.id):
        seqrun.approve(store, e.id, now=NOW)
    assert enrolments.get(root, e.id).state == "review"
    assert all(i.state == "drafted" for i in items_of(root, e))


def test_decline_keeps_the_reason_once(enrolled):
    root, store, e = enrolled
    e = seqrun.decline(store, e.id, "bad-fit", "too small")
    assert (e.state, e.stop_reason, e.decline_reason, e.stop_note) == (
        "stopped", "declined", "bad-fit", "too small")
    first, second = items_of(root, e)
    assert (first.state, first.skip_reason, first.skip_note) == ("skipped", "bad-fit", "too small")
    assert (second.state, second.skip_reason) == ("skipped", "sequence-stopped")
    with pytest.raises(sequences.SequenceError):
        seqrun.decline(store, e.id, "bad-fit")
    from outreach_fakes import git
    assert git(root, "log", "-1", "--format=%s").strip() == f"sequence: {e.id} declined"
    assert sorted(git(root, "show", "--name-only", "--format=", "HEAD").split()) == sorted(
        [e.path, first.path, second.path])


def test_decline_takes_only_a_reason_a_person_can_pick(enrolled):
    root, store, e = enrolled
    with pytest.raises(sequences.SequenceError, match="bad-fit"):
        seqrun.decline(store, e.id, "sequence-stopped")


def test_stop_pause_resume(enrolled):
    root, store, e = enrolled
    seqrun.approve(store, e.id, now=NOW)
    assert seqrun.pause(store, e.id, "holiday").stop_note == "holiday"
    with pytest.raises(sequences.SequenceError, match="paused"):
        seqrun.pause(store, e.id)
    assert seqrun.resume(store, e.id).state == "active"
    assert seqrun.pause_all(store) == [e.id] and enrolments.get(root, e.id).state == "paused"
    assert seqrun.resume_all(store) == [e.id] and enrolments.get(root, e.id).state == "active"
    e = seqrun.stop(store, e.id, "manual", "changed my mind")
    assert (e.state, e.stop_reason, e.stop_note) == ("stopped", "manual", "changed my mind")
    assert all((i.state, i.skip_reason) == ("skipped", "sequence-stopped")
               for i in items_of(root, e))
    with pytest.raises(sequences.SequenceError):
        seqrun.resume(store, e.id)
    with pytest.raises(sequences.SequenceError):
        seqrun.stop(store, e.id)


def test_resume_all_leaves_a_pause_of_your_own_alone(enrolled):
    root, store, e = enrolled
    seqrun.approve(store, e.id, now=NOW)
    seqrun.pause(store, e.id, "they asked to wait")
    assert seqrun.resume_all(store) == []
    assert enrolments.get(root, e.id).state == "paused"


def test_resume_refuses_while_the_company_is_closed(enrolled):
    root, store, e = enrolled
    seqrun.approve(store, e.id, now=NOW)
    seqrun.pause(store, e.id)
    store.update_company(MARA[0], stage="disqualified", lost_reason="too small",
                         keep_drafts=True)
    with pytest.raises(sequences.SequenceError, match="the company is disqualified now"):
        seqrun.resume(store, e.id)


def test_step_done_only_for_a_due_manual_step(enrolled):
    root, store, e = enrolled
    seqrun.approve(store, e.id, now=NOW)
    with pytest.raises(sequences.SequenceError, match="step 1"):
        seqrun.step_done(store, e.id)


def test_step_done_ticks_off_a_due_call_and_moves_on(enrolled):
    root, store, e = enrolled
    seqrun.approve(store, e.id, now=NOW)
    current = enrolments.get(root, e.id)
    current.steps[0].state, current.steps[0].done = "done", NOW
    current.steps[1].state, current.steps[1].due = "due", NOW.date()
    current.step = 2
    enrolments.write(root, current)
    e = seqrun.step_done(store, e.id, note="left a voicemail")
    assert (e.steps[1].state, e.steps[1].note, e.step) == ("done", "left a voicemail", 3)


def test_a_manual_email_step_can_be_skipped_not_ticked_off(tmp_path):
    root, store, _ = make_folder(tmp_path)
    prepare(root, store)
    write_trial(root, TRIAL.replace('wait_days = 0\n  text = "template"',
                                    'wait_days = 0\n  mode = "manual"\n  text = "template"'))
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    seqrun.approve(store, e.id, now=NOW)
    current = enrolments.get(root, e.id)
    current.steps[0].state, current.steps[0].due = "due", NOW.date()
    enrolments.write(root, current)
    with pytest.raises(sequences.SequenceError, match="is an email"):
        seqrun.step_done(store, e.id)
    e = seqrun.step_done(store, e.id, skipped=True)
    assert (e.steps[0].state, e.step) == ("skipped", 2)
    assert outreach.get_item(root, e.steps[0].item).skip_reason == "sequence-stopped"


def test_the_generic_actions_leave_sequence_items_to_the_enrolment(enrolled):
    root, store, e = enrolled
    first = items_of(root, e)[0]
    refused = pytest.raises(outreach.OutreachError, match="belongs to a sequence")
    with refused:
        outreach.mark_ready(store, first.id)
    with refused:
        outreach.skip(store, first.id, "bad-fit")
    with refused:
        outreach.save_text(store, first.id, subject="Another subject")
    seqrun.approve(store, e.id, now=NOW)
    first = outreach.get_item(root, first.id)
    first.state = "ready"                               # as a manual email step on its day would be
    outreach.write_item(root, first)
    assert sendqueue.schedule_all_ready(store, now=NOW, dry_run=True).scheduled == []
    with refused:
        outreach.unready(store, first.id)
    with refused:
        outreach.mark_sent(store, first.id)
    result = sendqueue.schedule(store, [first.id], now=NOW)
    assert "belongs to a sequence" in result.refused[first.id]
    with refused:
        send.send_now(store, first.id, now=NOW)      # not the due step of a manual email
    first.state = "queued"
    outreach.write_item(root, first)
    with refused:
        sendqueue.unschedule(store, first.id, NOW)
    with refused:
        sendqueue.move_to_front(store, first.id)
    first.state = "failed"
    outreach.write_item(root, first)
    with refused:
        sendqueue.retry(store, first.id)
    assert outreach.get_item(root, first.id).send_hash == first.send_hash


def test_a_logged_mail_completes_only_the_manual_step_on_its_day(enrolled):
    root, store, e = enrolled
    seqrun.approve(store, e.id, now=NOW)
    first = outreach.get_item(root, e.steps[0].item)
    first.state = "ready"            # an automatic step's mail, made ready by hand
    outreach.write_item(root, first)
    store.create_interaction(MARA[0], "email", "out", contact=MARA[1], subject="Hi",
                             date=NOW + timedelta(hours=1))
    assert outreach.get_item(root, first.id).state == "ready"


def test_reapprove_stamps_only_what_changed_and_resume_asks_for_it(enrolled):
    root, store, e = enrolled
    seqrun.approve(store, e.id, now=NOW)
    first, second = items_of(root, e)
    path = root / "outreach" / f"{first.id}.md"
    path.write_text(path.read_text(encoding="utf-8").replace("handle onboarding",
                                                             "handle billing"), encoding="utf-8")
    assert [i.id for i in seqrun.changed_items(store, e.id)] == [first.id]
    seqrun.pause(store, e.id, send.CHANGED_AFTER_APPROVAL)       # as the send path pauses it
    with pytest.raises(sequences.SequenceError, match="reapprove"):
        seqrun.resume(store, e.id)
    seqrun.reapprove(store, e.id, now=NOW)
    assert seqrun.changed_items(store, e.id) == [] and enrolments.get(root, e.id).state == "active"
    assert outreach.get_item(root, second.id).send_hash == second.send_hash      # untouched


def _edit_first(root, e):
    first = items_of(root, e)[0]
    path = root / "outreach" / f"{first.id}.md"
    path.write_text(path.read_text(encoding="utf-8").replace("handle onboarding",
                                                             "handle billing"), encoding="utf-8")
    return first


@pytest.mark.parametrize("note", [send.NEVER_APPROVED, send.CHANGED_AFTER_APPROVAL])
def test_reapprove_resumes_only_a_pause_for_the_fingerprint(enrolled, note):
    root, store, e = enrolled
    seqrun.approve(store, e.id, now=NOW)
    seqrun.run(root, now=NOW, store=store)            # step 1 due (and queued)
    _edit_first(root, e)
    seqrun.pause(store, e.id, note)
    later = NOW + timedelta(days=3)                   # Monday 19 October
    e = seqrun.reapprove(store, e.id, now=later)
    assert (e.state, e.stop_note, e.paused_until) == ("active", "", None)
    assert enrolments.get(root, e.id).current.due == later.date()     # restarts, as Resume does


def test_reapprove_leaves_a_pause_by_the_person_paused(enrolled):
    root, store, e = enrolled
    seqrun.approve(store, e.id, now=NOW)
    seqrun.run(root, now=NOW, store=store)
    _edit_first(root, e)
    seqrun.pause(store, e.id, "on holiday")
    e = seqrun.reapprove(store, e.id, now=NOW)
    assert (e.state, e.stop_note) == ("paused", "on holiday")
    assert enrolments.get(root, e.id).state == "paused"
    assert seqrun.changed_items(store, e.id) == []                    # the text is stamped
    seqrun.run(root, now=NOW, store=store, only=e.id)
    assert enrolments.get(root, e.id).state == "paused"
    assert all(i.state != "queued" for i in items_of(root, e))


def test_reapprove_with_nothing_changed_changes_nothing(enrolled):
    from outreach_fakes import git
    root, store, e = enrolled
    seqrun.approve(store, e.id, now=NOW)
    seqrun.pause(store, e.id, send.CHANGED_AFTER_APPROVAL)
    head = git(root, "rev-parse", "HEAD")
    e = seqrun.reapprove(store, e.id, now=NOW)
    assert e.state == "paused" and enrolments.get(root, e.id).state == "paused"
    assert git(root, "rev-parse", "HEAD") == head


def test_reapprove_on_a_closed_company_stamps_and_says_why_it_stays_paused(enrolled):
    root, store, e = enrolled
    seqrun.approve(store, e.id, now=NOW)
    _edit_first(root, e)
    seqrun.pause(store, e.id, send.CHANGED_AFTER_APPROVAL)
    store.update_company(MARA[0], stage="disqualified", lost_reason="too small",
                         keep_drafts=True)
    e = seqrun.reapprove(store, e.id, now=NOW)
    assert (e.state, e.stop_note) == ("paused", "the company is disqualified now")
    assert seqrun.changed_items(store, e.id) == []


# ------------------------------------------------------------------- the pages


def _web(tmp_path):
    import subprocess
    from fastapi.testclient import TestClient
    from hermitcrm.store import load_config
    from hermitcrm.web import create_app
    from outreach_fakes import git
    root, store, _ = make_folder(tmp_path)
    prepare(root, store)
    write_trial(root)
    git(root, "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "setup")
    app = create_app(root, {**load_config(root), "push_enabled": False}, clock=lambda: NOW)
    app.state.setup_redirected = True
    app.state.setup_runner = lambda argv, **kw: subprocess.CompletedProcess(argv, 0, "", "")
    return root, store, TestClient(app, follow_redirects=False)


def test_the_drafts_tab_leaves_a_sequence_draft_out(tmp_path):
    root, store, client = _web(tmp_path)
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    page = client.get("/outreach?tab=drafts")
    assert page.status_code == 200 and "A question about Lindenhof Data" not in page.text
    assert client.get(f"/outreach?contact={WHO}").status_code == 200


def test_the_scheduled_tab_shows_a_manual_step_as_yours_to_send(tmp_path):
    root, store, client = _web(tmp_path)
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    seqrun.approve(store, e.id, now=NOW)
    page = client.get("/outreach?tab=scheduled")     # the page view runs the sequence
    assert page.status_code == 200 and "step 1 of 4</a>: goes out" in page.text
    assert "waiting for its day" in page.text            # the later steps
    item = outreach.get_item(root, e.steps[0].item)
    item.state, item.queued, item.send_at = "ready", None, None
    outreach.write_item(root, item)
    page = client.get("/outreach?tab=scheduled")
    assert page.status_code == 200 and "yours to send" in page.text
    assert "A question about Lindenhof Data" not in client.get("/outreach?tab=ready").text


def test_the_mcp_skip_tool_leaves_a_sequence_item_alone(enrolled):
    from hermitcrm import mcp
    root, store, e = enrolled
    tools = {t.name: t for t in mcp.build_tools(root, store)}
    first = items_of(root, e)[0]
    before = (root / "outreach" / f"{first.id}.md").read_bytes()
    message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
               "params": {"name": "skip_outreach",
                          "arguments": {"id": first.id, "reason": "bad-fit"}}}
    payload = mcp.handle(message, tools)["result"]
    assert payload.get("isError") and "belongs to a sequence" in payload["content"][0]["text"]
    assert (root / "outreach" / f"{first.id}.md").read_bytes() == before


def test_a_step_resumed_on_a_weekend_is_due_from_monday(enrolled, monkeypatch):
    from datetime import date, datetime
    root, store, e = enrolled
    seqrun.approve(store, e.id, now=NOW)
    seqrun.run(root, now=NOW, store=store)              # Friday: step 1 due
    seqrun.pause(store, e.id)
    monkeypatch.setattr(store, "now", lambda: datetime(2026, 10, 17, 10, 0))    # Saturday
    e = seqrun.resume(store, e.id)
    assert (e.current.state, e.current.due) == ("due", date(2026, 10, 19))
