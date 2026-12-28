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

"""The company and contact pages in three columns: details on the left, one
activity feed in the middle, the people and the deal on the right."""

from __future__ import annotations

import re
from datetime import timedelta
from html import unescape
from pathlib import Path

import pytest

from fastapi.testclient import TestClient

from hermitcrm import layout
from hermitcrm.web import create_app
from conftest import FIXED_NOW
from test_layout import CONFIG, acme, app, repo, write_layout  # noqa: F401

TODAY = FIXED_NOW.date()
COMPANY = "/companies/acme"
JANE = "/companies/acme/contacts/jane-doe"
COLUMNS = ('<aside class="record-side record-left"', '<section class="record-main"',
           '<aside class="record-side record-right"')


def column(page: str, cls: str) -> str:
    """The HTML of one column: from its opening tag to the next column or the
    end of the grid."""
    start = page.index(f'class="{cls}' if cls != "record-main" else 'class="record-main"')
    rest = page[start:]
    ends = [rest.find(c, 1) for c in COLUMNS] + [rest.find("\n</div>\n", 1)]
    ends = [e for e in ends if e > 0]
    return rest[:min(ends)] if ends else rest


def left(page: str) -> str:
    return column(page, "record-side record-left")


def middle(page: str) -> str:
    return column(page, "record-main")


def right(page: str) -> str:
    return column(page, "record-side record-right")


def text(html: str) -> str:
    html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.S)   # data, not text
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def outside_edit_box(html: str) -> str:
    return re.sub(r'<details class="edit-box".*?</details>', "", html, flags=re.S)


# ------------------------------------------------------- the company page


def test_the_company_page_has_three_columns_in_order(client, acme):
    page = client.get(COMPANY).text
    at = [page.index(c) for c in COLUMNS]
    assert at == sorted(at)
    assert '<div class="record record-company">' in page
    assert 'aria-label="Company details"' in page and 'aria-label="Contacts and deal"' in page
    assert page.count("<h1") == 1 and "<h1" in left(page)
    assert "Acme GmbH" in text(left(page).split("</h1>")[0])


def test_the_left_column_reads_before_it_edits(client, acme):
    page = client.get(COMPANY).text
    side = left(page)
    assert 'data-collapse="company.about"' in side and 'data-collapse="company.profile"' in side
    about = text(side.split('data-collapse="company.about"')[1].split("</details>")[0])
    assert "acme.example" in about and "DE" in about
    assert 'name="website"' not in outside_edit_box(page)
    assert re.search(r'<details class="edit-box">', side)          # closed
    assert re.search(r'<details class="edit-box" open>', left(client.get(COMPANY + "?edit=1").text))


def test_profile_lists_filled_custom_fields_and_counts_the_empty(repo):
    (repo / "fields.toml").write_text(
        "".join(f'[[field]]\nkey = "f{n}"\nlabel = "Field {n}"\ntype = "text"\n\n'
                for n in range(4)), encoding="utf-8")
    fresh = create_app(repo, config=CONFIG, clock=lambda: FIXED_NOW)
    fresh.state.store.create_company("Acme GmbH", custom={"f1": "filled in"})
    page = TestClient(fresh, follow_redirects=False).get(COMPANY).text
    profile = left(page).split('data-collapse="company.profile"')[1].split("</details>")[0]
    assert "Field 1" in profile and "filled in" in profile
    assert "Field 0" not in profile and "Field 2" not in profile
    assert "+ 3 empty fields" in text(profile)
    assert 'href="?edit=1#details"' in profile


def test_the_company_form_has_no_next_step_fieldset_but_keeps_the_stored_one(client, app, acme):
    store = app.state.store
    store.update_company("acme", next_step="Call back", next_step_due=TODAY)
    page = client.get(COMPANY).text
    assert 'name="next_step"' not in page and "<legend>Next step</legend>" not in page
    form = re.search(r'<form method="post" action="/companies/acme" class="record-form">.*?</form>',
                     page, re.S).group(0)
    data = dict(re.findall(r'<input[^>]*name="([^"]+)"[^>]*value="([^"]*)"', form))
    data.update(name="Acme GmbH", stage="prospect", source="other", country="NL")
    r = client.post(COMPANY, data=data)
    assert r.status_code == 303
    company = store.get("acme")
    assert company.country == "NL"
    assert company.next_step == "Call back" and company.next_step_due == TODAY
    # The new-company form still asks for a first task.
    new = client.get("/companies/new").text
    assert 'name="next_step"' in new and 'name="next_step_due"' in new
    assert "<legend>First task</legend>" in new


