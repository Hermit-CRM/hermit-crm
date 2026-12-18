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

"""Open tracking, phase 7 task 2: the tracking_* settings, off by default; the
Settings form with its "I understand" tick; the relay secret through secrets.py;
doctor's one line. No test reads or writes the real Keychain: the OS store is a
recording fake, and a secret is put in .secrets.toml."""

from __future__ import annotations

import html
import re
import subprocess
import tomllib

import pytest
from fastapi.testclient import TestClient

from hermitcrm import adjust, datafolder, doctor, secrets, setup, tracking
from hermitcrm.store import DEFAULT_CONFIG, load_config
from hermitcrm.web import create_app
from outreach_fakes import NOW, git
from send_fakes import make_folder

ON = {"tracking_enabled": True, "tracking_understood": True,
      "tracking_hosts": {"mail.example.com": "https://t.example.com"}}


@pytest.fixture(autouse=True)
def no_keychain(monkeypatch):
    """The real OS store is never reached: a lookup or a save is recorded and fails."""
    calls = []

    def lookup(service, account, runner=None, *a, **kw):
        calls.append(("lookup", service, account))
        return ""

    monkeypatch.setattr(secrets, "keychain_lookup", lookup)
    monkeypatch.setattr(secrets, "secret_service_lookup", lambda s, a, *x, **k:
                        calls.append(("lookup", s, a)) or "")
    return calls


# ------------------------------------------------------------------ config


def test_no_keys_is_off_with_the_european_block_list():
    t = tracking.from_config({})
    assert (t.enabled, t.understood, t.on, t.hosts, t.problems) == (False, False, False, {}, ())
    assert t.block == frozenset(tracking.DEFAULT_BLOCK)
    for code in ("DE", "AT", "CH", "NL", "FR", "SE", "DK", "NO", "GB", "IE", "IS", "LI", "PL"):
        assert code in t.block
    assert "UK" not in t.block and "US" not in t.block


@pytest.mark.parametrize("config", [
    {"tracking_enabled": False, "tracking_understood": True,
     "tracking_hosts": {"mail.example.com": "https://t.example.com"}},
    {"tracking_enabled": True, "tracking_hosts": {"mail.example.com": "https://t.example.com"}},
    {"tracking_enabled": True, "tracking_understood": True},
    {"tracking_enabled": "true", "tracking_understood": "true",
     "tracking_hosts": {"mail.example.com": "https://t.example.com"}},
], ids=["switched-off", "not-understood", "no-relay", "strings-are-not-true"])
def test_on_needs_the_switch_the_tick_and_a_relay(config):
    t = tracking.from_config(config)
    assert not t.on and t.relay_for("mail.example.com") == ""


def test_on_gives_the_relay_of_the_sending_domain_only():
    t = tracking.from_config(ON)
    assert t.on
    assert t.relay_for("MAIL.example.com") == "https://t.example.com"
    assert t.relay_for("example.org") == ""


@pytest.mark.parametrize("url, ok", [
    ("https://t.example.com", True), ("https://t.example.com/relay", True),
    ("http://localhost:8787", True), ("http://127.0.0.1:8787", True),
    ("http://t.example.com", False), ("ftp://t.example.com", False),
    ("https://t.example.com/?x=1", False), ("https://user:pw@t.example.com", False),
    ("https://", False), ("t.example.com", False),
])
def test_a_relay_is_https_and_http_only_on_localhost(url, ok):
    assert (tracking.relay_problem(url) == "") is ok


def test_a_bad_relay_is_left_out_and_named():
    t = tracking.from_config({**ON, "tracking_hosts": {
        "mail.example.com": "http://t.example.com", "not a domain": "https://t.example.org",
        "example.org": "https://t.example.org/"}})
    assert t.hosts == {"example.org": "https://t.example.org"}
    assert len(t.problems) == 2


def test_the_block_list_is_normalised_like_company_countries():
    t = tracking.from_config({"tracking_block_countries": ["uk", " de ", "USA"]})
    assert t.block == {"GB", "DE", "US"} and t.block_ok and t.problems == ()
    assert tracking.from_config({"tracking_block_countries": []}).block == frozenset()


