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

"""Phase 4 acceptance (roadmap, "Phase 4: Web"): enrol 20 people in a
multichannel sequence through the pages, approve the ready ones in one click
and see step 1 queued for each; a failing check blocks only its own
enrolment; every POST refuses a forged token; an AI sequence is prepared by
the job and lands in Review. Plain form posts throughout (no script runs in
the test client). Every company and person here is made up."""
import re

import pytest
from fastapi.testclient import TestClient
from starlette.datastructures import URL, QueryParams

from hermitcrm import enrolments, outreach, seqrun
from hermitcrm.pages import sequences as seqpages
from hermitcrm.store import load_config
from hermitcrm.web import create_app
from outreach_fakes import FakeAI, ai, fake_page
from send_fakes import MARA, NOW, make_folder
from sequence_fakes import AIMIX, SOCIAL, prepare, prepare_social, write_trial

FIRST = ["Alex", "Bo", "Cato", "Dana", "Eli", "Fenna", "Gus", "Hana", "Ivo", "Juno",
         "Kai", "Lior", "Mika", "Noor", "Otto", "Pim", "Quin", "Rosa", "Sem", "Tess"]


def client_for(root, fake=None):
    app = create_app(root, {**load_config(root), "push_enabled": False})
    app.state.setup_redirected = True
    app.state.enricher = ai(fake or FakeAI())
    app.state.outreach_fetcher = fake_page
    app.state.store.clock = lambda: NOW
    return TestClient(app, follow_redirects=False)


def post(client, path, **data):
    return client.post(path, data={"csrf_token": client.app.state.csrf_token, **data})


def flash(response) -> str:
    return QueryParams(URL(response.headers["location"]).query).get("flash", "")


@pytest.fixture
def twenty(tmp_path, monkeypatch):
    """A demo folder with 20 new open-stage companies, one emailable person each."""
    monkeypatch.setattr(seqrun, "STEP_LOCK_WAIT", 0.0)
    root, store, _ = make_folder(tmp_path)
    prepare(root, store)
    write_trial(root, SOCIAL)
    refs = []
    for n, first in enumerate(FIRST, start=1):
        company = store.create_company(f"Fernhollow Works {n:02d}",
                                       website=f"https://fernhollow{n:02d}.example.com",
                                       stage="prospect")
        contact = store.create_contact(
            company.slug, first, f"Example{n:02d}", title="Head of Sales",
            email=f"{first.lower()}@fernhollow{n:02d}.example.com",
            phone=f"+31 6 1234 56{n:02d}",
            linkedin=f"https://www.linkedin.com/in/{first.lower()}-example{n:02d}",
            language="en")
        refs.append(f"{company.slug}/{contact.slug}")
    return root, store, refs


def test_enrol_twenty_approve_the_ready_ones_in_one_click(twenty):
    root, store, refs = twenty
    client = client_for(root)
    query = "&".join(f"contact={r}" for r in refs)
    preview = client.get(f"/sequences/enrol?sequence=social&{query}").text
    assert "Enrol 20" in preview
    response = post(client, "/sequences/enrol", sequence="social", contact=refs)
    assert "Enrolled 20" in flash(response)
    made = enrolments.every(root)
    assert len(made) == 20 and {e.state for e in made} == {"review"}

    broken = made[7]                    # one text fails a hard check
    item = outreach.get_item(root, broken.steps[0].item)
    item.body = item.body.replace("today", "[TOPIC]")
    outreach.write_item(root, item)

    page = client.get("/sequences?tab=review").text
    assert "Approve the 19 without problems" in page
    confirm = client.get("/sequences/approve-ready").text
    picks = re.findall(r'name="pick" value="([^"]+)"', confirm)
    assert len(picks) == 19 and not any(p.startswith(broken.id) for p in picks)
    response = post(client, "/sequences/approve-ready", pick=picks)
    assert flash(response).startswith("Approved 19.")
    for e in enrolments.every(root):
        first = outreach.get_item(root, e.steps[0].item)
        if e.id == broken.id:
            assert e.state == "review" and first.state == "drafted"
        else:
            assert e.state == "active" and first.state == "queued"


def _post_paths(eid: str) -> list[str]:
    paths = []
    for route in seqpages.router.routes:
        if "POST" in route.methods:
            paths.append(route.path.replace("{eid}", eid).replace("{step}", "1"))
    return paths


def test_every_post_route_refuses_a_forged_token(tmp_path, monkeypatch):
    monkeypatch.setattr(seqrun, "STEP_LOCK_WAIT", 0.0)
    root, store, _ = make_folder(tmp_path)
    prepare(root, store)
    write_trial(root)
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", ["/".join(MARA)], now=NOW),
                       now=NOW)
    client = client_for(root)
    paths = _post_paths(e.id)
    assert len(paths) >= 16
    for path in paths:
        response = client.post(path, data={"csrf_token": "forged", "step": "1",
                                           "reason": "bad-fit", "shown": "x"})
        assert response.status_code == 403, path
    assert enrolments.get(root, e.id).state == "review"


def test_an_ai_sequence_is_prepared_by_the_job_and_lands_in_review(tmp_path):
    root, store, _ = make_folder(tmp_path)
    prepare_social(root, store)
    write_trial(root, AIMIX)
    client = client_for(root)
    response = post(client, "/sequences/enrol", sequence="aimix", contact="/".join(MARA))
    assert response.headers["location"].startswith("/jobs/")
    [e] = enrolments.every(root)
    assert e.state == "review"
    page = client.get("/sequences?tab=review").text
    assert "Regenerate" in page and "<span class=\"tag\">AI</span>" in page
