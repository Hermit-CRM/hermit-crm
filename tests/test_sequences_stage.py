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

"""A closed company stops its sequence; the follow-up radar leaves an enrolled
contact to the sequence."""

from datetime import timedelta

import pytest

from hermitcrm import enrolments, followups, outreach, seqrun, sequences
from outreach_fakes import git
from send_fakes import MARA, NOW, make_folder
from sequence_fakes import prepare, write_trial

WHO = "/".join(MARA)


def nudges(store):
    return [r for r in followups.radar(store, today=NOW.date())
            if r.slug == MARA[0] and r.contact and r.contact.slug == MARA[1]
            and r.kind == followups.NUDGE]


def running(tmp_path):
    root, store, _ = make_folder(tmp_path)
    prepare(root, store)
    write_trial(root)
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    e = seqrun.approve(store, e.id, now=NOW)
    seqrun.run(root, now=NOW, store=store)
    return root, store, e


def test_disqualifying_the_company_stops_the_enrolment_in_the_same_commit(tmp_path):
    root, store, e = running(tmp_path)
    store.take_notices()
    store.update_company(MARA[0], stage="disqualified", lost_reason="too small")
    e = enrolments.get(root, e.id)
    assert (e.state, e.stop_reason, e.stop_note) == (
        "stopped", "stage", "the company is disqualified now")
    items = [outreach.get_item(root, s.item) for s in e.steps if s.item]
    assert items and all((i.state, i.skip_reason) == ("skipped", "company-closed")
                         for i in items)
    changed = git(root, "show", "--name-only", "--format=", "HEAD").split()
    assert e.path in changed and f"companies/{MARA[0]}/company.md" in changed
    assert any("1 sequence stopped" in n for n in store.take_notices())


def test_keep_drafts_pauses_it_and_resume_waits_for_an_open_stage(tmp_path):
    root, store, e = running(tmp_path)
    assert outreach.get_item(root, e.steps[0].item).state == "queued"
    store.update_company(MARA[0], stage="disqualified", lost_reason="x", keep_drafts=True)
    e = enrolments.get(root, e.id)
    assert (e.state, e.stop_note) == ("paused", "the company is disqualified now")
    first = outreach.get_item(root, e.steps[0].item)
    assert first.state == "planned" and first.send_hash       # unqueued, approval kept
    assert outreach.get_item(root, e.steps[2].item).state == "planned"
    assert any("1 sequence paused" in n for n in store.take_notices())
    with pytest.raises(sequences.SequenceError, match="disqualified"):
        seqrun.resume(store, e.id)


def test_a_stage_move_between_open_stages_leaves_it_alone(tmp_path):
    root, store, e = running(tmp_path)
    open_stages = [s for s in store.stages.names if store.stages.is_open(s)]
    other = next(s for s in open_stages if s != store.get(MARA[0]).stage)
    store.update_company(MARA[0], stage=other, force=True)
    assert enrolments.get(root, e.id).state == "active"


def test_the_radar_does_not_nudge_an_enrolled_contact(tmp_path):
    root, store, e = running(tmp_path)
    # a mail ten days ago: without the enrolment the radar would say "nudge"
    store.create_interaction(MARA[0], "email", "out", contact=MARA[1], body="Hi\n",
                             date=NOW - timedelta(days=10))
    assert not nudges(store)
    company = store.get(MARA[0])
    assert followups.for_contact(company, MARA[1], NOW.date(), enrolled=True) is None
    assert outreach.due_followups(store, today=NOW.date()) == [] or all(
        r.contact.slug != MARA[1] for r in outreach.due_followups(store, today=NOW.date()))
    seqrun.stop(store, e.id)
    assert nudges(store)