def test_a_block_list_entry_that_is_not_a_country_is_a_problem_and_tracks_nothing():
    """`EU`, `Germany`, a number or an empty entry blocks nothing a company file can
    hold, so it would let the pixel through: it is named, and while it is there no
    mail is tracked at all (fail closed)."""
    t = tracking.from_config({**ON, "tracking_block_countries": ["DE", "EU", "Germany", 1, ""]})
    assert not t.block_ok
    assert len(t.problems) == 1
    for bad in ("'EU'", "'Germany'", "1", "''"):
        assert bad in t.problems[0]
    assert "'DE'" not in t.problems[0]
    level, text = tracking.status_line({**ON, "tracking_block_countries": ["EU"]})
    assert level == "warn" and "no mail is tracked" in text


def test_the_keys_are_hints_not_defaults_and_not_for_agents(tmp_path):
    for key in tracking.KEYS:
        assert key in adjust.HINT_KEYS
        assert key not in adjust.AGENT_CONFIG_KEYS
        assert key not in DEFAULT_CONFIG
    assert "tracking" not in datafolder.render_config()
    root = datafolder.init_folder(tmp_path / "new", now=NOW)
    assert "tracking" not in (root / "config.toml").read_text(encoding="utf-8")
    assert "tracking_secret" in secrets.NAMES


def test_check_warns_about_a_bad_tracking_value_but_does_not_block(tmp_path):
    (tmp_path / "config.toml").write_text(
        'tracking_enabled = true\ntracking_hosts = { "mail.example.com" = "http://t.example.com" }\n'
        'tracking_enable = true\n', encoding="utf-8")
    found = adjust.validate_config(tmp_path)
    assert any(p.startswith(adjust.TRACKING_PROBLEM) for p in found)
    assert any("tracking_enable:" in p and "tracking_enabled" in p for p in found)
    assert adjust.blocking(found) == []


# ------------------------------------------------------------ saving


def test_switching_on_needs_the_tick_and_writes_nothing_without_it(tmp_path):
    root, _, _ = make_folder(tmp_path)
    before = (root / "config.toml").read_bytes()
    result = setup.save_tracking(root, {"enabled": True, "understood": False,
                                        "hosts": "mail.example.com = https://t.example.com"})
    assert not result.ok and "understood" in result.errors
    assert (root / "config.toml").read_bytes() == before


def test_saving_writes_the_keys_and_the_secret_goes_to_secrets_toml(tmp_path):
    root, _, _ = make_folder(tmp_path)
    result = setup.save_tracking(root, {
        "enabled": True, "understood": True, "countries": "de, uk, us, de",
        "hosts": "mail.example.com = https://t.example.com/\n# a note\nexample.org https://t.example.org"},
        "a-fictional-relay-secret")
    assert result.ok, result.errors
    text = (root / "config.toml").read_text(encoding="utf-8")
    assert "a-fictional-relay-secret" not in text
    config = tomllib.loads(text)
    assert config["tracking_hosts"] == {"mail.example.com": "https://t.example.com",
                                        "example.org": "https://t.example.org"}
    assert config["tracking_block_countries"] == ["DE", "GB", "US"]
    assert config["tracking_enabled"] is True and config["tracking_understood"] is True
    assert secrets.get("tracking_secret", root, env={}) == "a-fictional-relay-secret"
    assert tracking.from_config(load_config(root)).on


def test_the_secret_goes_to_the_os_store_through_its_own_service(tmp_path):
    root, _, _ = make_folder(tmp_path)
    calls = []

    def runner(argv, **kw):
        calls.append((argv, kw.get("input", "")))
        return subprocess.CompletedProcess(argv, 0, "", "")

    result = setup.save_tracking(root, {"understood": True, "hosts": ""}, "a-fictional-secret",
                                 use_keychain=True, runner=runner, platform="darwin")
    assert result.ok
    [(argv, stdin)] = calls
    assert argv == ["security", "-i"] and "hermitcrm-tracking" in stdin
    assert "a-fictional-secret" not in " ".join(argv)
    assert not (root / ".secrets.toml").exists()


@pytest.mark.parametrize("form, field", [
    ({"enabled": True, "understood": True, "hosts": ""}, "hosts"),
    ({"understood": True, "hosts": "mail.example.com = http://t.example.com"}, "hosts"),
    ({"understood": True, "hosts": "nonsense = https://t.example.com"}, "hosts"),
    ({"understood": True, "countries": "Germany"}, "countries"),
    ({"understood": True, "countries": "DE, EU"}, "countries"),
    ({"understood": True, "countries": "XX"}, "countries"),
])
def test_a_bad_form_is_refused(tmp_path, form, field):
    root, _, _ = make_folder(tmp_path)
    result = setup.save_tracking(root, form)
    assert not result.ok and field in result.errors


