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

"""A sequence may have AI steps: preview and enrol (sequences phase 4, task 1)."""
import pytest

from hermitcrm import enrolments, outreach, sequences, seqrun
from send_fakes import MARA, NOW, make_folder
from sequence_fakes import AIMIX, SOCIAL, prepare_social, write_trial

WHO = "/".join(MARA)


@pytest.fixture
def folder(tmp_path):
    root, store, settings = make_folder(tmp_path)
    prepare_social(root, store)          # Mara has a LinkedIn profile
    write_trial(root, AIMIX)
    return root, store


def test_preview_counts_ai_drafts_and_renders_no_ai_text(folder):
    root, store = folder
    plan = seqrun.preview(store, "aimix", [WHO], now=NOW)
    [row] = plan.rows
    assert row.ai_steps == [1, 4, 5]
    assert 1 not in row.texts and 4 not in row.texts and 5 not in row.texts
    assert row.texts[3][0] == ""                  # Re: the AI's subject, written by prepare
    assert plan.ai_drafts == 3
    assert row.approach == "Scaling the sales team"
    assert outreach.items(root) == [] and enrolments.every(root) == []


def test_enrol_with_an_ai_step_is_preparing_with_template_items_only(folder):
    root, store = folder
    [e] = seqrun.enrol(store, seqrun.preview(store, "aimix", [WHO], now=NOW), now=NOW)
    assert e.state == "preparing"
    assert [s.item != "" for s in e.steps] == [False, False, True, False, False]
    assert outreach.get_item(root, e.steps[2].item).state == "drafted"
    assert e.approach == "Scaling the sales team"


def test_a_sequence_that_names_its_approach_checks_that_one(folder):
    root, store = folder
    write_trial(root, AIMIX.replace('name = "AI mix', 'approach = "No such approach"\nname = "AI mix'))
    with pytest.raises(sequences.SequenceError, match="an approach called 'No such approach'"):
        seqrun.preview(store, "aimix", [WHO], now=NOW)


def test_a_whatsapp_ai_step_is_a_problem_of_the_sequence(folder):
    root, store = folder
    write_trial(root, SOCIAL.replace('type = "whatsapp"\n  wait_days = 1\n  text = "template"',
                                     'type = "whatsapp"\n  wait_days = 1\n  text = "ai"\n'
                                     '  brief = "x"'))
    assert any("a WhatsApp text is a template" in p for p in sequences.validate(root))
    with pytest.raises(sequences.SequenceError, match="a WhatsApp text is a template"):
        seqrun.preview(store, "social", [WHO], now=NOW)


def test_an_unknown_framework_on_an_ai_step_is_refused_at_preview(folder):
    root, store = folder
    write_trial(root, AIMIX.replace('brief = "Ask how they onboard new sales hires."',
                                    'brief = "Ask how they onboard new sales hires."\n'
                                    '  framework = "no-such-framework"'))
    with pytest.raises(sequences.SequenceError, match="no-such-framework"):
        seqrun.preview(store, "aimix", [WHO], now=NOW)
