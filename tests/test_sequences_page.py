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

"""The Sequences page: its tabs, the review cards and every action on them
(sequences phase 4, task 5)."""
import re

import pytest
from fastapi.testclient import TestClient
from starlette.datastructures import URL, QueryParams

from hermitcrm import enrolments, outreach, seqrun, seqtoday, today
from hermitcrm.pages import sequences as seqpages
from hermitcrm.store import load_config
from hermitcrm.web import create_app
from outreach_fakes import FakeAI, ai, default_draft, fake_page
from send_fakes import MARA, NOW, make_folder
from sequence_fakes import AIMIX, prepare, prepare_social, write_trial

WHO = "/".join(MARA)
DAAN = "kestrel-metrics/daan-visser"
CIARAN = "saltmarsh-labs/ciaran-doyle"
OLIVER = "tallpine-software/oliver-hart"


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


def shown(page: str, eid: str) -> str:
    return re.search(rf'action="/sequences/{eid}/(?:re)?approve".*?name="shown" value="(\w+)"',
                     page, re.S).group(1)


@pytest.fixture
def four(tmp_path, monkeypatch):
    """Four enrolled in the trial sequence, all in review."""
    monkeypatch.setattr(seqrun, "STEP_LOCK_WAIT", 0.0)
    root, store, _ = make_folder(tmp_path)
    prepare(root, store)
    write_trial(root)
    made = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO, DAAN, CIARAN, OLIVER],
                                              now=NOW), now=NOW)
    return root, store, {e.contact: e for e in made}


def by(four, name):
    return four[2][name]


def test_each_tab_lists_its_enrolments(four):
    root, store, es = four
    for name in ("daan-visser", "ciaran-doyle", "oliver-hart"):
        seqrun.approve(store, es[name].id, now=NOW)
    seqrun.pause(store, es["oliver-hart"].id, "holiday")
    seqrun.stop(store, es["ciaran-doyle"].id)
    client = client_for(root)
    page = client.get("/sequences").text                     # review by default
    assert "Review (1)" in page and "Mara Keller" in page and "How does Lindenhof" in page
    assert "Daan Visser" not in page
    active = client.get("/sequences?tab=active").text
    assert "Daan Visser" in active and "Pause" in active and "Mara Keller" not in active
    needs = client.get("/sequences?tab=needs").text
    assert "Oliver Hart" in needs and "holiday" in needs and "Resume" in needs
    finished = client.get("/sequences?tab=finished").text
    assert "Ciaran Doyle" in finished and "manual" in finished
    library = client.get("/sequences?tab=library").text
    assert "Trial: email, call, email, task" in library and "Decide: keep or drop" in library
    assert "Nothing is due" in client.get("/sequences?tab=due").text


@pytest.mark.parametrize("path", [
    "approve", "decline", "edit/1", "regenerate/1", "pause", "resume", "stop", "reapprove",
    "prepare"])
def test_every_post_needs_the_token(four, path):
    root, store, es = four
    eid = es["mara-keller"].id
    response = client_for(root).post(f"/sequences/{eid}/{path}", data={"shown": "x"})
    assert response.status_code == 403


@pytest.mark.parametrize("path", ["approve-ready", "pause-all", "resume-all"])
def test_the_page_wide_posts_need_the_token(four, path):
    root, store, es = four
    assert client_for(root).post(f"/sequences/{path}").status_code == 403


def test_approve_on_a_card_approves_and_queues_step_1(four):
    root, store, es = four
    e = es["mara-keller"]
    client = client_for(root)
    code = shown(client.get(f"/sequences/{e.id}").text, e.id)
    response = post(client, f"/sequences/{e.id}/approve", shown=code)
    assert "Approved" in flash(response)
    e = enrolments.get(root, e.id)
    assert e.state == "active"
    assert outreach.get_item(root, e.steps[0].item).state == "queued"


def test_approve_with_a_stale_code_is_refused(four):
    root, store, es = four
    e = es["mara-keller"]
    response = post(client_for(root), f"/sequences/{e.id}/approve", shown="00000000")
    assert "Not done" in flash(response) and "changed since you read" in flash(response)
    assert enrolments.get(root, e.id).state == "review"


def test_a_card_with_a_failing_check_cannot_be_approved(four):
    root, store, es = four
    e = es["mara-keller"]
    item = outreach.get_item(root, e.steps[0].item)
    item.body = item.body.replace("today", "[TOPIC]")
    outreach.write_item(root, item)
    client = client_for(root)
    page = client.get(f"/sequences/{e.id}").text
    assert re.search(r'<button type="submit"[^>]*disabled[^>]*>Approve</button>', page)
    assert "gap" in page and "Not ready to approve" in page
    response = post(client, f"/sequences/{e.id}/approve", shown=shown(page, e.id))
    assert "Not done" in flash(response)


def test_approve_the_ones_without_problems(four):
    root, store, es = four
    item = outreach.get_item(root, es["oliver-hart"].steps[0].item)
    item.body = item.body.replace("today", "[TOPIC]")
    outreach.write_item(root, item)
    client = client_for(root)
    assert "Approve the 3 without problems" in client.get("/sequences").text
    confirm = client.get("/sequences/approve-ready").text
    assert "Approve 3 enrolments?" in confirm and "Oliver Hart" not in confirm
    picks = re.findall(r'name="pick" value="([^"]+)"', confirm)
    assert len(picks) == 3
    mara = es["mara-keller"].id
    stale = [p if not p.startswith(mara) else f"{mara}:00000000" for p in picks]
    response = post(client, "/sequences/approve-ready", pick=stale)
    assert "Approved 2" in flash(response) and "changed since you looked" in flash(response)
    assert enrolments.get(root, mara).state == "review"
    assert enrolments.get(root, es["daan-visser"].id).state == "active"


