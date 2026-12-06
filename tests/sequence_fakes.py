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


"""The trial sequence the sequence tests share. Everything is fictional."""
from pathlib import Path

TRIAL = '''
[[sequence]]
id = "trial"
name = "Trial: email, call, email, task"

  [[sequence.step]]
  type = "email"
  wait_days = 0
  text = "template"
  subject = "A question about {company}"
  body = "Hi {first},\\n\\nHow does {company} handle onboarding today?\\n\\n{owner_first_name}\\n"

  [[sequence.step]]
  type = "call"
  wait_days = 2
  skip_after_days = 2
  brief = "Ask who owns onboarding."

  [[sequence.step]]
  type = "email"
  wait_days = 3
  text = "template"
  body = "Hi {first},\\n\\nDid my note about {company} reach you?\\n\\n{owner_first_name}\\n"

  [[sequence.step]]
  type = "task"
  wait_days = 2
  title = "Decide: keep or drop"
'''


def write_trial(root, text: str = TRIAL) -> None:
    (Path(root) / "sequences.toml").write_text(text, encoding="utf-8")


# A valid LinkedIn step, to swap in for the task step.
TASK_STEP = '  type = "task"\n  wait_days = 2\n  title = "Decide: keep or drop"\n'
LINKEDIN_STEP = '  type = "linkedin"\n  wait_days = 2\n  text = "template"\n  body = "Hi {first}, glad to connect."\n'
OPT_OUT = "If this is not for you, tell me and I will not write again."


def prepare(root, store) -> None:
    """Make the demo folder fit the sequence tests: the demo contact has no phone
    number and would be drafted in German, and the demo playbook has no opt-out line."""
    from send_fakes import MARA

    store.update_contact(*MARA, phone="+49 30 1234567", language="en")
    path = Path(root) / "MESSAGING.md"
    text = path.read_text(encoding="utf-8")
    if "opt_out:" not in text:
        path.write_text(text.replace("approaches:", f'opt_out: "{OPT_OUT}"\napproaches:', 1),
                        encoding="utf-8")


# Phase 3: an email, a LinkedIn connect with a pitch, a WhatsApp message and a
# LinkedIn message; each text asks what the channel rules want.
SOCIAL = '''
[[sequence]]
id = "social"
name = "Social: email, LinkedIn, WhatsApp, LinkedIn"

  [[sequence.step]]
  type = "email"
  text = "template"
  subject = "A question about {company}"
  body = "Hi {first},\\n\\nHow does {company} handle onboarding today?\\n\\n{owner_first_name}\\n"

  [[sequence.step]]
  type = "linkedin"
  action = "connect"
  wait_days = 1
  text = "template"
  body = "Hi {first}, glad to connect."
  pitch = "Thanks for connecting, {first}. How does {company} onboard new people today?"

  [[sequence.step]]
  type = "whatsapp"
  wait_days = 1
  text = "template"
  body = "Hi {first}, a quick one: is onboarding on your list this quarter?\\n"

  [[sequence.step]]
  type = "linkedin"
  action = "message"
  wait_days = 1
  text = "template"
  body = "Hi {first}, did my note about {company} reach you?"
'''
LINKEDIN_URL = "https://www.linkedin.com/in/mara-keller-example"


def prepare_social(root, store) -> None:
    """`prepare`, plus a LinkedIn profile for the demo contact and the SOCIAL sequence."""
    from send_fakes import MARA

    prepare(root, store)
    store.update_contact(*MARA, linkedin=LINKEDIN_URL)
    write_trial(root, SOCIAL)


def at_step(root, e, n, *, due, ready):
    """Steps before `n` done (their items sent at `ready`), step `n` due on
    `due` with its item ready since `ready`. Returns the enrolment."""
    from hermitcrm import enrolments, outreach

    e = enrolments.get(root, e.id)
    for s in e.steps[:n - 1]:
        s.state, s.done = "done", ready
        if s.item:
            item = outreach.get_item(root, s.item)
            item.state, item.sent = "sent", ready
            outreach.write_item(root, item)
    cur = e.steps[n - 1]
    cur.state, cur.due = "due", due
    e.step = n
    enrolments.write(root, e)
    if cur.item:
        item = outreach.get_item(root, cur.item)
        item.state, item.ready = "ready", ready
        outreach.write_item(root, item)
    return e


# Phase 4: AI steps. Step 1 and steps 4-5 are drafted by the AI when the
# enrolment is prepared; step 3 is a template reply to step 1.
AIMIX = '''
[[sequence]]
id = "aimix"
name = "AI mix: email, call, email, LinkedIn, LinkedIn"

  [[sequence.step]]
  type = "email"
  text = "ai"
  brief = "Ask how they onboard new sales hires."

  [[sequence.step]]
  type = "call"
  wait_days = 2
  brief = "Ask who owns onboarding."

  [[sequence.step]]
  type = "email"
  wait_days = 3
  text = "template"
  body = "Hi {first},\\n\\nDid my note about {company} reach you?\\n\\n{owner_first_name}\\n"

  [[sequence.step]]
  type = "linkedin"
  action = "connect"
  wait_days = 1
  text = "ai"
  brief = "A short connection note that names their team."

  [[sequence.step]]
  type = "linkedin"
  action = "message"
  wait_days = 1
  text = "ai"
  brief = "Ask whether onboarding is on their list this quarter."
'''
