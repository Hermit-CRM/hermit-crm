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

import ast
import json
import re
import struct
from html import unescape
from html.parser import HTMLParser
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

STATIC = Path(__file__).resolve().parent.parent / "src" / "hermitcrm" / "static"

# --------------------------------------------------------------- which language


def test_english_without_any_header_or_catalog(tmp_path, monkeypatch):
    monkeypatch.setattr(i18n, "LOCALES", tmp_path / "no-catalogs")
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


def test_a_language_without_a_catalog_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(i18n, "LOCALES", tmp_path / "no-catalogs")
    folder, app, client = demo(tmp_path)
    refused = client.post("/settings/language", data={"csrf_token": app.state.csrf_token,
                                                      "language": "de"})
    assert refused.status_code == 400
    assert load_config(folder)["language"] == "auto"
    assert setup_steps.save_language(folder, "de").ok is False
    assert setup_steps.save_language(folder, "auto").ok is True


# ------------------------------------------------------------------ the catalogs


def po_entries(path: Path) -> dict[str, str]:
    """msgid -> msgstr of a .po, a plural as gettext stores it (NUL separated)."""
    entries: dict[str, str] = {}
    for block in re.split(r"\n\s*\n", path.read_text(encoding="utf-8")):
        fields: dict[str, str] = {}
        field = ""
        for line in block.splitlines():
            if line.startswith("#"):
                continue
            keyword, _, rest = line.partition(" ")
            if not line.startswith('"'):
                field, line = keyword, rest
            fields[field] = fields.get(field, "") + ast.literal_eval(line)
        if "msgid" not in fields:
            continue
        plural = [fields[k] for k in sorted(fields) if k.startswith("msgstr[")]
        if "msgid_plural" in fields:
            entries[fields["msgid"] + "\0" + fields["msgid_plural"]] = "\0".join(plural)
        else:
            entries[fields["msgid"]] = fields["msgstr"]
    return entries


def mo_entries(path: Path) -> dict[str, str]:
    data = path.read_bytes()
    _magic, _version, count, ids, strings = struct.unpack("<5I", data[:20])

    def text(table: int, n: int) -> str:
        length, start = struct.unpack("<2I", data[table + 8 * n:table + 8 * n + 8])
        return data[start:start + length].decode("utf-8")
    return {text(ids, n): text(strings, n) for n in range(count)}


def test_every_po_has_a_compiled_mo():
    """A catalog that was edited without `pybabel compile` is a catalog that
    never reaches the page (docs/i18n.md). The contents are compared: a git
    checkout gives both files the time of the checkout, in any order."""
    if not LOCALES.is_dir():
        pytest.skip("no catalogs yet")
    for po in sorted(LOCALES.glob("*/LC_MESSAGES/*.po")):
        mo = po.with_suffix(".mo")
        assert mo.is_file(), f"{po} has no compiled {mo.name}"
        wanted = {k: v for k, v in po_entries(po).items() if k and v.strip("\0")}
        compiled = {k: v for k, v in mo_entries(mo).items() if k}
        assert compiled == wanted, \
            f"{mo} is not {po} compiled: run `uv run pybabel compile -d src/hermitcrm/locales`"


# ---------------------------------------------------- names in confirm() dialogs


def test_a_name_in_a_confirm_dialog_reads_as_typed(tmp_path):
    """`_()` escapes a variable for HTML; a dialog is not HTML."""
    _, app, _client = demo(tmp_path)
    env = app.state.templates.env if hasattr(app.state, "templates") else None
    if env is None:
        from jinja2 import Environment
        env = Environment(autoescape=True)
        i18n.install_jinja(env)
    name = """Sinéad O'Brien & "Co" </script>"""
    out = env.from_string(
        """<a onclick="return confirm({{ _('Remove %(name)s?', name=n) | plain | tojson"""
        """ | forceescape }})">""").render(n=name)
    assert "</script>" not in out and out.count('"') == 2      # still inside the attribute
    script = unescape(out[len('<a onclick="return confirm('):-len(')">')])
    assert json.loads(script) == f"Remove {name}?"


