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


"""The enrolment file (sequences/<id>.md): same data, same bytes; a broken file
is reported and left out."""

from datetime import date, datetime

import pytest

from hermitcrm import cli, enrolments
from hermitcrm.enrolments import Enrolment, StepRun
from hermitcrm.models import ValidationError

NOW = datetime(2026, 10, 16, 9, 0)


def sample(**kw):
    return Enrolment(id="2026-10-16T0900-trial-lindenhof-data-mara-keller", state="active",
                     sequence="trial", name="Trial", company="lindenhof-data",
                     contact="mara-keller", language="en", call_stops=["conversation"],
                     step=2, created=NOW, approved=NOW,
                     steps=[StepRun(1, "email", item="i1", state="done", due=date(2026, 10, 16),
                                    done=datetime(2026, 10, 16, 9, 40), by="2026-10-16T0940-email-out-mara-keller"),
                            StepRun(2, "call", wait_days=2, skip_after_days=2, brief="Ask: who?")],
                     **kw)


def test_same_data_same_bytes_and_every_key_is_written():
    text = enrolments.to_text(sample())
    assert enrolments.to_text(enrolments.from_text("x", text)) == text
    keys = [line.split(":")[0] for line in text.splitlines() if line and line[0].isalpha()]
    assert keys == list(enrolments.KEYS)
    assert text.count("\n  - {") == 2                 # one flow map per step and line


def test_round_trip_keeps_the_steps():
    back = enrolments.from_text("x", enrolments.to_text(sample(paused_until=date(2026, 10, 30))))
    assert back.steps[0].done == datetime(2026, 10, 16, 9, 40) and back.steps[0].due == date(2026, 10, 16)
    assert back.steps[1].brief == "Ask: who?" and back.steps[1].skip_after_days == 2
    assert back.paused_until == date(2026, 10, 30) and back.current.n == 2 and back.is_open


def test_unknown_state_is_refused():
    with pytest.raises(ValidationError):
        enrolments.from_text("x", enrolments.to_text(sample()).replace("state: active", "state: napping"))


def test_write_get_every_and_ids(tmp_path):
    e = sample()
    assert enrolments.write(tmp_path, e) == f"sequences/{e.id}.md"
    assert enrolments.get(tmp_path, e.id).company == "lindenhof-data"
    again = enrolments.new_id(tmp_path, NOW, "trial", "lindenhof-data", "mara-keller")
    assert again == e.id + "-2"
    assert [x.id for x in enrolments.every(tmp_path)] == [e.id]
    assert [x.id for x in enrolments.open_for(tmp_path, "lindenhof-data")] == [e.id]
    assert enrolments.open_for(tmp_path, "lindenhof-data", "someone-else") == []
    assert enrolments.get(tmp_path, "../config") is None
    assert enrolments.any_open(tmp_path)
    e.state = "finished"
    enrolments.write(tmp_path, e)
    assert not enrolments.any_open(tmp_path)


def test_a_broken_file_is_a_problem_and_is_left_out(tmp_path):
    enrolments.write(tmp_path, sample())
    (tmp_path / "sequences" / "bad.md").write_text("---\nstate: napping\n---\n", encoding="utf-8")
    assert len(enrolments.every(tmp_path)) == 1
    assert any("sequences/bad.md" in p for p in enrolments.problems(tmp_path))


def test_check_names_a_broken_enrolment_file(tmp_path, capsys):
    from outreach_fakes import demo
    root, _ = demo(tmp_path)
    (root / "sequences").mkdir()
    (root / "sequences" / "bad.md").write_text("---\nstate: napping\n---\n", encoding="utf-8")
    assert cli.main(["--data", str(root), "check"]) == 1
    out = capsys.readouterr()
    assert "sequences/bad.md" in out.out + out.err
