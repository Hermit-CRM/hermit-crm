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


"""Done, Skip and WhatsApp Sent in the app, the read-only /sequences page, and
the sequence rows on Today (sequences phase 3)."""
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from starlette.datastructures import URL, QueryParams

from hermitcrm import enrolments, outreach, seqrun, seqtoday, today
from hermitcrm.store import load_config
from hermitcrm.web import create_app
from send_fakes import MARA, NOW, make_folder
from sequence_fakes import LINKEDIN_URL, SOCIAL, TRIAL, at_step, prepare, write_trial

WHO = "/".join(MARA)
LATER = datetime(2026, 10, 21, 10, 0)        # Wed 21 October


def folder(tmp_path, monkeypatch, text, sequence, config=None):
    monkeypatch.setattr(seqrun, "STEP_LOCK_WAIT", 0.0)
    root, store, settings = make_folder(tmp_path, config)
    prepare(root, store)
    store.update_contact(*MARA, linkedin=LINKEDIN_URL)
    write_trial(root, text)
    [e] = seqrun.enrol(store, seqrun.preview(store, sequence, [WHO], now=NOW), now=NOW)
    return root, store, e


def client_for(root):
    app = create_app(root, {**load_config(root), "push_enabled": False})
    app.state.setup_redirected = True
    app.state.store.clock = lambda: LATER
    return TestClient(app, follow_redirects=False)


@pytest.fixture
def trial(tmp_path, monkeypatch):
    root, store, e = folder(tmp_path, monkeypatch, TRIAL, "trial")
    return root, store, seqrun.approve(store, e.id, now=NOW)


@pytest.fixture
def social(tmp_path, monkeypatch):
    root, store, e = folder(tmp_path, monkeypatch, SOCIAL, "social")
    return root, store, seqrun.approve(store, e.id, now=NOW)


def post(client, path, **data):
    return client.post(path, data={"csrf_token": client.app.state.csrf_token, **data})


def flash(response) -> str:
    return QueryParams(URL(response.headers["location"]).query).get("flash", "")


def rows(root, config=None):
    client = client_for(root)
    store = client.app.state.store
    return [i for i in today.build(store, config or load_config(root), LATER.date()).items
            if i.kind.startswith("sequence-")]


# ------------------------------------------------------------------ routes


def test_done_on_a_task_step_finishes_it_and_a_second_done_changes_nothing(trial):
    root, store, e = trial
    at_step(root, e, 4, due=LATER.date(), ready=NOW)
    client = client_for(root)
    resp = post(client, f"/sequences/{e.id}/done", step="4", back="/today")
    assert resp.headers["location"].startswith("/today?") and flash(resp) == "Step 4 done."
    e = enrolments.get(root, e.id)
    assert e.steps[3].state == "done" and e.state == "finished"
    again = post(client, f"/sequences/{e.id}/done", step="4", back="/today")
    assert "step 4 is already done or skipped" in flash(again)


def test_skip_on_a_call_step(trial):
    root, store, e = trial
    at_step(root, e, 2, due=LATER.date(), ready=NOW)
    resp = post(client_for(root), f"/sequences/{e.id}/skip", step="2", note="no time")
    assert flash(resp) == "Step 2 skipped."
    assert enrolments.get(root, e.id).steps[1].note == "no time"


def test_done_on_a_whatsapp_step_is_refused_with_why(social):
    root, store, e = social
    at_step(root, e, 3, due=LATER.date(), ready=NOW)
    resp = post(client_for(root), f"/sequences/{e.id}/done", step="3")
    assert "is a whatsapp step" in flash(resp)


def test_whatsapp_sent_route_logs_it_and_the_run_finishes_the_step(social):
    root, store, e = social
    at_step(root, e, 3, due=LATER.date(), ready=NOW)
    resp = post(client_for(root), f"/sequences/{e.id}/whatsapp-sent", step="3", back="/today")
    assert flash(resp).startswith("Logged: the WhatsApp message")
    e = enrolments.get(root, e.id)
    assert e.steps[2].state == "done" and e.step == 4


def test_a_post_without_the_csrf_token_or_the_step_is_refused(trial):
    root, store, e = trial
    at_step(root, e, 4, due=LATER.date(), ready=NOW)
    client = client_for(root)
    assert client.post(f"/sequences/{e.id}/done", data={"step": "4"}).status_code == 403
    assert post(client, f"/sequences/{e.id}/done").status_code == 400
    assert post(client, "/sequences/nobody/done", step="1").status_code == 404
    assert enrolments.get(root, e.id).steps[3].state == "due"


