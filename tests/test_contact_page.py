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

"""The contact page: the status strip on top of the middle column, the header
card, the read-only fields with an Edit box, the contact-page feed, Upcoming,
and the folded boxes. The three columns themselves: test_record_pages.py."""

from __future__ import annotations

import re
from datetime import timedelta
from html import unescape

import pytest

from hermitcrm import followups, layout
from hermitcrm.followups import NUDGE, REPLY
from conftest import FIXED_NOW
from test_layout import app, repo  # noqa: F401  (the same git-backed folder; client is in conftest.py)

TODAY = FIXED_NOW.date()
JANE = "/companies/acme/contacts/jane-doe"
MAX = "/companies/acme/contacts/max-roe"


def days_ago(n: int):
    return FIXED_NOW - timedelta(days=n)


@pytest.fixture
def store(app):
    store = app.state.store
    store.create_company("Acme GmbH", country="DE")
    store.create_contact("acme", "Jane", "Doe", title="CTO", email="jane@acme.example")
    store.create_contact("acme", "Max", "Roe")
    return store


def strip(page: str) -> dict[str, str]:
    """The status strip as {label: text}, whitespace collapsed."""
    block = page.split('<dl class="status-strip">', 1)[1].split("</dl>", 1)[0]
    pairs = re.findall(r"<dt>(.*?)</dt>\s*<dd[^>]*>(.*?)</dd>", block, re.S)
    clean = lambda html: " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())
    return {dt: clean(dd) for dt, dd in pairs}


# ------------------------------------------------------- followups.for_contact


def test_for_contact_is_none_without_touches_and_ignores_notes(store):
    company = store.get("acme")
    assert followups.for_contact(company, "jane-doe", TODAY) is None
    store.create_interaction("acme", channel="note", direction="", contact="jane-doe",
                             date=days_ago(9), body="Prefers mornings.")
    assert followups.for_contact(store.get("acme"), "jane-doe", TODAY) is None


def test_for_contact_uses_the_radar_rule_and_thresholds(store):
    store.create_interaction("acme", channel="email", direction="in", contact="jane-doe",
                             date=days_ago(3), subject="Pricing?", body="Can you send it?")
    company = store.get("acme")
    row = followups.for_contact(company, "jane-doe", TODAY)
    assert (row.kind, row.days, row.summary) == (REPLY, 3, "Pricing?")
    assert followups.for_contact(company, "jane-doe", TODAY, reply_after=4) is None
    # The radar says the same about the company.
    assert [(r.kind, r.days) for r in followups.radar(store, TODAY)] == [(REPLY, 3)]


def test_for_contact_looks_at_this_person_only(store):
    store.create_interaction("acme", channel="linkedin", direction="out", contact="jane-doe",
                             date=days_ago(8), body="Hi Jane,\n\nShall we talk?")
    store.create_interaction("acme", channel="email", direction="in", contact="max-roe",
                             date=days_ago(1), body="Thanks, got it.")
    company = store.get("acme")
    assert followups.for_contact(company, "jane-doe", TODAY).kind == NUDGE
    assert followups.for_contact(company, "max-roe", TODAY).kind == REPLY


def test_a_planned_next_step_silences_the_nudge_as_on_home(store):
    store.create_interaction("acme", channel="linkedin", direction="out", contact="jane-doe",
                             date=days_ago(8), body="Shall we talk?")
    store.add_task("acme", "call Jane", due=TODAY + timedelta(days=2))
    assert followups.for_contact(store.get("acme"), "jane-doe", TODAY) is None


def test_a_closed_company_waits_on_nobody(store):
    store.create_interaction("acme", channel="email", direction="in", contact="jane-doe",
                             date=days_ago(3), body="Hello")
    company = store.get("acme")
    company.stage = company.stages.names[-1]          # a closed stage
    assert not company.is_active
    assert followups.for_contact(company, "jane-doe", TODAY) is None


# ------------------------------------------------------------- the status strip


def test_the_strip_with_nothing_logged(client, store):
    facts = strip(client.get(MAX).text)
    assert facts == {"Last touch": "none yet", "Waiting on": "nobody",
                     "History": "no touches yet"}


