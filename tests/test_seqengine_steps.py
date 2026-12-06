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


"""The sequence engine: steps come due, complete, are skipped."""

from dataclasses import replace
from datetime import date, datetime

from hermitcrm.seqengine import Effect, Facts, ItemFact, Touch, advance
from test_seqengine_exits import FRI, enrolment, facts

SAT = datetime(2026, 10, 17, 10, 0)
MON = datetime(2026, 10, 19, 9, 0)
WED = datetime(2026, 10, 21, 9, 0)


def test_step_one_is_released_on_approval_day():
    new, effects, lines = advance(enrolment(), facts())
    assert (new.steps[0].state, new.steps[0].due, effects) == ("due", date(2026, 10, 16), [Effect("queue", "i1")])
    assert lines == ["step 1 due"]


def test_approved_on_a_saturday_waits_for_monday():
    e = enrolment(approved=SAT)
    assert advance(e, facts(now=SAT)) == (e, [], [])
    assert advance(e, facts(now=MON))[1] == [Effect("queue", "i1")]


def test_manual_mode_or_sending_off_releases_to_ready():
    assert advance(enrolment(), facts(send_on=False))[1] == [Effect("ready", "i1")]
    e = enrolment()
    e.steps[0].mode = "manual"
    assert advance(e, facts())[1] == [Effect("ready", "i1")]


def due_one():
    return advance(enrolment(), facts())[0]


def test_a_sent_email_completes_the_step_and_the_call_comes_due_two_working_days_later():
    sent = {"i1": ItemFact("sent", sent=datetime(2026, 10, 16, 9, 40), sent_with="int-1"), "i3": ItemFact("planned")}
    new, effects, lines = advance(due_one(), facts(now=MON, items=sent))
    assert (new.steps[0].state, new.steps[0].by, new.step, new.steps[1].state) == ("done", "int-1", 2, "pending")
    new, effects, lines = advance(new, facts(now=datetime(2026, 10, 20, 9, 0), items=sent))
    assert (new.steps[1].state, new.steps[1].due, effects) == ("due", date(2026, 10, 20), [])


def at_call():
    sent = {"i1": ItemFact("sent", sent=datetime(2026, 10, 16, 9, 40), sent_with="int-1"), "i3": ItemFact("planned")}
    return advance(due_one(), facts(now=datetime(2026, 10, 20, 9, 0), items=sent))[0], sent


def test_a_logged_call_completes_the_call_step():
    e, items = at_call()
    rang = Touch("c1", datetime(2026, 10, 20, 11, 0), "call", "out", contact="kim", call_outcome="no answer")
    new, _, lines = advance(e, facts(now=datetime(2026, 10, 20, 11, 5), items=items, touches=(rang,)))
    assert (new.steps[1].state, new.steps[1].by, new.step) == ("done", "c1", 3)


def test_a_call_not_made_is_skipped_after_its_days_and_the_email_follows():
    e, items = at_call()
    late = datetime(2026, 10, 23, 9, 0)          # due Tue 20; Thu 22 is the last day
    assert advance(e, facts(now=datetime(2026, 10, 22, 9, 0), items=items))[0].steps[1].state == "due"
    new, effects, _ = advance(e, facts(now=late, items=items))
    assert (new.steps[1].state, new.steps[1].note) == ("skipped", "not done in 2 working days")
    assert new.step == 3 and new.steps[2].state == "pending"
    later = datetime(2026, 10, 28, 9, 0)         # three working days after Fri 23
    assert advance(new, facts(now=later, items=items))[1] == [Effect("queue", "i3")]


def test_a_held_mail_pauses_and_a_resumed_one_is_queued_again():
    e = due_one()
    held = {"i1": ItemFact("planned", note="the text changed after it was approved"), "i3": ItemFact("planned")}
    new, effects, _ = advance(e, facts(now=MON, items=held))
    assert (new.state, new.stop_note, effects) == ("paused", "the text changed after it was approved", [])
    again = {"i1": ItemFact("planned"), "i3": ItemFact("planned")}       # due, but never released, or resumed
    assert advance(e, facts(now=MON, items=again))[1] == [Effect("queue", "i1")]
    assert advance(e, facts(now=MON, items={"i1": ItemFact("queued"), "i3": ItemFact("planned")}))[1] == []


