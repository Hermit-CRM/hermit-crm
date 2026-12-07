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

"""The demo folder of `hermitcrm init --demo` shows a sequence in every tab of
the Sequences page (sequences phase 6, task 6). Only the command line asks for
it: `init_folder(demo=True)`, which many tests build on, stays as it was."""
import re
import subprocess
from datetime import date, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from hermitcrm import cli, datafolder, enrolments, outreach, sample, seqrun, sequences
from hermitcrm.datafolder import _Demo, init_folder
from hermitcrm.setup import set_config_values
from hermitcrm.store import Store, load_config
from hermitcrm.web import create_app
from send_fakes import SEND_CONFIG

SATURDAY = datetime(2026, 12, 5, 10, 0)
MONDAY = datetime(2026, 12, 7, 9, 0)
WEDNESDAY = datetime(2026, 12, 9, 16, 30)
SUNDAY = datetime(2026, 12, 13, 8, 0)


def cli_demo(tmp_path, monkeypatch, now=WEDNESDAY) -> Path:
    """`hermitcrm init <dir> --demo`, as if run at `now`."""
    real = datafolder.init_folder
    asked = {}

    def at_now(target, **kwargs):
        asked.update(kwargs)
        return real(target, now=now, **kwargs)

    monkeypatch.setattr(cli, "init_folder", at_now)
    folder = tmp_path / "demo"
    assert cli.main(["init", str(folder), "--demo"]) == 0
    assert asked.get("demo_sequences") is True
    return folder


def client_for(folder, now):
    app = create_app(folder, config={**load_config(folder), "push_enabled": False,
                                     "welcome_dismissed": True})
    app.state.setup_redirected = True
    app.state.calendar_url = lambda refresh=False: ""
    app.state.store.clock = lambda: now
    return TestClient(app, follow_redirects=False)


def count(page: str, label: str) -> int:
    return int(re.search(rf">{re.escape(label)} \((\d+)\)</a>", page).group(1))


def by_state(folder) -> dict[str, list[enrolments.Enrolment]]:
    out: dict[str, list] = {}
    for e in enrolments.every(folder):
        out.setdefault(e.state, []).append(e)
    return out


def name_of(store, e) -> str:
    contact = store.get(e.company).contacts[e.contact]
    return f"{contact.first_name} {contact.last_name}"


@pytest.mark.parametrize("now", [SATURDAY, MONDAY, WEDNESDAY, SUNDAY],
                         ids=["saturday", "monday", "wednesday", "sunday"])
def test_cli_demo_has_a_sequence_in_every_tab(tmp_path, monkeypatch, now):
    folder = cli_demo(tmp_path, monkeypatch, now)
    client = client_for(folder, now)
    store = client.app.state.store
    states = by_state(folder)
    assert {k: len(v) for k, v in states.items()} == {"review": 1, "active": 2, "paused": 1,
                                                       "stopped": 1}
    stopped = states["stopped"][0]
    assert stopped.stop_reason == "replied"
    called = [e for e in states["active"] if e.steps[0].state == "done"]
    calling = [e for e in states["active"] if e.steps[0].state == "due"]
    assert len(called) == len(calling) == 1
    assert called[0].steps[1].state == "pending"       # the email waits
    assert called[0].steps[0].by                        # ticked off by the logged call

    page = client.get("/sequences?tab=due").text
    for label in ("Due", "Review", "Active", "Needs you", "Finished", "Library"):
        assert count(page, label) >= 1, label
    assert name_of(store, calling[0]) in page
    tabs = {"review": states["review"], "active": states["active"],
            "needs": states["paused"], "finished": states["stopped"]}
    for tab, es in tabs.items():
        text = client.get(f"/sequences?tab={tab}").text
        for e in es:
            assert name_of(store, e) in text, (tab, e.id)
    library = client.get("/sequences?tab=library").text
    assert "Demo: call, then two emails" in library
    # The page view ran the sequences at `now`: nothing moved out of its tab.
    assert {k: len(v) for k, v in by_state(folder).items()} == {
        "review": 1, "active": 2, "paused": 1, "stopped": 1}
    due = client.get("/sequences?tab=due").text
    assert name_of(store, calling[0]) in due


def test_the_demo_approves_on_the_last_weekday_before_today(tmp_path, monkeypatch):
    folder = cli_demo(tmp_path, monkeypatch, SATURDAY)
    approved = {e.approved.date() for e in enrolments.every(folder) if e.approved}
    assert approved == {date(2026, 12, 4)}                 # the Friday


def test_check_is_clean_on_the_cli_demo(tmp_path, monkeypatch):
    folder = cli_demo(tmp_path, monkeypatch)
    store = Store(folder)
    assert store.load() == []
    text, code = cli.cmd_check(store)
    assert code == 0, text
    assert cli.main(["--data", str(folder), "check"]) == 0


