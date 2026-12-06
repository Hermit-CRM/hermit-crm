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

"""The LinkedIn session takes a sequence's LinkedIn steps, with their guards
(sequences phase 3)."""
from datetime import datetime, timedelta

import pytest

from hermitcrm import enrolments, linkedin, outreach, seqrun, suppress
from send_fakes import MARA, NOW, make_folder
from sequence_fakes import SOCIAL, LINKEDIN_URL, at_step, prepare, write_trial

WHO = "/".join(MARA)
LATER = datetime(2026, 10, 21, 10, 0)        # Wed 21 October
CFG = linkedin.LinkedInSettings()
NO_PITCH = "\n".join(line for line in SOCIAL.splitlines() if not line.strip().startswith("pitch"))


def enrolled(tmp_path, monkeypatch, text=SOCIAL):
    monkeypatch.setattr(seqrun, "STEP_LOCK_WAIT", 0.0)
    root, store, settings = make_folder(tmp_path)
    prepare(root, store)
    store.update_contact(*MARA, linkedin=LINKEDIN_URL)
    write_trial(root, text)
    [e] = seqrun.enrol(store, seqrun.preview(store, "social", [WHO], now=NOW), now=NOW)
    return root, store, seqrun.approve(store, e.id, now=NOW)


@pytest.fixture
def social(tmp_path, monkeypatch):
    return enrolled(tmp_path, monkeypatch)


def connect_due(root, store, e):
    """Step 2 (the connect) due today, a session running."""
    at_step(root, e, 2, due=LATER.date(), ready=LATER - timedelta(hours=1))
    linkedin.start(store, LATER, CFG)
    return outreach.get_item(root, e.steps[1].item)


def card(store):
    return linkedin.next_card(store, LATER, CFG)


def test_a_due_connect_step_shows_as_a_connection_note(social):
    root, store, e = social
    item = connect_due(root, store, e)
    found = card(store)
    assert (found.card.item.id, found.card.kind) == (item.id, "note")


def test_a_sequence_connect_counts_against_the_daily_invite_cap(social):
    root, store, e = social
    item = connect_due(root, store, e)
    plain = outreach.Item(id="2026-10-21T0900-linkedin-lindenhof-data-mara-keller",
                          state="sent", kind="first-touch", channel="linkedin",
                          company=MARA[0], contact=MARA[1], body="Hi", language="en",
                          created=NOW, drafted=NOW, ready=NOW, sent=LATER,
                          invite_sent=LATER - timedelta(minutes=5))
    outreach.write_item(root, plain)
    found = linkedin.next_card(store, LATER, linkedin.LinkedInSettings(invites_per_day=1))
    assert found.card is None and found.reason.startswith("the invite cap is reached")
    assert outreach.get_item(root, item.id).state == "ready"


@pytest.mark.parametrize("how", ["stopped", "paused", "suppressed", "do-not-contact"])
def test_no_card_for_a_held_enrolment_or_contact(social, how):
    root, store, e = social
    connect_due(root, store, e)
    if how == "stopped":
        seqrun.stop(store, e.id, "manual")
    elif how == "paused":
        seqrun.pause(store, e.id, "holiday")
    elif how == "suppressed":
        suppress.add(root, "mara@lindenhof-data.example.com", "opted-out", "2026-10-20")
    else:
        store.update_company(MARA[0], tags=["do-not-contact"])
    assert card(store).card is None


def test_sent_on_a_card_skipped_meanwhile_says_so(social):
    root, store, e = social
    item = connect_due(root, store, e)
    seqrun.skip_step(store, e.id, 2, "")
    with pytest.raises(outreach.OutreachError, match="this step was skipped"):
        linkedin.sent(store, item.id, LATER, CFG)


