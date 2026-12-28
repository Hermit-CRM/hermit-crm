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

"""hermitcrm/help: the Markdown pages, the converter, the topic mapping, the /help
routes and `hermitcrm help`."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from hermitcrm import cli
from hermitcrm import help as helpdocs
from hermitcrm import i18n
from hermitcrm.datafolder import AGENT_RULES, init_folder
from hermitcrm.store import load_config
from hermitcrm.web import create_app


# ------------------------------------------------------------------ the pages


def test_the_cli_page_lists_every_outreach_draft_type():
    from hermitcrm import outreach
    text = helpdocs.read("cli")
    entry = text[text.index("hermitcrm outreach preview"):text.index("hermitcrm outreach build")]
    assert "--kind" in entry
    for kind in outreach.KINDS:
        assert kind in entry, kind


def test_every_topic_has_a_page_with_summary_and_related_line():
    for topic in helpdocs.topics():
        text = helpdocs.read(topic)
        assert text, topic
        assert text.startswith("# "), topic
        assert helpdocs.summary_of(text), f"{topic} has no one-line summary"
        assert re.search(r"^Related: .*\]\(/help/[a-z-]+\)", text, re.M), f"{topic}: no Related line"
        for link in re.findall(r"\]\(/help/([a-z-]+)\)", text):
            assert link in helpdocs.topics(), f"{topic} links to unknown topic {link}"


def test_folder_and_topic_list_agree_and_index_links_every_topic():
    on_disk = sorted(p.stem for p in helpdocs.HERE.glob("*.md"))
    assert on_disk == sorted(helpdocs.topics())
    index = helpdocs.read("index")
    for topic in helpdocs.topics():
        if topic != "index":
            assert f"(/help/{topic})" in index, topic
    assert helpdocs.read("nope") is None and helpdocs.read("../store") is None


def test_agent_rules_point_at_help():
    assert "`hermitcrm help <topic>` (topics: `hermitcrm help`)" in AGENT_RULES


# --------------------------------------------------------------- the converter


def test_render_blocks_and_inline():
    md = ("# Title\n\nA para with `code`, **bold** and a [link](/help/cli) "
          "plus <b>tags</b>.\ncontinued line\n\n## Sub\n\n- one\n- two\n  more\n\n"
          "1. first\n2. second\n\n```\nx = \"<y>\"\n```\n\n| a | b |\n|---|---|\n| 1 | `2` |\n")
    html = helpdocs.render(md)
    assert "<h1>Title</h1>" in html and '<h2 id="sub">Sub</h2>' in html
    assert ("<p>A para with <code>code</code>, <strong>bold</strong> and a "
            '<a href="/help/cli">link</a> plus &lt;b&gt;tags&lt;/b&gt;. continued line</p>') in html
    assert "<ul><li>one</li><li>two more</li></ul>" in html
    assert "<ol><li>first</li><li>second</li></ol>" in html
    assert "<pre><code>x = &quot;&lt;y&gt;&quot;</code></pre>" in html
    assert "<table><thead><tr><th>a</th><th>b</th></tr></thead>" in html
    assert "<tr><td>1</td><td><code>2</code></td></tr>" in html


def test_render_opens_links_out_of_the_app_in_a_new_tab():
    html = helpdocs.render("[in](/help/cli) and [out](https://ko-fi.com/gijsbos)")
    assert '<a href="/help/cli">in</a>' in html
    assert '<a href="https://ko-fi.com/gijsbos" target="_blank" rel="noopener">out</a>' in html


def test_render_turns_autolinks_into_links_without_the_brackets():
    html = helpdocs.render("Make one (<https://example.com/app?a=1&b=2>).")
    assert ('(<a href="https://example.com/app?a=1&amp;b=2" target="_blank" '
            'rel="noopener">https://example.com/app?a=1&amp;b=2</a>).') in html
    assert "&lt;" not in html
    # Only http(s); anything else stays escaped text, and code spans stay literal.
    assert "&lt;javascript:alert(1)&gt;" in helpdocs.render("<javascript:alert(1)>")
    assert "<code>&lt;https://example.com&gt;</code>" in helpdocs.render("`<https://example.com>`")


def test_sending_page_links_the_app_password_address():
    html = helpdocs.render(helpdocs.read("sending") or "")
    assert '<a href="https://myaccount.google.com/apppasswords"' in html
    assert "&lt;https://" not in html


def test_render_escapes_and_refuses_unsafe_links():
    html = helpdocs.render("[x](javascript:alert(1)) and `**not bold**` <script>")
    assert "javascript:" not in html or 'href="javascript' not in html
    assert "<code>**not bold**</code>" in html
    assert "&lt;script&gt;" in html and "<script>" not in html
    assert helpdocs.title_of("intro\n# The title\n") == "The title"
    assert helpdocs.summary_of("# T\n\nFirst line.\nSecond.\n") == "First line."


# ------------------------------------------------------------- topic mapping


@pytest.mark.parametrize("path,topic", [
    ("/", "index"), ("/pipeline", "pipeline"), ("/today", "pipeline"),
    ("/calendar", "calendar"), ("/calendar?month=2026-09", "calendar"),
    ("/companies", "companies"), ("/companies/new", "companies"),
    ("/companies/acme", "companies"), ("/companies/acme/", "companies"),
    ("/companies/acme/contacts/new", "contacts"),
    ("/companies/acme/contacts/jane-doe", "contacts"),
    ("/contacts", "contacts"),
    ("/companies/acme/interactions/new", "interactions"),
    ("/companies/acme/interactions/2026-09-14T1030-call-out-company/edit", "interactions"),
    ("/messages", "messages"), ("/reports", "reports"),
    ("/settings", "settings"), ("/setup", "settings"), ("/inbox", "settings"),
    ("/import", "import"), ("/import/preview", "import"),
    ("/extension", "extension"), ("/extension/new", "extension"),
    ("/capture", "extension"), ("/capture/new", "extension"),  # the old path
    ("/companies/acme/enrich", "enrich"), ("/companies/acme/enrich/apply", "enrich"),
    ("/companies/acme/fetch", "enrich"),
    ("/companies/acme/contacts/jane-doe/enrich", "enrich"),
    ("/companies/acme/merge", "merge"), ("/companies/acme/contacts/jane-doe/merge", "merge"),
    ("/help", "index"), ("/help/cli", "index"), ("/health", "index"),
])
def test_topic_for(path, topic):
    assert helpdocs.topic_for(path) == topic


# ------------------------------------------------------------------ the routes


@pytest.fixture
def client(tmp_path: Path):
    folder = init_folder(tmp_path / "demo", demo=True)
    config = {**load_config(folder), "push_enabled": False, "owner_email": "me@example.com"}
    app = create_app(folder, config)
    app.state.calendar_url = lambda refresh=False: ""
    return TestClient(app, follow_redirects=False)


def test_help_routes(client):
    r = client.get("/help")
    assert r.status_code == 200 and "<h1>Hermit CRM help</h1>" in r.text
    assert 'href="/help/pipeline"' in r.text
    r = client.get("/help/data-format")
    assert r.status_code == 200 and "<h1>Data format</h1>" in r.text
    assert "<table>" in r.text and "<td>stage_history</td>" in r.text
    assert 'class="current"><a href="/help/data-format">' in r.text
    assert "hermitcrm help data-format" in r.text
    r = client.get("/help/extension")
    assert r.status_code == 200 and "<h1>Extension</h1>" in r.text
    assert client.get("/help/nope").status_code == 404
    assert client.get("/help/..%2Fstore").status_code == 404


def test_every_page_links_to_its_help_topic(client):
    slug = next(iter(client.app.state.store.companies))
    for path, topic in [("/pipeline", "pipeline"), ("/calendar", "calendar"),
                        ("/companies", "companies"), (f"/companies/{slug}", "companies"),
                        ("/contacts", "contacts"), ("/messages", "messages"),
                        ("/reports", "reports"), ("/settings", "settings"),
                        ("/import", "import"), ("/extension", "extension"),
                        (f"/companies/{slug}/interactions/new", "interactions")]:
        nav = client.get(path).text.split("</nav>")[0]
        assert f'href="/help/{topic}"' in nav, path


# --------------------------------------------------------------------- CLI


def test_cli_help_prints_index_topic_and_errors(capsys):
    assert cli.main(["help"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("# Hermit CRM help") and "Topics: index, pipeline," in out
    assert cli.main(["help", "cli"]) == 0
    out = capsys.readouterr().out
    assert out == helpdocs.read("cli")
    assert cli.main(["help", "nope"]) == 2
    err = capsys.readouterr().err
    assert "unknown help topic 'nope'" in err and "settings" in err


def test_cli_help_needs_no_data_folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("HERMITCRM_DATA", raising=False)
    assert cli.main(["help", "ai-agents"]) == 0


def test_sub_headings_get_ids_that_pages_can_link_to():
    html = helpdocs.render("# T\n\n## AI: Enrich and `Ask`\n\n## Notes\n\n### Notes\n")
    assert '<h2 id="ai-enrich-and-ask">AI: Enrich and <code>Ask</code></h2>' in html
    assert '<h2 id="notes">' in html and '<h3 id="notes-">' in html   # never twice
    settings = helpdocs.render(helpdocs.read("settings"))
    for anchor in ("bcc-capture", "calendar", "backup", "fields", "outcomes",
                   "ai-enrich-and-ask-the-hermit", "schedule", "access"):
        assert f'id="{anchor}"' in settings, anchor


def test_stacked_help_layout_keeps_wide_content_inside_the_column():
    """Under 800px the topic list and the article stack. With the desktop
    `align-items: flex-start` the article sized to its widest table or code
    block and pushed every help page past a phone's width."""
    css = (Path(helpdocs.HERE).parent / "static" / "style.css").read_text(encoding="utf-8")
    stacked = re.search(r"@media \(max-width: 800px\) \{(.*?)\n\}", css, re.S)
    assert stacked and ".helpdoc-layout" in stacked.group(1)
    rules = stacked.group(1)
    assert re.search(r"\.helpdoc-layout \{[^}]*flex-direction: column;[^}]*align-items: stretch", rules)
    assert re.search(r"\.helpdoc table \{[^}]*overflow-x: auto", rules)