def test_a_step_that_comes_due_late_counts_its_days_from_then():
    e, items = at_call()                                 # the call's earliest day is Tue 20
    e.steps[1].state, e.steps[1].due = "pending", None
    late = datetime(2026, 10, 26, 9, 0)                  # nothing ran until Mon 26
    new, _, _ = advance(e, facts(now=late, items=items))
    assert (new.steps[1].state, new.steps[1].due) == ("due", date(2026, 10, 26))     # shown, not skipped unseen


def test_a_reply_thread_email_is_skipped_when_no_email_went_before():
    e = enrolment(step=3)
    e.steps[0].state, e.steps[0].note = "skipped", "skipped by you"
    e.steps[1].state, e.steps[1].done = "skipped", datetime(2026, 10, 16, 9, 0)
    e.steps[2].thread = "reply"
    new, effects, _ = advance(e, facts(now=datetime(2026, 10, 28, 9, 0)))
    assert (new.steps[2].state, new.steps[2].note) == ("skipped", "no earlier email to reply to")
    # its planned item is skipped with it (it stayed planned for ever before phase 3)
    assert effects == [Effect("skip-step-item", "i3", note="no earlier email to reply to")]


def test_failed_missing_and_skipped_items():
    e = due_one()
    failed = advance(e, facts(now=MON, items={"i1": ItemFact("failed", note="550 no such user"), "i3": ItemFact("planned")}))[0]
    assert (failed.state, failed.stop_note) == ("paused", "550 no such user")
    missing = advance(e, facts(now=MON, items={"i3": ItemFact("planned")}))[0]
    assert (missing.state, missing.stop_note) == ("paused", "item i1 is missing")
    skipped = advance(e, facts(now=MON, items={"i1": ItemFact("skipped"), "i3": ItemFact("planned")}))[0]
    assert (skipped.steps[0].state, skipped.steps[0].note, skipped.step) == ("skipped", "skipped by you", 2)


def test_a_pause_with_a_date_ends_on_that_date():
    e = replace(due_one(), state="paused", paused_until=date(2026, 10, 21), stop_note="out of office")
    assert advance(e, facts(now=MON))[0].state == "paused"
    new, _, lines = advance(e, facts(now=WED))
    assert (new.state, new.paused_until, new.stop_note) == ("active", None, "") and "resumed" in lines


def test_the_last_step_finishes_it():
    e = enrolment(step=4)
    for s in e.steps[:3]:
        s.state, s.done = "done", datetime(2026, 10, 16, 9, 0)
    e.steps[3].state, e.steps[3].due = "done", date(2026, 10, 20)
    e.steps[3].done = datetime(2026, 10, 20, 9, 0)
    new, effects, lines = advance(e, facts(now=WED))
    assert (new.state, new.finished, new.step, effects) == ("finished", WED, 5, [])


def test_steps_skipped_at_enrolment_are_passed_over():
    e = enrolment()
    e.steps[0].state, e.steps[0].note = "skipped", "no email address"
    new, effects, _ = advance(e, facts(now=FRI))
    assert new.step == 2 and effects == []
    assert advance(new, facts(now=datetime(2026, 10, 20, 9, 0)))[0].steps[1].state == "due"


def test_a_step_that_comes_due_on_a_weekend_counts_its_days_from_monday():
    e, items = at_call()                                 # the call's earliest day is Tue 20
    e.steps[1].state, e.steps[1].due = "pending", None
    weekend = datetime(2026, 10, 24, 10, 0)              # nothing ran until Saturday 24
    new, _, _ = advance(e, facts(now=weekend, items=items))
    assert (new.steps[1].state, new.steps[1].due) == ("due", date(2026, 10, 26))


# ------------------------------------------------- LinkedIn and WhatsApp (phase 3)

from hermitcrm.enrolments import StepRun  # noqa: E402

DONE = datetime(2026, 10, 16, 9, 30)


def social(*steps, step=1):
    return enrolment(step=step, steps=list(steps))


def test_a_linkedin_step_is_released_ready_on_its_day():
    e = social(StepRun(1, "linkedin", action="connect", item="l1", skip_after_days=3))
    new, effects, lines = advance(e, facts(items={"l1": ItemFact("planned")}))
    assert (new.steps[0].state, effects, lines) == ("due", [Effect("ready", "l1")], ["step 1 due"])