def test_a_form_with_errors_comes_back_open_in_the_left_column(client, acme):
    page = client.get(COMPANY).text
    form = re.search(r'<form method="post" action="/companies/acme" class="record-form">.*?</form>',
                     page, re.S).group(0)
    data = dict(re.findall(r'<input[^>]*name="([^"]+)"[^>]*value="([^"]*)"', form))
    data.update(name="Acme GmbH", stage="prospect", source="other", value_eur_month="lots")
    r = client.post(COMPANY, data=data)
    assert r.status_code == 400
    side = left(r.text)
    assert '<details class="edit-box" open>' in side
    assert "Could not save" in side and 'value="lots"' in side


def test_disqualify_is_in_the_header_and_merge_in_more(client, acme):
    page = client.get(COMPANY).text
    side = left(page)
    head = side.split('<header class="record-head">')[1].split("</header>")[0]
    assert 'summary class="button">Disqualify' in head
    assert head.count("record-meta") == 1
    more = side.split('data-collapse="company.more"')[1].split("</details>")[0]
    assert 'id="merge"' in more and "More: merge, slug and dates" in more
    assert re.search(r'<details class="prop-group more-group" data-collapse="company.more">', side)
    assert "slug acme" in text(more)


def test_stage_history_is_its_own_closed_group(client, app, acme):
    app.state.store.update_company("acme", stage="engaged")
    n = len(app.state.store.get("acme").stage_history)
    page = client.get(COMPANY).text
    group = re.search(r'<details class="prop-group" data-collapse="company.stage-history" '
                      r'id="stage-history">(.*?)</details>', page, re.S)
    assert group and f"Stage history ({n})" in group.group(1) and "engaged" in group.group(1)
    assert group.group(0) in left(page)
    assert 'href="/companies/acme#stage-history"' in right(page)


def test_contacts_are_cards_with_a_short_new_contact_form(client, app, acme):
    page = client.get(COMPANY).text
    side = right(page)
    assert '<section class="side-card" id="contacts">' in side
    assert side.count('<article class="contact-card">') == 2
    jane = side.split('<article class="contact-card">')[1].split("</article>")[0]
    assert "Jane Doe" in jane and "CTO" in jane and 'href="mailto:jane@acme.example"' in jane
    assert 'href="/companies/acme/contacts/jane-doe?compose=log#quick-add"' in jane
    assert '<details class="inline-edit new-contact">' in side
    r = client.post("/companies/acme/contacts", data={"first_name": "Ana", "last_name": "Roe",
                                                      "email": "ana@acme.example"})
    assert r.status_code == 303
    assert "ana-roe" in app.state.store.get("acme").contacts
    r = client.post("/companies/acme/contacts", data={"first_name": "", "last_name": "",
                                                      "title": "Typed title",
                                                      "email": "kept@acme.example"})
    assert r.status_code == 400
    assert 'value="kept@acme.example"' in r.text and 'value="Typed title"' in r.text


def test_the_deal_card_moves_the_stage_and_comes_back_here(client, app, acme):
    deal = right(client.get(COMPANY).text).split('id="deal"')[1].split("</section>")[0]
    assert 'action="/companies/acme/stage"' in deal and 'name="back" value="/companies/acme"' in deal
    assert 'id="stage"' not in deal and ">Move</button>" in deal
    assert "900 EUR/month" in deal
    r = client.post("/companies/acme/stage", data={"stage": "engaged", "back": COMPANY})
    assert r.status_code == 303 and r.headers["location"].startswith(COMPANY)
    assert app.state.store.get("acme").stage == "engaged"


