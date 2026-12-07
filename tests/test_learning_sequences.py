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

"""Sequence drafts in the learning loop: a step with an AI original feeds it, a
template step (no AI original) is left out. Every name is made up."""

from __future__ import annotations

from datetime import timedelta

import pytest

from hermitcrm import learning, outreach, sequences, seqrun
from outreach_fakes import NOW, demo
from sequence_fakes import AIMIX
from test_learning import APPROACH, CONTACTS, FIRSTS, ai_body


@pytest.fixture
def folder(tmp_path):
    return demo(tmp_path)


def put(root, n, *, enrolment="e1", step=1, ai="", state="ready", kind="follow-up",
        channel="email", framework="", skip_reason="", edit=False):
    """One outreach item of a sequence's enrolment; `ai` empty = a template text."""
    company, slug = CONTACTS[0]
    drafted = NOW - timedelta(days=1)
    body = ai or "Hi Mara,\n\nDid my note reach you?\n\nSam\n"
    item = outreach.Item(
        id=f"s{n:02d}", state=state, kind=kind, channel=channel, company=company,
        contact=slug, enrolment=enrolment, step=step, approach=APPROACH, language="en",
        subject="Your second office", framework=framework, created=drafted, drafted=drafted,
        ai_subject="Your second office" if ai else "", ai_body=ai, body=body)
    if edit:
        item.edits.append(outreach.TrackedEdit(
            at=outreach.fmt_datetime(drafted + timedelta(minutes=1)), words=3,
            subject=item.subject, body=body + "Thanks."))
        item.body = body + "Thanks."
    if state in ("ready", "sent"):
        item.ready = drafted + timedelta(minutes=5)
    if state == "sent":
        item.sent = item.ready
    if state == "skipped":
        item.skipped = drafted + timedelta(minutes=5)
        item.skip_reason = skip_reason or "bad-draft"
    outreach.write_item(root, item)
    return item


def ids(store):
    return [s.item_id for s in learning.signals(store)]


def test_a_template_step_is_left_out(folder):
    root, store = folder
    template = put(root, 1)
    edited = put(root, 2, edit=True)           # even one the person touched
    assert not learning.reviewed(template) and not learning.reviewed(edited)
    assert ids(store) == []
    # also when its enrolment was declined: the item was skipped by the decline
    declined = put(root, 3, state="skipped", skip_reason="bad-fit")
    assert not learning.reviewed(declined)
    assert ids(store) == []


def test_an_ai_step_feeds_the_loop(folder):
    root, store = folder
    put(root, 1, ai=ai_body())
    put(root, 2, ai=ai_body(), state="skipped", skip_reason="bad-draft")
    put(root, 3)                               # a template in the same enrolment
    assert ids(store) == ["s01", "s02"]


def test_an_item_outside_sequences_without_an_original_is_unchanged(folder):
    root, store = folder
    item = put(root, 1, enrolment="", step=0)
    assert learning.reviewed(item)


def test_a_later_email_counts_as_a_follow_up(folder):
    root, store = folder
    seq = sequences.parse(AIMIX).get("aimix")
    later = next(s for s in seq.steps if s.type == "email" and s.n > 1)
    kind = seqrun._kind(seq, later)
    assert kind == "follow-up"
    put(root, 1, ai=ai_body(), step=later.n, kind=kind)
    [sig] = learning.signals(store)
    assert (sig.kind, sig.framework) == ("follow-up", "")


def test_a_later_linkedin_connect_is_a_first_touch(folder):
    root, store = folder
    seq = sequences.parse(AIMIX).get("aimix")
    connect = next(s for s in seq.steps if s.type == "linkedin" and s.action == "connect")
    assert connect.n > 1
    kind = seqrun._kind(seq, connect)
    assert kind == "first-touch"
    put(root, 1, ai=ai_body(), step=connect.n, kind=kind, channel="linkedin",
        framework="gap-question")
    [sig] = learning.signals(store)
    assert (sig.kind, sig.channel, sig.framework) == ("first-touch", "linkedin", "gap-question")
