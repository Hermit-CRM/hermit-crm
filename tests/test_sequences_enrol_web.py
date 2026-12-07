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

"""Enrol from the app: the preview page, Enrol anyway, Enrol, the prepare job
and Prepare again (sequences phase 4, task 4)."""
import subprocess

import pytest
from fastapi.testclient import TestClient
from starlette.datastructures import URL, QueryParams

from hermitcrm import enrolments, sequences
from hermitcrm.enrich import Enricher
from hermitcrm.pages import sequences as seqpages
from hermitcrm.store import load_config
from hermitcrm.web import create_app
from outreach_fakes import FakeAI, ai, default_draft, fake_page
from send_fakes import MARA, NOW, make_folder
from sequence_fakes import AIMIX, TRIAL, prepare, prepare_social, write_trial

WHO = "/".join(MARA)
JORIS = "bluefin-analytics/joris-veldkamp"      # messaged 20 days ago: cooldown
INES = "ravenmoor-systems/ines-moreau"          # do-not-contact


def git(root, *args) -> str:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True,
                          check=True).stdout


def client_for(root, fake=None):
    app = create_app(root, {**load_config(root), "push_enabled": False})
    app.state.setup_redirected = True
    app.state.enricher = ai(fake or FakeAI())
    app.state.outreach_fetcher = fake_page
    app.state.store.clock = lambda: NOW
    return TestClient(app, follow_redirects=False)


@pytest.fixture
def trial(tmp_path):
    root, store, _ = make_folder(tmp_path)
    prepare(root, store)
    write_trial(root)
    return root, client_for(root)


@pytest.fixture
def aimix(tmp_path):
    root, store, _ = make_folder(tmp_path)
    prepare_social(root, store)
    write_trial(root, AIMIX)
    return root


def post(client, path, **data):
    return client.post(path, data={"csrf_token": client.app.state.csrf_token, **data})


def flash(response) -> str:
    return QueryParams(URL(response.headers["location"]).query).get("flash", "")


def test_the_preview_lists_who_is_in_and_out_and_writes_nothing(trial):
    root, client = trial
    head, status = git(root, "rev-parse", "HEAD"), git(root, "status", "--porcelain")
    page = client.get(f"/sequences/enrol?sequence=trial&contact={WHO}&contact={JORIS}"
                      f"&contact={INES}")
    assert page.status_code == 200
    assert "Mara Keller" in page.text and "earliest" in page.text
    assert "cooldown" in page.text and "do-not-contact" in page.text
    assert f'name="anyway" value="{JORIS}"' in page.text
    assert f'name="anyway" value="{INES}"' not in page.text
    assert "Enrol 1" in page.text
    assert git(root, "rev-parse", "HEAD") == head
    assert git(root, "status", "--porcelain") == status


def test_enrol_anyway_moves_a_contact_in(trial):
    root, client = trial
    page = client.get(f"/sequences/enrol?sequence=trial&contact={WHO}&contact={JORIS}"
                      f"&anyway={JORIS}")
    assert "Enrol 2" in page.text
    assert f'name="anyway" value="{JORIS}" checked' in page.text


def test_a_post_without_the_token_is_refused(trial):
    root, client = trial
    response = client.post("/sequences/enrol", data={"sequence": "trial", "contact": WHO})
    assert response.status_code == 403
    assert enrolments.every(root) == []


def test_enrol_a_template_sequence_waits_in_review_and_never_twice(trial):
    root, client = trial
    response = post(client, "/sequences/enrol", sequence="trial", contact=[WHO, JORIS],
                    anyway=[JORIS])
    assert response.status_code == 303
    assert response.headers["location"].startswith("/sequences?tab=review")
    assert "Enrolled 2" in flash(response)
    assert sorted(e.state for e in enrolments.every(root)) == ["review", "review"]
    again = post(client, "/sequences/enrol", sequence="trial", contact=[WHO])
    assert "Nobody enrolled" in flash(again) and "already in a sequence" in flash(again)
    assert len(enrolments.every(root)) == 2


