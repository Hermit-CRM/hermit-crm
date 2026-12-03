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

"""Settings > Calling: registering your own numbers and how the Call menu dials,
the four config keys behind it, and the config lint for them."""

from __future__ import annotations

from html import unescape

import pytest

from hermitcrm import adjust, setup
from hermitcrm.store import load_config

from test_settings import cfg, demo, make_client, token  # noqa: F401  (demo is a fixture)


def test_the_defaults_and_docs_exist(demo):
    # config.toml lists every key commented out, so the defaults come from load_config.
    c = load_config(demo)
    assert c["my_numbers"] == [] and c["call_from"] == ""
    assert c["call_device"] == "device" and c["call_link"] == ""
    text = (demo / "config.toml").read_text(encoding="utf-8")
    assert "Shown as Call from on a contact's Call menu" in text


def test_numbers_and_device_are_saved(demo, tmp_path):
    app, client = make_client(demo, tmp_path)
    r = client.post("/settings/calling", data={
        "csrf_token": token(client),
        "my_numbers": "+49 30 23125 111 (mobile)\n\n+44 20 7946 0123\n",
        "call_device": "qr", "call_link": ""})
    assert r.status_code == 303 and r.headers["location"].endswith("#calling")
    c = cfg(demo)
    assert c["my_numbers"] == ["+49 30 23125 111 mobile", "+44 20 7946 0123"]
    assert c["call_device"] == "qr"
    assert app.state.config["my_numbers"] == c["my_numbers"]        # live, no restart
    page = client.get("/settings").text
    assert ">+49 30 23125 111 mobile\n+44 20 7946 0123</textarea>" in page
    assert "Calling from +49 30 23125 111 mobile" in page


@pytest.mark.parametrize("data, message", [
    ({"my_numbers": "030 23125 222", "call_device": "device"},
     "Write 030 23125 222 with its country code, like +49 30 23125 111."),
    ({"my_numbers": "", "call_device": "fax"}, "Pick one of the ways to dial listed."),
    ({"my_numbers": "", "call_device": "link", "call_link": "sip:reception"},
     "Put {number} or {digits} where the phone number goes."),
])
def test_a_bad_form_is_refused_and_keeps_what_was_typed(demo, tmp_path, data, message):
    app, client = make_client(demo, tmp_path)
    r = client.post("/settings/calling", data={"csrf_token": token(client), "call_link": "", **data})
    assert r.status_code == 400 and message in unescape(r.text)
    c = load_config(demo)
    assert c["my_numbers"] == [] and c["call_device"] == "device"
    if data["my_numbers"]:
        assert f'>{data["my_numbers"]}</textarea>' in r.text


def test_saving_without_a_token_is_refused(demo, tmp_path):
    app, client = make_client(demo, tmp_path)
    assert client.post("/settings/calling", data={"my_numbers": "", "call_device": "qr"}).status_code == 403


def test_removing_the_number_in_use_resets_call_from(demo, tmp_path):
    setup.save_calling(demo, "+49 30 23125 111\n+44 20 7946 0123", "device", "")
    setup.set_config_values(demo / "config.toml", {"call_from": "+442079460123"})
    assert setup.save_calling(demo, "+49 30 23125 111", "device", "", call_from="+442079460123").ok
    assert cfg(demo)["call_from"] == ""


def test_choose_changes_only_what_is_given(demo):
    setup.save_calling(demo, "+49 30 23125 111\n+44 20 7946 0123", "device", "")
    assert setup.choose_calling(demo, cfg(demo), call_from="+442079460123").ok
    assert cfg(demo)["call_from"] == "+442079460123" and cfg(demo)["call_device"] == "device"
    assert setup.choose_calling(demo, cfg(demo), call_device="qr").ok
    assert cfg(demo)["call_device"] == "qr" and cfg(demo)["call_from"] == "+442079460123"


@pytest.mark.parametrize("kwargs", [{"call_from": "+15125550100"}, {"call_device": "fax"},
                                    {"call_device": "link"}])
def test_choose_refuses_what_is_not_on_offer(demo, kwargs):
    setup.save_calling(demo, "+49 30 23125 111", "device", "")
    before = (demo / "config.toml").read_text(encoding="utf-8")
    assert not setup.choose_calling(demo, cfg(demo), **kwargs).ok
    assert (demo / "config.toml").read_text(encoding="utf-8") == before


@pytest.mark.parametrize("line, word", [
    ('my_numbers = "x"', "my_numbers"), ('my_numbers = ["030 23125 222"]', "my_numbers"),
    ('call_device = "fax"', "call_device"),
    ('call_device = "link"\ncall_link = "javascript:{number}"', "call_link"),
])
def test_the_lint_names_a_bad_calling_key(demo, line, word):
    path = demo / "config.toml"          # no table headers in it, so appending is safe
    kept = [l for l in path.read_text(encoding="utf-8").splitlines()
            if not l.startswith(("my_numbers", "call_device", "call_link"))]
    path.write_text("\n".join(kept) + "\n" + line + "\n", encoding="utf-8")
    assert any(word in p for p in adjust.validate_config(demo))


def test_the_lint_is_quiet_on_a_good_folder(demo):
    setup.save_calling(demo, "+49 30 23125 111 mobile", "link", "sip:{number}")
    assert adjust.validate_config(demo) == []
