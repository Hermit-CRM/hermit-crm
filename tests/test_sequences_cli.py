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

"""`hermitcrm sequence`, `hermitcrm check` and `hermitcrm doctor` on sequences."""

import json

from hermitcrm import cli, doctor, enrolments, mailscan, outreach, send, seqrun
from hermitcrm.setup import set_config_values
from hermitcrm.store import load_config
from send_fakes import MARA, NOW, make_folder
from sequence_fakes import prepare, write_trial

WHO = "/".join(MARA)


def hermit(root, *args):
    return cli.main(["--data", str(root), *args])


def folder(tmp_path):
    root, store, _ = make_folder(tmp_path)
    prepare(root, store)
    write_trial(root)
    return root, store


def test_enrol_and_approve_from_the_command_line(tmp_path, capsys):
    # cli.main has no clock seam, so this runs on the wall clock: assert nothing that
    # depends on the weekday (on a Saturday step 1 is not due until Monday).
    root, store = folder(tmp_path)
    assert hermit(root, "sequence", "list") == 0
    assert ("trial | Trial: email, call, email, task | 4 steps: email, call, email, task"
            in capsys.readouterr().out)
    assert hermit(root, "sequence", "enrol", "trial", "--contact", WHO, "--dry-run") == 0
    assert f"in: {WHO}" in capsys.readouterr().out and enrolments.every(root) == []
    assert hermit(root, "sequence", "enrol", "trial", "--contact", WHO) == 0
    eid = enrolments.every(root)[0].id
    assert f"enrolled: {eid}" in capsys.readouterr().out
    assert hermit(root, "sequence", "review") == 0
    assert eid in capsys.readouterr().out
    assert hermit(root, "sequence", "review", eid) == 0
    assert "A question about" in capsys.readouterr().out
    assert hermit(root, "sequence", "approve", eid) == 0
    assert f"approved: {eid}" in capsys.readouterr().out
    assert enrolments.get(root, eid).state == "active"
    assert hermit(root, "sequence", "show", eid) == 0
    assert "step 2 | call" in capsys.readouterr().out
    assert hermit(root, "sequence", "stop", eid, "--note", "enough") == 0
    assert enrolments.get(root, eid).stop_reason == "manual"
    capsys.readouterr()
    assert hermit(root, "sequence", "show", eid) == 0
    shown = capsys.readouterr().out.splitlines()[0]
    assert shown.endswith("| stopped | at step 1 of 4 | manual: enough") and "due" not in shown
    assert hermit(root, "check") == 0


def test_run_status_pause_all_with_a_fixed_approval_day(tmp_path, capsys):
    # Enrolled and approved through the seam on Friday 16 October 2026, which is in
    # the past, so on any day this test runs step 1 is due.
    root, store = folder(tmp_path)
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    seqrun.approve(store, e.id, now=NOW)
    assert hermit(root, "sequence", "run") == 0
    assert "step 1 due" in capsys.readouterr().out
    assert hermit(root, "sequence", "status") == 0
    assert f"{e.id} | active | step 1 of 4 (email)" in capsys.readouterr().out
    assert hermit(root, "sequence", "pause", "--all") == 0
    assert "paused 1 enrolment" in capsys.readouterr().out
    assert enrolments.get(root, e.id).state == "paused"
    assert outreach.get_item(root, e.steps[0].item).state == "planned"       # out of the queue
    assert hermit(root, "sequence", "resume", "--all") == 0
    assert enrolments.get(root, e.id).state == "active"