def test_every_make_it_yours_recipe_is_titled_alike():
    """The topic list in the Help sidebar reads as one family."""
    for topic in helpdocs.topics():
        if topic.startswith("adjust"):
            assert helpdocs.title_of(helpdocs.read(topic)).startswith("Make it yours"), topic


def test_the_changelog_is_a_help_page_for_this_version(client):
    """The one changelog: Help > Changelog, `hermitcrm help changelog`, the
    website's /changelog/ and the GitHub release notes (release.yml takes the
    version's section) all read src/hermitcrm/help/changelog.md."""
    from hermitcrm import __version__
    text = helpdocs.read("changelog")
    headings = re.findall(r"^## (\S+) \((\d{4}-\d{2}-\d{2})\)$", text, re.M)
    assert headings[0][0] == __version__, "the newest changelog section is not this version"
    assert len({v for v, _ in headings}) == len(headings), "a version is listed twice"
    r = client.get("/help/changelog")
    assert r.status_code == 200 and "<h1>Changelog</h1>" in r.text
    assert f'id="{__version__.replace(".", "-")}-' in r.text
    workflow = (Path(__file__).resolve().parent.parent / ".github/workflows/release.yml").read_text()
    assert "src/hermitcrm/help/changelog.md" in workflow


# ---------------------------------------------------------- translated pages


