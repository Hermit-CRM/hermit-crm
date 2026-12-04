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

"""The Feedback form: the report a tester can send, and what must never be in it."""

from __future__ import annotations

import html
import re
import subprocess
import urllib.parse
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from hermitcrm import __version__, feedback
from hermitcrm.datafolder import init_folder
from hermitcrm.store import load_config
from hermitcrm.web import create_app

NOW = datetime(2026, 9, 18, 14, 32)


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    return init_folder(tmp_path / "crm")


def make_client(folder: Path, **config_overrides):
    config = load_config(folder)
    config["push_enabled"] = False
    config.update(config_overrides)
    app = create_app(folder, config)
    app.state.setup_platform = "linux"
    return app, TestClient(app, follow_redirects=False)


def token(client) -> str:
    page = client.get("/help/feedback").text
    return re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)


def send(client, **fields):
    data = {"csrf_token": token(client), "kind": "bug",
            "detail": "It broke\nI pressed the button.", "reporter": ""}
    data.update(fields)
    return client.post("/help/feedback", data=data)


# ------------------------------------------------------------- the pure parts


def test_report_is_markdown_with_front_matter_and_the_facts():
    text = feedback.report("bug", "  Sorting  looked   wrong  ", "Twice.\n",
                           reporter="Robin Vale <robin@example.org>",
                           facts=["Hermit CRM 0.3.0 on Python 3.13 (Linux)"],
                           now=NOW, version="0.3.0")
    assert text.startswith("---\nkind: feedback\nabout: bug\nversion: 0.3.0\n")
    assert "date: 2026-09-18T14:32:00" in text
    assert "# Sorting looked wrong" in text  # whitespace collapsed
    assert "Robin Vale <robin@example.org>" in text
    assert "- Hermit CRM 0.3.0 on Python 3.13 (Linux)" in text


def test_report_survives_an_unknown_kind_and_an_empty_body():
    text = feedback.report("nonsense", "", "", now=NOW)
    assert "about: idea" in text and "# (no summary)" in text
    assert "(nothing else written)" in text
    assert "## From" not in text  # no reporter, no empty section


def test_filename_is_dated_and_slugged():
    assert feedback.filename("Sorting looked wrong", now=NOW) == \
        "feedback/2026-09-18-1432-sorting-looked-wrong.md"
    assert feedback.filename("", now=NOW).endswith("-feedback.md")
    assert len(Path(feedback.filename("x " * 200, now=NOW)).stem) < 80


def test_mailto_needs_an_address():
    assert feedback.mailto("", "s", "b") == ""
    link = feedback.mailto("hermit@example.org", "It broke", "one two\nthree")
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query)
    assert urllib.parse.unquote(urllib.parse.urlsplit(link).path) == "hermit@example.org"
    assert query["subject"] == ["Hermit CRM feedback: It broke"]
    assert query["body"] == ["one two\nthree"]
    assert "+" not in link and "%20" in link  # spaces as %20: mail apps differ on "+"


def test_gmail_link_is_a_compose_link_with_the_same_fields():
    assert feedback.gmail("", "s", "b") == ""
    link = feedback.gmail("hermit@example.org", "It broke", "one two\nthree")
    parts = urllib.parse.urlsplit(link)
    assert (parts.scheme, parts.netloc, parts.path) == ("https", "mail.google.com", "/mail/")
    query = urllib.parse.parse_qs(parts.query)
    assert query["view"] == ["cm"] and query["fs"] == ["1"]
    assert query["to"] == ["hermit@example.org"]
    assert query["su"] == ["Hermit CRM feedback: It broke"]
    assert query["body"] == ["one two\nthree"]
    assert "+" not in link


def test_the_mail_body_puts_what_was_written_first_and_the_facts_after():
    body, shortened = feedback.mail_body("idea", "Sort by city, please.\nThanks.",
                                         reporter="Robin Vale <robin@example.org>",
                                         facts=["Hermit CRM 0.3.0 on Python 3.13 (Linux)"])
    assert not shortened
    assert body.startswith("Sort by city, please.\nThanks.")
    assert body.index("Robin Vale") < body.index("Hermit CRM 0.3.0")
    assert "An idea or a wish" in body
    assert "---" not in body.splitlines()[0]  # no front matter in a mail


def test_a_long_body_is_cut_in_what_was_written_and_keeps_the_facts():
    facts = [f"fact {n}: on" for n in range(12)]
    body, shortened = feedback.mail_body("bug", "word " * 2000, facts=facts, limit=1800)
    assert shortened
    assert len(body) <= 1800
    assert body.startswith("word word")
    assert all(f"fact {n}: on" in body for n in range(12))  # the facts survive the cut
    assert body.rstrip().splitlines()[-1].startswith("[Shortened")  # says so, last
    assert "word wo\n" not in body  # cut between words
    full, cut = feedback.mail_body("bug", "word " * 2000, facts=facts, limit=None)
    assert not cut and full.count("word") == 2000


