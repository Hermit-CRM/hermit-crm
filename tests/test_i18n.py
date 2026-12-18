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

"""The translation layer: which language a request is in (config `language`,
`Accept-Language`, English as the fallback), the gettext lookups, and the
catalog the app reads (i18n.py, docs/i18n.md)."""

from __future__ import annotations

import re
import struct
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from jinja2 import Environment

from hermitcrm import i18n
from hermitcrm import setup as setup_steps
from hermitcrm.datafolder import init_folder
from hermitcrm.store import DEFAULT_CONFIG, load_config
from hermitcrm.web import create_app

LOCALES = Path(__file__).resolve().parent.parent / "src" / "hermitcrm" / "locales"


def write_mo(localedir: Path, language: str, messages: dict) -> Path:
    """Write a small GNU gettext `messages.mo` for one language.

    Built with the standard library rather than Babel: Babel is a development
    tool for extracting and compiling (on the machine that runs `pybabel`), not
    something the test suite should need. A key is an English msgid, or a
    `(singular, plural)` pair; its value is the translation, or a tuple of
    plural forms (stored the way gettext reads them: NUL separated).
    """
    header = ("Content-Type: text/plain; charset=UTF-8\n"
              "Plural-Forms: nplurals=2; plural=(n != 1);\n")
    pairs = [(b"", header.encode("utf-8"))]
    for msgid, msgstr in messages.items():
        if isinstance(msgid, tuple):
            original, translated = "\x00".join(msgid), "\x00".join(msgstr)
        else:
            original, translated = msgid, msgstr
        pairs.append((original.encode("utf-8"), translated.encode("utf-8")))
    pairs.sort()
    ids = b"".join(msgid for msgid, _ in pairs)
    strings = b"".join(msgstr for _, msgstr in pairs)
    start = 28 + 16 * len(pairs)
    out = bytearray(struct.pack("<7I", 0x950412DE, 0, len(pairs), 28,
                                28 + 8 * len(pairs), 0, 0))
    offset = 0
    for msgid, _ in pairs:
        out += struct.pack("<2I", len(msgid), start + offset)
        offset += len(msgid)
    offset = 0
    for _, msgstr in pairs:
        out += struct.pack("<2I", len(msgstr), start + len(ids) + offset)
        offset += len(msgstr)
    out += ids + strings + b"\x00"          # a trailing byte: gettext's reader wants room
    folder = localedir / language / "LC_MESSAGES"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "messages.mo"
    path.write_bytes(bytes(out))
    return path


@pytest.fixture
def german(tmp_path: Path, monkeypatch):
    """A locales folder holding English and German, as if the de catalog shipped."""
    folder = tmp_path / "locales"
    write_mo(folder, "de", {"Save": "Speichern",
                            "Settings": "Einstellungen",
                            ("One draft", "%(count)s drafts"):
                                ("Ein Entwurf", "%(count)s Entwürfe")})
    monkeypatch.setattr(i18n, "LOCALES", folder)
    return folder


def html_tag(page: str) -> str:
    return re.search(r"<html [^>]*>", page).group(0)


def demo(tmp_path: Path, language: str = "auto"):
    folder = init_folder(tmp_path / "demo", demo=True)
    config = {**load_config(folder), "push_enabled": False,
              "owner_email": "me@example.com", "language": language}
    app = create_app(folder, config)
    app.state.calendar_url = lambda refresh=False: ""
    return folder, app, TestClient(app, follow_redirects=False)


# --------------------------------------------------------------- which language


def test_english_without_any_header_or_catalog():
    assert i18n.from_header(None) == "en"
    assert i18n.from_header("") == "en"
    assert i18n.available() == ["en"]


def test_a_catalog_makes_a_language_available(german):
    assert i18n.available() == ["en", "de"]
    assert i18n.choices() == [("auto", "Automatic (your browser)"),
                              ("en", "English"), ("de", "Deutsch")]


def test_the_header_picks_the_highest_quality(german):
    assert i18n.from_header("de-DE,de;q=0.9,en;q=0.8") == "de"
    assert i18n.from_header("en;q=0.5, de;q=0.9") == "de"
    assert i18n.from_header("fr;q=0.9, de;q=0.4") == "de"


def test_a_tie_keeps_the_order_the_browser_sent(german):
    assert i18n.from_header("de;q=0.7, en;q=0.7") == "de"
    assert i18n.from_header("en;q=0.7, de;q=0.7") == "en"


def test_a_regional_tag_counts_as_its_language(german):
    assert i18n.from_header("de-AT") == "de"
    assert i18n.from_header("de-CH, de;q=0.9") == "de"


def test_nothing_usable_falls_back_to_english(german):
    assert i18n.from_header("*") == "en"
    assert i18n.from_header("fr, nl") == "en"
    assert i18n.from_header("de;q=bogus") == "en"
    assert i18n.from_header("de;q=0") == "en"


def test_the_setting_beats_the_header(german):
    assert i18n.resolve("de", "en-US,en;q=0.9") == "de"
    assert i18n.resolve("en", "de-DE,de;q=0.9") == "en"


