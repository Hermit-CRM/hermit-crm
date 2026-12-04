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
