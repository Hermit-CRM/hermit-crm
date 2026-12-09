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

"""The Sequences help topic (phase 6): its own page, the sentences the spec asks
for, the consent note in both disclaimers, and the old anchors on Sending that
outside links may still use."""

from __future__ import annotations

import html
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from hermitcrm import help as helpdocs
from hermitcrm.datafolder import init_folder
from hermitcrm.store import load_config
from hermitcrm.web import create_app

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "hermitcrm"

# Spec 6.1: texts are approved up front and steps are skipped at run time.
STANDS_ALONE = ("No text may lean on another step having happened: a contact may skip a "
                "call or never see an email, so each text stands on its own.")
# Spec 6.13: help and the disclaimer say who sends and that consent may be needed.
CONSENT = ("Cold email needs the recipient's consent in some countries (Germany, for "
           "example); you are the sender and the controller, and you decide whom to "
           "write to.")
AGENTS = "approving and reapproving are the person's; see the agent rules"


def plain(page: str) -> str:
    """The text of a page or a Markdown source as one line, tags and entities gone."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", page)).split())


@pytest.fixture
def client(tmp_path: Path):
    folder = init_folder(tmp_path / "demo", demo=True)
    config = {**load_config(folder), "push_enabled": False, "owner_email": "me@example.com"}
    app = create_app(folder, config)
    app.state.calendar_url = lambda refresh=False: ""
    return TestClient(app, follow_redirects=False)


def test_the_sequences_topic_renders(client):
    assert helpdocs.topics().index("sequences") == helpdocs.topics().index("sending") + 1
    r = client.get("/help/sequences")
    assert r.status_code == 200 and "<h1>Sequences</h1>" in r.text
    text = plain(r.text)
    for sentence in (STANDS_ALONE, CONSENT, AGENTS):
        assert sentence in text, sentence
    # The mailboxes stay on Sending; the page points there.
    assert 'href="/help/sending#several-mailboxes"' in r.text
    # `hermitcrm help sequences` prints the same source.
    source = plain(helpdocs.read("sequences"))
    assert STANDS_ALONE in source and CONSENT in source and AGENTS in source


def test_the_disclaimer_says_cold_email_needs_consent(client):
    for path in (ROOT / "DISCLAIMER.md", SRC / "help" / "disclaimer.md"):
        doc = path.read_text(encoding="utf-8")
        assert "\n## Sending email\n" in doc, path
        section = plain(doc.split("\n## Sending email\n", 1)[1].split("\n## ", 1)[0])
        assert "consent in some countries (Germany, for example)" in section, path
        assert "you are the sender and the controller" in section, path
        assert "you decide whom to write to" in section, path
    r = client.get("/help/disclaimer")
    assert r.status_code == 200 and 'id="sending-email"' in r.text
    assert "consent in some countries (Germany, for example)" in plain(r.text)


def test_the_built_in_sequences_carry_the_consent_note(client):
    """The maintainer's choice of 7 Dec 2026: keep the German cold emails and
    say, next to the built-in sequences, that consent may be needed and which
    setting keeps a country out of email."""
    library = plain(helpdocs.read("sequences")).split("## The Library and sequences.toml", 1)[1]
    library = library.split(" ## ", 1)[0]
    assert "Hermit CRM comes with three sequences" in library
    assert "cold email needs the recipient's consent in some countries (Germany, for example)" in library
    assert "send_email_block_countries" in library
    r = client.get("/sequences?tab=library")
    assert r.status_code == 200
    page = plain(r.text)
    assert ("Cold email needs the recipient's consent in some countries, Germany for "
            "example: you decide whom to write to, and Hermit does not check the law.") in page
    assert "send_email_block_countries keeps a country out of email" in page
    assert 'href="/help/sequences#cold-email-and-consent"' in r.text


def test_old_anchors_still_land():
    page = helpdocs.render(helpdocs.read("sending"))
    for anchor in ("sequences", "sequence-steps-that-are-yours", "several-mailboxes"):
        assert f'id="{anchor}"' in page, anchor
    # The two sequence sections on Sending are pointers now; the content moved.
    for anchor in ("sequences", "sequence-steps-that-are-yours"):
        section = page.split(f'id="{anchor}"', 1)[1].split("<h2", 1)[0]
        assert 'href="/help/sequences' in section, anchor
        assert len(plain(section)) < 600, anchor
    # No link in the app points at a heading that is not there.
    files = [*(SRC / "templates").rglob("*.html"), *(SRC / "help").glob("*.md"),
             *SRC.rglob("*.py")]
    rendered: dict[str, str] = {}
    for path in files:
        for topic, anchor in re.findall(r"/help/([a-z-]+)#([a-z0-9-]+)",
                                        path.read_text(encoding="utf-8")):
            if topic not in rendered:
                source = helpdocs.read(topic)
                assert source is not None, f"{path.name}: unknown topic {topic}"
                rendered[topic] = helpdocs.render(source)
            assert f'id="{anchor}"' in rendered[topic], f"{path.name}: /help/{topic}#{anchor}"
    # The sequence pages now link the new topic, not Sending.
    for name in ("sequences.html", "sequences_enrol.html", "sequence_edit.html"):
        tpl = (SRC / "templates" / name).read_text(encoding="utf-8")
        assert "/help/sending#sequence" not in tpl, name
        assert "/help/sequences" in tpl, name
    index = helpdocs.read("index")
    assert "/help/sending#sequence" not in index


@pytest.mark.parametrize("path", ["/sequences", "/sequences?tab=library",
                                  "/sequences/library/new", "/sequences/enrol",
                                  "/sequences/2026-12-01T0900-trial-acme-jane-doe"])
def test_topic_for_the_sequence_pages(path):
    assert helpdocs.topic_for(path) == "sequences"


def test_help_link_on_the_sequences_page_opens_the_topic(client):
    r = client.get("/sequences")
    assert r.status_code == 200
    nav = r.text.split("</nav>")[0]
    assert 'href="/help/sequences"' in nav
    library = client.get("/sequences?tab=library").text
    assert 'href="/help/sequences' in library.split("</nav>", 1)[1]