def test_reapprove_shows_before_it_stamps(tmp_path, capsys):
    root, store = folder(tmp_path)
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    seqrun.approve(store, e.id, now=NOW)
    path = root / "outreach" / f"{e.steps[0].item}.md"
    path.write_text(path.read_text(encoding="utf-8").replace("handle onboarding",
                                                             "handle billing"),
                    encoding="utf-8")
    assert hermit(root, "sequence", "reapprove", e.id) == 1
    shown = capsys.readouterr().err
    assert "handle billing" in shown and "To: " in shown
    assert len(seqrun.changed_items(store, e.id)) == 1                       # nothing stamped yet
    code = shown.rsplit("--yes ", 1)[1].split()[0]
    # changed again after it was shown: the code no longer fits, nothing is stamped
    path.write_text(path.read_text(encoding="utf-8").replace("handle billing", "handle payroll"),
                    encoding="utf-8")
    assert hermit(root, "sequence", "reapprove", e.id, "--yes", code) == 1
    assert "changed again" in capsys.readouterr().err
    assert len(seqrun.changed_items(store, e.id)) == 1
    assert hermit(root, "sequence", "reapprove", e.id) == 1
    code = capsys.readouterr().err.rsplit("--yes ", 1)[1].split()[0]
    assert hermit(root, "sequence", "reapprove", e.id, "--yes", code) == 0
    assert seqrun.changed_items(store, e.id) == []


def test_reapprove_leaves_a_pause_alone_and_resume_all_still_finds_it(tmp_path, capsys):
    root, store = folder(tmp_path)
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    seqrun.approve(store, e.id, now=NOW)
    assert hermit(root, "sequence", "pause", "--all") == 0
    capsys.readouterr()
    assert hermit(root, "sequence", "reapprove", e.id) == 0           # nothing changed
    assert (f"nothing changed outside the app; {e.id} is paused; resume it with hermitcrm "
            f"sequence resume {e.id}") in capsys.readouterr().out
    assert enrolments.get(root, e.id).state == "paused"
    path = root / "outreach" / f"{e.steps[0].item}.md"
    path.write_text(path.read_text(encoding="utf-8").replace("handle onboarding",
                                                             "handle billing"),
                    encoding="utf-8")
    assert hermit(root, "sequence", "reapprove", e.id) == 1
    code = capsys.readouterr().err.rsplit("--yes ", 1)[1].split()[0]
    assert hermit(root, "sequence", "reapprove", e.id, "--yes", code) == 0
    out = capsys.readouterr().out
    assert f"still paused: {seqrun.PAUSE_ALL_NOTE}; resume it with hermitcrm sequence resume {e.id}" in out
    after = enrolments.get(root, e.id)
    assert (after.state, after.stop_note) == ("paused", seqrun.PAUSE_ALL_NOTE)
    assert outreach.get_item(root, e.steps[0].item).state == "planned"   # nothing queued
    assert hermit(root, "sequence", "resume", "--all") == 0
    assert enrolments.get(root, e.id).state == "active"


def test_errors_are_one_plain_line(tmp_path, capsys):
    root, store = folder(tmp_path)
    assert hermit(root, "sequence", "approve", "no-such-enrolment") == 1
    assert capsys.readouterr().err.startswith("error: ")       # non-zero results go to stderr
    assert hermit(root, "sequence", "enrol", "nope", "--contact", WHO) == 1
    assert "no sequence 'nope'" in capsys.readouterr().err
    assert hermit(root, "sequence", "enrol", "trial", "--contact", "no-such/person") == 1
    assert "out: no-such/person: not in the CRM" in capsys.readouterr().err
    assert hermit(root, "sequence", "stop", "no-such-enrolment") == 1
    assert capsys.readouterr().err.startswith("error: ")
    assert hermit(root, "sequence", "pause") == 1
    assert "--all" in capsys.readouterr().err


def test_validate(tmp_path, capsys):
    root, store = folder(tmp_path)
    assert hermit(root, "sequence", "validate") == 0
    assert "sequences.toml is fine" in capsys.readouterr().out
    write_trial(root, "[[sequence]\n")
    assert hermit(root, "sequence", "validate") == 1
    assert "sequences.toml" in capsys.readouterr().err


def test_check_names_an_item_whose_sequence_is_gone(tmp_path):
    root, store = folder(tmp_path)
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    assert seqrun.problems(root) == []
    (root / e.path).unlink()
    assert any(e.id in p and "missing" in p for p in seqrun.problems(root))