def test_a_whatsapp_step_is_released_ready_even_with_sending_on():
    e = social(StepRun(1, "whatsapp", item="w1"))
    assert advance(e, facts(items={"w1": ItemFact("planned")}))[1] == [Effect("ready", "w1")]


def test_a_whatsapp_step_is_done_when_its_item_is_sent():
    e = advance(social(StepRun(1, "whatsapp", item="w1"), StepRun(2, "task", title="Decide")),
                facts(items={"w1": ItemFact("planned")}))[0]
    sent = {"w1": ItemFact("sent", sent=DONE, sent_with="int-9")}
    new, effects, _ = advance(e, facts(now=MON, items=sent))
    assert (new.steps[0].state, new.steps[0].done, new.steps[0].by, new.step) == \
        ("done", DONE, "int-9", 2)


def _connect_done(accepted):
    e = social(StepRun(1, "linkedin", action="connect", item="l1"),
               StepRun(2, "linkedin", action="message", wait_days=1, item="l2"))
    e.steps[0].state, e.steps[0].done = "done", DONE
    e.step = 2
    return e, {"l1": ItemFact("sent", sent=DONE, accepted=accepted), "l2": ItemFact("planned")}


def test_a_message_step_is_skipped_when_the_connect_was_not_accepted():
    e, items = _connect_done(False)
    assert advance(e, facts(now=FRI, items=items))[1] == []        # the wait first
    new, effects, _ = advance(e, facts(now=MON, items=items))
    assert (new.steps[1].state, new.steps[1].note) == ("skipped", "invite not accepted yet")
    assert effects == [Effect("skip-step-item", "l2", note="invite not accepted yet")]
    assert new.state == "finished"


def test_a_message_step_shows_when_the_connect_was_accepted():
    e, items = _connect_done(True)
    new, effects, _ = advance(e, facts(now=MON, items=items))
    assert (new.steps[1].state, effects) == ("due", [Effect("ready", "l2")])


def test_the_latest_earlier_connect_decides():
    e = social(StepRun(1, "linkedin", action="connect", item="l1"),
               StepRun(2, "linkedin", action="connect", item="l2"),
               StepRun(3, "linkedin", action="message", item="l3"), step=3)
    for s in e.steps[:2]:
        s.state, s.done = "done", DONE
    items = {"l1": ItemFact("sent", accepted=False), "l2": ItemFact("sent", accepted=True),
             "l3": ItemFact("planned")}
    assert advance(e, facts(items=items))[1] == [Effect("ready", "l3")]


def test_a_message_step_after_a_skipped_connect_is_skipped():
    e, items = _connect_done(False)
    e.steps[0].state = "skipped"
    items["l1"] = ItemFact("skipped")
    assert advance(e, facts(now=MON, items=items))[0].steps[1].state == "skipped"


def test_a_message_step_after_a_connect_skipped_as_already_connected_shows():
    e, items = _connect_done(False)
    e.steps[0].state = "skipped"
    items["l1"] = ItemFact("skipped", accepted=True)
    new, effects, _ = advance(e, facts(now=MON, items=items))
    assert new.steps[1].state == "due" and effects == [Effect("ready", "l2")]


def test_a_message_step_without_a_connect_step_shows():
    e = social(StepRun(1, "linkedin", action="message", item="l1"))
    assert advance(e, facts(items={"l1": ItemFact("planned")}))[1] == [Effect("ready", "l1")]


def test_a_step_skipped_after_days_skips_its_open_item():
    e = advance(social(StepRun(1, "linkedin", action="connect", item="l1", skip_after_days=3)),
                facts(items={"l1": ItemFact("planned")}))[0]        # due Fri 16
    ready = {"l1": ItemFact("ready")}
    assert advance(e, facts(now=WED, items=ready))[0].steps[0].state == "due"   # Wed 21 is the last day
    new, effects, _ = advance(e, facts(now=datetime(2026, 10, 22, 9, 0), items=ready))
    assert (new.steps[0].state, new.steps[0].note) == ("skipped", "not done in 3 working days")
    assert effects == [Effect("skip-step-item", "l1", note="not done in 3 working days")]


def test_a_skipped_call_step_has_no_skip_item_effect():
    e, items = at_call()
    new, effects, _ = advance(e, facts(now=datetime(2026, 10, 23, 9, 0), items=items))
    assert new.steps[1].state == "skipped" and effects == []