def test_sent_note_then_accepted_brings_the_pitch_and_the_run_finishes_the_step(social):
    root, store, e = social
    item = connect_due(root, store, e)
    linkedin.sent(store, item.id, LATER, CFG)
    sent = outreach.get_item(root, item.id)
    assert sent.state == "sent" and sent.sent_with and sent.invite_sent == LATER
    seqrun.run(root, now=LATER, store=store)
    e = enrolments.get(root, e.id)
    assert (e.steps[1].state, e.steps[1].by) == ("done", sent.sent_with)
    linkedin.accepted(store, item.id, LATER + timedelta(hours=2))
    found = linkedin.queue(store, LATER + timedelta(hours=2))
    assert [(c.item.id, c.kind) for c in found] == [(item.id, "pitch")]


def test_no_pitch_after_accepted_when_the_sequence_stopped_for_an_opt_out(social):
    root, store, e = social
    item = connect_due(root, store, e)
    linkedin.sent(store, item.id, LATER, CFG)
    suppress.add(root, "mara@lindenhof-data.example.com", "opted-out", "2026-10-21")
    seqrun.run(root, now=LATER + timedelta(hours=1), store=store)
    assert enrolments.get(root, e.id).state == "stopped"
    linkedin.accepted(store, item.id, LATER + timedelta(hours=2))      # the fact is kept
    assert outreach.get_item(root, item.id).accepted is not None
    assert linkedin.queue(store, LATER + timedelta(hours=2)) == []


def test_already_connected_with_a_pitch_sends_it_and_finishes_the_step(social):
    root, store, e = social
    item = connect_due(root, store, e)
    linkedin.already_connected(store, item.id, LATER, CFG)
    found = card(store).card
    assert (found.item.id, found.kind, found.text) == (item.id, "pitch", item.pitch)
    linkedin.sent(store, item.id, LATER, CFG)
    seqrun.run(root, now=LATER, store=store)
    assert enrolments.get(root, e.id).steps[1].state == "done"


def test_already_connected_without_a_pitch_skips_the_step_and_counts_as_accepted(
        tmp_path, monkeypatch):
    root, store, e = enrolled(tmp_path, monkeypatch, NO_PITCH)
    item = connect_due(root, store, e)
    linkedin.already_connected(store, item.id, LATER, CFG)
    e = enrolments.get(root, e.id)
    skipped = outreach.get_item(root, item.id)
    assert (e.steps[1].state, e.steps[1].note, e.step) == ("skipped", "already connected", 3)
    assert skipped.state == "skipped" and skipped.accepted == LATER
    assert card(store).card is None


def test_not_connected_skips_a_message_step(social):
    root, store, e = social
    at_step(root, e, 4, due=LATER.date(), ready=LATER - timedelta(hours=1))
    linkedin.start(store, LATER, CFG)
    item = outreach.get_item(root, e.steps[3].item)
    assert card(store).card.kind == "message"
    linkedin.not_connected(store, item.id, LATER, CFG)
    e = enrolments.get(root, e.id)
    assert (e.steps[3].state, e.steps[3].note) == ("skipped", "not connected on LinkedIn")
    assert outreach.get_item(root, item.id).state == "skipped"


def test_not_connected_is_only_for_a_sequence_message(social):
    root, store, e = social
    item = connect_due(root, store, e)
    with pytest.raises(outreach.OutreachError, match="not a sequence's LinkedIn message"):
        linkedin.not_connected(store, item.id, LATER, CFG)


def test_a_gone_profile_skips_the_sequence_step(social):
    root, store, e = social
    item = connect_due(root, store, e)
    linkedin.couldnt_send(store, item.id, "profile-gone", "", LATER, CFG)
    e = enrolments.get(root, e.id)
    assert (e.steps[1].state, e.steps[1].note, e.step) == ("skipped", "LinkedIn profile gone", 3)


def test_due_sequence_cards_come_by_the_day_their_step_fell_due(social):
    root, store, e = social
    at_step(root, e, 2, due=(LATER - timedelta(days=3)).date(), ready=LATER)
    plain = outreach.Item(id="2026-10-20T0900-linkedin-lindenhof-data-jonas-weber",
                          state="ready", kind="first-touch", channel="linkedin",
                          company=MARA[0], contact=MARA[1], body="Hi", language="en",
                          created=NOW, drafted=NOW, ready=LATER - timedelta(days=1))
    outreach.write_item(root, plain)
    order = [c.item.id for c in linkedin.queue(store, LATER)]
    assert order == [e.steps[1].item, plain.id]