def test_a_back_to_another_site_goes_to_today(trial):
    root, store, e = trial
    at_step(root, e, 2, due=LATER.date(), ready=NOW)
    resp = post(client_for(root), f"/sequences/{e.id}/skip", step="2",
                back="https://evil.example.org/")
    assert resp.headers["location"].startswith("/today?")


def test_the_sequences_page_lists_due_review_and_paused(tmp_path, monkeypatch):
    root, store, e = folder(tmp_path, monkeypatch, TRIAL, "trial")
    client = client_for(root)
    page = client.get("/sequences").text
    assert "Waiting for your review" in page and f"hermitcrm sequence approve {e.id}" in page
    seqrun.approve(store, e.id, now=NOW)
    seqrun.pause(store, e.id, "holiday")
    page = client.get("/sequences").text
    assert 'id="needs"' in page and "holiday" in page and f"resume {e.id}" in page
    assert "The full Sequences page comes in a later version" in page


def test_the_sequences_page_without_enrolments(tmp_path):
    root, store, settings = make_folder(tmp_path)
    assert "Nobody is in a sequence" in client_for(root).get("/sequences").text


# ------------------------------------------------------------------- Today


def test_a_due_call_step_is_a_row_with_call_and_skip(trial):
    root, store, e = trial
    at_step(root, e, 2, due=LATER.date() - timedelta(days=1), ready=NOW)
    [row] = rows(root)
    assert row.kind == seqtoday.SEQ_STEP and row.title == "Call"
    assert row.reason.startswith("Step 2 of 4 of Trial") and "due since" in row.reason
    assert [a.label for a in row.actions] == ["Call", "Skip"]
    assert row.actions[0].href.endswith(f"/contacts/{MARA[1]}?call=1")
    assert row.actions[1].fields == (("step", "2"),)


def test_a_due_task_step_has_done_and_skip(trial):
    root, store, e = trial
    at_step(root, e, 4, due=LATER.date(), ready=NOW)
    [row] = rows(root)
    assert (row.title, [a.label for a in row.actions]) == ("Decide: keep or drop",
                                                           ["Done", "Skip"])
    assert "due since" not in row.reason


def test_a_due_whatsapp_step_has_open_whatsapp_in_a_new_tab_and_sent(social):
    root, store, e = social
    at_step(root, e, 3, due=LATER.date(), ready=NOW)
    [row] = rows(root)
    assert [a.label for a in row.actions] == ["Open WhatsApp", "Sent", "Skip"]
    assert row.actions[0].href.startswith("https://wa.me/49301234567?text=Hi%20Mara")
    page = client_for(root).get("/today").text
    assert 'href="https://wa.me/49301234567?text=' in page
    assert 'target="_blank" rel="noopener">Open WhatsApp</a>' in page


def test_a_whatsapp_step_whose_number_is_gone_offers_only_skip(social):
    root, store, e = social
    at_step(root, e, 3, due=LATER.date(), ready=NOW)
    store.update_contact(*MARA, phone="030 1234567")
    [row] = rows(root)
    assert [a.label for a in row.actions] == ["Skip"]
    assert "no phone number with a country code" in row.reason


def test_a_linkedin_step_points_to_the_session(social):
    root, store, e = social
    at_step(root, e, 2, due=LATER.date(), ready=NOW)
    [row] = rows(root)
    assert row.title == "LinkedIn connection request"
    assert [(a.label, a.href) for a in row.actions][0] == ("LinkedIn session", "/outreach/linkedin")


def test_a_pending_step_and_an_automatic_email_are_no_rows(trial):
    root, store, e = trial
    seqrun.run(root, now=NOW, store=store)          # step 1, an automatic email, queued
    assert rows(root) == []


def test_review_and_needs_you_counts(tmp_path, monkeypatch):
    root, store, e = folder(tmp_path, monkeypatch, TRIAL, "trial")
    [row] = rows(root)
    assert (row.kind, row.title, row.href) == (seqtoday.SEQ_REVIEW, "1 enrolment to review",
                                               "/sequences#review")
    seqrun.approve(store, e.id, now=NOW)
    seqrun.pause(store, e.id, "holiday")
    [row] = rows(root)
    assert (row.kind, row.title, row.href) == (seqtoday.SEQ_NEEDS, "1 sequence needs you",
                                               "/sequences#needs")


def test_the_rows_sit_under_one_heading_before_prepared_for_you():
    kinds = [k for k, _ in today.ORDER]
    at = kinds.index(today.DRAFT)
    assert kinds[at - 3:at] == [seqtoday.SEQ_STEP, seqtoday.SEQ_REVIEW, seqtoday.SEQ_NEEDS]
    assert {today.heading_of(k) for k in kinds[at - 3:at]} == {"Sequence steps due"}


