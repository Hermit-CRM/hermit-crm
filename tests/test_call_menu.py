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

"""The Call menu on the contact page: a row per number that dials through your
own phone, Call from and Device, the log form it readies, and what it refuses.
Every number here is from a range reserved for fiction."""

from __future__ import annotations

import re
from html import unescape

import pytest

from hermitcrm import calling, datafolder, setup

from test_settings import demo, make_client  # noqa: F401  (demo is a fixture)


@pytest.fixture
def web(demo, tmp_path):
    """web(phone, company_phone="", config=None, hide=(), without_sections=())
    -> (app, client, url of the first demo contact, with that phone)."""
    def build(phone, company_phone="", config=None, hide=(), without_sections=()):
        if config:
            setup.set_config_values(demo / "config.toml", config)
        if hide or without_sections:
            quoted = lambda names: "[" + ", ".join(f'"{n}"' for n in names) + "]"
            (demo / "layout.toml").write_text(
                f"[contact]\nhide_fields = {quoted(hide)}\n"
                f"hide_sections = {quoted(without_sections)}\n", encoding="utf-8")
        if company_phone:
            assert setup.add_field(demo, "phone", applies_to="company").ok
        app, client = make_client(demo, tmp_path)
        store = app.state.store
        slug, company = next((s, c) for s, c in store.companies.items() if c.contacts)
        person = next(iter(company.contacts))
        store.update_contact(slug, person, phone=phone)
        if company_phone:
            store.update_company(slug, custom={"phone": company_phone})
        return app, client, f"/companies/{slug}/contacts/{person}"
    return build


def page(client, url) -> str:
    """The <details class="call-menu"> block of the page, unescaped."""
    text = client.get(url).text
    start = text.index('<details class="call-menu"')
    depth, at = 0, start
    for tag in re.finditer(r"<details\b|</details>", text[start:]):
        depth += 1 if tag.group() != "</details>" else -1
        if depth == 0:
            at = start + tag.end()
            break
    return unescape(text[start:at])


def test_a_contact_with_a_number_gets_a_call_row(web):
    app, client, url = web("+44 20 7946 0123 (mobile)")
    menu = page(client, url)
    assert 'href="tel:+442079460123"' in menu and "Call +44 20 7946 0123" in menu
    assert "mobile" in menu and 'data-subject="Called +44 20 7946 0123"' in menu
    assert "+ Add phone number" in menu and "Log a call without dialling" in menu
    assert 'href="/settings#calling"' in menu            # nothing registered yet


def test_every_number_in_the_field_gets_a_row(web):
    app, client, url = web("+44 20 7946 0123; office: 030 23125 222")
    menu = page(client, url)
    assert 'href="tel:+442079460123"' in menu and 'href="tel:03023125222"' in menu
    assert menu.count("no country code: your phone dials it as a local number") == 1


def test_a_contact_without_a_number_still_has_the_menu(web):
    app, client, url = web("")
    menu = page(client, url)
    assert "No phone number yet." in menu and "tel:" not in menu


def test_a_hostile_phone_field_makes_no_link(web):
    app, client, url = web('"><script>alert(1)</script> javascript:alert(1)')
    text = client.get(url).text
    assert "<script>alert(1)" not in text and 'href="javascript:' not in text
    assert "tel:" not in text and "&lt;script&gt;" in text       # shown, escaped, in Details


def test_the_details_number_is_a_tel_link(web):
    app, client, url = web("+44 20 7946 0123 (mobile)")
    details = client.get(url).text.split('<section id="details"', 1)[1].split("</section>", 1)[0]
    assert '<a href="tel:+442079460123">+44 20 7946 0123</a>' in details


def test_company_numbers_come_from_a_custom_field_named_phone(web):
    app, client, url = web("+44 20 7946 0123", company_phone="+49 30 23125 000")
    menu = page(client, url)
    assert 'href="tel:+493023125000"' in menu
    assert menu.index("tel:+442079460123") < menu.index("tel:+493023125000")


def test_the_qr_device_draws_a_code_instead_of_a_link(web):
    app, client, url = web("+44 20 7946 0123", config={"call_device": "qr"})
    menu = page(client, url)
    assert '<details class="call-qr">' in menu and "<svg" in menu
    assert 'href="tel:' not in menu and "Point your phone's camera here" in menu


def test_another_app_uses_the_link_template(web):
    app, client, url = web("+44 20 7946 0123", config={"call_device": "link", "call_link": "sip:{number}"})
    assert 'href="sip:+442079460123"' in page(client, url)


def test_a_broken_device_setting_falls_back_to_tel(web):
    app, client, url = web("+44 20 7946 0123", config={"call_device": "link", "call_link": ""})
    assert 'href="tel:+442079460123"' in page(client, url)