def test_automatic_uses_the_header(german):
    assert i18n.resolve("auto", "de-DE") == "de"
    assert i18n.resolve("", "de-DE") == "de"
    assert i18n.resolve(None, None) == "en"


def test_a_setting_without_a_catalog_uses_the_header(german):
    assert i18n.resolve("fr", "de-DE") == "de"
    assert i18n.resolve("fr", None) == "en"


def test_normalise_setting(german):
    assert i18n.normalise_setting("DE") == "de"
    assert i18n.normalise_setting("auto") == "auto"
    assert i18n.normalise_setting("xx") == "auto"
    assert i18n.normalise_setting(None) == "auto"


def test_default_config_has_automatic_language():
    assert DEFAULT_CONFIG["language"] == "auto"


# ------------------------------------------------------------------ the lookups


def test_gettext_reads_the_current_language(german):
    assert i18n.gettext("Save") == "Save"            # English is the source
    token = i18n.set_language("de")
    try:
        assert i18n.gettext("Save") == "Speichern"
        assert i18n.gettext("Nothing like this") == "Nothing like this"
        assert i18n.ngettext("One draft", "%(count)s drafts", 1) == "Ein Entwurf"
        assert i18n.ngettext("One draft", "%(count)s drafts", 3) == "%(count)s Entwürfe"
    finally:
        i18n.reset_language(token)
    assert i18n.current() == "en"


def test_jinja_trans_blocks_follow_the_language(german):
    env = Environment(extensions=["jinja2.ext.i18n"])
    i18n.install_jinja(env)
    page = env.from_string('{% trans %}Save{% endtrans %} | {{ _("Settings") }} | '
                           '{% trans count=n %}One draft{% pluralize %}{{ count }} drafts{% endtrans %}')
    assert page.render(n=1) == "Save | Settings | One draft"
    token = i18n.set_language("de")
    try:
        assert page.render(n=2) == "Speichern | Einstellungen | 2 Entwürfe"
    finally:
        i18n.reset_language(token)


# ------------------------------------------------------------------ in the app


def test_the_page_says_english_by_default(tmp_path):
    folder, app, client = demo(tmp_path)
    page = client.get("/settings")
    assert page.status_code == 200
    assert 'lang="en"' in html_tag(page.text)


def test_a_german_browser_gets_a_german_page(german, tmp_path):
    folder, app, client = demo(tmp_path)
    page = client.get("/settings", headers={"Accept-Language": "de-DE,de;q=0.9"})
    assert page.status_code == 200
    assert 'lang="de"' in html_tag(page.text)


def test_the_setting_overrides_the_browser(german, tmp_path):
    folder, app, client = demo(tmp_path, language="de")
    page = client.get("/settings", headers={"Accept-Language": "en-US,en;q=0.9"})
    assert 'lang="de"' in html_tag(page.text)


def test_settings_offers_the_language_row(german, tmp_path):
    folder, app, client = demo(tmp_path)
    page = client.get("/settings")
    assert page.status_code == 200
    assert 'action="/settings/language"' in page.text
    assert 'value="de"' in page.text and "Deutsch" in page.text


def test_a_hand_edited_setting_is_shown_normalised(german, tmp_path):
    """`language = "DE"` typed into config.toml by hand counts as `de`, and the
    German radio is the one that shows as checked."""
    folder, app, client = demo(tmp_path, language="DE")
    page = client.get("/settings", headers={"Accept-Language": "en"})
    assert 'lang="de"' in html_tag(page.text)
    assert 'value="de" checked' in page.text


def test_saving_the_language_writes_the_config(german, tmp_path):
    folder, app, client = demo(tmp_path)
    saved = client.post("/settings/language", data={"csrf_token": app.state.csrf_token,
                                                    "language": "de"})
    assert saved.status_code == 303
    assert load_config(folder)["language"] == "de"
    assert 'lang="de"' in html_tag(client.get("/settings", headers={"Accept-Language": "en"}).text)
    back = client.post("/settings/language", data={"csrf_token": app.state.csrf_token,
                                                   "language": "auto"})
    assert back.status_code == 303
    assert load_config(folder)["language"] == "auto"


def test_a_language_without_a_catalog_is_refused(tmp_path):
    folder, app, client = demo(tmp_path)
    refused = client.post("/settings/language", data={"csrf_token": app.state.csrf_token,
                                                      "language": "de"})
    assert refused.status_code == 400
    assert load_config(folder)["language"] == "auto"
    assert setup_steps.save_language(folder, "de").ok is False
    assert setup_steps.save_language(folder, "auto").ok is True


# ------------------------------------------------------------------ the catalogs


def test_every_po_has_a_compiled_mo():
    """A catalog that was edited without `pybabel compile` is a catalog that
    never reaches the page (docs/i18n.md)."""
    if not LOCALES.is_dir():
        pytest.skip("no catalogs yet")
    for po in sorted(LOCALES.glob("*/LC_MESSAGES/*.po")):
        mo = po.with_suffix(".mo")
        assert mo.is_file(), f"{po} has no compiled {mo.name}"
        assert mo.stat().st_mtime >= po.stat().st_mtime, \
            f"{mo} is older than {po}: run `uv run pybabel compile -d src/hermitcrm/locales`"