@pytest.mark.parametrize("back", ["https://evil.example.com/", "//evil.example.com/x"])
def test_the_deal_card_refuses_a_foreign_back(client, app, acme, back):
    r = client.post("/companies/acme/stage", data={"stage": "engaged", "back": back})
    assert r.status_code == 303
    assert "evil.example.com" not in r.headers["location"]
    assert r.headers["location"].startswith("/")


HOSTILE = '"><script>alert(1)</script>'


def test_hostile_text_is_escaped_in_every_column(client, app):
    store = app.state.store
    store.create_company(HOSTILE, product_oneliner=HOSTILE, tags=[HOSTILE],
                         custom={"fit_score": 1, "segment": HOSTILE})
    slug = next(iter(store.companies))
    store.create_contact(slug, HOSTILE, "Doe", title=HOSTILE)
    store.add_task(slug, HOSTILE)
    store.create_interaction(slug, channel="note", direction="", body=HOSTILE,
                             date=FIXED_NOW - timedelta(days=1))
    page = client.get(f"/companies/{slug}").text
    assert "<script>alert(1)</script>" not in page
    page = client.get(f"/companies/{slug}", params={"show": HOSTILE}).text
    assert "<script>alert(1)</script>" not in page


def test_an_empty_company_has_honest_empty_states(client, app):
    app.state.store.create_company("Acme GmbH")
    page = client.get(COMPANY).text
    side = right(page)
    assert "No contacts yet." in text(side)
    assert '<details class="inline-edit new-contact" open>' in side


def test_hidden_sections_and_fields_stay_hidden(client, repo, acme):
    write_layout(repo, '[company]\nhide_sections = ["merge", "enrich", "deal"]\n'
                       'hide_fields = ["website", "value_eur_month"]\n')
    page = client.get(COMPANY).text
    assert 'id="merge"' not in page and "record-actions" not in page and 'id="deal"' not in page
    assert "More: slug and dates" in page
    side = outside_edit_box(left(page))
    assert "acme.example" not in side and "EUR/month" not in side
    assert ">website<" not in side and ">value<" not in side


# ---------------------------------------------- the middle column (Task 4)


def section_of(page: str, ident: str) -> str:
    """One <section id=...> with everything up to its own closing tag."""
    start = page.index(f'<section id="{ident}"')
    depth, at = 0, start
    for m in re.finditer(r"<(/?)section\b", page[start:]):
        depth += -1 if m.group(1) else 1
        if depth == 0:
            return page[start:start + m.end() + 1]
    return page[start:]


def entries(html: str) -> list[tuple[str, bool]]:
    """(data-kind, hidden) of every feed entry."""
    return [(k, bool(h)) for k, h in
            re.findall(r'<li class="interaction[^"]*"[^>]*data-kind="([^"]+)"[^>]*?( hidden)?>', html)]


def test_upcoming_holds_open_tasks_and_the_feed_holds_done_ones(client, app, acme):
    store = app.state.store
    store.add_task("acme", "Send the deck", contact="jane-doe")
    store.set_task_done("acme", 0, contact="jane-doe")
    page = client.get(COMPANY).text
    tasks = section_of(page, "tasks")
    # the task, and the reply owed to Jane's email
    assert "Upcoming (2)" in tasks and "send the pricing" in tasks and "Send the deck" not in tasks
    feed = section_of(page, "timeline")
    done = re.search(r'<li class="interaction task done" data-kind="task">.*?</li>', feed, re.S)
    assert done and "Send the deck" in done.group(0) and "Reopen" in done.group(0)
    assert "Jane Doe" in done.group(0)


def test_the_page_never_says_next_step(client, app, acme):
    store = app.state.store
    store.update_company("acme", next_step="Call back", next_step_due=TODAY)
    store.add_task("acme", "Her task", contact="jane-doe")
    store.add_task("acme", "His task", contact="max-roe")
    page = client.get(COMPANY).text
    assert "next step" not in text(page).lower()
    assert "next-step-line" not in page and 'class="tag next-step"' not in page
    assert "Call back" in section_of(page, "tasks")


