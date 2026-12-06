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

"""Enrolling into LinkedIn and WhatsApp steps (sequences phase 3, task 2)."""
from pathlib import Path

import pytest

from hermitcrm import linkedin, outreach, send, seqrun
from hermitcrm.store import load_config
from send_fakes import MARA, NOW, make_folder
from sequence_fakes import SOCIAL, prepare_social, write_trial

WHO = "/".join(MARA)


@pytest.fixture
def social(tmp_path):
    root, store, settings = make_folder(tmp_path)
    prepare_social(root, store)
    return root, store


def enrolled(root, store):
    [e] = seqrun.enrol(store, seqrun.preview(store, "social", [WHO], now=NOW), now=NOW)
    return e


def test_enrol_writes_an_item_per_text_step(social):
    root, store = social
    e = enrolled(root, store)
    items = [outreach.get_item(root, s.item) for s in e.steps]
    assert [i.channel for i in items] == ["email", "linkedin", "whatsapp", "linkedin"]
    assert [i.kind for i in items] == ["first-touch", "first-touch", "follow-up", "follow-up"]
    assert all((i.state, i.enrolment, i.step) == ("drafted", e.id, n)
               for n, i in enumerate(items, 1))
    connect, whats, message = items[1:]
    assert connect.body == "Hi Mara, glad to connect.\n"
    assert connect.pitch == "Thanks for connecting, Mara. How does Lindenhof Data onboard new people today?"
    assert (whats.subject, whats.pitch) == ("", "")
    assert whats.body == "Hi Mara, a quick one: is onboarding on your list this quarter?\n"
    assert message.pitch == ""                   # a pitch only on a connect step
    assert all(i.checks == [] for i in items), [i.checks for i in items]
    assert e.steps[1].skip_after_days == 3 and e.steps[3].skip_after_days == 3
    assert e.steps[2].skip_after_days is None


def test_a_set_skip_after_days_is_kept(social):
    root, store = social
    write_trial(root, SOCIAL.replace('action = "connect"\n',
                                     'action = "connect"\n  skip_after_days = 5\n', 1))
    assert enrolled(root, store).steps[1].skip_after_days == 5


def test_a_connect_step_that_is_step_3_is_a_first_touch(social):
    root, store = social
    swapped = SOCIAL.replace('  [[sequence.step]]\n  type = "linkedin"\n  action = "connect"',
                             '  [[sequence.step]]\n  type = "task"\n  title = "Look them up"\n'
                             '  [[sequence.step]]\n  type = "linkedin"\n  action = "connect"', 1)
    write_trial(root, swapped)
    e = enrolled(root, store)
    connect = outreach.get_item(root, e.steps[2].item)
    assert (e.steps[2].type, connect.kind) == ("linkedin", "first-touch")


def test_a_whatsapp_step_with_no_text_before_it_is_a_first_touch(social):
    root, store = social
    write_trial(root, '[[sequence]]\nid = "wa"\nname = "WhatsApp only"\n'
                      '  [[sequence.step]]\n  type = "whatsapp"\n  text = "template"\n'
                      '  body = "Hi {first}, is onboarding on your list?"\n')
    [e] = seqrun.enrol(store, seqrun.preview(store, "wa", [WHO], now=NOW), now=NOW)
    assert outreach.get_item(root, e.steps[0].item).kind == "first-touch"


def test_preview_skips_linkedin_without_a_profile_and_whatsapp_without_a_country_code(social):
    root, store = social
    store.update_contact(*MARA, linkedin="", phone="030 1234567")
    [row] = seqrun.preview(store, "social", [WHO], now=NOW).rows
    assert row.skipped == {2: "no LinkedIn profile", 3: "no phone number with a country code",
                           4: "no LinkedIn profile"}
    e = enrolled(root, store)
    assert [s.item != "" for s in e.steps] == [True, False, False, False]


def test_approve_plans_the_linkedin_and_whatsapp_items(social):
    root, store = social
    e = seqrun.approve(store, enrolled(root, store).id, now=NOW)
    for s in e.steps:
        item = outreach.get_item(root, s.item)
        assert item.state == "planned" and item.send_hash == send.approval_hash(store, item)


def test_the_fingerprint_follows_the_channels_own_address(social):
    """An email change does not touch a WhatsApp item's approval; a phone change does."""
    root, store = social
    e = seqrun.approve(store, enrolled(root, store).id, now=NOW)
    whats = outreach.get_item(root, e.steps[2].item)
    connect = outreach.get_item(root, e.steps[1].item)
    store.update_contact(*MARA, email="mara.keller@lindenhof-data.example.org")
    assert send.approval_hash(store, whats) == whats.send_hash
    assert send.approval_hash(store, connect) == connect.send_hash
    store.update_contact(*MARA, phone="+49 30 7654321")
    assert send.approval_hash(store, whats) != whats.send_hash
    store.update_contact(*MARA, linkedin="https://www.linkedin.com/in/someone-else-example")
    assert send.approval_hash(store, connect) != connect.send_hash


def test_a_changed_pitch_needs_a_new_approval(social):
    root, store = social
    e = seqrun.approve(store, enrolled(root, store).id, now=NOW)
    connect = outreach.get_item(root, e.steps[1].item)
    connect.pitch = "Something else entirely?"
    outreach.write_item(root, connect)
    assert [i.id for i in seqrun.changed_items(store, e.id)] == [connect.id]


def test_a_whatsapp_text_over_the_limit_fails_its_check(social):
    root, store = social
    e = enrolled(root, store)
    whats = outreach.get_item(root, e.steps[2].item)
    whats.body = "Is onboarding on your list? " + "x" * 973 + "\n"
    assert len(whats.body.strip()) == 1001
    assert seqrun.check(store, whats) == ["the WhatsApp message is 1001 characters; at most 1000"]


def test_an_item_file_with_an_unknown_channel_is_a_problem(social):
    root, store = social
    e = enrolled(root, store)
    path = Path(root) / outreach.get_item(root, e.steps[2].item).path
    path.write_text(path.read_text(encoding="utf-8").replace("channel: whatsapp",
                                                             "channel: pigeon"),
                    encoding="utf-8")
    assert any("pigeon" in p for p in outreach.problems(root))


def test_the_connect_outlook_names_the_binding_cap(social, monkeypatch):
    root, store = social
    plan = seqrun.preview(store, "social", [WHO], now=NOW)
    have = linkedin.Counters(invites_today=3, invites_week=79, messages_today=0, session=0,
                             cfg=linkedin.LinkedInSettings())
    monkeypatch.setattr(linkedin, "counters", lambda *a, **k: have)
    assert seqrun.connect_outlook(store, plan, load_config(root), NOW) == (
        "1 connect step; about 0 will be skipped at the current invite cap "
        "(1 invite left: 17 today, 1 this week)")
    have.invites_week = 80
    assert seqrun.connect_outlook(store, plan, load_config(root), NOW).startswith(
        "1 connect step; about 1 will be skipped")


def test_review_shows_the_pitch_and_no_subject_for_linkedin(social):
    from hermitcrm.cli import _enrolment_texts
    root, store = social
    lines = _enrolment_texts(root, enrolled(root, store))
    text = "\n".join(lines)
    assert "  After they accept:" in text
    assert text.count("Subject:") == 1           # the email only
