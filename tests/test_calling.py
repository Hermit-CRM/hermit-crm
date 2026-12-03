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

"""Phone numbers read out of a phone field, and the links and menu built from
them for click to call. Every number here is from a range reserved for fiction."""

from __future__ import annotations

import time

import pytest

from hermitcrm import calling
from hermitcrm.calling import Number


def one(text):
    (n,) = calling.parse_numbers(text)
    return n


@pytest.mark.parametrize("text, dial, label", [
    ("+44 20 7946 0123", "+442079460123", ""),
    ("+44 (0)20 7946 0123 (office)", "+442079460123", "office"),
    ("0044 20 7946 0123", "+442079460123", ""),
    ("mobile: +49 30 23125 111", "+493023125111", "mobile"),
    ("+1 (512) 555-0100 ext. 12", "+15125550100", "ext. 12"),
    ("030 23125 222", "03023125222", ""),
    ("(512) 555-0100", "5125550100", ""),
])
def test_a_number_is_read_with_its_label(text, dial, label):
    n = one(text)
    assert (n.dial, n.label) == (dial, label)
    assert n.international == dial.startswith("+")


def test_raw_is_the_number_as_written():
    assert one("  +44 (0)20  7946 0123 (office)").raw == "+44 (0)20 7946 0123"


def test_several_numbers_in_one_field():
    got = calling.parse_numbers("mobile: +49 30 23125 111; office: 030 23125 222\n+44 20 7946 0123 | +49 30 23125 111")
    assert [(n.dial, n.label) for n in got] == [
        ("+493023125111", "mobile"), ("03023125222", "office"), ("+442079460123", "")]


@pytest.mark.parametrize("text", ["", None, "n/a", "12", "ask reception",
                                  '"><script>alert(1)</script>', "javascript:alert(1)",
                                  "+1234567890123456789"])
def test_junk_is_not_a_number(text):
    assert calling.parse_numbers(text) == []


def test_the_tel_link_holds_only_plus_and_digits():
    assert calling.tel_href(one("+44 (0)20 7946 0123")) == "tel:+442079460123"
    assert calling.tel_href(one("030 23125 222")) == "tel:03023125222"


@pytest.mark.parametrize("template, href", [
    ("sip:{number}", "sip:+442079460123"),
    ("https://wa.me/{digits}", "https://wa.me/442079460123"),
])
def test_a_link_template_is_filled(template, href):
    assert calling.link_problem(template) == ""
    assert calling.link_href(template, one("+44 20 7946 0123")) == href


@pytest.mark.parametrize("template", ["", "sip:reception", "{number}", "javascript:alert({number})",
                                      "data:text/html,{number}", "sip:{number} x", 'sip:{number}"'])
def test_an_unusable_link_template_is_refused(template):
    assert calling.link_problem(template)
    assert calling.link_href(template, one("+44 20 7946 0123")) == ""


def test_own_numbers_are_stored_as_written_with_their_label():
    values, problem = calling.plan_own_numbers("+49 30 23125 111 (mobile)\n\n0044 20 7946 0123\n")
    assert problem == ""
    assert values == ["+49 30 23125 111 mobile", "0044 20 7946 0123"]
    own = calling.own_numbers({"my_numbers": values})
    assert [(n.dial, n.label) for n in own] == [("+493023125111", "mobile"), ("+442079460123", "")]


def test_a_label_with_a_digit_survives_being_stored():
    values, problem = calling.plan_own_numbers("+49 30 23125 222 (2nd line)")
    assert problem == ""
    (n,) = calling.own_numbers({"my_numbers": values})
    assert (n.dial, n.label) == ("+493023125222", "2nd line")


@pytest.mark.parametrize("raw, problem", [
    ("hello", '"hello" is not a phone number.'),
    ("030 23125 222", "Write 030 23125 222 with its country code, like +49 30 23125 111."),
    ("+49 30 23125 111\n0049 30 23125 111", "0049 30 23125 111 is there twice."),
])
def test_an_own_number_needs_a_country_code_and_no_twin(raw, problem):
    assert calling.plan_own_numbers(raw) == ([], problem)


def test_nothing_registered_is_fine():
    assert calling.plan_own_numbers(" \n") == ([], "")
    assert calling.own_numbers({}) == [] and calling.current_from({}) is None


