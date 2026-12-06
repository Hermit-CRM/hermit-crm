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

"""The facts and the runner (sequences phase 1, task 8)."""
from datetime import datetime

import pytest

from hermitcrm import enrolments, outreach, sendqueue, seqrun
from send_fakes import MARA, NOW, make_folder
from sequence_fakes import prepare, write_trial

WHO = "/".join(MARA)
MON = datetime(2026, 10, 19, 9, 0)


@pytest.fixture
def active(tmp_path):
    root, store, settings = make_folder(tmp_path)
    prepare(root, store)
    write_trial(root)
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    return root, store, seqrun.approve(store, e.id, now=NOW)


def test_nothing_open_is_nothing_to_do(tmp_path):
    root, store, _ = make_folder(tmp_path)
    assert seqrun.run(root, now=NOW, store=store) == []
    assert seqrun.due_now(root, NOW) is False


def test_the_first_run_queues_step_one_and_keeps_the_fingerprint(active):
    root, store, e = active
    before = outreach.get_item(root, e.steps[0].item).send_hash
    lines = seqrun.run(root, now=NOW, store=store)
    item = outreach.get_item(root, e.steps[0].item)
    assert (item.state, item.send_hash) == ("queued", before) and item.send_at is not None
    assert outreach.get_item(root, e.steps[2].item).state == "planned"
    assert enrolments.get(root, e.id).steps[0].state == "due"
    assert any("step 1 due" in line for line in lines)
    assert any("step 1 queued" in line for line in lines)
    assert seqrun.run(root, now=NOW, store=store) == []           # nothing new: no commit, no lines


def test_dry_run_writes_nothing(active):
    root, store, e = active
    assert seqrun.run(root, now=NOW, store=store, dry_run=True) == [f"would: {e.id}: step 1 due"]
    assert enrolments.get(root, e.id).steps[0].state == "pending"
    assert outreach.get_item(root, e.steps[0].item).state == "planned"


def test_an_inbound_interaction_stops_it_and_skips_what_is_left(active):
    root, store, e = active
    seqrun.run(root, now=NOW, store=store)
    store.create_interaction(MARA[0], "email", "in", contact=MARA[1], body="Not now, thanks.\n",
                             date=MON)
    seqrun.run(root, now=MON, store=store)
    e = enrolments.get(root, e.id)
    assert (e.state, e.stop_reason) == ("stopped", "replied")
    items = [outreach.get_item(root, s.item) for s in e.steps if s.item]
    assert all((i.state, i.skip_reason, i.send_at) == ("skipped", "sequence-stopped", None)
               for i in items)
    assert sendqueue.queued_items(root) == []


def test_with_sending_off_the_email_step_is_ready_for_the_person(tmp_path):
    root, store, _ = make_folder(tmp_path, {"send_enabled": False})
    prepare(root, store)
    write_trial(root)
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    seqrun.approve(store, e.id, now=NOW)
    seqrun.run(root, now=NOW, store=store)
    assert outreach.get_item(root, e.steps[0].item).state == "ready"


def test_one_change_is_one_commit(active):
    from outreach_fakes import git
    root, store, e = active
    before = int(git(root, "rev-list", "--count", "HEAD"))
    seqrun.run(root, now=NOW, store=store)
    assert int(git(root, "rev-list", "--count", "HEAD")) == before + 1
    assert git(root, "log", "-1", "--format=%s").strip() == f"sequence: {e.id} step 1 due"


def test_the_runner_never_writes_back_an_older_copy(active, monkeypatch):
    from hermitcrm import seqengine
    root, store, e = active
    real = seqengine.advance

    def stopped_meanwhile(enrolment, facts):
        result = real(enrolment, facts)
        seqrun.stop(store, enrolment.id, "manual", "the person clicked Stop mid-run")
        return result

    monkeypatch.setattr(seqengine, "advance", stopped_meanwhile)
    lines = seqrun.run(root, now=NOW, store=store)
    assert enrolments.get(root, e.id).state == "stopped"
    assert outreach.get_item(root, e.steps[0].item).state == "skipped"
    assert any("changed meanwhile" in line for line in lines)