def test_the_use_buttons_are_only_there_without_javascript(web):
    app, client, url = web("+44 20 7946 0123",
                           config={"my_numbers": ["+49 30 23125 111 mobile",
                                                  "+49 30 23125 222 desk"]})
    menu = page(client, url)
    uses = re.findall(r"(<noscript>)?<button[^>]*>Use</button>(</noscript>)?", menu)
    assert len(uses) == 2 and all(a and b for a, b in uses), uses


def test_several_own_numbers_can_be_switched(web):
    app, client, url = web("+44 20 7946 0123",
                           config={"my_numbers": ["+49 30 23125 111 mobile", "+49 30 23125 222 desk"]})
    menu = page(client, url)
    assert '<option value="+493023125111" selected>' in menu
    assert 'data-subject="Called +44 20 7946 0123 from mobile"' in menu
    r = client.post("/settings/calling/choose", data={
        "csrf_token": app.state.csrf_token, "call_from": "+493023125222", "next": url})
    assert r.status_code == 303 and r.headers["location"] == url + "?call=1"
    menu = page(client, url + "?call=1")
    assert menu.startswith('<details class="call-menu" open')
    assert 'data-subject="Called +44 20 7946 0123 from desk"' in menu


def test_choose_refuses_a_foreign_next(web):
    app, client, url = web("+44 20 7946 0123")
    for bad in ("https://evil.example.com", "//evil.example.com"):
        r = client.post("/settings/calling/choose", data={
            "csrf_token": app.state.csrf_token, "call_device": "qr", "next": bad})
        assert r.headers["location"].startswith("/settings")


def test_choose_needs_the_token_and_an_offered_choice(web):
    app, client, url = web("+44 20 7946 0123")
    assert client.post("/settings/calling/choose", data={"call_device": "qr", "next": url}).status_code == 403
    r = client.post("/settings/calling/choose", data={
        "csrf_token": app.state.csrf_token, "call_device": "fax", "next": url})
    assert "/settings" in r.headers["location"] and app.state.config["call_device"] == "device"


def test_the_subject_in_the_address_fills_the_log_form(web):
    app, client, url = web("+44 20 7946 0123")
    form = client.get(url + "?channel=call&subject=Called%20%2B44%2020%207946%200123").text
    assert 'name="subject" value="Called +44 20 7946 0123"' in form
    assert '<option value="call" selected>' in form


def test_a_subject_in_the_address_is_cut_and_cleaned(web):
    app, client, url = web("+44 20 7946 0123")
    form = client.get(url + "?channel=call&subject=" + "a%07b" + "x" * 300).text
    value = re.search(r'name="subject" value="([^"]*)"', form).group(1)
    assert value.startswith("abx") and len(value) == 200


def test_layout_hiding_phone_hides_the_call_button(web):
    app, client, url = web("+44 20 7946 0123", hide=["phone"])
    assert 'class="call-menu"' not in client.get(url).text


def test_without_quick_add_the_log_link_goes_to_the_full_form(web):
    app, client, url = web("+44 20 7946 0123", without_sections=["quick-add"])
    menu = page(client, url)
    assert "/interactions/new?contact=" in menu and "channel=call" in menu
    r = client.get(re.search(r'href="(/companies/[^"]+/interactions/new\?[^"]*subject=[^"]+)"', menu).group(1))
    assert r.status_code == 200 and 'value="Called +44 20 7946 0123"' in unescape(r.text)


def test_the_call_script_is_loaded_and_never_blocks_the_link(web):
    app, client, url = web("+44 20 7946 0123")
    assert re.search(r'<script src="/static/call\.js\?v=[^"]+" defer></script>', client.get(url).text)
    script = client.get("/static/call.js").text
    assert "data-call" in script and "preventDefault" not in script
    assert "location" not in script and "fetch(" not in script and "XMLHttpRequest" not in script


def test_the_demo_has_contacts_to_call(tmp_path):
    folder = datafolder.init_folder(tmp_path / "demo", demo=True)
    app, client = make_client(folder, tmp_path)
    phones = [p.phone for c in app.state.store.companies.values() for p in c.contacts.values() if p.phone]
    assert len(phones) >= 3
    for phone in phones:
        for n in calling.parse_numbers(phone):
            assert n.dial.startswith(("+44207946", "+1512555", "+493023125"))


def test_help_explains_calling(web):
    app, client, url = web("")
    contacts = client.get("/help/contacts").text
    assert 'id="call"' in contacts and "QR code" in contacts and "country code" in contacts
    settings = client.get("/help/settings").text
    assert 'id="calling"' in settings
    for key in ("my_numbers", "call_from", "call_device", "call_link"):
        assert key in settings
    assert "Call from a contact page, through your own phone." in client.get("/help/changelog").text


def test_help_explains_iphone_calls_on_a_mac(web):
    app, client, url = web("")
    contacts = client.get("/help/contacts").text
    assert "iPhone Calls Not Available" in contacts and "Calls on Other Devices" in contacts
    assert 'id="iphone-calls-not-available-on-a-mac"' in contacts
    assert 'href="/help/contacts#iphone-calls-not-available-on-a-mac"' in client.get("/settings").text