def test_enrol_an_ai_sequence_runs_the_prepare_job(aimix):
    client = client_for(aimix)
    response = post(client, "/sequences/enrol", sequence="aimix", contact=WHO)
    assert response.status_code == 303 and response.headers["location"].startswith("/jobs/")
    job = client.app.state.jobs.get(response.headers["location"].rsplit("/", 1)[1])
    assert job.kind == "sequence-prepare" and job.state == "done"
    [e] = enrolments.every(aimix)
    assert job.params["ids"] == [e.id]
    assert e.state == "review"
    assert "Review them" in client.get(response.headers["location"]).text


def test_without_the_ai_they_stay_preparing_and_the_flash_says_so(aimix):
    client = client_for(aimix)
    client.app.state.enricher = Enricher(provider="claude", which=lambda b: None,
                                         runner=FakeAI())
    response = post(client, "/sequences/enrol", sequence="aimix", contact=WHO)
    assert response.headers["location"].startswith("/sequences?tab=review")
    assert "not available" in flash(response)
    [e] = enrolments.every(aimix)
    assert e.state == "preparing"


def test_prepare_again_after_a_failed_preparation(aimix):
    client = client_for(aimix, FakeAI(drafts=[RuntimeError("the AI tool crashed")]))
    post(client, "/sequences/enrol", sequence="aimix", contact=WHO)
    [e] = enrolments.every(aimix)
    assert e.state == "preparing" and "crashed" in e.stop_note
    client.app.state.enricher = ai(FakeAI(drafts=[default_draft]))
    response = post(client, f"/sequences/{e.id}/prepare")
    assert response.headers["location"].startswith("/jobs/")
    assert enrolments.get(aimix, e.id).state == "review"
    again = post(client, f"/sequences/{e.id}/prepare")
    assert "Not done" in flash(again) and "review" in flash(again)


def test_the_contacts_filter_and_a_company_pick_the_rows(trial):
    root, client = trial
    page = client.get("/sequences/enrol?sequence=trial&from=contacts&q=lindenhof")
    assert "Mara Keller" in page.text and "Daan Visser" not in page.text
    assert f'name="contact" value="{WHO}"' in page.text
    page = client.get("/sequences/enrol?sequence=trial&company=saltmarsh-labs")
    assert "Ciaran Doyle" in page.text and "Niamh Walsh" in page.text


def test_more_than_the_limit_are_cut_with_a_note(trial, monkeypatch):
    root, client = trial
    monkeypatch.setattr(seqpages, "MAX_ENROL", 1)
    page = client.get("/sequences/enrol?sequence=trial&company=saltmarsh-labs")
    assert "only the first 1" in page.text and "Niamh Walsh" not in page.text


def test_an_unknown_sequence_is_said_on_the_page(trial):
    root, client = trial
    page = client.get(f"/sequences/enrol?sequence=nope&contact={WHO}")
    assert page.status_code == 200 and "no sequence &#39;nope&#39;" in page.text


def test_the_only_sequence_is_picked_by_itself(trial, monkeypatch):
    root, client = trial
    monkeypatch.setattr(sequences, "default_text", lambda: "")      # no shipped ones
    page = client.get(f"/sequences/enrol?contact={WHO}")
    assert "Enrol 1" in page.text


def test_the_record_pages_link_to_the_preview(trial):
    root, client = trial
    page = client.get("/companies/lindenhof-data/contacts/mara-keller")
    assert f"/sequences/enrol?contact={WHO}" in page.text
    assert "/sequences/enrol?company=lindenhof-data" in client.get(
        "/companies/lindenhof-data").text
    assert "/sequences/enrol?from=contacts&amp;q=linden" in client.get(
        "/contacts?q=linden").text


def test_before_a_sequence_is_picked_the_page_names_who_is_picked(trial):
    root, client = trial
    write_trial(root, TRIAL + AIMIX)
    page = client.get(f"/sequences/enrol?contact={WHO}&contact={JORIS}")
    assert "Pick a sequence" in page.text and "Enrol 2" not in page.text
    assert "2 contacts picked: Mara Keller, Joris Veldkamp" in page.text