def test_the_old_next_step_shows_as_a_task_and_can_be_ticked_edited_deleted(client, app, acme):
    import subprocess
    store = app.state.store
    store.update_company("acme", next_step="Call back", next_step_due=TODAY)
    tasks = section_of(client.get(COMPANY).text, "tasks")
    assert 'action="/companies/acme/next-step"' in tasks and "Call back" in tasks
    assert 'action="/companies/acme/next-step/delete"' in tasks
    assert 'name="new_text" value="Call back"' in tasks
    last = lambda: subprocess.run(["git", "log", "-1", "--format=%s"], cwd=app.state.root,
                                  capture_output=True, text=True).stdout.strip()
    client.post("/companies/acme/next-step", data={"status": "done"})
    assert last() == "company: acme next step done"
    page = client.get(COMPANY).text
    assert "Call back" not in section_of(page, "tasks")
    assert "Call back" in section_of(page, "timeline")         # done, in the feed
    client.post("/companies/acme/next-step", data={"status": "open"})
    client.post("/companies/acme/todo-edit", data={"index": "", "text": "Call back",
                                                   "new_text": "Call back soon", "due": ""})
    assert last() == "task: acme next step edited"
    client.post("/companies/acme/next-step/delete", data={})
    assert store.get("acme").next_step == ""


def test_a_reply_owed_heads_upcoming_on_the_company_page_too(client, acme):
    tasks = section_of(client.get(COMPANY).text, "tasks")
    rows = re.findall(r"<tr[^>]*>.*?</tr>", tasks, re.S)
    assert 'class="reply-owed"' in rows[0] and "Jane Doe" in rows[0]
    assert 'href="/companies/acme/contacts/jane-doe?channel=email#quick-add">Log reply' in rows[0]
    assert "send the pricing" in rows[1]


def test_the_filter_is_links_and_hides_the_rest(client, app, acme):
    store = app.state.store
    store.create_interaction("acme", channel="note", direction="", body="A note",
                             date=FIXED_NOW - timedelta(days=1))
    page = client.get(COMPANY + "?show=note").text
    feed = section_of(page, "timeline")
    found = entries(feed)
    assert ("note", False) in found and ("email", True) in found
    assert all(hidden for kind, hidden in found if kind != "note")
    assert re.search(r'<section id="tasks" hidden>', page)
    chip = re.search(r'<a class="chip on" href="([^"]+)" data-show="note" aria-current="true">', feed)
    assert chip and chip.group(1) == "/companies/acme?show=note#timeline"
    assert 'href="/companies/acme#timeline" data-show=""' in feed
    plain = client.get(COMPANY).text
    assert not any(h for _, h in entries(section_of(plain, "timeline")))
    assert '<section id="tasks">' in plain


def test_a_junk_show_value_shows_everything_and_is_never_echoed(client, acme):
    page = client.get(COMPANY, params={"show": "fax<b>"}).text
    grid = page.split('<div class="record record-company">', 1)[1]
    assert "fax" not in grid and "fax<b>" not in page
    assert not any(h for _, h in entries(section_of(page, "timeline")))
    assert '<a class="chip on" href="/companies/acme#timeline" data-show=""' in page


def test_company_notes_and_peoples_notes_are_one_notes_filter(client, app, acme):
    store = app.state.store
    for who, body in (("", "budget freeze"), ("jane-doe", "jane likes mornings"),
                      ("max-roe", "max is new")):
        store.create_interaction("acme", channel="note", direction="", contact=who, body=body,
                                 date=FIXED_NOW - timedelta(days=1))
    feed = section_of(client.get(COMPANY + "?show=note").text, "timeline")
    shown = [li for li in re.findall(r"<li class=\"interaction note\".*?</li>", feed, re.S)
             if " hidden" not in li.split(">", 1)[0]]
    assert len(shown) == 3
    assert any("budget freeze" in li and ">company<" in li for li in shown)
    assert any("jane likes mornings" in li and "Jane Doe" in li for li in shown)
    assert any("max is new" in li and "Max Roe" in li for li in shown)
    assert 'id="company-notes"' not in client.get(COMPANY).text