def test_one_row_per_company_per_kind_keeps_a_step_and_the_review_row(trial):
    root, store, e = trial
    at_step(root, e, 2, due=LATER.date(), ready=NOW)
    step_row = rows(root)[0]
    review = today.Item(kind=seqtoday.SEQ_REVIEW, company=step_row.company, contact=None,
                        title="x", reason="", due=LATER.date(), href="/sequences")
    kept = today._once_per_company([step_row, review, step_row])
    assert [i.kind for i in kept] == [seqtoday.SEQ_STEP, seqtoday.SEQ_REVIEW]


def test_a_manual_email_row_with_sending_on_is_send_now(trial):
    root, store, e = trial
    path = root / "sequences.toml"
    path.write_text(path.read_text().replace('type = "email"\n  wait_days = 3',
                                              'type = "email"\n  mode = "manual"\n  wait_days = 3'))
    # A fresh enrolment on the edited sequence.
    seqrun.stop(store, e.id, "manual")
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    e = seqrun.approve(store, e.id, now=NOW)
    at_step(root, e, 3, due=LATER.date(), ready=NOW)
    [row] = rows(root)
    item = enrolments.get(root, e.id).steps[2].item
    assert [(a.label, a.href) for a in row.actions] == [
        ("Send now", f"/outreach/{item}/send-now"), ("Skip", f"/sequences/{e.id}/skip")]
    off = {**load_config(root), "send_enabled": False}
    [row] = rows(root, off)
    assert [a.label for a in row.actions] == ["Open in mail", "Log it", "Skip"]
    assert row.actions[0].href.startswith("mailto:mara@lindenhof-data.example.com?subject=")
    assert row.actions[0].new_tab


# ------------------------------------- a link carries only what was approved


def change_body(root, item_id):
    item = outreach.get_item(root, item_id)
    item.body = "Something you never approved\n"
    outreach.write_item(root, item)


def test_a_whatsapp_text_changed_after_approval_has_no_link(social):
    root, store, e = social
    at_step(root, e, 3, due=LATER.date(), ready=NOW)
    change_body(root, e.steps[2].item)
    [row] = rows(root)
    assert [a.label for a in row.actions] == ["Skip"]
    assert f"changed after it was approved: hermitcrm sequence reapprove {e.id}" in row.reason


def test_a_reply_logged_a_minute_ago_takes_the_links_away(social):
    root, store, e = social
    at_step(root, e, 3, due=LATER.date(), ready=NOW)
    store.create_interaction(MARA[0], "email", "in", contact=MARA[1],
                             date=LATER - timedelta(minutes=1), body="No thanks")
    [row] = rows(root)
    assert [a.label for a in row.actions] == ["Skip"]
    assert "held: its sequence stopped (replied)" in row.reason


def test_a_linkedin_row_whose_text_changed_has_no_session_link(social):
    root, store, e = social
    at_step(root, e, 2, due=LATER.date(), ready=NOW)
    change_body(root, e.steps[1].item)
    [row] = rows(root)
    assert [a.label for a in row.actions] == ["Skip"]


def manual_trial(root, store, e):
    path = root / "sequences.toml"
    path.write_text(path.read_text().replace('type = "email"\n  wait_days = 3',
                                              'type = "email"\n  mode = "manual"\n  wait_days = 3'))
    seqrun.stop(store, e.id, "manual")
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    e = seqrun.approve(store, e.id, now=NOW)
    return at_step(root, e, 3, due=LATER.date(), ready=NOW)


def test_a_manual_email_changed_after_approval_has_no_mail_link(trial):
    root, store, e = trial
    e = manual_trial(root, store, e)
    change_body(root, e.steps[2].item)
    off = {**load_config(root), "send_enabled": False}
    [row] = rows(root, off)
    assert [a.label for a in row.actions] == ["Skip"]
    assert "changed after it was approved" in row.reason


def test_the_mail_link_goes_to_the_approved_address(trial):
    root, store, e = trial
    e = manual_trial(root, store, e)
    store.update_contact(*MARA, email="Mara@Lindenhof-Data.example.com")   # same address
    off = {**load_config(root), "send_enabled": False}
    [row] = rows(root, off)
    assert row.actions[0].href.startswith("mailto:mara@lindenhof-data.example.com?subject=")


def test_not_connected_in_the_session_moves_the_sequence_on_at_once(social):
    root, store, e = social
    at_step(root, e, 4, due=LATER.date(), ready=NOW)
    client = client_for(root)
    post(client, "/outreach/linkedin/start")
    item = enrolments.get(root, e.id).steps[3].item
    resp = post(client, f"/outreach/linkedin/{item}/not-connected")
    assert "Skipped" in flash(resp)
    assert enrolments.get(root, e.id).state == "finished"      # the run went right away
