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

"""Sequences phase 6, final review fixes: home and dashboards skip the
Sequences report section, MCP undo leaves the Library's commits alone, a
mailbox without an address is named by its id, the demo sequence's texts stand
alone and are written the way the Library writes them, the editor keeps its
place and says when a preparation failed. Every person, company and address is
fictional (example.com)."""

import re
import subprocess
import tomllib
from datetime import date, datetime
from pathlib import Path

from fastapi.testclient import TestClient

from hermitcrm import datafolder, enrolments, mcp, reports, seqedit, seqreports, seqrun
from hermitcrm import sequences
from hermitcrm.sequences import SequenceProblems
from hermitcrm.store import load_config
from hermitcrm.web import create_app
from outreach_fakes import git
from send_fakes import MARA, NOW, make_folder
from sequence_fakes import AIMIX, prepare, write_trial

WHO = "/".join(MARA)
TODAY = date(2026, 10, 30)


def _commit_all(root, message="setup"):
    git(root, "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", message)


def _client(root):
    config = load_config(root)
    config["push_enabled"] = False
    config["disclaimer_accepted"] = "2026-09-01T09:00:00"
    config["welcome_dismissed"] = True
    app = create_app(root, config)
    app.state.store.clock = lambda: datetime.combine(TODAY, datetime.min.time().replace(hour=9))
    app.state.setup_redirected = True
    app.state.calendar_url = lambda refresh=False: ""
    return TestClient(app, follow_redirects=False)


def _enrolled(tmp_path):
    """A folder with an approved enrolment, so the Sequences section has rows."""
    root, store, _ = make_folder(tmp_path)
    prepare(root, store)
    write_trial(root)
    _commit_all(root)
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    seqrun.approve(store, e.id, now=NOW)
    return root, store


# ------------------------------------------- 1. home and dashboards skip the section


def test_home_and_a_dashboard_never_build_the_sequences_section(tmp_path, monkeypatch):
    root, _ = _enrolled(tmp_path)
    (root / "dashboards").mkdir(exist_ok=True)
    (root / "dashboards" / "week.toml").write_text(
        'title = "Week"\n\n[[widget]]\ntype = "report"\nsection = "funnel"\n'
        'period = "30d"\n', encoding="utf-8")

    def never(*args, **kwargs):
        raise AssertionError("seqreports.report was called")

    monkeypatch.setattr(seqreports, "report", never)
    c = _client(root)
    home = c.get("/")
    assert home.status_code == 200, home.text[:300]
    dash = c.get("/d/week")
    assert dash.status_code == 200, dash.text[:300]


def test_reports_page_cli_and_build_still_have_the_section(tmp_path, monkeypatch):
    root, store = _enrolled(tmp_path)
    period = reports.Period(date(2026, 10, 1), TODAY)
    assert reports.build(store, period, TODAY)["sequences"] is not None
    assert reports.build(store, period, TODAY, sequences=False)["sequences"] is None
    calls = []
    real = seqreports.report
    monkeypatch.setattr(seqreports, "report", lambda *a, **k: calls.append(1) or real(*a, **k))
    page = _client(root).get("/reports?period=30d")
    assert page.status_code == 200 and '<section id="sequences">' in page.text
    assert calls
    assert "\n## Sequences\n" in reports.render_text(reports.build(store, period, TODAY), md=True)


# ------------------------------------------------ 2. MCP undo and the Library


def test_mcp_undo_refuses_a_library_save_and_the_file_stays(tmp_path):
    root, store, _ = make_folder(tmp_path)
    prepare(root, store)
    write_trial(root)
    _commit_all(root)
    t = sequences.table_of(sequences.load(root).get("trial"))
    t["name"] = "Trial, renamed in the Library"
    message = sequences.save(store, t, old_id="trial", base=sequences.fingerprint(root))
    assert message == "sequences: trial saved"
    assert git(root, "log", "-1", "--format=%s").strip() == message
    before = (root / sequences.FILENAME).read_bytes()
    sha = git(root, "rev-parse", "HEAD").strip()
    tools = {t.name: t for t in mcp.build_tools(root, store)}
    payload = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                          "params": {"name": "undo", "arguments": {"sha": sha}}},
                         tools)["result"]
    assert payload.get("isError") and payload["content"][0]["text"] == mcp.UNDO_SEQUENCE
    assert git(root, "rev-parse", "HEAD").strip() == sha
    assert (root / sequences.FILENAME).read_bytes() == before


def test_mcp_undo_still_takes_back_an_agents_own_edit_of_the_file(tmp_path):
    root, store, _ = make_folder(tmp_path)
    write_trial(root)
    _commit_all(root)
    path = root / sequences.FILENAME
    path.write_text(path.read_text(encoding="utf-8") + "\n# a note of the agent\n",
                    encoding="utf-8")
    _commit_all(root, "ai: a note in sequences.toml")
    sha = git(root, "rev-parse", "HEAD").strip()
    tools = {t.name: t for t in mcp.build_tools(root, store)}
    payload = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                          "params": {"name": "undo", "arguments": {"sha": sha}}},
                         tools)["result"]
    assert not payload.get("isError"), payload
    assert "# a note of the agent" not in path.read_text(encoding="utf-8")


# ------------------------------------------- 3. a mailbox without an address


def test_a_mailbox_without_an_address_is_labelled_by_its_id(tmp_path):
    root, store = _enrolled(tmp_path)
    config = {**load_config(root), "send_from": "", "owner_email": ""}
    rows = reports.Rows()
    s = seqreports.report(store, reports.Period(date(2026, 10, 1), TODAY), TODAY, rows,
                          config)
    [box] = s["mailboxes"]
    assert box["from"] == "" and box["label"] == box["id"] == "default"
    assert rows.label(box["keys"]["sent"]) == "Mailbox default: sent"