def test_logging_from_the_company_page_comes_back_to_it(client, app, acme):
    r = client.post("/companies/acme/interactions",
                    data={"channel": "call", "direction": "out", "contact": "max-roe",
                          "date": "2026-09-14 10:00", "back": COMPANY})
    assert r.status_code == 303
    assert r.headers["location"].startswith(COMPANY + "?flash=")
    assert "#i-" in r.headers["location"]
    # without a back it goes to the person, as before
    r = client.post("/companies/acme/interactions",
                    data={"channel": "call", "direction": "out", "contact": "max-roe",
                          "date": "2026-09-14 11:00"})
    assert r.headers["location"].startswith("/companies/acme/contacts/max-roe?")


@pytest.mark.parametrize("back", ["https://evil.example.com/", "//evil.example.com/x"])
def test_the_log_form_refuses_a_foreign_back(client, app, acme, back):
    r = client.post("/companies/acme/interactions",
                    data={"channel": "call", "direction": "out", "contact": "max-roe",
                          "date": "2026-09-14 10:00", "back": back})
    assert r.status_code == 303
    assert r.headers["location"].startswith("/companies/acme/contacts/max-roe?")


def test_compose_opens_from_the_address(client, acme):
    closed = client.get(COMPANY).text
    assert '<details class="compose" id="compose-log">' in closed
    opened = client.get(COMPANY + "?compose=log").text
    assert '<details class="compose" id="compose-log" open>' in opened
    note = client.get(COMPANY + "?channel=note").text
    assert '<details class="compose" id="compose-log" open>' in note
    assert '<option value="note" selected>' in section_of(note, "quick-add")
    for label in ("Add note", "Log interaction", "Add task"):
        assert f"{label}</a>" in section_of(closed, "quick-add")
    assert 'name="back" value="/companies/acme"' in section_of(closed, "quick-add")


def test_months_are_headed_newest_first(client, app, acme):
    app.state.store.create_interaction("acme", channel="note", direction="", body="old",
                                       date=FIXED_NOW - timedelta(days=60))
    feed = section_of(client.get(COMPANY).text, "timeline")
    months = re.findall(r'<h3 class="feed-month">([^<]+)</h3>', feed)
    assert months == ["September 2026", "July 2026"]


def test_an_interaction_without_a_contact_still_needs_one_unless_it_is_a_note(client, acme):
    r = client.post("/companies/acme/interactions",
                    data={"channel": "email", "direction": "out", "contact": "",
                          "date": "2026-09-14 10:00", "back": COMPANY})
    assert r.status_code == 400 and "pick a contact" in r.text
    r = client.post("/companies/acme/interactions",
                    data={"channel": "note", "direction": "", "contact": "", "body": "whole",
                          "date": "2026-09-14 10:00", "back": COMPANY})
    assert r.status_code == 303 and r.headers["location"].startswith(COMPANY + "?")


def test_an_empty_company_has_an_empty_feed_and_nothing_planned(client, app):
    app.state.store.create_company("Acme GmbH")
    page = client.get(COMPANY).text
    assert "Nothing planned." in section_of(page, "tasks")
    feed = section_of(page, "timeline")
    assert "No activity yet." in feed
    assert feed.count('class="chip') == 1                  # All, nothing else


# ------------------------------------------------------- the contact page


def card_of(page: str, ident: str) -> str:
    """One right-column card, <section class="side-card" id=...>."""
    start = page.index(f'<section class="side-card" id="{ident}"')
    return page[start:page.index("</section>", start) + len("</section>")]


def test_the_contact_page_has_three_columns_in_order(client, acme):
    page = client.get(JANE).text
    at = [page.index(c) for c in COLUMNS]
    assert at == sorted(at)
    assert '<div class="record record-contact">' in page
    assert page.count("<h1") == 1 and "Jane Doe" in text(left(page).split("</h1>")[0])
    side = left(page)
    assert 'class="call-menu"' in side and "Save to phone" in side and "Generate outreach" in side
    assert 'data-collapse="contact.details"' in side and '<dl class="fields">' in side
    assert side.split("<script>")[0].rstrip().endswith("</aside>")   # then the boot snippet
    assert '<details class="more-box">' in side
    assert side.index('id="details"') < side.index('<details class="more-box">')
    assert '<dl class="status-strip">' in middle(page)
    assert [n for n in ("company", "deal", "people") if f'id="{n}"' in right(page)] == \
        ["company", "deal", "people"]
    grid = page.split('<div class="record record-contact">', 1)[1].split("</main>", 1)[0]
    # Only the groups' boot snippet: one script of any kind, in any case.
    lower = grid.lower()
    assert lower.count("<script") == 1
    assert "hermit-groups" in grid[lower.index("<script"):]


