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

"""Where the runner is called from: the send job and page views (sequences
phase 1, task 10)."""
import json
import subprocess
from datetime import timedelta

from hermitcrm import cli, enrolments, outreach, send, seqrun
from send_fakes import MARA, NOW, make_folder
from sequence_fakes import prepare, write_trial

WHO = "/".join(MARA)


def approved(tmp_path, config=None):
    root, store, _ = make_folder(tmp_path, config)
    prepare(root, store)
    write_trial(root)
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    return root, store, seqrun.approve(store, e.id, now=NOW)


def test_send_due_runs_sequences_even_with_sending_off(tmp_path, capsys):
    # This runs on the wall clock. It passes on any day because the approval (NOW, 16 October
    # 2026) is in the past and step 1 has no skip_after_days: the step is due whenever it runs.
    root, store, e = approved(tmp_path, {"send_enabled": False, "push_enabled": False})
    assert cli.main(["--data", str(root), "send", "due"]) == 0
    out = capsys.readouterr().out
    assert "step 1 due" in out and "sending is off" in out
    assert enrolments.get(root, e.id).steps[0].state == "due"
    assert outreach.get_item(root, e.steps[0].item).state == "ready"      # yours to send


def test_send_due_with_nothing_open_reads_no_store(tmp_path, capsys, monkeypatch):
    root, store, _ = make_folder(tmp_path, {"send_enabled": False})
    monkeypatch.setattr(seqrun, "run", lambda *a, **k: 1 / 0)
    assert cli.main(["--data", str(root), "send", "due"]) == 0
    assert "sending is off" in capsys.readouterr().out


def test_a_second_run_while_one_holds_the_lock_does_nothing(tmp_path):
    root, store, e = approved(tmp_path)
    with send.SendLock(root):
        assert seqrun.run(root, now=NOW, store=store) == [
            "another run is in progress; this one does nothing"]
    assert outreach.get_item(root, e.steps[0].item).state == "planned"
    seqrun.run(root, now=NOW, store=store)
    seqrun.run(root, now=NOW, store=store)
    assert outreach.get_item(root, e.steps[0].item).state == "queued"


def test_run_on_view_at_most_every_five_minutes_and_never_raises(tmp_path, monkeypatch):
    root, store, e = approved(tmp_path)
    calls = []
    monkeypatch.setattr(seqrun, "run", lambda *a, **k: calls.append(k.get("now")) or [])
    monkeypatch.setattr(seqrun, "due_now", lambda *a, **k: True)
    seqrun.run_on_view(store, {}, now=NOW)
    seqrun.run_on_view(store, {}, now=NOW + timedelta(minutes=4))
    seqrun.run_on_view(store, {}, now=NOW + timedelta(minutes=6))
    assert len(calls) == 2
    monkeypatch.setattr(seqrun, "run", lambda *a, **k: 1 / 0)
    seqrun.run_on_view(store, {}, now=NOW + timedelta(minutes=30))        # logged, not raised


def test_run_on_view_keeps_the_keys_of_run(tmp_path):
    root, store, e = approved(tmp_path)
    seqrun.run(root, now=NOW, store=store)
    seqrun.run_on_view(store, {}, now=NOW + timedelta(minutes=10))
    state = json.loads((send.runtime_dir(root) / seqrun.STATE_FILE).read_text(encoding="utf-8"))
    assert "head" in state and "viewed" in state


def test_a_page_view_moves_the_enrolment_on(tmp_path):
    from fastapi.testclient import TestClient
    from hermitcrm.store import load_config
    from hermitcrm.web import create_app
    from outreach_fakes import git
    root, store, e = approved(tmp_path)
    git(root, "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "setup")
    app = create_app(root, {**load_config(root), "push_enabled": False}, clock=lambda: NOW)
    app.state.setup_redirected = True
    app.state.setup_runner = lambda argv, **kw: subprocess.CompletedProcess(argv, 0, "", "")
    client = TestClient(app, follow_redirects=False)
    assert client.get("/").status_code in (200, 303)
    assert enrolments.get(root, e.id).steps[0].state == "due"
    assert outreach.get_item(root, e.steps[0].item).state == "queued"
