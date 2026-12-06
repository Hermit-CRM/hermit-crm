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

"""Review helpers: problems, approve with what was shown, approve the ready
ones, edits before and after approval, regenerate (sequences phase 4, task 3)."""
from datetime import date, datetime

import pytest

from hermitcrm import enrolments, outreach, send, sequences, seqrun
from outreach_fakes import FakeAI, ai, default_draft, fake_page
from send_fakes import MARA, NOW, make_folder
from sequence_fakes import AIMIX, SOCIAL, prepare, prepare_social, write_trial

WHO = "/".join(MARA)


def items_of(root, e):
    e = enrolments.get(root, e.id)
    return {s.n: outreach.get_item(root, s.item) for s in e.steps if s.item}


def tools(store, fake):
    enricher = ai(fake)
    researcher = outreach.researcher_for("scrape", enricher, fetcher=fake_page,
                                         today=store.today(), timeout=10)
    return researcher, outreach.AIDrafter(store, enricher)


def varied(prompt):
    """The fake AI's draft, with a connection note of its own (the fake writes
    the same first touch for every channel, which the repeat check would flag)."""
    out = default_draft(prompt)
    if "This message: A short connection note" in prompt:
        out["body"] = "Hi Mara, I saw your team is hiring. Glad to connect here."
    return out


@pytest.fixture
def trial(tmp_path):
    root, store, _ = make_folder(tmp_path)
    prepare(root, store)
    write_trial(root)
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    return root, store, e


@pytest.fixture
def aimix(tmp_path):
    root, store, _ = make_folder(tmp_path)
    prepare_social(root, store)
    write_trial(root, AIMIX)
    [e] = seqrun.enrol(store, seqrun.preview(store, "aimix", [WHO], now=NOW), now=NOW)
    e = seqrun.prepare(store, e.id, *tools(store, FakeAI(drafts=[varied])), now=NOW)
    return root, store, e


# ------------------------------------------------------------------ problems

def test_a_follow_up_that_repeats_the_first_email_is_a_problem_and_blocks_approve(aimix):
    root, store, e = aimix
    items = items_of(root, e)
    items[3].body = items[1].body
    outreach.write_item(root, items[3])
    found = seqrun.review_problems(store, enrolments.get(root, e.id))
    assert found == {items[3].id: ["repeats step 1"]}
    with pytest.raises(sequences.SequenceError, match="repeats step 1"):
        seqrun.approve(store, e.id, now=NOW)
    assert enrolments.get(root, e.id).state == "review"


@pytest.mark.parametrize("text,sid", [(None, "trial"), (SOCIAL, "social")])
def test_the_shipped_style_sequences_are_not_flagged_as_repeats(tmp_path, text, sid):
    root, store, _ = make_folder(tmp_path)
    prepare_social(root, store)
    write_trial(root, text) if text else write_trial(root)
    [e] = seqrun.enrol(store, seqrun.preview(store, sid, [WHO], now=NOW), now=NOW)
    for item in items_of(root, e).values():     # as if the AI had written them all
        item.ai_body = item.body
        outreach.write_item(root, item)
    assert seqrun.review_problems(store, enrolments.get(root, e.id)) == {}


def test_approve_refuses_a_text_step_with_no_text_yet(tmp_path):
    root, store, _ = make_folder(tmp_path)
    prepare_social(root, store)
    write_trial(root, AIMIX)
    [e] = seqrun.enrol(store, seqrun.preview(store, "aimix", [WHO], now=NOW), now=NOW)
    e.state = "review"
    enrolments.write(root, e)
    with pytest.raises(sequences.SequenceError, match="step 1 has no text yet"):
        seqrun.approve(store, e.id, now=NOW)


# ------------------------------------------------------------ what was shown

def test_approve_with_a_stale_card_code_is_refused(trial):
    root, store, e = trial
    code = seqrun.review_code(store, e)
    item = items_of(root, e)[1]
    item.body = item.body.replace("today", "these days")
    outreach.write_item(root, item)
    with pytest.raises(sequences.SequenceError, match="changed since you read them"):
        seqrun.approve(store, e.id, now=NOW, shown=code)
    assert enrolments.get(root, e.id).state == "review"
    e = seqrun.approve(store, e.id, now=NOW, shown=seqrun.review_code(store, e))
    assert e.state == "active"