def test_the_strip_has_three_facts_and_the_first_task_is_in_upcoming(client, app, acme):
    store = app.state.store
    store.add_task("acme", "send the deck", due=TODAY + timedelta(days=5), contact="jane-doe")
    store.add_task("acme", "send the pricing page", due=TODAY - timedelta(days=1),
                   contact="jane-doe")
    page = client.get(JANE).text
    strip = page.split('<dl class="status-strip">', 1)[1].split("</dl>", 1)[0]
    assert re.findall(r"<dt>([^<]+)</dt>", strip) == ["Last touch", "Waiting on", "History"]
    tasks = section_of(page, "tasks")
    rows = re.findall(r"<tr class=\"([^\"]*)\">\s*<td>([^<]+)", tasks)
    assert [r[1].strip() for r in rows if r[0] != "reply-owed"] == \
        ["send the pricing page", "send the deck"]
    assert rows[1][0] == "overdue"
    # the company's own task is not Jane's
    assert "send the pricing" not in tasks.split("<form", 1)[0].replace("send the pricing page", "")


def test_whole_company_notes_are_in_the_feed_marked_company(client, app, acme):
    store = app.state.store
    store.create_interaction("acme", channel="note", direction="", contact="", body="budget freeze in Q1",
                             date=FIXED_NOW - timedelta(days=1))
    feed = section_of(client.get(JANE).text, "timeline")
    note = re.search(r'<li class="interaction note elsewhere".*?</li>', feed, re.S)
    assert note and "budget freeze in Q1" in note.group(0)
    assert '<span class="who">' in note.group(0) and "company" in text(note.group(0))
    own = re.search(r'<li class="interaction"[^>]*data-kind="email".*?</li>', feed, re.S)
    assert own and 'class="who"' not in own.group(0)       # her own: no name


def test_other_peoples_notes_show_only_for_everyone(client, app, acme):
    store = app.state.store
    store.create_interaction("acme", channel="note", direction="", contact="max-roe", body="prefers phone calls",
                             date=FIXED_NOW - timedelta(days=1))
    assert "prefers phone calls" not in client.get(JANE).text
    page = client.get(JANE + "?scope=all").text
    feed = section_of(page, "timeline")
    note = re.search(r'<li class="interaction note elsewhere".*?</li>', feed, re.S)
    assert note and "prefers phone calls" in note.group(0)
    assert '<a href="/companies/acme/contacts/max-roe">Max Roe</a>' in note.group(0)
    # Upcoming stays Jane's: the company-wide task is not hers
    assert "send the pricing" not in section_of(page, "tasks").split("<form", 1)[0]


def test_scope_and_show_keep_each_other_in_the_links(client, app, acme):
    store = app.state.store
    store.create_interaction("acme", channel="note", direction="", contact="jane-doe", body="likes tea")
    page = client.get(JANE + "?scope=all&show=note").text
    feed = section_of(page, "timeline")
    scope = feed.split('class="feed-scope', 1)[1].split("</nav>", 1)[0]
    assert 'href="/companies/acme/contacts/jane-doe?show=note#timeline">Jane</a>' in scope
    assert ('href="/companies/acme/contacts/jane-doe?scope=all&amp;show=note#timeline"'
            ' aria-current="true">Everyone at Acme GmbH</a>') in scope
    chips = feed.split('class="feed-filter', 1)[1].split("</nav>", 1)[0]
    assert 'href="/companies/acme/contacts/jane-doe?scope=all&amp;show=email#timeline"' in chips
    assert 'href="/companies/acme/contacts/jane-doe?scope=all#timeline"' in chips   # All
    assert "junk" not in section_of(client.get(JANE + "?scope=junk").text, "timeline")


