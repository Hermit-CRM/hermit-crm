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


"""Acceptance for sequences phase 3: a sequence across every channel runs to
the end the way a person works it, a call can stop it, and the LinkedIn invite
cap skips a connect step without holding up the next email."""
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from hermitcrm import enrolments, linkedin, outreach, send, sendqueue, seqrun
from hermitcrm.store import load_config
from hermitcrm.web import create_app
from send_fakes import GOOD_PASSWORD, MARA, NOW, FakeImap, FakeSmtp, make_folder
from sequence_fakes import LINKEDIN_URL, TRIAL, at_step, prepare, write_trial

WHO = "/".join(MARA)
CFG = linkedin.LinkedInSettings()
FIRST = '''
  [[sequence.step]]
  type = "email"
  text = "template"
  subject = "A question about {company}"
  body = "Hi {first},\\n\\nHow does {company} handle onboarding today?\\n\\n{owner_first_name}\\n"
'''
CONNECT = '''
  [[sequence.step]]
  type = "linkedin"
  action = "connect"
  wait_days = 1
  text = "template"
  body = "Hi {first}, glad to connect."
'''
MULTI = '''
[[sequence]]
id = "multi"
name = "Multi: every channel"
''' + FIRST + CONNECT + '''
  [[sequence.step]]
  type = "call"
  wait_days = 1
  brief = "Ask who owns onboarding."

  [[sequence.step]]
  type = "whatsapp"
  wait_days = 1
  text = "template"
  body = "Hi {first}, a quick one: is onboarding on your list this quarter?\\n"

  [[sequence.step]]
  type = "task"
  wait_days = 1
  title = "Send the onboarding checklist"

  [[sequence.step]]
  type = "email"
  mode = "manual"
  wait_days = 1
  text = "template"
  body = "Hi {first},\\n\\nShall I send the checklist to someone else at {company}?\\n\\n{owner_first_name}\\n"
'''
CAPPED = '''
[[sequence]]
id = "capped"
name = "Capped: email, connect, email"
''' + FIRST + CONNECT + '''
  [[sequence.step]]
  type = "email"
  wait_days = 1
  text = "template"
  body = "Hi {first},\\n\\nDid my note about {company} reach you?\\n\\n{owner_first_name}\\n"
'''


class World:
    """A demo folder with one approved enrolment and a clock that moves."""

    def __init__(self, tmp_path, monkeypatch, text, sequence):
        monkeypatch.setattr(seqrun, "STEP_LOCK_WAIT", 0.0)
        self.root, self.store, _ = make_folder(tmp_path)
        self.now = NOW
        self.store.clock = lambda: self.now
        prepare(self.root, self.store)
        self.store.update_contact(*MARA, linkedin=LINKEDIN_URL)
        write_trial(self.root, text)
        plan = seqrun.preview(self.store, sequence, [WHO], now=NOW)
        [e] = seqrun.enrol(self.store, plan, now=NOW)
        self.id = seqrun.approve(self.store, e.id, now=NOW).id
        self.smtp, self.imap = FakeSmtp(), FakeImap()

    @property
    def e(self):
        return enrolments.get(self.root, self.id)

    def item(self, n):
        return outreach.get_item(self.root, self.e.steps[n - 1].item)

    def run(self):
        return seqrun.run(self.root, now=self.now, store=self.store)

    def until_due(self, n):
        """Morning by morning until step `n` is due; returns the enrolment."""
        for _ in range(12):
            e = self.e
            if e.current is not None and e.current.n == n and e.current.state == "due":
                return e
            day = self.now.date() + timedelta(days=1)
            self.now = datetime.combine(day, datetime.min.time()).replace(hour=10)
            self.run()
        raise AssertionError(f"step {n} never came due: {self.e.steps}")

    def client(self):
        app = create_app(self.root, {**load_config(self.root), "push_enabled": False})
        app.state.setup_redirected = True
        app.state.store.clock = lambda: self.now
        return TestClient(app, follow_redirects=False)

    def post(self, path, **data):
        client = self.client()
        return client.post(path, data={"csrf_token": client.app.state.csrf_token, **data})