def test_every_dialog_with_a_variable_is_plain():
    """A translated text with a variable in confirm() goes through `plain`."""
    for page in sorted((STATIC.parent / "templates").glob("*.html")):
        for call in re.findall(r"confirm\(\{\{(.*?)\}\}\)", page.read_text(encoding="utf-8"), re.S):
            if re.search(r"%\(\w+\)s|_confirm|confirm_text", call):
                assert "| plain | tojson" in call, f"{page.name}: {call.strip()[:90]}"


# ------------------------------------------------------ what is saved is English


def test_saved_text_is_english_and_shown_in_the_language_of_the_page(german):
    write_mo(german, "de", {"paused by you": "von dir pausiert"})
    i18n._catalog.cache_clear()

    @i18n.english()
    def write() -> str:
        return i18n.gettext("paused by you")

    token = i18n.set_language("de")
    try:
        assert write() == "paused by you"
        assert i18n.current() == "de"                      # and back afterwards
        assert i18n.stored("paused by you") == "von dir pausiert"
        assert i18n.stored("my own <note> 100%") == "my own <note> 100%"
        assert i18n.stored("") == "" and i18n.stored(None) == ""
    finally:
        i18n.reset_language(token)
        i18n._catalog.cache_clear()


# ----------------------------------------------------------- the scripts' text


BOOKMARKLETS = {"i18n.js", "bookmarklet.js", "conversation-bookmarklet.js"}
JS_T_CALL = re.compile(r"""\bt\(\s*(['"])((?:\\.|(?!\1).)*)\1""")


JS_LITERAL = re.compile(r"""(['"])((?:\\.|(?!\1).)*)\1""")


def join_js_literals(source: str) -> str:
    """`"a " + "b"` becomes one literal, the way the browser reads it."""
    matches = list(JS_LITERAL.finditer(source))
    out, at = [], 0
    i = 0
    while i < len(matches):
        first = matches[i]
        value = ast.literal_eval(first.group(0))
        end = first.end()
        while i + 1 < len(matches) and re.fullmatch(r"\s*\+\s*", source[end:matches[i + 1].start()]):
            i += 1
            value += ast.literal_eval(matches[i].group(0))
            end = matches[i].end()
        out.append(source[at:first.start()])
        out.append(json.dumps(value))
        at = end
        i += 1
    out.append(source[at:])
    return "".join(out)


def js_t_strings() -> set[str]:
    """Every literal the static scripts pass to t()."""
    found = set()
    for path in sorted(STATIC.glob("*.js")):
        if path.name in BOOKMARKLETS:
            continue
        source = path.read_text(encoding="utf-8")
        source = re.sub(r"/\*.*?\*/", " ", source, flags=re.S)
        source = re.sub(r"(?m)//.*$", " ", source)
        for quote, text in JS_T_CALL.findall(join_js_literals(source)):
            found.add(ast.literal_eval(quote + text + quote))
    return found


def test_every_string_the_scripts_print_is_in_the_catalog():
    """static/*.js calls t("...") — the msgid has to be in i18n.JS_STRINGS, or
    the page carries no translation for it (docs/i18n.md)."""
    missing = sorted(js_t_strings() - set(i18n.JS_STRINGS))
    assert not missing, f"add to i18n.JS_STRINGS: {missing}"


def test_every_string_the_scripts_print_has_a_german_line():
    if not (LOCALES / "de" / "LC_MESSAGES" / "messages.mo").is_file():
        pytest.skip("no German catalog yet")
    catalog = i18n._catalog(str(LOCALES), "de")
    known = getattr(catalog, "_catalog", {})
    missing = sorted(s for s in i18n.JS_STRINGS if s and s not in known)
    assert not missing, f"no German entry in the catalog for: {missing}"


