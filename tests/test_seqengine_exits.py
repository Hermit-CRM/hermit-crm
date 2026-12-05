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


"""The sequence engine: working days and the exit rules."""

from datetime import date, datetime

from hermitcrm.enrolments import Enrolment, StepRun
from hermitcrm.seqengine import Effect, Facts, ItemFact, Touch, add_working_days, advance

FRI = datetime(2026, 10, 16, 9, 0)      # a Friday
WEEK = (0, 1, 2, 3, 4)


def enrolment(**kw):
    base = dict(id="e1", state="active", sequence="trial", company="acme", contact="kim",
                call_stops=["conversation"], step=1, created=FRI, approved=FRI,
                steps=[StepRun(1, "email", item="i1"), StepRun(2, "call", wait_days=2, skip_after_days=2),
                       StepRun(3, "email", wait_days=3, item="i3"), StepRun(4, "task", wait_days=2, title="Decide")])
    base.update(kw)
    return Enrolment(**base)


def facts(**kw):
    base = dict(now=FRI, items={"i1": ItemFact("planned"), "i3": ItemFact("planned")})
    base.update(kw)
    return Facts(**base)


def test_working_days():
    assert add_working_days(date(2026, 10, 16), 0, WEEK) == date(2026, 10, 16)
    assert add_working_days(date(2026, 10, 17), 0, WEEK) == date(2026, 10, 19)   # Saturday
    assert add_working_days(date(2026, 10, 16), 1, WEEK) == date(2026, 10, 19)
    assert add_working_days(date(2026, 10, 16), 3, WEEK) == date(2026, 10, 21)
    assert add_working_days(date(2026, 10, 17), 2, ()) == date(2026, 10, 19)


def stopped(e, f):
    new, effects, lines = advance(e, f)
    return new.state, new.stop_reason, effects


def test_a_reply_from_anyone_at_the_company_stops_it():
    t = Touch("t1", datetime(2026, 10, 19, 8, 0), "email", "in", contact="someone-else")
    assert stopped(enrolment(), facts(touches=(t,))) == ("stopped", "replied", [Effect("skip-items")])


def test_a_reply_from_before_the_day_of_enrolling_does_not():
    t = Touch("t1", datetime(2026, 10, 15, 8, 0), "email", "in", contact="kim")
    assert advance(enrolment(), facts(touches=(t,)))[0].state == "active"


def test_a_reply_in_review_or_logged_with_only_a_date_counts():
    waited = enrolment(created=datetime(2026, 10, 14, 9, 0))        # enrolled Wed, approved Fri
    t = Touch("t1", datetime(2026, 10, 15, 8, 0), "email", "in", contact="kim")
    assert stopped(waited, facts(touches=(t,)))[:2] == ("stopped", "replied")
    midnight = Touch("t2", datetime(2026, 10, 16, 0, 0), "email", "in", contact="kim")
    assert stopped(enrolment(), facts(touches=(midnight,)))[:2] == ("stopped", "replied")


def test_the_other_exits():
    e = enrolment()
    assert stopped(e, facts(do_not_contact=True))[:2] == ("stopped", "do-not-contact")
    assert stopped(e, facts(suppressed="bounced"))[:2] == ("stopped", "bounced")
    assert stopped(e, facts(suppressed="manual"))[:2] == ("stopped", "opted-out")
    assert stopped(e, facts(meeting_ahead=True))[:2] == ("stopped", "meeting")
    met = Touch("m", datetime(2026, 10, 20, 15, 0), "meeting", "out", contact="kim")
    assert stopped(e, facts(touches=(met,)))[:2] == ("stopped", "meeting")
    spoke = Touch("c", datetime(2026, 10, 20, 15, 0), "call", "out", contact="kim", call_outcome="conversation")
    assert stopped(e, facts(touches=(spoke,)))[:2] == ("stopped", "call")
    rang = Touch("c", datetime(2026, 10, 20, 15, 0), "call", "out", contact="kim", call_outcome="no answer")
    assert advance(e, facts(touches=(rang,)))[0].state == "active"


def test_do_not_contact_wins_over_a_reply():
    t = Touch("t1", datetime(2026, 10, 19, 8, 0), "email", "in", contact="kim")
    assert stopped(enrolment(), facts(touches=(t,), do_not_contact=True))[1] == "do-not-contact"


def test_a_closed_stage_or_a_missing_record_pauses_with_the_reason():
    new, effects, _ = advance(enrolment(), facts(stage_open=False, stage="lost"))
    assert (new.state, new.stop_note, effects) == ("paused", "the company is lost now", [])
    gone, _, _ = advance(enrolment(), facts(in_crm=False))
    assert (gone.state, gone.stop_note) == ("paused", "acme/kim is not in the CRM any more")
    assert advance(gone, facts(in_crm=False)) == (gone, [], [])


def test_nothing_happens_to_a_closed_enrolment_and_the_argument_is_untouched():
    done = enrolment(state="finished")
    assert advance(done, facts(do_not_contact=True)) == (done, [], [])
    e = enrolment()
    advance(e, facts(do_not_contact=True))
    assert e.state == "active"
