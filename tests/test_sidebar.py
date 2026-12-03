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

"""The collapsible left navigation: the Collapse button and the [ key
(static/sidebar.js), its look (static/sidebar.css) and the start state in
Settings > Appearance (config `sidebar`)."""

from __future__ import annotations

import re
import subprocess
import tomllib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from hermitcrm import setup as setup_steps
from hermitcrm.datafolder import init_folder
from hermitcrm.store import DEFAULT_CONFIG, load_config
from hermitcrm.web import create_app, sidebar_start

STATIC = Path(__file__).resolve().parent.parent / "src" / "hermitcrm" / "static"
HELP = Path(__file__).resolve().parent.parent / "src" / "hermitcrm" / "help"


@pytest.fixture
def demo(tmp_path: Path):
    folder = init_folder(tmp_path / "demo", demo=True)
    config = {**load_config(folder), "push_enabled": False, "owner_email": "me@example.com"}
    app = create_app(folder, config)
    app.state.calendar_url = lambda refresh=False: ""
    return folder, app, TestClient(app, follow_redirects=False)


def save(app, client, state: str):
    return client.post("/settings/sidebar", data={"csrf_token": app.state.csrf_token,
                                                  "sidebar": state})


def html_tag(page: str) -> str:
    return re.search(r"<html [^>]*>", page).group(0)


# ---------------------------------------------------------------- the start state


def test_the_menu_starts_expanded_by_default():
    assert DEFAULT_CONFIG["sidebar"] == "expanded"
    assert sidebar_start({}) == "expanded"


@pytest.mark.parametrize("value,start", [
    ("collapsed", "collapsed"), ("Collapsed ", "collapsed"), ("expanded", "expanded"),
    ("closed", "expanded"), ("", "expanded"), (None, "expanded"), (3, "expanded"),
])
def test_a_config_value_that_is_not_a_state_reads_as_expanded(value, start):
    assert sidebar_start({"sidebar": value}) == start


def test_every_page_says_how_the_menu_starts(demo):
    folder, app, client = demo
    for path in ("/pipeline", "/companies", "/settings", "/help/settings"):
        assert 'data-sidebar="expanded"' in html_tag(client.get(path).text), path
    assert save(app, client, "collapsed").status_code == 303
    for path in ("/pipeline", "/companies", "/settings", "/help/settings"):
        assert 'data-sidebar="collapsed"' in html_tag(client.get(path).text), path


def test_settings_saves_the_start_state_and_refuses_anything_else(demo):
    folder, app, client = demo
    page = client.get("/settings").text
    assert 'action="/settings/sidebar"' in page
    assert re.search(r'name="sidebar" value="expanded" checked', page)

    r = save(app, client, "collapsed")
    assert r.status_code == 303 and r.headers["location"].endswith("#appearance")
    assert tomllib.loads((folder / "config.toml").read_text())["sidebar"] == "collapsed"
    assert re.search(r'name="sidebar" value="collapsed" checked', client.get("/settings").text)

    bad = save(app, client, "sideways")
    assert bad.status_code == 400
    assert "The menu starts expanded or collapsed." in bad.text
    assert tomllib.loads((folder / "config.toml").read_text())["sidebar"] == "collapsed"


def test_saving_needs_the_csrf_token(demo):
    folder, app, client = demo
    r = client.post("/settings/sidebar", data={"csrf_token": "wrong", "sidebar": "collapsed"})
    assert r.status_code in (400, 403)
    assert "sidebar" not in tomllib.loads((folder / "config.toml").read_text())


def test_the_save_is_one_commit_that_names_the_change(demo):
    folder, app, client = demo
    save(app, client, "collapsed")
    subject = subprocess.run(["git", "log", "-1", "--format=%s"], cwd=folder,
                             capture_output=True, text=True, check=True).stdout.strip()
    assert subject.startswith("settings: ") and "sidebar" in subject and "collapsed" in subject


def test_save_sidebar_writes_only_its_own_key(tmp_path):
    (tmp_path / "config.toml").write_text('theme = "dark"\n')
    result = setup_steps.save_sidebar(tmp_path, " COLLAPSED ")
    assert result.ok and result.values == {"sidebar": "collapsed"}
    assert tomllib.loads((tmp_path / "config.toml").read_text()) == {
        "theme": "dark", "sidebar": "collapsed"}


def test_a_new_data_folder_explains_the_key(tmp_path):
    folder = init_folder(tmp_path / "fresh")
    text = (folder / "config.toml").read_text()
    assert "sidebar" in text and "--sidebar-start" in text


# ---------------------------------------------------------------- the page


def test_the_button_is_in_the_menu_hidden_until_the_script_shows_it(demo):
    folder, app, client = demo
    page = client.get("/companies").text
    nav = re.search(r'<nav class="sidebar" id="main-nav".*?</nav>', page, re.S).group(0)
    button = re.search(r"<button[^>]*data-sidebar-toggle[^>]*>", nav).group(0)
    assert 'aria-controls="main-nav"' in button
    assert 'aria-expanded="true"' in button
    assert "hidden" in button
    assert 'type="button"' in button
    assert "/static/sidebar.js" in page and "/static/sidebar.css" in page


def test_the_start_state_is_set_before_the_page_draws_and_after_theme_css(demo):
    """The inline script reads --sidebar-start, so it has to come after theme.css;
    it must be in <head>, or a collapsed menu flashes open first."""
    folder, app, client = demo
    (folder / "theme.css").write_text(":root { --sidebar-start: collapsed; }\n")
    page = client.get("/companies").text
    head = page.split("</head>", 1)[0]
    assert '<link rel="stylesheet" href="/theme.css">' in head
    script = head.index('getPropertyValue("--sidebar-start")')
    assert head.index("/theme.css") < script
    assert head.index("/static/sidebar.css") < head.index("/theme.css")
    assert 'localStorage.getItem("hermit-sidebar")' in head


def test_the_script_and_the_head_agree_on_the_storage_key():
    js = (STATIC / "sidebar.js").read_text()
    assert 'var KEY = "hermit-sidebar"' in js
    assert "data-sidebar-toggle" in js and 'getElementById("main-nav")' in js


def test_the_phone_layout_is_left_alone():
    """Below 760 px the menu is one swipeable row (style.css); the collapsed look
    is only for wider screens and the button is hidden on a phone."""
    css = (STATIC / "sidebar.css").read_text()
    rules = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    collapsed_rules = [m.start() for m in re.finditer(r'html\[data-sidebar="collapsed"\] (body|nav\.sidebar)[ {:]', rules)]
    wide = rules.index("@media (min-width: 761px)")
    assert collapsed_rules and all(pos > wide for pos in collapsed_rules
                                   if "chevron" not in rules[pos:pos + 80])
    assert re.search(r"@media \(max-width: 760px\) \{\s*nav\.sidebar \.sidebar-toggle \{ display: none; \}", rules)


def test_the_key_is_listed_in_the_palette_and_in_help():
    assert '["[", "Collapse or expand the menu", ""]' in (STATIC / "palette.js").read_text()
    assert "| [ | Collapse or expand the menu on the left |" in (HELP / "search.md").read_text()
    settings = (HELP / "settings.md").read_text()
    assert 'sidebar = "expanded"' in settings and "--sidebar-start: collapsed" in settings