# ------------------------------------------- fresh facts, not the stored state


def reply(store, when=LATER - timedelta(minutes=30)):
    store.create_interaction(MARA[0], "email", "in", contact=MARA[1], date=when,
                             body="No thanks", subject="Re: a question")


def test_a_reply_logged_a_minute_ago_hides_the_note_and_refuses_sent(social):
    root, store, e = social
    item = connect_due(root, store, e)
    reply(store)                                   # no run since: the enrolment is still active
    assert enrolments.get(root, e.id).state == "active"
    assert linkedin.queue(store, LATER) == []
    with pytest.raises(outreach.OutreachError, match="may not go out now"):
        linkedin.sent(store, item.id, LATER, CFG)
    assert outreach.get_item(root, item.id).state == "ready"
    assert not [i for i in store.get(MARA[0], refresh=True).interactions
                if i.channel == "linkedin"]


def test_a_logged_meeting_hides_the_note(social):
    root, store, e = social
    connect_due(root, store, e)
    store.create_interaction(MARA[0], "meeting", "out", contact=MARA[1],
                             date=LATER - timedelta(hours=2), body="Intro call")
    assert linkedin.queue(store, LATER) == []


@pytest.mark.parametrize("finished", [False, True])
def test_no_pitch_after_a_reply_while_active_or_finished(social, finished):
    root, store, e = social
    item = connect_due(root, store, e)
    linkedin.sent(store, item.id, LATER, CFG)
    if finished:                       # a finished enrolment is never run again
        done = enrolments.get(root, e.id)
        done.state, done.finished = "finished", LATER
        enrolments.write(root, done)
    reply(store, LATER + timedelta(minutes=30))
    linkedin.accepted(store, item.id, LATER + timedelta(hours=1))
    assert linkedin.queue(store, LATER + timedelta(hours=1)) == []
    with pytest.raises(outreach.OutreachError, match="may not go out now"):
        linkedin.sent(store, item.id, LATER + timedelta(hours=1), CFG)


def test_couldnt_send_never_brings_back_a_step_skipped_meanwhile(social, monkeypatch):
    root, store, e = social
    item = connect_due(root, store, e)
    real = linkedin.Session.load

    def load(where):          # Skip on Today lands between the read and the write
        monkeypatch.setattr(linkedin.Session, "load", real)
        seqrun.skip_step(store, e.id, 2, "meanwhile")
        return real(where)

    monkeypatch.setattr(linkedin.Session, "load", staticmethod(load))
    linkedin.couldnt_send(store, item.id, "other", "page did not load", LATER, CFG)
    after = outreach.get_item(root, item.id)
    assert after.state == "skipped"
    assert after.send_note == "could not send on LinkedIn: page did not load"
    assert enrolments.get(root, e.id).steps[1].state == "skipped"


@pytest.mark.parametrize("action", ["sent", "already", "failed", "accepted", "withdrawn"])
def test_the_session_refuses_an_item_that_is_not_a_linkedin_one(social, action):
    root, store, e = social
    at_step(root, e, 3, due=LATER.date(), ready=LATER - timedelta(hours=1))
    wa = e.steps[2].item
    call = {"sent": lambda: linkedin.sent(store, wa, LATER, CFG),
            "already": lambda: linkedin.already_connected(store, wa, LATER, CFG),
            "failed": lambda: linkedin.couldnt_send(store, wa, "other", "", LATER, CFG),
            "accepted": lambda: linkedin.accepted(store, wa, LATER),
            "withdrawn": lambda: linkedin.withdrawn(store, wa, LATER)}[action]
    with pytest.raises(outreach.OutreachError, match="is not a LinkedIn item"):
        call()
    assert outreach.get_item(root, wa).state == "ready"
