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

"""Preview and enrol (sequences phase 1, task 6)."""
from datetime import date
from pathlib import Path

import pytest

from hermitcrm import enrolments, outreach, sequences, seqrun
from send_fakes import MARA, NOW, make_folder
from sequence_fakes import LINKEDIN_STEP, TASK_STEP, TRIAL, prepare, write_trial

WHO = "/".join(MARA)


@pytest.fixture
def folder(tmp_path):
    root, store, settings = make_folder(tmp_path)
    prepare(root, store)
    write_trial(root)
    return root, store


def test_preview_lets_the_demo_contact_in_with_dates(folder):
    root, store = folder
    plan = seqrun.preview(store, "trial", [WHO], now=NOW)       # NOW is Friday 16 October 2026
    assert [(r.company, r.contact, r.reason) for r in plan.rows] == [(*MARA, "")]
    assert plan.left_out == []
    assert plan.rows[0].dates == {1: date(2026, 10, 16), 2: date(2026, 10, 20),
                                  3: date(2026, 10, 23), 4: date(2026, 10, 27)}
    assert outreach.items(root) == [] and enrolments.every(root) == []      # no writes


def test_preview_refuses_what_phase_one_cannot_do(folder):
    root, store = folder
    write_trial(root, TRIAL.replace(TASK_STEP, LINKEDIN_STEP))        # a valid linkedin step
    assert sequences.validate(root) == []
    seqrun.preview(store, "trial", [WHO], now=NOW)                  # phase 3: it is
    write_trial(root, TRIAL.replace('text = "template"\n  subject',
                                    'text = "ai"\n  brief = "x"\n  subject'))
    assert seqrun.preview(store, "trial", [WHO], now=NOW).rows[0].ai_steps == [1]   # phase 4
    with pytest.raises(sequences.SequenceError, match="no sequence 'nope'"):
        seqrun.preview(store, "nope", [WHO], now=NOW)


def test_a_sequence_with_a_problem_names_the_problem(folder):
    root, store = folder
    write_trial(root, TRIAL.replace("wait_days = 3", "wait_days = 99"))
    with pytest.raises(sequences.SequenceError, match="sequence 'trial' step 3"):
        seqrun.preview(store, "trial", [WHO], now=NOW)


def test_enrol_writes_the_enrolment_and_two_drafted_emails_in_one_commit(folder):
    root, store = folder
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    assert (e.state, e.sequence, e.step, e.call_stops) == ("review", "trial", 1, ["conversation"])
    assert [(s.type, s.state, bool(s.item)) for s in e.steps] == [
        ("email", "pending", True), ("call", "pending", False),
        ("email", "pending", True), ("task", "pending", False)]
    first, second = (outreach.get_item(root, e.steps[0].item),
                     outreach.get_item(root, e.steps[2].item))
    assert (first.state, first.kind, first.enrolment, first.step) == (
        "drafted", "first-touch", e.id, 1)
    assert (second.kind, second.step) == ("follow-up", 3)
    assert first.approach == "" and first.batch == f"{NOW:%Y-%m-%dT%H%M}-trial"
    assert first.subject == "A question about Lindenhof Data"
    assert second.subject == "Re: A question about Lindenhof Data"
    assert first.body.startswith("Hi Mara,\n\nHow does Lindenhof Data handle onboarding today?")
    assert first.body.endswith("\n\nIf this is not for you, tell me and I will not write again.\n")
    assert "tell me and I will not write again" in second.body
    assert first.checks == [] and second.checks == []
    assert enrolments.get(root, e.id) == e
    from outreach_fakes import git
    assert git(root, "log", "-1", "--format=%s").strip() == f"sequence: {e.id} enrolled"
    assert sorted(git(root, "show", "--name-only", "--format=", "HEAD").split()) == sorted(
        [e.path, first.path, second.path])


def test_a_second_enrolment_for_the_company_is_left_out(folder):
    root, store = folder
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    again = seqrun.preview(store, "trial", [WHO], now=NOW)
    assert again.rows == [] and e.id in again.left_out[0].reason