def test_the_review_tab_pages_its_cards(four, monkeypatch):
    root, store, es = four
    monkeypatch.setattr(seqpages, "PER_PAGE", 3)
    client = client_for(root)
    first = client.get("/sequences?tab=review").text
    assert "Review (4)" in first and first.count('class="sequence-card card') == 3
    assert "?tab=review&amp;page=2" in first
    second = client.get("/sequences?tab=review&page=2").text
    assert second.count('class="sequence-card card') == 1


def test_decline_needs_a_reason(four):
    root, store, es = four
    e = es["mara-keller"]
    client = client_for(root)
    assert "Not done" in flash(post(client, f"/sequences/{e.id}/decline", reason=""))
    response = post(client, f"/sequences/{e.id}/decline", reason="bad-fit", note="Too small")
    assert "Declined" in flash(response)
    assert enrolments.get(root, e.id).decline_reason == "bad-fit"


def test_edit_a_text_on_the_card(four):
    root, store, es = four
    e = es["mara-keller"]
    client = client_for(root)
    response = post(client, f"/sequences/{e.id}/edit/1", subject="Onboarding at Lindenhof",
                    body="Hi Mara,\n\nHow do new people get started at Lindenhof?\n\nSam\n")
    assert "Saved" in flash(response) and "step 3" in flash(response)
    e = enrolments.get(root, e.id)
    assert outreach.get_item(root, e.steps[2].item).subject == "Re: Onboarding at Lindenhof"
    assert "Not done" in flash(post(client, f"/sequences/{e.id}/edit/2", body="x"))


def test_regenerate_on_a_card(tmp_path):
    root, store, _ = make_folder(tmp_path)
    prepare_social(root, store)
    write_trial(root, AIMIX)
    [e] = seqrun.enrol(store, seqrun.preview(store, "aimix", [WHO], now=NOW), now=NOW)
    client = client_for(root)
    seqrun.prepare(store, e.id, *seqpages.ai_tools(_request(client))[0], now=NOW)
    response = post(client, f"/sequences/{e.id}/regenerate/1", note="shorter")
    assert "regenerated" in flash(response).lower()
    item = outreach.get_item(root, enrolments.get(root, e.id).steps[0].item)
    assert len(item.earlier) == 1 and item.earlier[0].why == "shorter"


def _request(client):
    class R:
        app = client.app
    return R()


def test_read_and_approve_again(four):
    root, store, es = four
    e = seqrun.approve(store, es["mara-keller"].id, now=NOW)
    item = outreach.get_item(root, e.steps[2].item)
    item.body = item.body.replace("reach", "get to")
    outreach.write_item(root, item)
    client = client_for(root)
    page = client.get("/sequences?tab=needs").text
    assert "Read and approve again" in page and "get to you" in page
    code = shown(page, e.id)
    item.pitch = ""
    item.body = item.body.replace("get to", "find")
    outreach.write_item(root, item)
    assert "Not done" in flash(post(client, f"/sequences/{e.id}/reapprove", shown=code))
    page = client.get(f"/sequences/{e.id}").text
    response = post(client, f"/sequences/{e.id}/reapprove", shown=shown(page, e.id))
    assert "Approved again" in flash(response)
    assert seqrun.changed_items(store, e.id) == []


def test_pause_all_and_resume_all(four):
    root, store, es = four
    for e in es.values():
        seqrun.approve(store, e.id, now=NOW)
    client = client_for(root)
    assert "Paused 4" in flash(post(client, "/sequences/pause-all"))
    assert {e.state for e in enrolments.every(root)} == {"paused"}
    assert "Resumed 4" in flash(post(client, "/sequences/resume-all"))
    assert {e.state for e in enrolments.every(root)} == {"active"}


def test_one_enrolment_has_its_own_page(four):
    root, store, es = four
    client = client_for(root)
    assert client.get("/sequences/no-such-one").status_code == 404
    page = client.get(f"/sequences/{es['mara-keller'].id}").text
    assert "Mara Keller" in page and "Approve" in page and "Decline" in page


def test_a_failed_preparation_offers_prepare_again(tmp_path):
    root, store, _ = make_folder(tmp_path)
    prepare_social(root, store)
    write_trial(root, AIMIX)
    [e] = seqrun.enrol(store, seqrun.preview(store, "aimix", [WHO], now=NOW), now=NOW)
    client = client_for(root)
    assert "not prepared" in client.get("/sequences?tab=review").text
    e.stop_note = "preparation failed: the AI tool crashed"
    enrolments.write(root, e)
    page = client.get("/sequences?tab=review").text
    assert "preparation failed: the AI tool crashed" in page
    assert f'action="/sequences/{e.id}/prepare"' in page


def test_the_nav_and_today_link_to_the_page(four):
    root, store, es = four
    client = client_for(root)
    assert 'href="/sequences" data-tour="sequences"' in client.get("/").text
    rows = [i for i in today.build(client.app.state.store, load_config(root), NOW.date()).items
            if i.kind == seqtoday.SEQ_REVIEW]
    assert rows[0].href == "/sequences?tab=review"


def test_the_page_with_nobody_and_with_a_broken_file(tmp_path):
    root, store, _ = make_folder(tmp_path)
    client = client_for(root)
    assert "Nobody is in a sequence" in client.get("/sequences").text
    (root / "sequences.toml").write_text("[[sequence]]\nid = 3\n", encoding="utf-8")
    library = client.get("/sequences?tab=library").text
    assert library.count('class="flash error"') >= 1
