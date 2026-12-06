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

"""The sequence line on contact and company pages, and the sequence label on
the Outreach page (sequences phase 4, task 6)."""
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient

from hermitcrm import enrolments, seqrun
from hermitcrm.store import load_config
from hermitcrm.web import create_app
from send_fakes import MARA, NOW, make_folder
from sequence_fakes import prepare, write_trial

WHO = "/".join(MARA)
PAGE = f"/companies/{MARA[0]}/contacts/{MARA[1]}"


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(seqrun, "STEP_LOCK_WAIT", 0.0)
    root, store, _ = make_folder(tmp_path)
    prepare(root, store)
    write_trial(root)
    app = create_app(root, {**load_config(root), "push_enabled": False})
    app.state.setup_redirected = True
    app.state.store.clock = lambda: NOW
    return root, store, TestClient(app, follow_redirects=False)


def enrol(store):
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    return e


def test_status_line_says_where_it_stands(folder):
    root, store, _ = folder
    e = enrol(store)
    assert seqrun.status_line(store, e) == "In sequence Trial: email, call, email, task: in review"
    e = seqrun.approve(store, e.id, now=NOW)
    e.steps[0].state, e.steps[0].done = "done", datetime(2026, 10, 16, 10, 0)
    e.step = 2
    enrolments.write(root, e)
    line = seqrun.status_line(store, enrolments.get(root, e.id), today=date(2026, 10, 16))
    assert line == "In sequence Trial: email, call, email, task: step 2 of 4, next: call on Tue 20 Oct"
    seqrun.pause(store, e.id, "holiday")
    assert seqrun.status_line(store, enrolments.get(root, e.id)).endswith("paused: holiday")


def test_the_line_and_its_buttons_on_the_contact_page(folder):
    root, store, client = folder
    assert "In sequence" not in client.get(PAGE).text
    e = seqrun.approve(store, enrol(store).id, now=NOW)
    page = client.get(PAGE).text
    assert "In sequence Trial" in page and f'href="/sequences/{e.id}"' in page
    assert f'action="/sequences/{e.id}/pause"' in page and f'action="/sequences/{e.id}/stop"' in page
    assert "/sequences/enrol?contact=" not in page          # already in one
    seqrun.pause(store, e.id, "holiday")
    page = client.get(PAGE).text
    assert f'action="/sequences/{e.id}/resume"' in page and "paused: holiday" in page


def test_stop_from_the_contact_page_comes_back_to_it(folder):
    root, store, client = folder
    e = seqrun.approve(store, enrol(store).id, now=NOW)
    response = client.post(f"/sequences/{e.id}/stop", data={
        "csrf_token": client.app.state.csrf_token, "back": PAGE})
    assert response.headers["location"].startswith(PAGE)
    assert enrolments.get(root, e.id).state == "stopped"
    assert "In sequence" not in client.get(PAGE).text


def test_the_company_page_shows_its_enrolments(folder):
    root, store, client = folder
    e = enrol(store)
    page = client.get(f"/companies/{MARA[0]}").text
    assert "In sequence Trial" in page and "Mara Keller" in page and "in review" in page


def test_the_outreach_scheduled_tab_names_the_sequence(folder):
    root, store, client = folder
    e = seqrun.approve(store, enrol(store).id, now=NOW)
    page = client.get("/outreach?tab=scheduled").text
    assert f'<a href="/sequences/{e.id}">Trial: email, call, email, task, step 1 of 4</a>' in page
