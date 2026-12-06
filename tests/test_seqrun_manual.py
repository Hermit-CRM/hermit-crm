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

"""The person's own steps: Done, Skip and WhatsApp Sent (sequences phase 3)."""
from datetime import timedelta
from pathlib import Path
from urllib.parse import unquote

import pytest

from hermitcrm import calling, enrolments, outreach, send, sequences, seqrun
from send_fakes import MARA, NOW, make_folder
import sequence_fakes
from sequence_fakes import prepare_social

WHO = "/".join(MARA)
LATER = NOW + timedelta(days=5)        # Wed 21 October


@pytest.fixture
def social(tmp_path, monkeypatch):
    monkeypatch.setattr(seqrun, "STEP_LOCK_WAIT", 0.0)
    root, store, settings = make_folder(tmp_path)
    prepare_social(root, store)
    [e] = seqrun.enrol(store, seqrun.preview(store, "social", [WHO], now=NOW), now=NOW)
    return root, store, seqrun.approve(store, e.id, now=NOW)


def at_step(root, e, n):
    """Steps before `n` done, step `n` due today with its item ready."""
    return sequence_fakes.at_step(root, e, n, due=LATER.date(), ready=NOW)


def files(root):
    return {p.name: p.read_bytes() for d in ("sequences", "outreach")
            for p in sorted((Path(root) / d).glob("*.md"))}


def test_whatsapp_link_encodes_everything():
    number = calling.whatsapp_number("+44 (0) 20 7946 0000")
    text = "Hi Mara & team #1\nSee you \U0001F600\n"
    link = calling.whatsapp_link(number, text)
    assert link == ("https://wa.me/442079460000?text=Hi%20Mara%20%26%20team%20%231%0ASee%20you"
                    "%20%F0%9F%98%80")
    assert unquote(link.partition("?text=")[2]) == text.rstrip("\n")


def test_whatsapp_number_needs_a_country_code():
    assert calling.whatsapp_number("030 1234567") is None
    assert calling.whatsapp_number("office 030 1234567, mobile: +49 30 1234567").dial == \
        "+49301234567"


def test_done_is_for_calls_and_tasks_only(social):
    root, store, e = social
    for n, word in ((1, "is an email"), (2, "is a linkedin step"), (3, "is a whatsapp step")):
        at_step(root, e, n)
        with pytest.raises(sequences.SequenceError, match=word):
            seqrun.step_done(store, e.id, step=n)


def test_skip_a_whatsapp_step_skips_its_item(social):
    root, store, e = social
    at_step(root, e, 3)
    e = seqrun.skip_step(store, e.id, 3, "no WhatsApp")
    assert (e.steps[2].state, e.steps[2].note, e.step) == ("skipped", "no WhatsApp", 4)
    assert outreach.get_item(root, e.steps[2].item).skip_reason == "sequence-stopped"


def test_a_stale_step_number_changes_nothing(social):
    root, store, e = social
    at_step(root, e, 3)
    before = files(root)
    with pytest.raises(sequences.SequenceError, match="step 2 is already done or skipped"):
        seqrun.skip_step(store, e.id, 2, "")
    assert files(root) == before


def test_a_running_send_refuses_a_skip(social):
    root, store, e = social
    at_step(root, e, 3)
    before = files(root)
    with send.SendLock(root):
        with pytest.raises(sequences.SequenceError, match="a send is running"):
            seqrun.skip_step(store, e.id, 3, "")
    assert files(root) == before


def test_whatsapp_sent_logs_the_exact_text_and_the_run_finishes_the_step(social):
    root, store, e = social
    at_step(root, e, 3)
    item = outreach.get_item(root, e.steps[2].item)
    seqrun.whatsapp_sent(store, e.id, 3, now=LATER)
    company = store.get(MARA[0], refresh=True)
    [it] = [i for i in company.interactions if i.channel == "whatsapp"]
    assert (it.direction, it.contact, it.body, it.source) == ("out", MARA[1], item.body, "outreach")
    sent = outreach.get_item(root, item.id)
    assert (sent.state, sent.sent_with) == ("sent", it.id)
    seqrun.run(root, now=LATER, store=store)
    e = enrolments.get(root, e.id)
    assert (e.steps[2].state, e.steps[2].by, e.step) == ("done", it.id, 4)


def test_whatsapp_sent_refuses_a_stale_step_and_a_paused_enrolment(social):
    root, store, e = social
    at_step(root, e, 3)
    with pytest.raises(sequences.SequenceError, match="step 2 is already done or skipped"):
        seqrun.whatsapp_sent(store, e.id, 2, now=LATER)
    seqrun.pause(store, e.id, "holiday")
    before = files(root)
    with pytest.raises(sequences.SequenceError, match="paused"):
        seqrun.whatsapp_sent(store, e.id, 3, now=LATER)
    assert files(root) == before


def test_whatsapp_sent_refuses_a_text_changed_after_approval(social):
    root, store, e = social
    at_step(root, e, 3)
    item = outreach.get_item(root, e.steps[2].item)
    item.body = "Something else?\n"
    outreach.write_item(root, item)
    with pytest.raises(sequences.SequenceError, match="changed after"):
        seqrun.whatsapp_sent(store, e.id, 3, now=LATER)


def test_a_hand_logged_whatsapp_completes_the_due_step_a_back_dated_one_does_not(social):
    root, store, e = social
    at_step(root, e, 3)
    item = e.steps[2].item
    store.create_interaction(MARA[0], "whatsapp", "out", contact=MARA[1], body="Hi\n",
                             date=LATER - timedelta(days=2))          # before the step was due
    assert outreach.get_item(root, item).state == "ready"
    store.create_interaction(MARA[0], "whatsapp", "out", contact=MARA[1], body="Hi\n",
                             date=LATER + timedelta(hours=1))
    assert outreach.get_item(root, item).state == "sent"


def test_send_now_refuses_a_whatsapp_item_and_changes_nothing(social):
    root, store, e = social
    at_step(root, e, 3)
    before = files(root)
    with pytest.raises(outreach.OutreachError):
        send.send_now(store, e.steps[2].item, now=LATER)
    assert files(root) == before


def test_a_held_release_never_leaves_a_skipped_steps_item_open(social):
    # Step 2 (connect) passes its skip deadline in the same run that brings
    # step 3 due, and step 3's release is held: the skip still takes item 2.
    root, store, e = social
    e = sequence_fakes.at_step(root, e, 2, due=(LATER - timedelta(days=7)).date(), ready=NOW)
    e.steps[2].wait_days = 0
    enrolments.write(root, e)
    wa = outreach.get_item(root, e.steps[2].item)
    wa.send_hash = ""                                   # step 3 never approved: held
    outreach.write_item(root, wa)
    seqrun.run(root, now=LATER, store=store)
    e = enrolments.get(root, e.id)
    assert (e.state, e.steps[1].state) == ("paused", "skipped")
    assert outreach.get_item(root, e.steps[1].item).state == "skipped"


def test_a_refused_whatsapp_sent_says_to_log_it_if_it_went_anyway(social):
    root, store, e = social
    at_step(root, e, 3)
    store.create_interaction(MARA[0], "email", "in", contact=MARA[1],
                             date=LATER - timedelta(minutes=5), body="No thanks")
    with pytest.raises(sequences.SequenceError,
                       match=r"not logged: its sequence stopped \(replied\); if you sent it "
                             r"anyway, log it on their page"):
        seqrun.whatsapp_sent(store, e.id, 3, now=LATER)