def test_the_strip_when_a_reply_is_owed(client, store):
    store.create_interaction("acme", channel="linkedin", direction="out", contact="jane-doe",
                             date=days_ago(10), body="Hi Jane,\n\nShall we talk?")
    store.create_interaction("acme", channel="email", direction="in", contact="jane-doe",
                             date=days_ago(3), subject="Pricing?", body="Can you send it?")
    store.create_interaction("acme", channel="note", direction="", contact="jane-doe",
                             date=days_ago(1), body="She reads mail at night.")
    facts = strip(client.get(JANE).text)
    assert facts["Last touch"] == "2026-09-11, email ← in 3 days ago"   # the note is no touch
    assert facts["Waiting on"] == "you: reply owed since 2026-09-11 · Pricing?"
    assert facts["History"] == "2 touches, 1 in / 1 out since 2026-09-04"


def test_the_strip_when_waiting_on_them(client, store):
    store.create_interaction("acme", channel="linkedin", direction="out", contact="jane-doe",
                             date=days_ago(6), body="Hi Jane,\n\nShall we talk next week?")
    facts = strip(client.get(JANE).text)
    assert facts["Waiting on"] == "them: no answer since 2026-09-08 · Shall we talk next week?"
    assert facts["History"] == "1 touch, 0 in / 1 out since 2026-09-08"


def test_upcoming_leads_with_the_persons_task_due_first_overdue_in_red(client, store):
    store.add_task("acme", "send the deck", due=TODAY + timedelta(days=5), contact="jane-doe")
    store.add_task("acme", "send the pricing", due=TODAY - timedelta(days=1),
                   contact="jane-doe")
    store.add_task("acme", "company-wide thing", due=TODAY - timedelta(days=9))
    page = client.get(JANE).text
    assert "Next for" not in page
    text = tasks_block(page)
    assert text.index("send the pricing") < text.index("send the deck")
    assert "company-wide thing" not in text
    assert re.search(r'<tr class="overdue">\s*<td>send the pricing', page)


# ------------------------------------------------------------ header and fields


def test_the_line_under_the_name_says_nothing_about_missing_fields(client, store):
    jane = client.get(JANE).text
    assert re.search(r"CTO at <a href=\"/companies/acme\">Acme GmbH</a>", jane)
    maxs = client.get(MAX).text
    assert "no title" not in maxs and "no role" not in maxs and "no phone" not in maxs
    assert '<a href="?edit=1#details">+ phone</a>' in maxs


def test_the_action_row_never_offers_to_send(client, store):
    page = client.get(JANE).text
    actions = page.split('<div class="contact-actions">', 1)[1].split("</header>", 1)[0]
    compose = page.split('<section id="quick-add"', 1)[1].split("<details", 1)[0]
    assert "Log interaction" in compose and "Add note" in compose and "Add task" in compose
    assert "Add company note" in compose
    # The email is copied from the Details row; Opted out lives in the More box.
    assert "copy email" not in actions and "data-copy-email" not in page
    assert "Opted out" not in actions
    more = page.split('<details class="more-box">', 1)[1].split("</details>", 1)[0]
    assert 'id="opt-out"' in more and ">Opted out</button>" in more
    assert "Send" not in actions


def test_add_note_opens_the_log_form_on_note(client, store):
    page = client.get(JANE + "?channel=note").text
    assert '<option value="note" selected>' in page
    assert 'class="interaction-form is-note"' in page


def test_details_are_read_only_until_edit(client, store):
    assert '<details class="edit-box">' in client.get(JANE).text
    assert '<details class="edit-box" open>' in client.get(JANE + "?edit=1").text


def test_a_form_with_errors_comes_back_open(client, store):
    response = client.post(JANE, data={"first_name": "", "last_name": ""})
    assert response.status_code == 400
    assert '<details class="edit-box" open>' in response.text
    assert '<dl class="status-strip">' in response.text


# ----------------------------------------------------------------- the timeline