def test_an_item_nobody_approved_is_never_released(active):
    root, store, e = active
    item = outreach.get_item(root, e.steps[0].item)
    item.state, item.send_hash = "drafted", ""          # as after a hand-edited file
    outreach.write_item(root, item)
    seqrun.run(root, now=NOW, store=store)
    assert outreach.get_item(root, item.id).state == "drafted"
    assert enrolments.get(root, e.id).state == "paused"


def test_a_planned_item_without_a_fingerprint_is_never_released(active):
    root, store, e = active
    item = outreach.get_item(root, e.steps[0].item)
    item.send_hash = ""
    outreach.write_item(root, item)
    seqrun.run(root, now=NOW, store=store)
    assert outreach.get_item(root, item.id).state == "planned"
    e = enrolments.get(root, e.id)
    assert e.state == "paused" and "never approved" in e.stop_note


def test_a_contact_that_is_gone_pauses_that_enrolment_only(active):
    root, store, e = active
    store.delete_contact(MARA[0], MARA[1])
    lines = seqrun.run(root, now=NOW, store=store)
    assert enrolments.get(root, e.id).stop_note == f"{WHO} is not in the CRM any more"
    assert not any(line.startswith("error") for line in lines)


def test_a_broken_enrolment_file_does_not_stop_the_others(active):
    root, store, e = active
    (root / "sequences" / "bad.md").write_text("---\nstate: napping\n---\n", encoding="utf-8")
    seqrun.run(root, now=NOW, store=store)
    assert enrolments.get(root, e.id).steps[0].state == "due"


def test_an_error_in_one_enrolment_is_reported_and_the_others_run(active, monkeypatch):
    root, store, e = active
    real = seqrun.facts

    def broken(store_, enrolment, now, config):
        if enrolment.id == e.id:
            raise RuntimeError("the suppression list cannot be read")
        return real(store_, enrolment, now, config)

    monkeypatch.setattr(seqrun, "facts", broken)
    assert seqrun.run(root, now=NOW, store=store) == [
        f"error: {e.id}: the suppression list cannot be read"]


def test_it_runs_on_from_the_snapshot_when_the_definition_is_gone(active):
    root, store, e = active
    (root / "sequences.toml").unlink()
    seqrun.run(root, now=NOW, store=store)
    assert outreach.get_item(root, e.steps[0].item).state == "queued"


def test_two_runs_at_once_the_second_does_nothing(active):
    from hermitcrm import send
    root, store, e = active
    with send.SendLock(root):
        assert seqrun.run(root, now=NOW, store=store) == [
            "another run is in progress; this one does nothing"]
    assert enrolments.get(root, e.id).steps[0].state == "pending"


def test_due_now_is_cheap_and_right(active):
    root, store, e = active
    assert seqrun.due_now(root, NOW) is True                      # no state file yet
    seqrun.run(root, now=NOW, store=store)
    assert seqrun.due_now(root, NOW) is False
    store.create_interaction(MARA[0], "note", "", body="x\n")     # HEAD moved
    assert seqrun.due_now(root, NOW) is True
    seqrun.run(root, now=NOW, store=store)
    assert seqrun.due_now(root, NOW) is False
    (root / "inbox").mkdir(exist_ok=True)
    (root / "inbox" / "upcoming.json").write_text("[]", encoding="utf-8")      # not in git
    assert seqrun.due_now(root, NOW) is True


def test_next_knows_skip_deadlines_and_pause_dates(active):
    import json
    from datetime import date
    from hermitcrm import send
    root, store, e = active
    e = enrolments.get(root, e.id)
    e.state, e.paused_until = "paused", date(2026, 10, 21)
    enrolments.write(root, e)
    seqrun.run(root, now=NOW, store=store)
    state = json.loads((send.runtime_dir(root) / seqrun.STATE_FILE).read_text(encoding="utf-8"))
    assert state["next"].startswith("2026-10-21")
    assert seqrun.due_now(root, datetime(2026, 10, 20, 9, 0)) is False
    assert seqrun.due_now(root, datetime(2026, 10, 21, 9, 0)) is True