def test_a_heading_can_pin_its_anchor():
    """A translated heading keeps the anchor the English one gets: templates and
    other help pages link to it (docs/i18n.md)."""
    html = helpdocs.render("## BCC-Erfassung {#bcc-capture}\n\nText.")
    assert '<h2 id="bcc-capture">BCC-Erfassung</h2>' in html


def anchors(html: str) -> list[str]:
    return re.findall(r'<h[1-6][^>]*id="([^"]+)"', html)


def test_a_translated_page_pins_the_anchors_of_the_english_one():
    for folder in sorted(i18n.LOCALES.glob("*/help")):
        for page in sorted(folder.glob("*.md")):
            english = helpdocs.HERE / page.name
            assert english.is_file(), f"{page} is not a help topic"
            assert anchors(helpdocs.render(page.read_text(encoding="utf-8"))) == anchors(
                helpdocs.render(english.read_text(encoding="utf-8"))), page


def test_a_page_without_a_translation_is_english_and_says_so(tmp_path, monkeypatch):
    from test_i18n import demo, write_mo
    folder = tmp_path / "locales"
    write_mo(folder, "de", {"Save": "Speichern"})
    monkeypatch.setattr(i18n, "LOCALES", folder)
    _, _, client = demo(tmp_path, language="de")
    page = client.get("/help/merge").text
    assert "This page is not translated yet" in page
    assert "<h1>Merge" in page


def test_a_translated_page_is_shown_instead(tmp_path, monkeypatch):
    from test_i18n import demo, write_mo
    folder = tmp_path / "locales"
    write_mo(folder, "de", {"Save": "Speichern"})
    (folder / "de" / "help").mkdir(parents=True)
    (folder / "de" / "help" / "merge.md").write_text(
        "# Zusammenführen\n\nEin Absatz.\n", encoding="utf-8")
    monkeypatch.setattr(i18n, "LOCALES", folder)
    _, _, client = demo(tmp_path, language="de")
    page = client.get("/help/merge").text
    assert "<h1>Zusammenführen</h1>" in page
    assert "This page is not translated yet" not in page