def test_the_right_column_shows_the_company_the_deal_and_the_others(client, app, acme):
    page = client.get(JANE).text
    company = card_of(page, "company")
    assert '<a href="/companies/acme">Acme GmbH</a>' in company and "acme.example" in company
    assert "DE" in text(company) and "last touch" in text(company)
    deal = card_of(page, "deal")
    assert 'name="back" value="/companies/acme/contacts/jane-doe"' in deal
    people = page.split('<section class="side-card" id="people">', 1)[1]
    assert "People at Acme GmbH (1)" in people
    assert '<a href="/companies/acme/contacts/max-roe">Max Roe</a>' in people
    assert '/contacts/jane-doe">Jane Doe</a>' not in people.split("</ul>")[0]
    write_layout(app.state.root, '[company]\nhide_fields = ["website", "country"]\n')
    company = card_of(client.get(JANE).text, "company")
    assert "acme.example" not in company and "country" not in company


def test_a_new_contact_can_be_added_from_a_contact_page(client, app, acme):
    people = client.get(JANE).text.split('<section class="side-card" id="people">', 1)[1]
    assert 'action="/companies/acme/contacts"' in people and "Add contact" in people
    r = client.post("/companies/acme/contacts", data={"first_name": "Ann", "last_name": "Lee"})
    assert r.status_code == 303
    assert "Ann Lee" in client.get(JANE).text.split('id="people"', 1)[1]


def test_the_reply_owed_row_and_log_reply_still_work(client, app, acme):
    tasks = section_of(client.get(JANE).text, "tasks")
    assert "Reply to their email" in tasks and 'href="?channel=email#quick-add">Log reply</a>' in tasks
    assert "Upcoming (1)" in tasks           # the reply; the company's task is not Jane's
    r = client.post("/companies/acme/interactions",
                    data={"channel": "email", "direction": "out", "contact": "jane-doe",
                          "body": "Here it is.", "back": JANE})
    assert r.status_code == 303 and r.headers["location"].startswith(JANE)
    assert "Reply to their email" not in section_of(client.get(JANE).text, "tasks")


def test_without_quick_add_the_log_link_goes_to_the_full_form(client, app, acme):
    app.state.store.update_contact("acme", "jane-doe", phone="+44 20 7946 0123")
    page = client.get(JANE).text
    assert 'href="?channel=call&amp;subject=' in page and 'id="quick-add"' in page
    write_layout(app.state.root, '[contact]\nhide_sections = ["quick-add"]\n')
    page = client.get(JANE).text
    assert 'id="quick-add"' not in page
    assert "/companies/acme/interactions/new?contact=jane-doe&amp;channel=call" in page


def test_every_section_of_both_pages_has_its_anchor_once(client, app, acme):
    for url, page in ((COMPANY, "company"), (JANE, "contact")):
        html = client.get(url).text
        for name in layout.SECTIONS[page]:   # merge: there are two contacts; stage
            assert html.count(f'id="{name}"') == 1, (page, name)   # history: since creation


def test_the_contact_page_says_nothing_of_a_next_step_or_notes_elsewhere(client, app, acme):
    store = app.state.store
    store.create_interaction("acme", channel="note", direction="", contact="", body="budget freeze in Q1")
    page = client.get(JANE).text
    assert "Notes elsewhere" not in page and 'id="other-notes"' not in page
    assert "Next for" not in page and "next step" not in text(page).lower()


# ------------------------------------------------------------ record.js


RECORD_JS = Path(__file__).resolve().parents[1] / "src" / "hermitcrm" / "static" / "record.js"
GROUP_KEYS = {"company.about", "company.profile", "company.stage-history", "company.more",
              "contact.details"}


def test_record_js_is_loaded_and_has_no_dependencies(client, acme):
    for url in (COMPANY, JANE):
        assert re.search(r'<script src="/static/record\.js\?v=[^"]+" defer></script>',
                         client.get(url).text), url
    source = RECORD_JS.read_text(encoding="utf-8")
    for banned in ("import ", "require(", "fetch(", "XMLHttpRequest", "eval(", "innerHTML"):
        assert banned not in source, banned
    assert '"hermit-groups"' in source and "replaceState" in source and "hermit:swap" in source