def test_the_page_carries_the_scripts_dictionary(tmp_path):
    _, _, client = demo(tmp_path)
    page = client.get("/settings").text
    assert '<script type="application/json" id="i18n">' in page
    assert "/static/i18n.js" in page
    match = re.search(r'<script type="application/json" id="i18n">(.*?)</script>', page, re.S)
    carried = json.loads(match.group(1))
    assert set(carried) == {s for s in i18n.JS_STRINGS if s}


# ------------------------------------------------- nothing is left out unnoticed


# Names, examples and code: the same in every language.
NOT_TRANSLATED = {
    "Ask the Hermit", "Claude Code", "Claude Desktop", "Cursor", "Feedback", "Gmail", "Hermit CRM",
    "Hermit CRM v", "HubSpot", "LinkedIn", "LinkedIn:", "Pipedrive", "Playbook",
    "fields.toml", "hermitcrm check",
}
# A sample value in a form field, not a sentence.
EXAMPLE_PLACEHOLDERS = {
    "/opt/homebrew/bin/claude", "acme.example.com", "cold@mail.example.com", "example.com",
    "example.com = https://t.example.com", "git@github.com:you/crm.git", "imap.gmail.com",
    "kim@mail.example.com", "main", "name\twebsite\thq_country\tfounder_name\tfounder_title",
    "segment", "sip:{number}", "smb, mid-market, enterprise", "stage=prospect; country=DE",
    "you+crm@gmail.com", "~/Clients", "+49 30 23125 111 mobile",
}
WORDS = re.compile(r"[A-Za-z]{3}")


class UnmarkedText(HTMLParser):
    """The words a template writes straight into the page, with their line."""

    SKIP = ("script", "style", "svg", "code", "pre")

    def __init__(self):
        super().__init__()
        self.found: list[tuple[int, str]] = []
        self.skipping = 0

    def handle_starttag(self, tag, attrs):
        self.skipping += tag in self.SKIP
        for name, value in attrs:
            if name in ("title", "placeholder", "aria-label", "alt") and WORDS.search(value or ""):
                known = EXAMPLE_PLACEHOLDERS if name == "placeholder" else NOT_TRANSLATED
                if value not in known:
                    self.found.append((self.getpos()[0], f"{name}={value}"))

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skipping:
            self.skipping -= 1

    def handle_data(self, data):
        if self.skipping:
            return
        line = self.getpos()[0]
        for piece in data.split("\x01"):          # \x01: a Jinja tag stood here
            text = " ".join(piece.split()).strip(" ·↗—…")
            # `class="num"` and `#timeline`: a macro that builds an attribute
            if WORDS.search(text) and text not in NOT_TRANSLATED \
                    and not re.match(r"""#|[\w-]+=["']""", text):
                start = len(piece) - len(piece.lstrip())
                self.found.append((line + piece[:start].count("\n"), text))
            line += piece.count("\n")


def unmarked(source: str) -> list[tuple[int, str]]:
    def blank(match):
        return "\x01" + "\n" * match.group().count("\n")
    for jinja in (r"\{#.*?#\}", r"\{%-?\s*trans\b.*?endtrans\s*-?%\}", r"\{%.*?%\}", r"\{\{.*?\}\}"):
        source = re.sub(jinja, blank, source, flags=re.S)
    # `<b{% if on %} class="x"{% endif %}>` is `<b\x01 class="x"\x01>` by now
    source = re.sub(r"<[a-zA-Z][^<>]*>", lambda m: m.group().replace("\x01", " "), source)
    parser = UnmarkedText()
    parser.feed(source)
    parser.close()
    return parser.found


def test_the_scan_sees_unmarked_text():
    assert unmarked("<p>\n{{ _('Save') }} {% trans %}Two words{% endtrans %}</p>") == []
    assert unmarked('<a{% if x %} class="on"{% endif %}>{{ name }}</a>') == []
    assert unmarked("<p>\n{{ icon('note') }}Add note</p>") == [(2, "Add note")]
    assert unmarked('<nav aria-label="Filter activity">') == [(1, "aria-label=Filter activity")]