# ------------------------------------------- 4 and 5. the demo sequence


def test_every_demo_email_stands_alone():
    data = tomllib.loads(datafolder.DEMO_SEQUENCES)
    [seq] = data["sequence"]
    texts = [s.get(k, "") for s in seq["step"] if s["type"] == "email"
             for k in ("subject", "body")]
    assert len(texts) == 4
    for text in texts:
        low = text.lower()
        for word in ("call", "earlier", "last note", "follow-up", "follow up", "again",
                     "my last", "reach"):
            assert word not in low, (word, text)
    bodies = [s["body"] for s in seq["step"] if s["type"] == "email"]
    assert all(b.startswith("Hi {first},\n\n") and b.endswith("\n\nAlex\n") for b in bodies)


def test_the_demo_sequence_is_in_the_editors_own_form():
    text = datafolder.DEMO_SEQUENCES
    header, block = text.split("[[sequence]]", 1)
    assert header.startswith("# ")
    seq = sequences.parse(text).get(datafolder.DEMO_SEQUENCE)
    assert "[[sequence]]" + block == seqedit.dump(sequences.table_of(seq))


def test_a_library_save_of_the_demo_changes_only_what_was_changed(tmp_path):
    root, store, _ = make_folder(tmp_path)
    (root / sequences.FILENAME).write_text(datafolder.DEMO_SEQUENCES, encoding="utf-8")
    _commit_all(root)
    sid = datafolder.DEMO_SEQUENCE
    t = sequences.table_of(sequences.load(root).get(sid))
    assert sequences.save(store, t, old_id=sid, base=sequences.fingerprint(root)) == ""
    t["name"] = "Demo: a call and two emails"
    assert sequences.save(store, t, old_id=sid, base=sequences.fingerprint(root)) == \
        f"sequences: {sid} saved"
    diff = subprocess.run(["git", "diff", "-U0", "HEAD~1", "HEAD", "--", sequences.FILENAME],
                          cwd=root, capture_output=True, text=True, check=True).stdout
    changed = [line for line in diff.splitlines()
               if line[:1] in "+-" and not line.startswith(("+++", "---"))]
    assert changed == ['-name = "Demo: call, then two emails"',
                       '+name = "Demo: a call and two emails"']


# ------------------------------------------- 6. the editor keeps its place


def test_the_editor_buttons_return_to_the_step_they_acted_on(tmp_path):
    root, store, _ = make_folder(tmp_path)
    write_trial(root)
    _commit_all(root)
    page = _client(root).get("/sequences/library/trial/edit")
    assert page.status_code == 200
    html = page.text
    n = len(sequences.load(root).get("trial").steps)
    assert n >= 3
    save = "/sequences/library/save"
    assert f'value="up:2" class="secondary" formaction="{save}#step-1"' in html
    assert f'value="remove:1" class="secondary" formaction="{save}#step-1"' in html
    assert f'value="remove:{n}" class="secondary" formaction="{save}#step-{n - 1}"' in html
    assert f'value="add" class="secondary" formaction="{save}#step-{n + 1}"' in html
    assert re.search(r'value="save"(?![^>]*formaction)', html)
    # A type, mode or text kind changed in a step refreshes the form back to that step.
    js = (Path(seqedit.__file__).parent / "static" / "sequences.js").read_text(
        encoding="utf-8")
    assert 'closest(".sequence-edit-step")' in js and '"#" + step.id' in js
    # The buttons are named "action", so form.action is a button, not the URL.
    assert not re.search(r"form\.action\s*(=|\.)", js) and 'form.setAttribute("action"' in js


def test_removing_the_only_step_returns_to_the_buttons(tmp_path):
    root, store, _ = make_folder(tmp_path)
    write_trial(root)
    _commit_all(root)
    c = _client(root)
    page = c.get("/sequences/library/new")
    assert page.status_code == 200
    assert 'formaction="/sequences/library/save#step-actions"' in page.text
    assert 'id="step-actions"' in page.text


# ------------------------------------------- 7. a failed preparation


def test_a_failed_preparation_says_prepare_again_or_decline(tmp_path, monkeypatch):
    monkeypatch.setattr(seqrun, "STEP_LOCK_WAIT", 0.0)
    root, store, _ = make_folder(tmp_path)
    prepare(root, store)
    write_trial(root, AIMIX)
    [e] = seqrun.enrol(store, seqrun.preview(store, "aimix", [WHO], now=NOW), now=NOW)
    assert e.state == "preparing"
    assert "being prepared" in sequences.editable(root, "aimix")
    e.stop_note = "preparation failed: the AI was not available"
    enrolments.write(root, e)
    why = sequences.editable(root, "aimix")
    assert "preparing failed for 1 enrolment" in why
    assert "prepare it again or decline it in Review" in why
    assert "edit it once they are in Review" not in why
    t = sequences.table_of(sequences.load(root).get("aimix"))
    t["name"] = "Changed"
    try:
        sequences.save(store, t, old_id="aimix", base=sequences.fingerprint(root))
    except SequenceProblems as exc:
        assert "preparing failed for 1 enrolment" in str(exc)
    else:
        raise AssertionError("saved while an enrolment is preparing")
    page = _client(root).get("/sequences/library/aimix/edit")
    assert "preparing failed for 1 enrolment" in page.text


# ------------------------------------------- 9. the MCP report tool says so


def test_the_mcp_report_tool_mentions_the_sequences_section(tmp_path):
    root, store, _ = make_folder(tmp_path)
    tool = {t.name: t for t in mcp.build_tools(root, store)}["report"]
    assert "Sequences" in tool.description