def test_the_summary_is_the_first_line_cut_at_a_word():
    assert feedback.summary_from("  Sort by city\nplease  ") == "Sort by city"
    assert feedback.summary_from("\n\n  second line wins when the first is empty") == \
        "second line wins when the first is empty"
    long = "The export to CSV drops the last column when a company has no contacts at all"
    short = feedback.summary_from(long)
    assert len(short) <= feedback.SUMMARY_LIMIT + 1 and short.endswith("\u2026")
    assert long.startswith(short[:-1]) and long[len(short) - 1] == " "  # at a word
    assert feedback.summary_from("x" * 200) == "x" * feedback.SUMMARY_LIMIT + "\u2026"
    assert feedback.summary_from("") == ""


def test_idea_is_the_first_kind():
    assert feedback.KIND_VALUES[0] == "idea"
    assert dict(feedback.KINDS)["idea"] == "An idea or a wish"
    assert set(feedback.KIND_VALUES) >= {"bug", "confusing", "missing", "praise"}


def test_diagnostics_are_numbers_and_flags_only():
    lines = feedback.diagnostics("0.3.0", "3.13.1", "Linux 6.1 (x86_64)",
                                 {"companies": 12, "contacts": 31, "interactions": 88},
                                 data_format=4, features={"BCC import": "off"})
    assert lines[0] == "Hermit CRM 0.3.0 on Python 3.13.1 (Linux 6.1 (x86_64))"
    assert lines[1] == "Data folder: 12 companies, 31 contacts, 88 interactions, format 4"
    assert lines[2] == "BCC import: off"


# ------------------------------------------------------------------- the page


def test_feedback_is_a_help_topic_with_a_form(folder):
    app, client = make_client(folder)
    page = client.get("/help/feedback")
    assert page.status_code == 200
    assert '/help/feedback">Feedback' in page.text  # in the help sidebar
    assert 'action="/help/feedback"' in page.text
    assert "What would make Hermit CRM better for you?" in page.text
    assert 'name="summary"' not in page.text  # derived, no longer asked
    assert re.search(r'<textarea name="detail"[^>]*required', page.text)
    assert re.search(r'<select name="kind"(?![^>]*required)', page.text)
    assert '<option value="idea" selected>' in page.text
    assert "Nothing is sent anywhere" in page.text  # the topic prose renders too
    # The facts are shown before anything is written, not hidden behind a checkbox.
    assert "The facts that will be attached" in page.text
    assert f"Hermit CRM {__version__} on Python" in page.text


def saved_name(page) -> str:
    return re.search(r"<code>(feedback/[^<]+)</code>", page.text).group(1)


def test_saving_writes_a_file_and_commits_it(folder):
    app, client = make_client(folder)
    page = send(client, detail="Sorting looked wrong\nI pressed it twice.")
    assert page.status_code == 200
    name = saved_name(page)
    assert name.endswith("-sorting-looked-wrong.md")  # the summary is the first line
    text = (folder / name).read_text(encoding="utf-8")
    assert "# Sorting looked wrong" in text and "I pressed it twice." in text
    assert "I pressed it twice." in html.unescape(page.text)  # shown back for copying
    log = subprocess.run(["git", "log", "-1", "--format=%s"], cwd=folder,
                         capture_output=True, text=True).stdout.strip()
    assert log == "feedback: Sorting looked wrong"


def test_the_kind_is_optional(folder):
    app, client = make_client(folder)
    page = send(client, kind="")
    text = (folder / saved_name(page)).read_text(encoding="utf-8")
    assert "about: idea" in text


def test_the_report_carries_no_paths_and_no_crm_data(folder):
    """A data folder path is /Users/<their name>/...; nobody expects a bug report
    to carry their name, so the diagnostics are numbers and flags only."""
    app, client = make_client(folder)
    client.post("/companies", data={"csrf_token": token(client),
                                    "name": "Blue Heron Analytics", "stage": "prospect"})
    page = send(client, detail="Counts look off")
    text = (folder / saved_name(page)).read_text(encoding="utf-8")
    assert str(folder) not in text and "/Users/" not in text
    assert "Blue Heron" not in text
    assert "Data folder: 1 companies" in text  # the count, not the company
    copy = re.search(r'<button[^>]*data-copy-text="([^"]*)"[^>]*>Copy text<', page.text)
    mail = html.unescape(copy.group(1))  # what the person sends
    assert str(folder) not in mail and "Blue Heron" not in mail


def test_an_empty_report_is_refused(folder):
    app, client = make_client(folder)
    page = send(client, detail="   ")
    assert page.status_code == 422
    assert "an empty report cannot be acted on" in page.text
    assert not list((folder / "feedback").glob("*.md")) if (folder / "feedback").exists() else True