def test_live_parts_hold_no_script_tag(client, app, acme):
    app.state.store.add_task("acme", "a task", contact="jane-doe")
    for url in (COMPANY, JANE, JANE + "?scope=all&show=note", COMPANY + "?compose=log"):
        page = client.get(url).text
        for part in ("quick-add", "tasks", "timeline"):
            assert "<script" not in section_of(page, part), (url, part)


def test_every_group_has_a_collapse_key_and_a_summary(client, app, acme):
    found = set()
    for url in (COMPANY, JANE):
        page = client.get(url).text
        for tag in re.findall(r'<details class="prop-group[^"]*"[^>]*>\s*<summary>', page):
            key = re.search(r'data-collapse="([^"]+)"', tag)
            assert key, tag
            found.add(key.group(1))
    assert found == GROUP_KEYS


def test_the_boot_snippet_follows_the_left_column_and_reads_storage_safely(client, acme):
    for url in (COMPANY, JANE):
        page = client.get(url).text
        after = page.split("</aside>", 1)[1].lstrip()
        assert after.startswith("<script>"), url
        boot = after.split("</script>", 1)[0]
        assert "hermit-groups" in boot and "try" in boot and "catch" in boot
        assert ".edit-box[open]" in boot                 # a form in use is never folded away


def test_the_pages_work_without_the_script(client, acme):
    for url in (COMPANY, JANE):
        page = client.get(url).text
        feed = section_of(page, "timeline")
        chips = feed.split('class="feed-filter', 1)[1].split("</nav>", 1)[0]
        assert re.findall(r"<a\b", chips) and not re.findall(r"<button\b", chips)
        assert all('href="' in a for a in re.findall(r"<a\b[^>]*>", chips))
        assert '<details class="compose" id="compose-log">' in page
        deal = page.split('<section class="side-card" id="deal">', 1)[1].split("</section>", 1)[0]
        assert '<button type="submit">Move</button>' in deal


def test_call_js_opens_the_log_box_it_fills():
    source = (RECORD_JS.parent / "call.js").read_text(encoding="utf-8")
    assert 'form.closest("details")' in source


# ------------------------------------------------------------ help


def test_help_describes_the_three_columns(client):
    companies = text(client.get("/help/companies").text)
    assert "three columns" in companies and "Upcoming" in companies and "filter" in companies
    assert "next step line" not in companies.lower()
    contacts = text(client.get("/help/contacts").text)
    assert "three columns" in contacts and "Everyone at" in contacts
    recipe = client.get("/help/adjust-layout").text
    for name in layout.SECTIONS["company"] + layout.SECTIONS["contact"]:
        assert f"<code>{name}</code>" in recipe, name
    assert "column" in text(recipe)
    assert "<code>next-step</code>" in recipe and "no longer a section" in text(recipe)
    assert "Company and contact pages in three columns." in text(client.get("/help/changelog").text)
    assert "Notes elsewhere" not in text(client.get("/help/interactions").text)


def test_the_columns_follow_the_page_area_not_the_window():
    """The menu beside the page takes 208px open and 56px collapsed, so the grid
    asks how wide `main` is (a container query), never how wide the window is:
    at 1280px with the menu open the middle column was 372px."""
    css = (Path(create_app.__code__.co_filename).parent / "static" / "record.css").read_text()
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    assert re.search(r"main:has\(\.record\)\s*\{[^}]*container-type:\s*inline-size", css)
    widths = [int(w) for w in re.findall(r"@container record-page \(min-width: (\d+)px\)", css)]
    assert widths == [800, 1140]
    # The middle column keeps room for Upcoming's table: 800 - 300 - gap, and
    # 1140 - 300 - 320 - two gaps.
    assert widths[0] - 300 - 16 >= 480 and widths[1] - 300 - 320 - 32 >= 480
    assert "@media (min-width" not in css
