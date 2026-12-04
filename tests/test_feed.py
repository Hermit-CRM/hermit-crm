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

"""feed.py: a company's interactions and to-dos as the middle column of the
company and contact pages."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta

import pytest

from hermitcrm import feed
from conftest import FIXED_NOW

TODAY = FIXED_NOW.date()


def at(days: int, hour: int = 10) -> datetime:
    return (FIXED_NOW - timedelta(days=days)).replace(hour=hour, minute=0)


@pytest.fixture
def acme(store):
    store.create_company("Acme GmbH", country="DE")
    store.create_contact("acme", "Jane", "Doe")
    store.create_contact("acme", "Max", "Roe")
    return store


def test_the_company_feed_has_everything_newest_first(acme):
    acme.create_interaction("acme", channel="note", direction="", date=at(40),
                            body="Budget freeze until Q1")
    acme.create_interaction("acme", channel="email", direction="in", contact="jane-doe",
                            date=at(2), subject="Re: proposal")
    acme.create_interaction("acme", channel="call", direction="out", contact="max-roe",
                            date=at(5))
    acme.add_task("acme", "Send the pricing page", due=TODAY + timedelta(days=3),
                  contact="jane-doe")
    acme.add_task("acme", "Send the deck", contact="jane-doe")
    acme.set_task_done("acme", 1, contact="jane-doe")       # done today
    f = feed.build(acme.get("acme"))
    assert [t.text for t in f.upcoming] == ["Send the pricing page"]
    label, entries = f.months[0]
    assert label == "September 2026"
    assert [e.kind for e in entries] == ["task", "email", "call"]
    assert entries[0].todo.text == "Send the deck"
    assert entries[0].when == datetime(2026, 9, 14)
    assert f.months[1][0] == "August 2026"
    assert [e.kind for e in f.months[1][1]] == ["note"]
    assert all(e.own for _, es in f.months for e in es)
    assert f.undated == []
    assert f.total == 5


def test_open_tasks_are_upcoming_due_first_undated_last(acme):
    acme.add_task("acme", "no date")
    acme.add_task("acme", "later", due=TODAY + timedelta(days=9))
    acme.add_task("acme", "sooner", due=TODAY + timedelta(days=1), contact="max-roe")
    acme.add_task("acme", "also no date", contact="jane-doe")
    f = feed.build(acme.get("acme"))
    assert [t.text for t in f.upcoming] == ["sooner", "later", "no date", "also no date"]
    assert f.months == [] and f.undated == []


def test_a_done_task_without_a_date_is_undated_not_lost(acme):
    acme.add_task("acme", "Old one")
    company = acme.get("acme")
    company.tasks[0] = replace(company.tasks[0], done=True, done_on=None)
    f = feed.build(company)
    assert f.months == []
    assert [(e.kind, e.when, e.todo.text) for e in f.undated] == [("task", None, "Old one")]
    assert f.counts["task"] == 1


def test_a_contacts_own_feed_is_theirs_plus_whole_company_notes(acme):
    acme.create_interaction("acme", channel="note", direction="", date=at(3), body="Company")
    acme.create_interaction("acme", channel="email", direction="out", contact="jane-doe",
                            date=at(2), subject="Hi Jane")
    acme.create_interaction("acme", channel="email", direction="out", contact="max-roe",
                            date=at(1), subject="Hi Max")
    acme.create_interaction("acme", channel="note", direction="", contact="max-roe",
                            date=at(1), body="About Max")
    acme.add_task("acme", "Jane's task", contact="jane-doe")
    acme.add_task("acme", "Max's task", contact="max-roe")
    acme.add_task("acme", "Company task")
    f = feed.build(acme.get("acme"), "jane-doe")
    entries = [e for _, es in f.months for e in es]
    assert [(e.kind, e.own) for e in entries] == [("email", True), ("note", False)]
    assert entries[0].interaction.subject == "Hi Jane"
    assert [t.text for t in f.upcoming] == ["Jane's task"]


def test_scope_all_on_a_contact_page_is_the_company_feed_with_own_marked(acme):
    acme.create_interaction("acme", channel="note", direction="", date=at(3), body="Company")
    acme.create_interaction("acme", channel="email", direction="out", contact="jane-doe",
                            date=at(2), subject="Hi Jane")
    acme.create_interaction("acme", channel="email", direction="out", contact="max-roe",
                            date=at(1), subject="Hi Max")
    acme.add_task("acme", "Jane's task", contact="jane-doe")
    acme.add_task("acme", "Max's task", contact="max-roe")
    company = acme.get("acme")
    f = feed.build(company, "jane-doe", "all")
    entries = [e for _, es in f.months for e in es]
    assert [(e.interaction.contact, e.own) for e in entries] == [
        ("max-roe", False), ("jane-doe", True), ("", False)]
    assert [t.text for t in f.upcoming] == ["Jane's task", "Max's task"]
    # Any other scope is "own".
    assert feed.build(company, "jane-doe", "bogus") == feed.build(company, "jane-doe")


def test_counts_and_kinds_follow_what_is_there(acme):
    acme.create_interaction("acme", channel="call", direction="out", contact="max-roe",
                            date=at(5))
    acme.create_interaction("acme", channel="note", direction="", date=at(4), body="n")
    acme.create_interaction("acme", channel="email", direction="in", contact="jane-doe",
                            date=at(3))
    acme.create_interaction("acme", channel="email", direction="out", contact="jane-doe",
                            date=at(2))
    acme.add_task("acme", "open one")
    acme.add_task("acme", "done one")
    acme.set_task_done("acme", 1)
    f = feed.build(acme.get("acme"))
    assert f.kinds == ["note", "email", "call", "task"]
    assert f.counts == {"note": 1, "email": 2, "call": 1, "task": 2}
    assert f.total == 6


def test_shown_falls_back_to_everything(acme):
    acme.create_interaction("acme", channel="note", direction="", date=at(4), body="n")
    f = feed.build(acme.get("acme"))
    assert feed.shown("note", f) == "note"
    assert feed.shown("fax", f) == ""
    assert feed.shown("email", f) == ""                    # a kind with nothing in it
    assert feed.shown('"><script>', f) == ""
    assert feed.shown("", f) == ""


def test_an_unknown_channel_keeps_its_name(acme):
    acme.create_interaction("acme", channel="email", direction="in", contact="jane-doe",
                            date=at(3))
    company = acme.get("acme")
    company.interactions[0].channel = "fax"                # hand-edited data
    f = feed.build(company)
    assert f.kinds == ["fax"]
    assert f.counts == {"fax": 1}
    assert f.months[0][1][0].kind == "fax"
    assert feed.label("fax") == "fax"
    assert feed.label("note") == "Notes"


def test_the_old_next_step_fields_are_one_more_task(acme):
    acme.update_company("acme", next_step="Call back", next_step_due=TODAY + timedelta(days=1))
    acme.add_task("acme", "later", due=TODAY + timedelta(days=5))
    f = feed.build(acme.get("acme"))
    assert [t.text for t in f.upcoming] == ["Call back", "later"]
    assert f.upcoming[0].is_field
    # On a contact page the company's own next step is not theirs.
    assert feed.build(acme.get("acme"), "jane-doe").upcoming == []


def test_an_undated_interaction_goes_last(acme):
    acme.create_interaction("acme", channel="email", direction="in", contact="jane-doe",
                            date=at(3))
    company = acme.get("acme")
    company.interactions[0].date = None
    f = feed.build(company)
    assert f.months == []
    assert [e.kind for e in f.undated] == ["email"]


def test_an_empty_company_gives_an_empty_feed(acme):
    f = feed.build(acme.get("acme"))
    assert f == feed.Feed(upcoming=[], months=[], undated=[], counts={}, kinds=[], total=0)
    assert feed.build(acme.get("acme"), "nobody").total == 0


def test_kinds_and_labels_are_fixed():
    assert feed.KINDS == ("note", "email", "call", "meeting", "linkedin", "whatsapp", "task")
    assert [feed.LABELS[k] for k in feed.KINDS] == [
        "Notes", "Emails", "Calls", "Meetings", "LinkedIn", "WhatsApp", "Tasks"]
