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


"""An out-of-office mail pauses a sequence until the return date, never twice
for the same mail, and never over a pause by the person (sequences phase 2,
task 3; format 30)."""
from datetime import date, datetime

import pytest

from hermitcrm import enrolments, migrations, outreach, seqrun
from hermitcrm.datafolder import CONFIG_DOCS
from hermitcrm.store import DEFAULT_CONFIG
from outreach_fakes import git
from send_fakes import MARA, NOW, make_folder
from sequence_fakes import prepare, write_trial

WHO = "/".join(MARA)
OOO = "<ooo1@lindenhof-data.example.com>"
BACK = date(2026, 10, 26)                      # a Monday


@pytest.fixture
def queued(tmp_path):
    """Approved on Friday 16 October; step 1 is in the send queue."""
    root, store, _ = make_folder(tmp_path)
    prepare(root, store)
    write_trial(root)
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    seqrun.approve(store, e.id, now=NOW)
    seqrun.run(root, now=NOW, store=store)
    assert outreach.get_item(root, e.steps[0].item).state == "queued"
    return root, store, enrolments.get(root, e.id)


def count(root):
    return int(git(root, "rev-list", "--count", "HEAD"))


def first(root, e):
    return outreach.get_item(root, e.steps[0].item)


def test_an_out_of_office_pauses_until_the_return_date_and_unqueues(queued):
    root, store, e = queued
    before = count(root)
    got = seqrun.pause_for_auto_reply(store, e.id, OOO, BACK, now=NOW)
    e = enrolments.get(root, e.id)
    assert got == e
    assert (e.state, e.paused_until, e.auto_replies) == ("paused", BACK, [OOO])
    assert e.stop_note == "out of office until Mon 26 Oct"
    assert first(root, e).state == "planned" and first(root, e).send_at is None
    assert count(root) == before + 1
    assert git(root, "log", "-1", "--format=%s").strip() == \
        f"sequence: {e.id} paused (out of office until 2026-10-26)"


def test_the_same_out_of_office_never_pauses_twice(queued):
    root, store, e = queued
    seqrun.pause_for_auto_reply(store, e.id, OOO, BACK, now=NOW)
    seqrun.pause(store, e.id, "mine")             # take it over, then resume by hand
    seqrun.resume(store, e.id)
    head = git(root, "rev-parse", "HEAD")
    assert seqrun.pause_for_auto_reply(store, e.id, OOO, BACK, now=NOW) is None
    assert git(root, "rev-parse", "HEAD") == head
    assert enrolments.get(root, e.id).state == "active"


def test_it_never_touches_a_pause_by_the_person(queued):
    root, store, e = queued
    seqrun.pause(store, e.id, "on holiday")
    assert seqrun.pause_for_auto_reply(store, e.id, OOO, BACK, now=NOW) is None
    e = enrolments.get(root, e.id)
    assert (e.state, e.stop_note, e.paused_until, e.auto_replies) == (
        "paused", "on holiday", None, [])


def test_pause_takes_over_an_out_of_office_pause(queued):
    root, store, e = queued
    seqrun.pause_for_auto_reply(store, e.id, OOO, BACK, now=NOW)
    seqrun.pause(store, e.id, "until I call her")
    e = enrolments.get(root, e.id)
    assert (e.state, e.paused_until, e.stop_note) == ("paused", None, "until I call her")
    seqrun.run(root, now=datetime(2026, 10, 27, 9, 0), store=store)
    assert enrolments.get(root, e.id).state == "paused"


def test_pause_all_takes_over_an_out_of_office_pause_too(queued):
    root, store, e = queued
    seqrun.pause_for_auto_reply(store, e.id, OOO, BACK, now=NOW)
    assert seqrun.pause_all(store) == [e.id]
    e = enrolments.get(root, e.id)
    assert (e.paused_until, e.stop_note) == (None, seqrun.PAUSE_ALL_NOTE)
    seqrun.run(root, now=datetime(2026, 10, 27, 9, 0), store=store)
    assert enrolments.get(root, e.id).state == "paused"
    assert seqrun.resume_all(store) == [e.id]


def test_the_engine_resumes_it_on_the_return_day_and_the_next_email_goes_out(queued):
    root, store, e = queued
    item = first(root, e)
    item.send_error = "the mail server said: try again later"     # a retry in progress
    outreach.write_item(root, item)
    seqrun.pause_for_auto_reply(store, e.id, OOO, BACK, now=NOW)
    assert first(root, e).send_error == ""
    seqrun.run(root, now=datetime(2026, 10, 25, 9, 0), store=store)        # Sunday
    assert enrolments.get(root, e.id).state == "paused"
    seqrun.run(root, now=datetime(2026, 10, 26, 9, 0), store=store)        # Monday
    e = enrolments.get(root, e.id)
    assert (e.state, e.current.due) == ("active", BACK)
    assert first(root, e).state == "queued"


def test_they_have_left_pauses_with_no_end(queued):
    root, store, e = queued
    seqrun.pause_for_auto_reply(store, e.id, OOO, None, now=NOW)
    e = enrolments.get(root, e.id)
    assert (e.state, e.paused_until) == ("paused", None)
    assert e.stop_note == "out of office: they may have left the company"
    seqrun.run(root, now=datetime(2026, 12, 1, 9, 0), store=store)
    assert enrolments.get(root, e.id).state == "paused"


def test_auto_replies_is_written_only_when_there_is_one(queued):
    root, store, e = queued
    path = root / "sequences" / f"{e.id}.md"
    text = path.read_text(encoding="utf-8")
    assert "auto_replies" not in text
    assert enrolments.to_text(enrolments.from_text(e.id, text)) == text
    seqrun.pause_for_auto_reply(store, e.id, OOO, BACK, now=NOW)
    text = path.read_text(encoding="utf-8")
    assert enrolments.from_text(e.id, text).auto_replies == [OOO]
    assert text.index("paused_until:") < text.index("auto_replies:") < text.index("batch:")
    assert enrolments.to_text(enrolments.from_text(e.id, text)) == text


def test_migration_30_changes_no_file():
    assert migrations.LATEST == 31
    m30 = {m.version: m for m in migrations.MIGRATIONS}[30]
    assert m30.glob == "sequences/*.md"
    meta = {"state": "active"}
    assert m30.apply(meta) is meta


def test_the_two_settings_have_defaults_and_help():
    assert DEFAULT_CONFIG["send_reply_scan_minutes"] == 10
    assert DEFAULT_CONFIG["sequence_ooo_days"] == 7
    assert "send_reply_scan_minutes" in CONFIG_DOCS and "sequence_ooo_days" in CONFIG_DOCS