def test_the_cli_demo_has_five_more_companies_tagged_demo(tmp_path, monkeypatch):
    folder = cli_demo(tmp_path, monkeypatch)
    store = Store(folder)
    store.load()
    companies = store.all()
    assert len(companies) == 18
    assert all("demo" in c.tags for c in companies)
    enrolled = {e.company for e in enrolments.every(folder)}
    assert len(enrolled) == 5
    old = {c[0] for c in datafolder.DEMO_COMPANIES}
    for slug in enrolled:
        c = store.get(slug)
        assert c.name not in old
        assert c.website.split("//")[1].endswith((".example.com", ".example.org"))
        for p in c.contacts.values():
            assert p.email.endswith((".example.com", ".example.org"))
            assert re.fullmatch(r"\+1 \d{3} 555 01\d\d", p.phone)
    assert {e.language for e in enrolments.every(folder)} == {"en"}
    log = subprocess.run(["git", "log", "--format=%s"], cwd=folder, capture_output=True,
                         text=True, check=True).stdout
    assert log.splitlines() == [datafolder.INIT_COMMIT]          # no commit of its own


def test_demo_sequence_emails_are_manual(tmp_path, monkeypatch):
    library = sequences.parse(datafolder.DEMO_SEQUENCES)
    assert library.problems == []
    seq = library.get("demo-call-first")
    assert seq.name == "Demo: call, then two emails"
    assert [(s.type, s.wait_days) for s in seq.steps] == [("call", 0), ("email", 2),
                                                          ("email", 3)]
    assert all(s.mode == "manual" for s in seq.steps if s.type == "email")
    assert "{owner_" not in datafolder.DEMO_SEQUENCES
    folder = cli_demo(tmp_path, monkeypatch)
    assert (folder / sequences.FILENAME).read_text(encoding="utf-8") == datafolder.DEMO_SEQUENCES
    for e in enrolments.every(folder):
        assert all(s.mode == "manual" for s in e.steps if s.type == "email")


def test_the_demo_queues_nothing_even_with_sending_on(tmp_path, monkeypatch):
    folder = cli_demo(tmp_path, monkeypatch, MONDAY)
    set_config_values(folder / "config.toml", SEND_CONFIG)
    assert load_config(folder)["send_enabled"] is True
    store = Store(folder)
    store.load()
    later = datetime(2026, 12, 21, 10, 0)              # every wait is over
    seqrun.run(folder, now=later, store=store)
    seqrun.run(folder, now=later, store=store)
    items = [outreach.get_item(folder, s.item) for e in enrolments.every(folder)
             for s in e.steps if s.item]
    assert items
    assert not [i for i in items if i.state == "queued" or i.queued or i.send_at]
    released = [i for i in items if i.state == "ready"]
    assert released                                    # yours to send, by hand
    from hermitcrm import sendqueue
    assert sendqueue.queued_items(folder) == []


@pytest.mark.parametrize("values", [{"send_enabled": True},
                                    {"mailboxes": [{"id": "main",
                                                    "from": "sam@mail.example.com"}]}])
def test_demo_sequences_refuses_a_folder_with_sending_on(tmp_path, values):
    folder = init_folder(tmp_path / "crm")
    set_config_values(folder / "config.toml", values)
    store = Store(folder)
    store.load()
    demo = _Demo(store, date(2026, 12, 9))
    with pytest.raises(datafolder.InitError):
        with demo.backdated():
            demo.sequences()
    assert not (folder / sequences.FILENAME).exists()
    assert not (folder / enrolments.DIR).exists()
    assert len(store.all()) == 0


def test_sample_add_makes_no_enrolment(tmp_path):
    folder = init_folder(tmp_path / "crm")
    store = Store(folder)
    store.load()
    sample.add(store)
    assert enrolments.every(folder) == []
    assert not (folder / enrolments.DIR).exists()
    assert not (folder / sequences.FILENAME).exists()


def test_init_folder_demo_is_unchanged_without_the_flag(tmp_path):
    folder = init_folder(tmp_path / "demo", demo=True, now=WEDNESDAY)
    store = Store(folder)
    store.load()
    assert len(store.all()) == 13
    assert not (folder / enrolments.DIR).exists()
    assert not (folder / sequences.FILENAME).exists()


def test_every_page_of_the_cli_demo_returns_200(tmp_path, monkeypatch):
    folder = cli_demo(tmp_path, monkeypatch, MONDAY)
    client = client_for(folder, MONDAY)
    urls = ["/", "/today", "/sequences", "/outreach", "/reports?period=90d"]
    urls += [f"/sequences/{e.id}" for e in enrolments.every(folder)]
    urls += [f"/companies/{e.company}" for e in enrolments.every(folder)]
    for url in urls:
        assert client.get(url).status_code == 200, url


def test_the_demo_report_has_the_sequence(tmp_path, monkeypatch):
    folder = cli_demo(tmp_path, monkeypatch, WEDNESDAY)
    page = client_for(folder, WEDNESDAY).get("/reports")
    assert page.status_code == 200
    assert 'id="sequences"' in page.text
    assert "Demo: call, then two emails" in page.text or "demo-call-first" in page.text
