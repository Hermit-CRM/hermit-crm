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

"""Prepare: research once, one AI draft per AI step (sequences phase 4, task 2)."""
import subprocess

import pytest

from hermitcrm import enrolments, outreach, sequences, seqrun
from hermitcrm.outreach import Brief
from outreach_fakes import FakeAI, ai, default_draft, fake_page
from send_fakes import MARA, NOW, make_folder
from sequence_fakes import AIMIX, OPT_OUT, prepare_social, write_trial

WHO = "/".join(MARA)


def subjects(root):
    return subprocess.run(["git", "log", "--format=%s"], cwd=root, capture_output=True,
                          text=True, check=True).stdout.splitlines()


@pytest.fixture
def enrolled(tmp_path):
    root, store, settings = make_folder(tmp_path)
    prepare_social(root, store)
    write_trial(root, AIMIX)
    [e] = seqrun.enrol(store, seqrun.preview(store, "aimix", [WHO], now=NOW), now=NOW)
    return root, store, e


def tools(store, fake):
    enricher = ai(fake)
    researcher = outreach.researcher_for("scrape", enricher, fetcher=fake_page,
                                         today=store.today(), timeout=10)
    return researcher, outreach.AIDrafter(store, enricher)


def test_prepare_drafts_each_ai_step_and_moves_to_review(enrolled):
    root, store, e = enrolled
    fake = FakeAI()
    e = seqrun.prepare(store, e.id, *tools(store, fake), now=NOW)
    assert e.state == "review" and e.stop_note == ""
    items = {s.n: outreach.get_item(root, s.item) for s in e.steps if s.item}
    assert sorted(items) == [1, 3, 4, 5]
    first = items[1]
    assert (first.state, first.kind, first.channel) == ("drafted", "first-touch", "email")
    assert first.approach == "Scaling the sales team" and first.notes_linked
    assert first.ai_body == first.body and first.body.count(OPT_OUT) == 1
    assert items[3].subject == f"Re: {first.subject}" and not items[3].ai_body
    assert items[4].kind == "first-touch" and items[5].kind == "follow-up"
    assert items[4].subject == "" and items[5].subject == ""
    assert all(i.enrolment == e.id and i.step == n for n, i in items.items())
    assert subjects(root)[0] == f"sequence: {e.id} prepared"
    assert f"sequence: {e.id} research" in subjects(root)


def test_later_drafts_are_given_the_earlier_texts(enrolled):
    root, store, e = enrolled
    fake = FakeAI()
    seqrun.prepare(store, e.id, *tools(store, fake), now=NOW)
    prompts = [c["prompt"] for c in fake.of("draft")]
    assert len(prompts) == 3
    first_body = outreach.get_item(root, enrolments.get(root, e.id).steps[0].item).body
    line = first_body.splitlines()[2]
    assert "the earlier steps of this sequence" not in prompts[0]
    assert line in prompts[1] and line in prompts[2]
    assert "Did my note about" in prompts[1]                 # the template step 3 too
    assert "This message: A short connection note" in prompts[1]


def test_a_failing_draft_leaves_it_preparing_with_the_reason_and_writes_no_item(enrolled):
    root, store, e = enrolled
    fake = FakeAI(drafts=[default_draft, RuntimeError("the AI tool crashed")])
    before = {i.id for i in outreach.items(root)}
    with pytest.raises(sequences.SequenceError, match="crashed"):
        seqrun.prepare(store, e.id, *tools(store, fake), now=NOW)
    after = enrolments.get(root, e.id)
    assert after.state == "preparing" and after.stop_note.startswith("preparation failed")
    assert {i.id for i in outreach.items(root)} == before
    # Prepare again works.
    again = seqrun.prepare(store, e.id, *tools(store, FakeAI()), now=NOW)
    assert again.state == "review" and again.stop_note == ""


def test_declined_while_preparing_writes_nothing(enrolled):
    root, store, e = enrolled

    def draft(prompt):
        if enrolments.get(root, e.id).state == "preparing":
            seqrun.decline(store, e.id, "bad-fit")
        return default_draft(prompt)

    before = {i.id for i in outreach.items(root)}
    out = seqrun.prepare(store, e.id, *tools(store, FakeAI(drafts=[draft])), now=NOW)
    assert out.state == "stopped"
    assert {i.id for i in outreach.items(root)} == before


def test_prepare_all_goes_on_after_one_fails(tmp_path):
    root, store, settings = make_folder(tmp_path)
    prepare_social(root, store)
    write_trial(root, AIMIX)
    [e] = seqrun.enrol(store, seqrun.preview(store, "aimix", [WHO], now=NOW), now=NOW)
    seen = []
    result = seqrun.prepare_all(store, [e.id, "no-such-enrolment"], *tools(store, FakeAI()),
                                lambda *a, **k: seen.append(a))
    assert result["prepared"] == 1 and len(result["lines"]) == 2
    assert "not prepared" in result["lines"][1]
    assert result["link"] == "/sequences?tab=review"


def test_brief_step_is_in_the_text_only_when_set():
    assert "This message" not in Brief(who="Mara Keller").text()
    assert Brief(who="Mara Keller", step="Ask about onboarding.").text().endswith(
        "This message: Ask about onboarding.")