def test_the_shown_code_covers_the_pitch_and_the_number(tmp_path):
    root, store, _ = make_folder(tmp_path)
    prepare_social(root, store)
    [e] = seqrun.enrol(store, seqrun.preview(store, "social", [WHO], now=NOW), now=NOW)
    items = items_of(root, e)
    before = seqrun.shown_code(store, list(items.values()))
    items[2].pitch = "Another pitch"
    assert seqrun.shown_code(store, list(items.values())) != before
    items = items_of(root, e)
    store.update_contact(*MARA, phone="+49 30 7654321")
    assert seqrun.shown_code(store, list(items.values())) != before


def test_ready_to_approve_leaves_out_one_with_a_failing_check(trial):
    root, store, e = trial
    assert [x.id for x in seqrun.ready_to_approve(store)] == [e.id]
    item = items_of(root, e)[1]
    item.body = item.body.replace("today", "[TOPIC]")
    outreach.write_item(root, item)
    assert seqrun.ready_to_approve(store) == []


def test_approve_ready_approves_only_what_was_shown_and_releases_step_1(trial):
    root, store, e = trial
    code = seqrun.review_code(store, e)
    done, not_done = seqrun.approve_ready(store, {e.id: "00000000"}, now=NOW)
    assert done == [] and not_done == [f"{e.id}: changed since you looked"]
    assert enrolments.get(root, e.id).state == "review"
    done, not_done = seqrun.approve_ready(store, {e.id: code, "nobody": "x"}, now=NOW)
    assert done == [e.id] and not_done == ["nobody: changed since you looked"]
    e = enrolments.get(root, e.id)
    assert e.state == "active"
    assert items_of(root, e)[1].state == "queued"


# -------------------------------------------------------------------- edits

def test_edit_in_review_tracks_the_edit_and_rechecks(aimix):
    root, store, e = aimix
    first = items_of(root, e)[1]
    item, rewritten = seqrun.edit_text(store, first.id, body=first.body.replace(
        "caught my eye", "stood out to me"), note="warmer")
    assert len(item.edits) == 1 and item.edits[0].note == "warmer"
    assert item.body.count("If this is not for you") == 1
    assert item.ai_body != item.body and item.state == "drafted"
    assert rewritten == []
    assert outreach.get_item(root, first.id) == item
    item, _ = seqrun.edit_text(store, first.id, body=item.body.replace("Where", "[WHERE]"))
    assert any("gap" in c for c in item.checks)


def test_edit_after_approval_restamps_when_the_file_was_untouched(trial):
    root, store, e = trial
    seqrun.approve(store, e.id, now=NOW)
    third = items_of(root, e)[3]
    item, _ = seqrun.edit_text(store, third.id, body=third.body.replace("reach", "find"))
    assert "find you" in item.body and item.state == "planned"
    assert item.send_hash == send.approval_hash(store, item) and item.checks == []
    assert seqrun.changed_items(store, e.id) == []


def test_edit_after_an_outside_change_does_not_restamp(trial):
    root, store, e = trial
    seqrun.approve(store, e.id, now=NOW)
    third = items_of(root, e)[3]
    third.body = third.body.replace("reach", "get to")
    outreach.write_item(root, third)
    seqrun.edit_text(store, third.id, body=third.body.replace("Did", "So, did"))
    assert [i.id for i in seqrun.changed_items(store, e.id)] == [third.id]


def test_an_edit_after_approval_that_fails_a_check_is_refused(tmp_path):
    root, store, _ = make_folder(tmp_path)
    prepare_social(root, store)
    [e] = seqrun.enrol(store, seqrun.preview(store, "social", [WHO], now=NOW), now=NOW)
    seqrun.approve(store, e.id, now=NOW)
    items = items_of(root, e)
    for n in (1, 3):                                # an email and a WhatsApp text
        before = outreach.get_item(root, items[n].id)
        with pytest.raises(sequences.SequenceError, match="Not saved"):
            seqrun.edit_text(store, items[n].id, body=items[n].body + "\n[NAME]\n")
        assert outreach.get_item(root, items[n].id) == before


def test_editing_the_first_subject_rewrites_the_re_subjects(trial):
    root, store, e = trial
    first = items_of(root, e)[1]
    item, rewritten = seqrun.edit_text(store, first.id, subject="Onboarding at Lindenhof")
    assert item.subject == "Onboarding at Lindenhof" and rewritten == [3]
    assert items_of(root, e)[3].subject == "Re: Onboarding at Lindenhof"