def test_every_text_in_a_template_is_marked():
    """A catalog can be complete and a page still English: pybabel only sees what
    is marked. Words written straight into a template are not."""
    left = [f"{page.name}:{line}: {text}"
            for page in sorted((STATIC.parent / "templates").glob("*.html"))
            for line, text in unmarked(page.read_text(encoding="utf-8"))]
    assert not left, "wrap in {{ _('...') }} or {% trans %} (docs/i18n.md):\n" + "\n".join(left)


def label_tables() -> dict[str, list[str]]:
    """The tables whose English labels are looked up when the page is drawn."""
    from hermitcrm import (dateformat, feed, feedback, importer, outreach, search, seqreports,
                           today, web)
    return {
        "web.TASK_WHEN": [label for _, label, _ in web.TASK_WHEN],
        "web.EXIT_VERBS": list(web.EXIT_VERBS.values()),
        "search": [row[0] for row in (*search.PAGES, *search.COMMANDS, *search.ON_MATCH)]
                  + [label for _, label in search.GROUPS],
        "feedback.KINDS": [label for _, label in feedback.KINDS],
        "feed.LABELS": list(feed.LABELS.values()),
        "today.ORDER": [label for _, label in today.ORDER] + [today.OTHER_HEADING],
        "outreach.SKIP_REASON_WORDS": list(outreach.SKIP_REASON_WORDS),
        "seqreports.LABELS": list(seqreports.LABELS.values()),
        "importer": [*importer.COMPANY_TARGETS.values(), *importer.CONTACT_TARGETS.values(),
                     *importer.SPECIAL_TARGETS.values()],
        "dateformat": [*dateformat.MONTHS, *dateformat.MONTHS_SHORT, *dateformat.WEEKDAYS,
                       *dateformat.WEEKDAYS_SHORT],
    }


def test_every_label_in_a_table_has_a_german_line():
    """`gettext(label)` finds nothing when the table's label was never marked N_()."""
    known = po_entries(LOCALES / "de" / "LC_MESSAGES" / "messages.po")
    missing = [f"{table}: {label}" for table, labels in label_tables().items()
               for label in labels if label not in known and label != "WhatsApp"]
    assert not missing, "mark with N_() and translate:\n" + "\n".join(missing)


def test_every_skip_reason_has_its_words():
    from hermitcrm import outreach
    assert [r.replace("-", " ") for r in outreach.SKIP_REASONS] == list(outreach.SKIP_REASON_WORDS)


def test_the_company_and_contact_pages_are_german(tmp_path):
    _, app, client = demo(tmp_path, language="de")
    company = next(c for c in app.state.store.companies.values() if c.contacts)
    slug = next(iter(company.contacts))
    for url in (f"/companies/{company.slug}", f"/companies/{company.slug}/contacts/{slug}"):
        page = client.get(url).text
        for text in ("Notiz hinzufügen", "Interaktion erfassen", "Aufgabe hinzufügen", "Anstehend"):
            assert text in page, (url, text)
        for text in ("Add note", "Log interaction", "Upcoming (", "Filter activity"):
            assert text not in page, (url, text)


def test_a_german_page_keeps_the_pipeline_file_english(tmp_path):
    folder, app, client = demo(tmp_path, language="de")
    before = (folder / "PIPELINE.md").read_text(encoding="utf-8")
    slug = next(iter(app.state.store.companies))
    done = client.post(f"/companies/{slug}/tasks", data={"csrf_token": app.state.csrf_token,
                                                         "text": "Call"})
    assert done.status_code == 303
    after = (folder / "PIPELINE.md").read_text(encoding="utf-8")
    assert "last: keine" not in after and "letzter" not in after
    assert ("last: none" in after) == ("last: none" in before)