def links(page) -> dict:
    found = {}
    for href in re.findall(r'href="((?:mailto:|https://mail\.google\.com/)[^"]+)"', page.text):
        href = html.unescape(href)
        found["gmail" if href.startswith("https") else "mailto"] = href
    return found


def test_a_fresh_install_sends_to_the_project_address(folder):
    """Nothing configured: the default address, a mail-app link and a Gmail link."""
    app, client = make_client(folder)
    page = send(client)
    found = links(page)
    assert urllib.parse.unquote(urllib.parse.urlsplit(found["mailto"]).path) == \
        feedback.DEFAULT_ADDRESS
    gmail = urllib.parse.parse_qs(urllib.parse.urlsplit(found["gmail"]).query)
    assert gmail["to"] == [feedback.DEFAULT_ADDRESS]
    assert gmail["body"][0].startswith("It broke\nI pressed the button.")
    assert "Nothing has left your computer yet" in page.text
    assert f'data-copy-text="{feedback.DEFAULT_ADDRESS}"' in page.text  # the address
    # An outside link opens a new tab and tells the other site nothing.
    tag = re.search(r'<a [^>]*href="https://mail\.google\.com/[^>]*>', page.text).group(0)
    assert 'target="_blank"' in tag and 'rel="noopener noreferrer"' in tag
    # Copy text carries the whole report.
    copy = re.search(r'<button[^>]*data-copy-text="([^"]*)"[^>]*>Copy text<', page.text)
    assert copy and "I pressed the button." in html.unescape(copy.group(1))


def test_a_configured_address_wins_and_an_empty_one_means_copy_only(folder):
    app, client = make_client(folder, feedback_email="hermit@example.org")
    found = links(send(client))
    assert urllib.parse.unquote(urllib.parse.urlsplit(found["mailto"]).path) == \
        "hermit@example.org"

    app, client = make_client(folder, feedback_email="")
    page = send(client)
    assert links(page) == {} and "feedback_email" in page.text
    assert ">Copy text<" in page.text


def test_a_long_report_says_the_links_carry_the_first_part(folder):
    app, client = make_client(folder)
    page = send(client, detail="A long one\n" + "more words here " * 400)
    assert "Copy text carries all of it" in page.text
    found = links(page)
    body = urllib.parse.parse_qs(urllib.parse.urlsplit(found["mailto"]).query)["body"][0]
    assert len(body) <= feedback.MAILTO_LIMIT and "[Shortened" in body
    text = (folder / saved_name(page)).read_text(encoding="utf-8")
    assert text.count("more words here") == 400  # the file is always whole
    page = send(client, detail="A short one")
    assert "Copy text carries all of it" not in page.text


def test_the_form_needs_a_csrf_token(folder):
    app, client = make_client(folder)
    assert client.post("/help/feedback", data={"csrf_token": "no",
                                               "detail": "y"}).status_code == 403


def test_every_page_has_a_feedback_link_in_its_footer(folder):
    app, client = make_client(folder)
    for url in ("/help", "/companies", "/settings"):
        footer = re.search(r"<footer[^>]*>(.*?)</footer>", client.get(url).text, re.S).group(1)
        assert '<a href="/help/feedback">Feedback</a>' in footer, url


# ------------------------------------------------------------ the ask on Home

TODAY = date(2026, 12, 4)
STARTED = TODAY - timedelta(days=feedback.MIN_FOLDER_DAYS)
EMPTY = feedback.AskState()


def ask(today=TODAY, interactions=feedback.MIN_INTERACTIONS, started=STARTED,
        state=EMPTY, enabled=True, intro=False):
    return feedback.should_ask(today, interactions, started, state,
                               enabled=enabled, intro=intro)


def test_the_ask_shows_when_every_rule_holds_and_remembers_since_when():
    show, state = ask()
    assert show and state == feedback.AskState(shown_since=TODAY)
    # Shown again the next day: the first day stays.
    show, again = ask(today=TODAY + timedelta(days=1), state=state)
    assert show and again == state


@pytest.mark.parametrize("change", [
    {"enabled": False},
    {"intro": True},
    {"interactions": feedback.MIN_INTERACTIONS - 1},
    {"started": None},                               # git could not say
    {"started": TODAY - timedelta(days=feedback.MIN_FOLDER_DAYS - 1)},
    {"state": feedback.AskState(quiet_until=TODAY + timedelta(days=1))},
])
def test_the_ask_stays_hidden_when_one_rule_fails(change):
    show, state = ask(**change)
    assert not show
    assert state == change.get("state", EMPTY)  # nothing new to remember


def test_the_quiet_period_ends_on_its_date():
    show, _ = ask(state=feedback.AskState(quiet_until=TODAY))
    assert show