def test_call_from_picks_the_chosen_number_or_the_first():
    cfg = {"my_numbers": ["+49 30 23125 111 mobile", "+44 20 7946 0123 UK"]}
    assert calling.current_from(cfg).label == "mobile"
    assert calling.current_from({**cfg, "call_from": "+442079460123"}).label == "UK"
    assert calling.current_from({**cfg, "call_from": "+15125550100"}).label == "mobile"


@pytest.mark.parametrize("cfg, expected", [
    ({}, "device"), ({"call_device": "qr"}, "qr"), ({"call_device": "fax"}, "device"),
    ({"call_device": "link", "call_link": "sip:{number}"}, "link"),
    ({"call_device": "link", "call_link": ""}, "device"),
    ({"call_device": "link", "call_link": "javascript:{number}"}, "device"),
])
def test_a_bad_config_falls_back(cfg, expected):
    assert calling.device({"my_numbers": "x", "call_from": 7, **cfg}) == expected
    assert calling.own_numbers({"my_numbers": "x"}) == []


def test_the_subject_names_the_line_only_when_there_are_several():
    to = one("+44 20 7946 0123")
    a, b = calling.own_numbers({"my_numbers": ["+49 30 23125 111 mobile", "+49 30 23125 222"]})
    assert calling.subject(to, [], None) == "Called +44 20 7946 0123"
    assert calling.subject(to, [a], a) == "Called +44 20 7946 0123"
    assert calling.subject(to, [a, b], a) == "Called +44 20 7946 0123 from mobile"
    assert calling.subject(to, [a, b], b) == "Called +44 20 7946 0123 from +49 30 23125 222"


def test_the_menu_for_a_tel_link():
    m = calling.menu("+44 20 7946 0123 (mobile)", "+49 30 23125 000", {})
    assert m["device"] == "device" and m["has_numbers"] and m["own"] == [] and m["current"] is None
    assert [r["href"] for r in m["contact"]] == ["tel:+442079460123"]
    assert [r["href"] for r in m["company"]] == ["tel:+493023125000"]
    assert m["contact"][0]["subject"] == "Called +44 20 7946 0123"
    assert m["devices"] == [("device", "This device"), ("qr", "My phone (QR code)")]


def test_the_menu_offers_another_app_only_with_a_usable_link():
    m = calling.menu("+44 20 7946 0123", "", {"call_device": "link", "call_link": "sip:{number}"})
    assert m["contact"][0]["href"] == "sip:+442079460123"
    assert m["devices"][-1] == ("link", "Another app")


def test_the_menu_draws_a_code_per_number_for_qr():
    m = calling.menu("+44 20 7946 0123", "", {"call_device": "qr"}, qr=lambda text: f"<svg>{text}</svg>")
    assert m["contact"][0] == {**m["contact"][0], "href": "", "qr": "<svg>tel:+442079460123</svg>", "problem": ""}


def test_a_code_that_cannot_be_drawn_falls_back_to_a_tel_link():
    from hermitcrm.vcard import CardError
    def broken(text): raise CardError("The code needs the segno package.")
    row = calling.menu("+44 20 7946 0123", "", {"call_device": "qr"}, qr=broken)["contact"][0]
    assert row["href"] == "tel:+442079460123" and row["qr"] == "" and "segno" in row["problem"]


def test_a_menu_without_numbers():
    m = calling.menu("ask reception", "", {})
    assert m["contact"] == [] and m["company"] == [] and not m["has_numbers"]


def test_a_country_code_in_brackets():
    n = one("(+44) 20 7946 0123")
    assert (n.raw, n.dial, n.label) == ("(+44) 20 7946 0123", "+442079460123", "")


@pytest.mark.parametrize("text", ["(\t" * 50_000, "(" * 100_000, "1(" * 50_000, "+ " * 50_000])
def test_a_huge_junk_field_is_read_quickly(text):
    # A phone field is free text an import or an agent can fill, read on every
    # page view: reading it must take linear time (CodeQL: polynomial regex).
    start = time.perf_counter()
    assert calling.parse_numbers(text) == []
    assert time.perf_counter() - start < 2


def test_a_long_field_still_gives_its_numbers():
    junk = ("(\t" * 50_000)[:500]
    text = ";".join([junk] * 200 + ["+44 20 7946 0123 (office)"])
    assert [(n.dial, n.label) for n in calling.parse_numbers(text)] == [("+442079460123", "office")]


def test_digits_of_another_script_are_not_dialled():
    # Arabic-Indic digits: \d would match them, and they must never reach a tel: link.
    assert calling.parse_numbers("\u0660\u0663\u0660 \u0662\u0663\u0661\u0662\u0665 \u0662\u0662\u0662") == []