def test_check_names_an_enrolment_whose_item_is_gone(tmp_path):
    root, store = folder(tmp_path)
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    (root / "outreach" / f"{e.steps[0].item}.md").unlink()
    assert any(e.path in p and "does not exist" in p for p in seqrun.problems(root))


def _doctor(root, tmp_path, **kw):
    class Enricher:
        available, provider_name = True, "claude"

    base = dict(env={}, which=lambda n: "/usr/bin/git", platform="linux",
                home=tmp_path / "home", enricher=Enricher(),
                update_fetcher=lambda: "0.0.1", update_cache=tmp_path / "update.json")
    base.update(kw)
    return {c.name: c for c in doctor.run_checks(root, **base)}


def test_doctor_warns_when_nothing_will_send_an_approved_email(tmp_path):
    root, store = folder(tmp_path)
    assert "sequences" not in _doctor(root, tmp_path)          # no enrolment yet: no line
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    line = _doctor(root, tmp_path)["sequences"]
    assert (line.status, line.detail) == ("ok", "0 active, 1 to review, 0 paused")
    seqrun.approve(store, e.id, now=NOW)
    line = _doctor(root, tmp_path)["sequences"]               # the send job is not installed
    assert line.status == "warn" and "nothing will send" in line.detail
    seqrun.pause(store, e.id)
    line = _doctor(root, tmp_path)["sequences"]
    assert line.status == "warn" and "hermitcrm sequence status says why" in line.detail


def _replies_line(root, sched=None):
    rows = []
    doctor.sequence_checks(lambda *row: rows.append(row), root, load_config(root),
                           sched if sched is not None else {"send_installed": True})
    return {name: (status, detail) for name, status, detail in rows}.get("sequence replies")


def test_doctor_says_why_replies_are_not_read(tmp_path):
    root, store = folder(tmp_path)
    assert "sequence replies" not in _doctor(root, tmp_path)   # nothing open: no line
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    line = _doctor(root, tmp_path)["sequence replies"]          # the send job is not installed
    assert line.status == "warn" and "the send job is not installed" in line.detail
    assert "a reply stops a sequence only once it is logged" in line.detail
    set_config_values(root / "config.toml", {"send_imap_host": ""})
    status, detail = _replies_line(root)
    assert status == "warn" and "send_imap_host is empty" in detail
    set_config_values(root / "config.toml", {"send_imap_host": "imap.mail.example.com",
                                             "send_reply_scan_minutes": 0})
    status, detail = _replies_line(root)
    assert status == "warn" and "the scan is switched off (send_reply_scan_minutes = 0)" in detail
    set_config_values(root / "config.toml", {"send_reply_scan_minutes": 10})
    send.SendState.load(root).pause(send.AUTH, "535 no", NOW)
    status, detail = _replies_line(root)
    assert status == "warn" and "the login was refused" in detail
    send.SendState.load(root).resume()
    (send.runtime_dir(root) / mailscan.CURSOR_FILE).write_text(json.dumps(
        {"sam@mail.example.com": {"folder": "INBOX", "scan": "2026-10-19T10:00"}}))
    status, detail = _replies_line(root)
    assert status == "warn" and "no All Mail folder" in detail
    assert "replies moved out of the inbox before the scan are not seen" in detail
    seqrun.stop(store, e.id)
    assert _replies_line(root) is None


def test_doctor_says_when_the_mailbox_was_read(tmp_path):
    root, store = folder(tmp_path)
    seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    assert _replies_line(root) == ("ok", "not read yet; the send job reads it every 10 minutes")
    (send.runtime_dir(root) / mailscan.CURSOR_FILE).write_text(json.dumps(
        {"sam@mail.example.com": {"folder": "[Gmail]/All Mail", "scan": "2026-10-19T10:00"}}))
    assert _replies_line(root) == ("ok", "read 2026-10-19 10:00 ([Gmail]/All Mail)")