def test_a_contact_without_a_phone_number_keeps_the_sequence_minus_the_call(folder):
    root, store = folder
    store.update_contact(MARA[0], MARA[1], phone="")
    row = seqrun.preview(store, "trial", [WHO], now=NOW).rows[0]
    assert row.skipped == {2: "no phone number"}
    assert row.dates == {1: date(2026, 10, 16), 3: date(2026, 10, 21), 4: date(2026, 10, 23)}
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    assert (e.steps[1].state, e.steps[1].note) == ("skipped", "no phone number")


def test_a_contact_without_an_email_address_keeps_the_call_and_the_task(folder):
    root, store = folder
    store.update_contact(MARA[0], MARA[1], email="")
    row = seqrun.preview(store, "trial", [WHO], now=NOW).rows[0]
    assert row.skipped == {1: "no email address", 3: "no email address"}
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    assert [s.state for s in e.steps] == ["skipped", "pending", "skipped", "pending"]
    assert outreach.items(root) == []


def test_an_email_only_sequence_leaves_a_contact_without_an_address_out(folder):
    root, store = folder
    only_email = TRIAL.split("  [[sequence.step]]\n  type = \"call\"")[0]
    write_trial(root, only_email)
    store.update_contact(MARA[0], MARA[1], email="")
    plan = seqrun.preview(store, "trial", [WHO], now=NOW)
    assert plan.rows == [] and plan.left_out[0].reason == "no email address"


def test_a_blocked_country_skips_the_email_steps(tmp_path):
    root, store, _ = make_folder(tmp_path, config={"send_email_block_countries": ["DE"]})
    prepare(root, store)
    write_trial(root)
    store.update_company(MARA[0], country="DE")
    row = seqrun.preview(store, "trial", [WHO], now=NOW).rows[0]
    assert row.skipped == {1: "email to DE is blocked", 3: "email to DE is blocked"}


def test_an_empty_field_or_a_missing_language_leaves_the_contact_out(folder):
    root, store = folder
    write_trial(root, TRIAL.replace('subject = "A question about {company}"',
                                    'subject = { de = "Eine Frage" }'))
    out = seqrun.preview(store, "trial", [WHO], now=NOW).left_out
    assert [r.reason for r in out] == ["no text in en for step 1"]   # prepare() set en


def test_an_empty_custom_field_leaves_the_contact_out_and_nothing_writes_a_bracket(folder):
    root, store = folder
    with (Path(root) / "fields.toml").open("a", encoding="utf-8") as f:
        f.write('\n[[field]]\nkey = "segment"\nlabel = "segment"\ntype = "text"\n'
                'applies_to = "company"\nmessaging = true\nshow_in = ["detail"]\n')
    write_trial(root, TRIAL.replace("handle onboarding today?", "handle {segment} today?"))
    plan = seqrun.preview(store, "trial", [WHO], now=NOW)
    assert plan.rows == [] and "is empty for this contact" in plan.left_out[0].reason
    assert seqrun.enrol(store, plan, now=NOW) == [] and outreach.items(root) == []
    store.update_company(MARA[0], custom={"segment": "fintech"})
    plan = seqrun.preview(store, "trial", [WHO], now=NOW)
    assert plan.left_out == [], plan.left_out
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    body = outreach.get_item(root, e.steps[0].item).body
    assert "handle fintech today?" in body and "[" not in body


def test_a_contact_field_fills_the_template_per_person(folder):
    root, store = folder
    with (Path(root) / "fields.toml").open("a", encoding="utf-8") as f:
        f.write('\n[[field]]\nkey = "academy_url"\nlabel = "academy url"\ntype = "text"\n'
                'applies_to = "contact"\nmessaging = true\nshow_in = ["detail"]\n')
    assert "academy_url" in sequences.custom_field_keys(root)
    write_trial(root, TRIAL.replace("handle onboarding today?", "open {academy_url} today?"))
    assert sequences.validate(root) == []
    plan = seqrun.preview(store, "trial", [WHO], now=NOW)
    assert plan.rows == [] and "is empty for this contact" in plan.left_out[0].reason
    store.update_contact(MARA[0], MARA[1], custom={"academy_url": "https://example.com/a/mara"})
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    body = outreach.get_item(root, e.steps[0].item).body
    assert "open https://example.com/a/mara today?" in body