def test_search_answers_each_reader_in_their_language(tmp_path):
    """Help titles are kept in memory: per language, not in the first one asked for."""
    _, _, client = demo(tmp_path)

    def ask(language: str, q: str) -> dict:
        return client.get("/search.json", params={"q": q},
                          headers={"Accept-Language": language}).json()

    def titles(answer: dict, kind: str) -> list[str]:
        return [h["title"] for g in answer["groups"] if g["kind"] == kind for h in g["hits"]]

    assert "Kalender" in titles(ask("de", "calendar"), "help")
    assert "Calendar" in titles(ask("en", "calendar"), "help")
    assert "Einstellungen" in titles(ask("de", "einstellungen"), "pages")
    assert "Einstellungen" in titles(ask("de", "settings"), "pages")     # the English name too
    assert "Neue Firma" in [a["label"] for a in ask("de", "")["actions"]]
    assert "New company" in [a["label"] for a in ask("en", "")["actions"]]


def test_dates_are_written_in_the_language_of_the_page():
    from datetime import date

    from hermitcrm import dateformat
    day = date(2026, 10, 7)
    assert dateformat.month_year(day) == "October 2026"
    assert dateformat.month_year_short(day) == "Oct 2026"
    assert dateformat.day_month(day) == "7 Oct"
    assert dateformat.weekday_day_month(day) == "Wednesday 7 October"
    assert dateformat.weekday_short(day) == "Wed"
    token = i18n.set_language("de")
    try:
        assert dateformat.month_year(day) == "Oktober 2026"
        assert dateformat.weekday_day_month(day) == "Mittwoch, 7. Oktober"
    finally:
        i18n.reset_language(token)


# ------------------------------------------- background jobs and the walkthrough


def test_a_background_job_runs_in_the_language_of_the_page_that_started_it(tmp_path):
    """A job's thread has no request of its own: the language is copied when it
    starts, so the progress and error lines it reports are translated."""
    from hermitcrm import jobs

    runner = jobs.JobRunner(tmp_path, executor=jobs.Inline())

    def work(report):
        report(i18n.gettext("Reading what you wrote"))

    token = i18n.set_language("de")
    try:
        job = runner.start("test", "Label", work)
    finally:
        i18n.reset_language(token)
    assert job.state == "done"
    assert job.progress == "Liest deinen Text"


def test_a_job_started_outside_a_page_speaks_english(tmp_path):
    from hermitcrm import jobs

    runner = jobs.JobRunner(tmp_path, executor=jobs.Inline())
    job = runner.start("test", "Label",
                       lambda report: report(i18n.gettext("Reading what you wrote")))
    assert job.progress == "Reading what you wrote"


def test_the_walkthrough_and_the_suggestion_job_use_the_page_language(tmp_path):
    from hermitcrm import assist, welcome
    from hermitcrm.store import Store

    folder = init_folder(tmp_path / "crm")
    store = Store(folder)
    store.load()
    step = next(s for s in welcome.steps(store, {}, {}, ai_available=False) if s.key == "find")
    assert step.why.endswith("Once an AI CLI is set up under Settings.")   # English is the source
    token = i18n.set_language("de")
    try:
        step = next(s for s in welcome.steps(store, {}, {}, ai_available=True) if s.key == "find")
        assert step.why.endswith("einfachen Worten.")      # no AI note when there is a CLI
        step = next(s for s in welcome.steps(store, {}, {}, ai_available=False) if s.key == "find")
        assert step.why.endswith("Sobald unter Einstellungen eine KI-CLI eingerichtet ist.")
        assert assist._channel("call") == "Anruf"
        assert (i18n.gettext("Reading the %(channel)s with %(who)s")
                % {"channel": assist._channel("email"),
                   "who": i18n.gettext("the company as a whole")}
                == "Liest E-Mail für die Firma als Ganzes")
    finally:
        i18n.reset_language(token)