def test_the_contact_timeline_drops_the_name_and_no_subject(client, store):
    store.create_interaction("acme", channel="linkedin", direction="out", contact="jane-doe",
                             date=days_ago(2), body="Hi Jane,\n\nSaw your post on robots.\nMore.")
    page = client.get(JANE).text
    timeline = page.split('id="timeline"', 1)[1]
    assert "(no subject)" not in timeline and 'class="who"' not in timeline
    assert '<span class="visually-hidden">out</span>' in timeline
    assert '<span class="first-line">Saw your post on robots.</span>' in timeline
    company = client.get("/companies/acme").text            # unchanged there
    assert "(no subject)" in company and 'class="who"' in company


# ------------------------------------------------------------ the folded boxes


def test_the_contact_page_links_to_generate_outreach_and_has_no_drafts_box(client, store):
    page = client.get(JANE).text
    assert 'href="/outreach?contact=acme/jane-doe#generate"' in page and "Generate outreach" in page
    assert 'id="drafts"' not in page and "Message drafts" not in page
    assert 'class="outreach-start"' not in page and "Refresh drafts" not in page


def test_merge_and_delete_live_in_the_closed_more_box(client, store):
    page = client.get(JANE).text
    more = page.split('<details class="more-box">', 1)[1].split("</details>", 1)[0]
    assert 'id="merge"' in more and 'id="delete"' in more and "slug jane-doe" in more
    (store.root / layout.FILENAME).write_text('[contact]\nhide_sections = ["delete"]\n')
    page = client.get(JANE).text
    assert "Delete contact" not in page and "More: merge, opted out, slug and dates" in page


def test_every_contact_section_still_has_its_anchor(client, store):
    page = client.get(JANE).text
    for name in layout.SECTIONS["contact"]:
        assert f'id="{name}"' in page, name


# ------------------------------------------------- the Tasks section's reply owed


def tasks_block(page: str) -> str:
    """The contact page's Upcoming section, whitespace collapsed, tags stripped."""
    block = page.split('<section id="tasks">', 1)[1].split("</section>", 1)[0]
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", block)).split())


def test_the_tasks_subtitle_says_its_scope(client, store):
    page = client.get(JANE).text
    text = tasks_block(page)
    assert "Only Jane's tasks. All of Acme GmbH's are on the company page" in text
    assert "Things you owe" not in page
    assert "Nothing planned." in text


def test_a_reply_owed_heads_the_tasks_without_being_one(client, store):
    store.create_interaction("acme", channel="email", direction="in", contact="jane-doe",
                             date=days_ago(3), subject="Pricing?", body="Can you send it?")
    store.add_task("acme", "send the deck", contact="jane-doe")
    page = client.get(JANE).text
    block = page.split('<section id="tasks">', 1)[1].split("</section>", 1)[0]
    text = tasks_block(page)
    assert "Reply to their email Pricing? reply owed since 2026-09-11 3 days" in text
    assert text.index("Reply to their email") < text.index("send the deck")
    assert 'href="?channel=email#quick-add">Log reply</a>' in block
    assert "Nothing planned." not in text
    # Read-only: it is not stored as a task, so ticking or deleting cannot touch it.
    assert [t.text for t in store.get("acme").contacts["jane-doe"].tasks] == ["send the deck"]
    assert block.count("/tasks/0/done") == 1


def test_no_reply_row_when_you_wrote_last_or_for_someone_else(client, store):
    store.create_interaction("acme", channel="email", direction="in", contact="max-roe",
                             date=days_ago(2), body="Thanks, got it.")
    store.create_interaction("acme", channel="linkedin", direction="out", contact="jane-doe",
                             date=days_ago(8), body="Shall we talk?")
    assert "reply owed" not in tasks_block(client.get(JANE).text)
    assert "Reply to their email" in tasks_block(client.get(MAX).text)


def test_logging_the_reply_clears_the_row(client, store):
    store.create_interaction("acme", channel="email", direction="in", contact="jane-doe",
                             date=days_ago(3), body="Can you send it?")
    store.create_interaction("acme", channel="email", direction="out", contact="jane-doe",
                             date=days_ago(1), body="Here it is.")
    text = tasks_block(client.get(JANE).text)
    assert "reply owed" not in text
    assert "Nothing planned." in text