def test_ask_me_later_and_a_report_start_their_quiet_periods():
    assert feedback.later(TODAY) == feedback.AskState(
        quiet_until=TODAY + timedelta(days=feedback.LATER_DAYS))
    assert feedback.reported(TODAY) == feedback.AskState(
        quiet_until=TODAY + timedelta(days=feedback.AFTER_REPORT_DAYS))


def test_an_ask_ignored_for_a_week_counts_as_later():
    shown = feedback.AskState(shown_since=TODAY)
    show, state = ask(today=TODAY + timedelta(days=feedback.IGNORED_DAYS - 1), state=shown)
    assert show and state == shown
    day = TODAY + timedelta(days=feedback.IGNORED_DAYS)
    show, state = ask(today=day, state=shown)
    assert not show and state == feedback.later(day)


def test_the_state_file_round_trips_and_survives_damage(folder):
    assert feedback.load_state(folder) == EMPTY
    state = feedback.AskState(quiet_until=TODAY, shown_since=STARTED)
    feedback.save_state(folder, state)
    assert (folder / ".git" / feedback.STATE_FILE).is_file()
    assert feedback.load_state(folder) == state
    for junk in ("{not json", '["a list"]', '{"quiet_until": "soon", "shown_since": 3}', ""):
        (folder / ".git" / feedback.STATE_FILE).write_text(junk, encoding="utf-8")
        assert feedback.load_state(folder) == EMPTY
    (folder / ".git" / feedback.STATE_FILE).write_bytes(b"\xff\xfe")
    assert feedback.load_state(folder) == EMPTY
    status = subprocess.run(["git", "status", "--porcelain"], cwd=folder,
                            capture_output=True, text=True).stdout
    assert feedback.STATE_FILE not in status


CARD = "One question from the person who built Hermit CRM"


@pytest.fixture
def busy(tmp_path: Path) -> Path:
    """A folder with enough interactions (the demo data) and no Getting started."""
    return init_folder(tmp_path / "busy", demo=True)


def home_client(root: Path, today=TODAY, started=STARTED, **config):
    config.setdefault("welcome_dismissed", True)
    app = create_app(root, {**load_config(root), "push_enabled": False, **config},
                     clock=lambda: datetime.combine(today, datetime.min.time()))
    app.state.setup_platform = "linux"
    app.state.folder_started = started
    return app, TestClient(app, follow_redirects=False)


def test_home_shows_the_card_when_the_rules_hold(busy):
    app, client = home_client(busy)
    page = client.get("/").text
    assert CARD in page
    assert 'href="/help/feedback"' in page and ">Tell me<" in page
    assert 'action="/feedback/later"' in page and "Ask me later" in page
    assert feedback.load_state(busy).shown_since == TODAY
    # Only Home: never on another page.
    assert CARD not in client.get("/companies").text


def test_home_hides_the_card_for_a_young_folder_and_when_switched_off(busy):
    app, client = home_client(busy, started=TODAY)
    assert CARD not in client.get("/").text
    app, client = home_client(busy, feedback_prompt=False)
    assert CARD not in client.get("/").text
    assert feedback.load_state(busy) == EMPTY  # nothing remembered when not shown


def test_home_hides_the_card_for_an_empty_folder(folder):
    app, client = home_client(folder)
    assert CARD not in client.get("/").text


def test_ask_me_later_quiets_the_card_without_a_commit(busy):
    app, client = home_client(busy)
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=busy,
                          capture_output=True, text=True).stdout
    page = client.post("/feedback/later", data={"csrf_token": app.state.csrf_token})
    assert page.status_code == 303 and page.headers["location"].startswith("/?flash=")
    assert feedback.load_state(busy) == feedback.later(TODAY)
    assert CARD not in client.get("/").text
    assert subprocess.run(["git", "rev-parse", "HEAD"], cwd=busy,
                          capture_output=True, text=True).stdout == head
    assert client.post("/feedback/later", data={"csrf_token": "no"}).status_code == 403
    # A month later it is back.
    app, client = home_client(busy, today=TODAY + timedelta(days=feedback.LATER_DAYS))
    assert CARD in client.get("/").text


def test_a_saved_report_quiets_the_card_for_longer(busy):
    app, client = home_client(busy)
    send(client)
    assert feedback.load_state(busy) == feedback.reported(TODAY)
    assert CARD not in client.get("/").text


def test_a_damaged_state_file_never_breaks_home(busy):
    (busy / ".git" / feedback.STATE_FILE).write_text("{oops", encoding="utf-8")
    app, client = home_client(busy)
    page = client.get("/")
    assert page.status_code == 200 and CARD in page.text


def test_the_folder_start_is_the_first_commit_date(busy):
    from hermitcrm.gitops import GitOps
    started = GitOps(busy).first_commit_date()
    assert started == date.today()
    assert GitOps(busy / "nowhere").first_commit_date() is None