def test_fields_for_has_the_built_in_names_and_an_empty_owner_stays_empty(folder):
    root, store = folder
    company = store.get(MARA[0])
    values = seqrun.fields_for(store, company, company.contacts[MARA[1]], {})
    assert values["first"] == "Mara" and values["company"] == "Lindenhof Data"
    assert values["owner_first_name"] == "" and values["owner_name"] == ""
    values = seqrun.fields_for(store, company, company.contacts[MARA[1]],
                               {"owner_name": "Sam Rivera"})
    assert (values["owner_first_name"], values["owner_name"]) == ("Sam", "Sam Rivera")


def test_a_closed_company_is_left_out_even_for_one_named_contact(folder):
    root, store = folder
    store.update_company(MARA[0], stage="disqualified", lost_reason="too small")
    plan = seqrun.preview(store, "trial", [WHO], now=NOW, anyway=[WHO])
    assert plan.rows == [] and "disqualified" in plan.left_out[0].reason


def test_more_than_ten_contacts_all_get_a_row(folder):
    root, store = folder
    everyone = [f"{c.slug}/{p}" for c in store.all() for p in c.contacts]
    assert len(everyone) > 10
    plan = seqrun.preview(store, "trial", everyone, now=NOW)
    assert len(plan.rows) + len(plan.left_out) == len(everyone)
    assert not any(r.reason == "over the batch limit" for r in plan.left_out)
    companies = [r.company for r in plan.rows]
    assert len(companies) == len(set(companies))                        # one contact per company


def test_enrol_anyway_lifts_a_judgement_but_keeps_one_contact_per_company(folder):
    root, store = folder
    from datetime import timedelta
    store.create_interaction(MARA[0], "email", "out", subject="Hello", contact=MARA[1],
                             date=NOW - timedelta(days=3))
    store.create_contact(MARA[0], "Jonas", "Weber", email="jonas@lindenhof-data.example.com",
                         phone="+49 30 7654321", language="en")
    jonas = f"{MARA[0]}/jonas-weber"
    plan = seqrun.preview(store, "trial", [WHO], now=NOW)
    [out] = plan.left_out
    assert out.reason.startswith("messaged 3 days ago") and out.overridable
    plan = seqrun.preview(store, "trial", [jonas, WHO], anyway=[WHO], now=NOW)
    assert [r.record for r in plan.rows] == [WHO]
    assert any("drafted anyway" in w for w in plan.rows[0].warnings)
    assert [(r.record, r.reason) for r in plan.left_out] == [
        (jonas, "its company already has a contact in this batch")]
    [e] = seqrun.enrol(store, plan, now=NOW)
    assert outreach.get_item(root, e.steps[0].item).flags == plan.rows[0].warnings


def test_a_fact_is_never_lifted_by_enrol_anyway(folder):
    root, store = folder
    store.update_company(MARA[0], tags=["do-not-contact"])
    plan = seqrun.preview(store, "trial", [WHO], anyway=[WHO], now=NOW)
    assert plan.rows == [] and plan.left_out[0].reason == "tagged do-not-contact"
    assert plan.left_out[0].overridable is False


def test_a_template_sequence_needs_no_approach(folder):
    root, store = folder
    store.update_company(MARA[0], country="US")     # fits no approach
    plan = seqrun.preview(store, "trial", [WHO], now=NOW)
    assert [r.reason for r in plan.rows] == [""] and plan.rows[0].warnings == []


def test_enrolling_the_same_preview_twice_makes_one_enrolment(folder):
    root, store = folder
    plan = seqrun.preview(store, "trial", [WHO], now=NOW)
    assert len(seqrun.enrol(store, plan, now=NOW)) == 1
    assert seqrun.enrol(store, plan, now=NOW) == []
    assert len(enrolments.every(root)) == 1


# ---------------------------------------------------- outreach.select switches