def test_eu_in_the_form_is_refused_with_a_clear_message(tmp_path):
    root, _, _ = make_folder(tmp_path)
    before = (root / "config.toml").read_bytes()
    result = setup.save_tracking(root, {"understood": True, "countries": "de eea"})
    assert not result.ok
    assert "EEA" in result.errors["countries"] and "not a country code" in result.errors["countries"]
    assert (root / "config.toml").read_bytes() == before


def test_doctor_shows_a_bad_block_list(tmp_path):
    root, _, _ = make_folder(tmp_path, {**ON, "tracking_block_countries": ["EU"]})
    secrets.set("tracking_secret", "a-fictional-relay-secret", root)
    rows, _ = _doctor(root)
    assert rows["open tracking config"][0] == doctor.WARN
    assert "'EU'" in rows["open tracking config"][1]
    assert rows["open tracking"][0] == doctor.WARN
    assert "no mail is tracked" in rows["open tracking"][1]


def test_a_domain_key_with_a_dot_is_quoted_in_config_toml(tmp_path):
    path = tmp_path / "config.toml"
    setup.set_config_values(path, {"tracking_hosts": {"mail.example.com": "https://t.example.com"},
                                   "plain": {"id": "x"}})
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    assert data["tracking_hosts"] == {"mail.example.com": "https://t.example.com"}
    assert 'plain = {id = "x"}' in path.read_text(encoding="utf-8")


# ------------------------------------------------------------ the page


def _client(root, calls):
    app = create_app(root, {**load_config(root), "push_enabled": False}, clock=lambda: NOW)
    app.state.setup_redirected = True
    app.state.schedule_home = root.parent / "home"
    app.state.setup_platform = "darwin"

    def runner(argv, **kw):
        calls.append(list(argv))
        return subprocess.CompletedProcess(argv, 1, "", "")

    app.state.setup_runner = runner
    return TestClient(app, follow_redirects=False)


def _token(page) -> str:
    return re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)


def test_the_settings_page_shows_tracking_off_and_reads_no_secret(tmp_path, no_keychain):
    root, _, _ = make_folder(tmp_path)
    calls: list = []
    page = _client(root, calls).get("/settings")
    assert page.status_code == 200
    assert "Open tracking: off" in page.text
    assert "ePrivacy Directive, article 5(3)" in page.text and "CNIL" in page.text
    assert "By default mail is plain text only: no links, no tracking pixel." in page.text
    assert not [c for c in calls if "hermitcrm-tracking" in " ".join(c)]
    assert not [c for c in no_keychain if c[1] == tracking.KEYCHAIN_SERVICE]


def test_the_form_saves_and_never_echoes_the_secret(tmp_path):
    root, _, _ = make_folder(tmp_path)
    git(root, "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "setup")
    calls: list = []
    client = _client(root, calls)
    token = _token(client.get("/settings"))
    refused = client.post("/settings/send/tracking", data={
        "csrf_token": token, "enabled": "1", "hosts": "mail.example.com = https://t.example.com"})
    assert refused.status_code == 400 and "understand" in refused.text
    assert "tracking_enabled" not in (root / "config.toml").read_text(encoding="utf-8")
    saved = client.post("/settings/send/tracking", data={
        "csrf_token": token, "enabled": "1", "understood": "1",
        "hosts": "mail.example.com = https://t.example.com", "countries": "DE",
        "secret": "a-fictional-relay-secret"})
    assert saved.status_code == 303, saved.text
    assert saved.headers["location"].endswith("#send")      # the Sending tab
    assert tracking.from_config(load_config(root)).on
    page = client.get("/settings")
    assert "Open tracking: on" in page.text
    assert "a-fictional-relay-secret" not in page.text
    assert "stored; leave empty to keep it" in page.text


def _token_text(page: str) -> str:
    return re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)