def test_edit_refuses_a_sent_try_a_stopped_enrolment_and_an_empty_body(trial):
    root, store, e = trial
    first = items_of(root, e)[1]
    with pytest.raises(sequences.SequenceError, match="empty"):
        seqrun.edit_text(store, first.id, body="  \n")
    first.message_id = "<abc@mail.example.com>"
    outreach.write_item(root, first)
    with pytest.raises(sequences.SequenceError, match="look in Sent first"):
        seqrun.edit_text(store, first.id, body="Hi\n\nNew\n\nSam\n")
    third = items_of(root, e)[3]
    seqrun.stop(store, e.id)
    with pytest.raises(sequences.SequenceError, match="stopped"):
        seqrun.edit_text(store, third.id, body="Hi\n\nNew\n\nSam\n")


# --------------------------------------------------------------- regenerate

def test_regenerate_moves_the_old_text_to_earlier(aimix):
    root, store, e = aimix
    first = items_of(root, e)[1]
    seqrun.edit_text(store, first.id, body=first.body.replace("caught my eye", "stood out"))
    old = outreach.get_item(root, first.id)

    def other(prompt):
        out = default_draft(prompt)
        out["body"] = out["body"].replace("Hi ", "Hello ", 1)
        return out

    item = seqrun.regenerate(store, e.id, 1, tools(store, FakeAI(drafts=[other]))[1],
                             note="too stiff")
    assert item.body.startswith("Hello ") and item.ai_body == item.body
    assert item.edits == [] and len(item.earlier) == 1
    assert item.earlier[0].ai_body == old.ai_body and item.earlier[0].why == "too stiff"
    assert len(item.earlier[0].edits) == 1
    assert item.body.count("If this is not for you") == 1
    assert items_of(root, e)[3].subject == f"Re: {item.subject}"


def test_regenerate_only_in_review_and_only_an_ai_step(aimix):
    root, store, e = aimix
    drafter = tools(store, FakeAI())[1]
    with pytest.raises(sequences.SequenceError, match="template"):
        seqrun.regenerate(store, e.id, 3, drafter)
    with pytest.raises(sequences.SequenceError, match="no text"):
        seqrun.regenerate(store, e.id, 2, drafter)
    seqrun.approve(store, e.id, now=NOW)
    with pytest.raises(sequences.SequenceError, match="active"):
        seqrun.regenerate(store, e.id, 1, drafter)


def test_regenerate_writes_nothing_when_it_was_approved_meanwhile(aimix):
    root, store, e = aimix
    before = items_of(root, e)[1]

    def approve_then_draft(prompt):
        seqrun.approve(store, e.id, now=NOW)
        return default_draft(prompt)

    with pytest.raises(sequences.SequenceError, match="changed while"):
        seqrun.regenerate(store, e.id, 1, tools(store, FakeAI(drafts=[approve_then_draft]))[1])
    after = items_of(root, e)[1]
    assert after.body == before.body and after.earlier == [] and after.state == "planned"


def test_a_failed_regenerate_changes_nothing(aimix):
    root, store, e = aimix
    before = items_of(root, e)[1]
    with pytest.raises(sequences.SequenceError, match="no usable draft"):
        seqrun.regenerate(store, e.id, 1,
                          tools(store, FakeAI(drafts=[RuntimeError("down")]))[1])
    assert items_of(root, e)[1] == before


# -------------------------------------------------------------------- dates

def test_earliest_dates_count_from_approval_and_closed_steps(trial):
    root, store, e = trial
    days = (0, 1, 2, 3, 4)
    got = seqrun.earliest_dates(e, date(2026, 10, 16), days)       # a Friday
    assert got == {1: date(2026, 10, 16), 2: date(2026, 10, 20), 3: date(2026, 10, 23),
                   4: date(2026, 10, 27)}
    e.steps[0].state, e.steps[0].due = "done", date(2026, 10, 19)
    e.steps[0].done = datetime(2026, 10, 19, 10, 0)
    e.steps[1].state, e.steps[1].due = "due", date(2026, 10, 21)
    got = seqrun.earliest_dates(e, date(2026, 10, 22), days)
    assert got[1] == date(2026, 10, 19) and got[2] == date(2026, 10, 21)
    assert got[3] == date(2026, 10, 27)         # step 2 can close today at the earliest