def test_a_six_step_multichannel_sequence_runs_to_finished(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch, MULTI, "multi")
    # 1. an automatic email: the send worker sends it on its own
    w.run()
    first = w.item(1)
    assert first.state == "queued"
    w.now = first.send_at
    send.SendState.load(w.root).mark_scan(w.now)
    sendqueue.due(w.root, now=w.now, store=w.store, smtp_factory=w.smtp.factory,
                  imap_factory=w.imap.factory, password=GOOD_PASSWORD)
    assert w.item(1).state == "sent" and len(w.smtp.sent) == 1
    w.run()
    assert w.e.steps[0].state == "done"
    # 2. the LinkedIn connect, sent on the LinkedIn session
    w.until_due(2)
    linkedin.start(w.store, w.now, CFG)
    assert linkedin.next_card(w.store, w.now, CFG).card.item.id == w.item(2).id
    linkedin.sent(w.store, w.item(2).id, w.now, CFG)
    w.run()
    assert w.e.steps[1].state == "done"
    # 3. the call: nobody answered, and the sequence goes on
    w.until_due(3)
    w.store.create_interaction(MARA[0], "call", "out", contact=MARA[1], date=w.now,
                               call_outcome="no answer")
    w.run()
    assert w.e.steps[2].state == "done" and w.e.state == "active"
    # 4. WhatsApp: Open WhatsApp, send it, Sent
    w.until_due(4)
    assert w.post(f"/sequences/{w.id}/whatsapp-sent", step="4").status_code == 303
    assert w.e.steps[3].state == "done"
    # 5. the task: Done
    w.until_due(5)
    assert w.post(f"/sequences/{w.id}/done", step="5").status_code == 303
    assert w.e.steps[4].state == "done"
    # 6. the manual email: Send now
    w.until_due(6)
    assert w.item(6).state == "ready"
    send.SendState.load(w.root).mark_scan(w.now)
    out = send.send_now(w.store, w.item(6).id, now=w.now, smtp_factory=w.smtp.factory,
                        imap_factory=w.imap.factory, password=GOOD_PASSWORD)
    assert out.kind == "sent" and len(w.smtp.sent) == 2
    w.run()
    e = w.e
    assert e.state == "finished" and [s.state for s in e.steps] == ["done"] * 6
    channels = [i.channel for i in w.store.get(MARA[0], refresh=True).interactions
                if i.source == "outreach"]
    assert sorted(channels) == ["email", "email", "linkedin", "whatsapp"]


@pytest.mark.parametrize("outcome, state", [("conversation", "stopped"), ("no answer", "active")])
def test_a_call_logged_as_a_conversation_stops_the_enrolment(tmp_path, monkeypatch, outcome,
                                                              state):
    w = World(tmp_path, monkeypatch, TRIAL, "trial")
    at_step(w.root, w.e, 2, due=NOW.date(), ready=NOW)
    w.now = NOW + timedelta(hours=1)
    w.store.create_interaction(MARA[0], "call", "out", contact=MARA[1], date=w.now,
                               call_outcome=outcome)
    w.run()
    assert w.e.state == state
    if state == "stopped":
        assert w.e.stop_reason == "call"
        assert w.item(3).state == "skipped"


def test_with_the_weekly_invite_cap_reached_the_connect_step_is_skipped_and_the_next_email_goes(
        tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch, CAPPED, "capped")
    due = datetime(2026, 10, 19, 10, 0)                   # Mon 19 October
    at_step(w.root, w.e, 2, due=due.date(), ready=NOW)
    for n in range(80):                                   # 80 invites in the last 7 days
        outreach.write_item(w.root, outreach.Item(
            id=f"2026-10-1{n % 5}T09{n:02d}-linkedin-lindenhof-data-mara-keller",
            state="sent", kind="first-touch", channel="linkedin", company=MARA[0],
            contact=MARA[1], body="Hi", language="en", created=NOW, drafted=NOW, ready=NOW,
            sent=NOW, invite_sent=due - timedelta(days=1 + n % 5)))
    w.now = due
    linkedin.start(w.store, w.now, CFG)
    found = linkedin.next_card(w.store, w.now, CFG)
    assert found.card is None and found.reason.startswith("the invite cap is reached")
    for day in (20, 21, 22):                              # the step's three working days
        w.now = due.replace(day=day)
        w.run()
        assert w.e.steps[1].state == "due"
    w.until_due(3)
    e = w.e
    assert (e.steps[1].state, e.steps[1].note) == ("skipped", "not done in 3 working days")
    assert w.item(2).state == "skipped"
    assert w.item(3).state == "queued"