def test_next_is_the_day_the_next_step_comes_due(active):
    import json
    from hermitcrm import send
    root, store, e = active
    seqrun.run(root, now=NOW, store=store)
    item = outreach.get_item(root, e.steps[0].item)
    item.message_id = "<m1@example.org>"          # as the send path writes it before SMTP
    outreach.write_item(root, item)
    store.create_interaction(MARA[0], "email", "out", contact=MARA[1], subject=item.subject,
                             body=item.body, message_id="<m1@example.org>",
                             date=NOW.replace(hour=12))
    seqrun.run(root, now=NOW.replace(hour=13), store=store)
    e = enrolments.get(root, e.id)
    assert e.steps[0].state == "done" and e.step == 2
    state = json.loads((send.runtime_dir(root) / seqrun.STATE_FILE).read_text(encoding="utf-8"))
    assert state["next"] == "2026-10-20T08:30"                    # 2 working days after Friday


def test_schedule_keep_hash_refuses_an_item_nobody_approved(active):
    root, store, e = active
    item = outreach.get_item(root, e.steps[0].item)
    item.state, item.send_hash = "ready", ""
    outreach.write_item(root, item)
    result = sendqueue.schedule(store, [item.id], now=NOW, keep_hash=True)
    assert "never approved" in result.refused[item.id]


def test_facts_see_a_meeting_booked_ahead(active):
    import json
    root, store, e = active
    (root / "inbox").mkdir(exist_ok=True)
    (root / "inbox" / "upcoming.json").write_text(json.dumps({"events": [{
        "start": "2026-10-20T10:00", "end": "2026-10-20T10:30",
        "companies": [{"slug": MARA[0]}]}]}), encoding="utf-8")
    from hermitcrm.store import load_config
    assert seqrun.facts(store, e, NOW, load_config(root)).meeting_ahead is True
    seqrun.run(root, now=NOW, store=store)
    assert (enrolments.get(root, e.id).state, enrolments.get(root, e.id).stop_reason) == (
        "stopped", "meeting")


def test_a_manual_email_skipped_after_days_skips_its_ready_item(tmp_path):
    from datetime import timedelta
    from sequence_fakes import TRIAL
    root, store, _ = make_folder(tmp_path)
    prepare(root, store)
    write_trial(root, TRIAL.replace('  wait_days = 0\n  text = "template"',
                                    '  wait_days = 0\n  mode = "manual"\n  skip_after_days = 2\n'
                                    '  text = "template"', 1))
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    seqrun.approve(store, e.id, now=NOW)
    seqrun.run(root, now=NOW, store=store)
    item = e.steps[0].item
    assert outreach.get_item(root, item).state == "ready"
    seqrun.run(root, now=NOW + timedelta(days=7), store=store)
    e = enrolments.get(root, e.id)
    assert (e.steps[0].state, e.steps[0].note) == ("skipped", "not done in 2 working days")
    found = outreach.get_item(root, item)
    assert (found.state, found.skip_reason, found.skip_note) == \
        ("skipped", "sequence-stopped", "not done in 2 working days")


def test_send_now_after_the_skip_deadline_is_held_before_any_run(tmp_path):
    """A Today page left open past skip_after_days: the run that would skip the
    step has not come, and the send-time check holds the mail anyway."""
    from datetime import timedelta
    from sequence_fakes import TRIAL
    root, store, _ = make_folder(tmp_path)
    prepare(root, store)
    write_trial(root, TRIAL.replace('  wait_days = 0\n  text = "template"',
                                    '  wait_days = 0\n  mode = "manual"\n  skip_after_days = 2\n'
                                    '  text = "template"', 1))
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    seqrun.approve(store, e.id, now=NOW)
    seqrun.run(root, now=NOW, store=store)
    item = outreach.get_item(root, e.steps[0].item)
    assert seqrun.send_check(store, item, NOW) == ""
    assert "step 1 of its sequence is skipped" in seqrun.send_check(store, item,
                                                                    NOW + timedelta(days=7))