def test_select_without_need_approach_picks_a_contact_that_fits_no_approach(folder):
    root, store = folder
    store.update_company(MARA[0], country="US")
    sel = outreach.select(store, contacts=[WHO])
    assert sel.picked == [] and sel.excluded[0].reason.startswith("fits no approach")
    sel = outreach.select(store, contacts=[WHO], need_approach=False)
    assert [c.record for c in sel.picked] == [WHO] and sel.picked[0].approach == ""
    assert sel.gate == ""


def test_select_without_need_approach_still_honours_a_tag_disqualifier(folder):
    root, store = folder
    store.update_company(MARA[0], tags=["b2b-saas", "customer"])
    sel = outreach.select(store, contacts=[WHO], need_approach=False)
    assert sel.picked == [] and sel.excluded[0].never_lifted


def test_select_without_need_approach_has_no_gate_for_an_unready_playbook(folder):
    root, store = folder
    path = Path(root) / "MESSAGING.md"
    path.write_text(path.read_text(encoding="utf-8").replace("approaches:", "approachez:", 1),
                    encoding="utf-8")
    assert outreach.select(store, contacts=[WHO]).gate != ""
    sel = outreach.select(store, contacts=[WHO], need_approach=False)
    assert sel.gate == "" and [c.record for c in sel.picked] == [WHO]


def test_select_without_need_address_lets_a_contact_without_email_in(folder):
    root, store = folder
    store.update_contact(MARA[0], MARA[1], email="")
    assert outreach.select(store, contacts=[WHO]).excluded[0].reason == "no email address"
    sel = outreach.select(store, contacts=[WHO], need_address=False)
    assert [c.record for c in sel.picked] == [WHO]


def test_a_template_item_of_a_sequence_is_checked_against_the_channel_rules_only(folder):
    root, store = folder
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    item = outreach.get_item(root, e.steps[0].item)
    item.body = "Hi Mara,\n\n" + "word " * 100 + "\n\nIf this is not for you, tell me and " \
        "I will not write again.\n"
    assert not any("words" in p for p in seqrun.check(store, item))   # house would say 75
    item.body = "Hi Mara,\n\n" + "word " * 130 + "\n"
    assert any("words" in p for p in seqrun.check(store, item))


def _shot_field(root):
    with (Path(root) / "fields.toml").open("a", encoding="utf-8") as f:
        f.write('\n[[field]]\nkey = "shot"\nlabel = "shot"\ntype = "text"\n'
                'applies_to = "contact"\nmessaging = true\nshow_in = ["detail"]\n')


def test_an_email_step_attaches_a_per_contact_file(folder):
    root, store = folder
    _shot_field(root)
    write_trial(root, TRIAL.replace('  subject = "A question',
                                    '  files = ["shots/{shot}.png"]\n  subject = "A question', 1))
    assert sequences.validate(root) == []
    store.update_contact(MARA[0], MARA[1], custom={"shot": "mara"})
    plan = seqrun.preview(store, "trial", [WHO], now=NOW)
    assert plan.rows == [] and "no file shots/mara.png" in plan.left_out[0].reason
    (Path(root) / "shots").mkdir()
    (Path(root) / "shots" / "mara.png").write_bytes(b"\x89PNG fake")
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    item = outreach.get_item(root, e.steps[0].item)
    assert [a.name for a in item.attachments] == ["mara.png"]
    assert e.state == "review"                      # no auto_approve: it waits


def test_files_must_stay_inside_the_folder_and_belong_to_a_template_email(folder):
    root, store = folder
    write_trial(root, TRIAL.replace('  subject = "A question',
                                    '  files = ["../secret.png"]\n  subject = "A question', 1))
    assert any("inside the data folder" in p for p in sequences.validate(root))


def test_auto_approve_approves_what_passes_at_enrol(folder):
    root, store = folder
    write_trial(root, TRIAL.replace('name = "Trial: email, call, email, task"',
                                    'name = "Trial: email, call, email, task"\nauto_approve = true'))
    assert sequences.validate(root) == []
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    assert enrolments.get(root, e.id).state != "review"
