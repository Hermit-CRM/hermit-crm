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

"""Call links in a table row: the phone column of the Contacts table and of a
company page's contacts. They dial the way the Call menu does; a QR device
opens the contact's Call menu instead, since a row cannot hold a code.
Every number here is from a range reserved for fiction."""

from __future__ import annotations

import re
from html import unescape

import pytest

from hermitcrm import calling, layout
from hermitcrm.web import contact_columns

from test_call_menu import web  # noqa: F401  (a fixture)
from test_settings import demo  # noqa: F401  (a fixture)

URL = "/companies/acme/contacts/jane-doe"


# ------------------------------------------------------------- calling.links


def test_a_row_link_dials_with_a_tel_link():
    (link,) = calling.links("+44 20 7946 0123 (mobile)", {}, URL)
    assert link["href"] == "tel:+442079460123" and link["dials"]
    assert (link["number"].raw, link["number"].label) == ("+44 20 7946 0123", "mobile")


def test_a_row_link_uses_the_link_of_another_app():
    config = {"call_device": "link", "call_link": "sip:{number}"}
    (link,) = calling.links("+44 20 7946 0123", config, URL)
    assert link["href"] == "sip:+442079460123" and link["dials"]


def test_a_row_link_opens_the_call_menu_for_the_qr_device():
    (link,) = calling.links("+44 20 7946 0123", {"call_device": "qr"}, URL)
    assert link["href"] == URL + "?call=1" and not link["dials"]


def test_every_number_gets_a_row_link_and_junk_gets_none():
    found = calling.links("+44 20 7946 0123; office: 030 23125 222", {}, URL)
    assert [l["href"] for l in found] == ["tel:+442079460123", "tel:03023125222"]
    for junk in ("", None, "ask reception", '"><script>alert(1)</script>'):
        assert calling.links(junk, {}, URL) == []


def test_a_broken_device_setting_still_dials():
    config = {"call_device": "link", "call_link": "javascript:{number}"}
    assert calling.links("+44 20 7946 0123", config, URL)[0]["href"] == "tel:+442079460123"


# ------------------------------------------------------- the Contacts table


def row(text: str, url: str) -> str:
    """The table row that links to `url`, unescaped."""
    for found in re.findall(r"<tr>.*?</tr>", text, re.S):
        if f'href="{url}"' in found:
            return unescape(found)
    raise AssertionError(f"no row for {url}")


def test_phone_is_a_contacts_column_after_email():
    keys = [c.key for c in contact_columns([])]
    assert keys.index("phone") == keys.index("email") + 1
    assert tuple(keys) == layout.COLUMNS["contacts"]


def test_the_contacts_table_has_a_call_link_per_number(web):
    app, client, url = web("+44 20 7946 0123 (mobile); 030 23125 222")
    text = client.get("/contacts").text
    assert re.search(r"<th[^>]*>phone\b", text)
    found = row(text, url)
    assert '<a class="call-link" href="tel:+442079460123"' in found
    assert ">+44 20 7946 0123</a>" in found and "mobile" in found
    assert 'href="tel:03023125222"' in found


def test_the_contacts_table_opens_the_menu_for_the_qr_device(web):
    app, client, url = web("+44 20 7946 0123", config={"call_device": "qr"})
    found = row(client.get("/contacts").text, url)
    assert f'href="{url}?call=1"' in found and "tel:" not in found
    assert ">+44 20 7946 0123</a>" in found


def test_the_contacts_table_uses_another_apps_link(web):
    app, client, url = web("+44 20 7946 0123",
                           config={"call_device": "link", "call_link": "sip:{number}"})
    assert 'href="sip:+442079460123"' in row(client.get("/contacts").text, url)


def test_a_phone_field_without_a_number_shows_as_text_in_the_table(web):
    app, client, url = web('"><script>alert(1)</script> ask reception')
    text = client.get("/contacts").text
    assert "<script>alert(1)" not in text
    found = row(text, url)
    assert "ask reception" in found and "call-link" not in found


def test_hiding_phone_on_the_contact_page_hides_the_column(web):
    app, client, url = web("+44 20 7946 0123", hide=["phone"])
    text = client.get("/contacts").text
    assert not re.search(r"<th[^>]*>phone\b", text) and "tel:+442079460123" not in text


def test_the_contacts_table_filters_on_phone(web):
    app, client, url = web("+44 20 7946 0199")
    text = client.get("/contacts?f_phone=7946+0199").text
    assert f'href="{url}"' in text
    assert len(re.findall(r'<a class="call-link"', text)) == 1


# ---------------------------------------------------------- the company page


def contacts_section(client, url: str) -> str:
    company = url.split("/contacts/")[0]
    text = client.get(company).text
    return unescape(text.split('<section class="side-card" id="contacts">', 1)[1]
                    .split("</section>", 1)[0])


def test_the_company_page_has_a_call_link_per_contact_number(web):
    app, client, url = web("+44 20 7946 0123 (mobile)")
    section = contacts_section(client, url)
    assert '<a class="call-link" href="tel:+442079460123"' in section
    assert ">+44 20 7946 0123</a>" in section


def test_the_company_page_opens_the_menu_for_the_qr_device(web):
    app, client, url = web("+44 20 7946 0123", config={"call_device": "qr"})
    section = contacts_section(client, url)
    assert f'href="{url}?call=1"' in section and "tel:" not in section


def test_the_company_page_hides_phone_when_the_contact_page_does(web):
    app, client, url = web("+44 20 7946 0123", hide=["phone"])
    section = contacts_section(client, url)
    assert "tel:" not in section and "+44 20 7946 0123" not in section
    assert 'name="phone"' not in section            # nor in the short New contact form


def test_a_company_without_contacts_says_so(web):
    app, client, url = web("+44 20 7946 0123")
    app.state.store.create_company("Emptyco GmbH", country="DE")
    slug = next(s for s, c in app.state.store.companies.items() if c.name == "Emptyco GmbH")
    text = client.get(f"/companies/{slug}").text
    section = text.split('<section class="side-card" id="contacts">', 1)[1].split("</section>", 1)[0]
    assert '<p class="empty">No contacts yet.</p>' in section


def test_help_and_the_layout_recipe_mention_the_phone_column(web):
    app, client, url = web("")
    contacts = client.get("/help/contacts").text
    assert "Contacts table" in contacts and "company page" in contacts
    recipe = client.get("/help/adjust-layout").text
    listed = recipe.split("[contacts]</code>")[-1].split("</tr>", 1)[0]
    assert "<code>phone</code>" in listed