def _shown_form(page: str) -> dict:
    """The Open tracking form's fields as the page shows them, to post back unchanged."""
    form = page.split('id="tracking-form"', 1)[1].split("</form>", 1)[0]
    hosts = re.search(r'<textarea name="hosts"[^>]*>(.*?)</textarea>', form, re.S).group(1)
    countries = re.search(r'name="countries" value="([^"]*)"', form).group(1)
    data = {"hosts": html.unescape(hosts), "countries": html.unescape(countries)}
    for name in ("understood", "enabled"):
        if re.search(rf'name="{name}" value="1" checked', form):
            data[name] = "1"
    return data


def _folder_with(tmp_path, config):
    root, _, _ = make_folder(tmp_path, config)
    secrets.set("tracking_secret", "a-fictional-relay-secret", root)
    git(root, "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "setup")
    return root


@pytest.mark.parametrize("block, bad", [
    (["Germany", "France"], ["Germany", "France"]),
    (["DE", "EU"], ["EU"]),
])
def test_a_bad_block_list_is_shown_as_written_and_saving_it_unchanged_is_refused(
        tmp_path, block, bad):
    """Showing only the valid codes would let one Save turn ["Germany", "France"]
    into [] and start tracking German and French companies. The field shows the
    entries as written, so Save is refused until they are corrected."""
    root = _folder_with(tmp_path, {**ON, "tracking_block_countries": block})
    client = _client(root, [])
    page = client.get("/settings").text
    data = _shown_form(page)
    for entry in block:
        assert entry in data["countries"]
    before = (root / "config.toml").read_bytes()
    r = client.post("/settings/send/tracking", data={"csrf_token": _token_text(page), **data})
    assert r.status_code == 400
    assert (root / "config.toml").read_bytes() == before
    error = r.text.split('id="tracking"', 1)[1].split("</details>", 1)[0]
    for entry in bad:
        assert f"&#39;{entry}&#39;" in error or f"'{entry}'" in error
    assert not tracking.from_config(load_config(root)).block_ok


def test_a_valid_block_list_round_trips(tmp_path):
    root = _folder_with(tmp_path, {**ON, "tracking_block_countries": ["uk", "DE", "US"]})
    client = _client(root, [])
    page = client.get("/settings").text
    data = _shown_form(page)
    assert data["countries"] == "DE, GB, US"
    r = client.post("/settings/send/tracking", data={"csrf_token": _token_text(page), **data})
    assert r.status_code == 303, r.text
    t = tracking.from_config(load_config(root))
    assert t.block == {"DE", "GB", "US"} and t.block_ok and t.on


# ------------------------------------------------------------ doctor


def _doctor(root):
    calls = []

    def runner(args, **kw):
        calls.append(list(args))
        return subprocess.CompletedProcess(list(args), 1 if args[:1] == ["git"] else 0, "", "")

    found = doctor.run_checks(root, platform="darwin", runner=runner, now=NOW, env={},
                              which=lambda n: "/usr/bin/" + n, home=root.parent / "home",
                              update_fetcher=lambda: "0.0.1",
                              update_cache=root.parent / "update.json")
    return {c.name: (c.status, c.detail) for c in found}, calls


def test_doctor_is_silent_without_keys_says_off_with_them_and_looks_nothing_up(
        tmp_path, no_keychain):
    root, _, _ = make_folder(tmp_path)
    rows, _ = _doctor(root)
    assert not [name for name in rows if "tracking" in name]
    setup.set_config_values(root / "config.toml", {**ON, "tracking_enabled": False})
    rows, _ = _doctor(root)
    assert rows["open tracking"] == (doctor.OK, "off")
    assert not [c for c in no_keychain if c[1] == tracking.KEYCHAIN_SERVICE]


@pytest.mark.parametrize("config, status, words", [
    ({"tracking_enabled": True}, doctor.WARN, "not ticked as understood"),
    ({"tracking_enabled": True, "tracking_understood": True}, doctor.WARN, "no relay"),
    (ON, doctor.WARN, "no relay secret"),
])
def test_doctor_names_what_keeps_it_off(tmp_path, config, status, words):
    root, _, _ = make_folder(tmp_path, config)
    rows, _ = _doctor(root)
    assert rows["open tracking"][0] == status and words in rows["open tracking"][1]


def test_doctor_lists_the_relays_when_on(tmp_path):
    root, _, _ = make_folder(tmp_path, ON)
    secrets.set("tracking_secret", "a-fictional-relay-secret", root)
    rows, _ = _doctor(root)
    assert rows["open tracking"] == (doctor.OK, "on: mail.example.com via https://t.example.com")
