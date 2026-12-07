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

"""The read-only MCP tools for sequences (phase 6): list_sequences,
list_enrolments and show_enrolment. An agent may read; enrolling, approving,
moving, editing a definition and sending stay with the person."""
import re
import subprocess
from datetime import date, datetime

import pytest
from send_fakes import make_folder
from sequence_fakes import TRIAL, prepare, write_trial

from hermitcrm import enrolments, mcp, sequences
from hermitcrm.enrolments import Enrolment, StepRun
from test_mcp_read import call

NAMES = ("list_sequences", "list_enrolments", "show_enrolment")
WHOS = (("lindenhof-data", "mara-keller"), ("kestrel-metrics", "daan-visser"),
        ("ravenmoor-systems", "ines-moreau"))


def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True,
                          check=True).stdout


def enrol(root, who, *, state="active", sequence="trial", name="Trial: email, call, email, task",
          day=16, stop_reason="", stop_note="", mailbox=""):
    steps = [StepRun(1, "email", item="item-1", state="done",
                     done=datetime(2026, 10, day, 9)),
             StepRun(2, "call", wait_days=2, state="due", due=date(2026, 10, day + 2)),
             StepRun(3, "email", wait_days=3, item="item-3"),
             StepRun(4, "task", wait_days=2, title="Decide: keep or drop")]
    e = Enrolment(id=f"2026-10-{day:02d}T0900-{sequence}-{who[0]}-{who[1]}", state=state,
                  sequence=sequence, name=name, company=who[0], contact=who[1], step=2,
                  steps=steps, stop_reason=stop_reason, stop_note=stop_note, mailbox=mailbox,
                  created=datetime(2026, 10, day, 9), approved=datetime(2026, 10, day, 9))
    enrolments.write(root, e)
    return e


SHIPPED = '''
[[sequence]]
id = "welcome"
name = "Welcome: one call"

  [[sequence.step]]
  type = "call"
  brief = "Say hello."

[[sequence]]
id = "mine"
name = "Shipped version of mine"

  [[sequence.step]]
  type = "task"
  title = "Shipped"
'''


@pytest.fixture(autouse=True)
def shipped_library(monkeypatch):
    """The package ships no sequences yet; give it two, one the folder replaces."""
    monkeypatch.setattr(sequences, "default_text", lambda: SHIPPED)


@pytest.fixture
def folder(tmp_path):
    root, store, _ = make_folder(tmp_path)
    prepare(root, store)
    write_trial(root, TRIAL + '''
[[sequence]]
id = "mine"
name = "Mine: one call"

  [[sequence.step]]
  type = "call"
  brief = "Say hello."
''')
    enrol(root, WHOS[0], day=16)
    enrol(root, WHOS[1], day=17, state="paused", mailbox="default")
    enrol(root, WHOS[2], day=18, state="stopped", stop_reason="replied",
          stop_note="Said yes in the thread.")
    enrol(root, ("saltmarsh-labs", "ciaran-doyle"), day=19, sequence="gone", name="Retired one")
    git(root, "add", "-A")
    git(root, "commit", "-m", "test: enrolments")
    return root, store


@pytest.fixture
def tools(folder):
    root, store = folder
    return {t.name: t for t in mcp.build_tools(root, store)}


def test_list_sequences_names_shipped_and_own(tools):
    text, data, failed = call(tools, "list_sequences")
    assert not failed
    rows = {r["id"]: r for r in data["sequences"]}
    assert set(rows) == {"welcome", "mine", "trial"}
    assert rows["welcome"]["shipped"] is True
    assert rows["trial"]["shipped"] is False
    assert rows["mine"]["shipped"] is False          # the folder's own replaces the shipped one
    assert rows["mine"]["name"] == "Mine: one call"
    assert rows["trial"]["steps"] == ["email", "call", "email", "task"]
    assert (rows["trial"]["open"], rows["mine"]["open"], rows["welcome"]["open"]) == (2, 0, 0)
    # an id no longer in the library still counts its open enrolment, with its name
    assert data["gone"] == [{"id": "gone", "name": "Retired one", "open": 1}]
    assert data["problems"] == []
    assert "trial" in text and "Retired one" in text


def test_list_sequences_reports_the_librarys_problems(folder):
    root, store = folder
    write_trial(root, TRIAL.replace("wait_days = 3", "wait_days = 99"))
    tools = {t.name: t for t in mcp.build_tools(root, store)}
    _, data, _ = call(tools, "list_sequences")
    assert any("sequence 'trial' step 3" in p for p in data["problems"])


def test_list_enrolments_filters_by_state_and_sequence(tools):
    _, data, failed = call(tools, "list_enrolments")
    assert not failed and data["state"] == "open" and data["total"] == 3
    assert {r["state"] for r in data["items"]} == {"active", "paused"}
    first = next(r for r in data["items"] if r["contact"] == "mara-keller")
    assert first == {"id": "2026-10-16T0900-trial-lindenhof-data-mara-keller",
                     "state": "active", "sequence": "trial", "company": "lindenhof-data",
                     "contact": "mara-keller", "step": 2,
                     "next": {"type": "call", "due": "2026-10-18"}, "mailbox": ""}
    _, data, _ = call(tools, "list_enrolments", state="all")
    assert data["total"] == 4
    _, data, _ = call(tools, "list_enrolments", state="stopped")
    assert [r["contact"] for r in data["items"]] == ["ines-moreau"]
    _, data, _ = call(tools, "list_enrolments", state="all", sequence="gone")
    assert [r["contact"] for r in data["items"]] == ["ciaran-doyle"]
    _, data, _ = call(tools, "list_enrolments", state="paused")
    assert data["items"][0]["mailbox"] == "default"
    text, _, failed = call(tools, "list_enrolments", state="sent")
    assert failed and "state is one of" in text


def test_list_enrolments_pages(tools):
    _, first, _ = call(tools, "list_enrolments", state="all", limit=3)
    assert len(first["items"]) == 3 and first["total"] == 4 and first["next_cursor"]
    _, second, _ = call(tools, "list_enrolments", state="all", limit=3,
                        cursor=first["next_cursor"])
    ids = [r["id"] for r in first["items"] + second["items"]]
    assert len(ids) == len(set(ids)) == 4 and "next_cursor" not in second


def test_show_enrolment_has_every_step(tools):
    eid = "2026-10-18T0900-trial-ravenmoor-systems-ines-moreau"
    text, data, failed = call(tools, "show_enrolment", id=eid)
    assert not failed
    assert (data["state"], data["stop_reason"], data["stop_note"]) == (
        "stopped", "replied", "Said yes in the thread.")
    assert [(s["n"], s["type"], s["state"]) for s in data["steps"]] == [
        (1, "email", "done"), (2, "call", "due"), (3, "email", "pending"),
        (4, "task", "pending")]
    one, two = data["steps"][:2]
    assert one["done"].startswith("2026-10-18T09:00") and one["item"] == "item-1"
    assert two["due"] == "2026-10-20" and two["done"] == ""
    assert "Said yes in the thread." in text and "show_outreach" in text


def test_a_bad_enrolment_id_is_a_tool_error(tools):
    for bad in ("../config", "a/b", "..", "", "no-such-enrolment"):
        text, data, failed = call(tools, "show_enrolment", id=bad)
        assert failed and data is None, bad


def test_the_sequence_tools_only_read(folder, tools):
    root, _ = folder
    eid = "2026-10-16T0900-trial-lindenhof-data-mara-keller"

    def state():
        own = {p.name: p.read_bytes() for p in (root / ".git").iterdir()
               if p.is_file() and p.name.startswith("hermitcrm")}
        return git(root, "rev-parse", "HEAD"), git(root, "status", "--porcelain"), own

    before = state()
    assert before[1] == ""
    for name, args in (("list_sequences", {}), ("list_enrolments", {"state": "all"}),
                       ("show_enrolment", {"id": eid})):
        _, _, failed = call(tools, name, **args)
        assert not failed and state() == before, name


def test_only_these_tools_name_a_sequence_or_enrolment(tools):
    named = {n for n in tools if re.search(r"sequence|enrolment", n)}
    assert named == set(NAMES)
    for name in NAMES:
        assert tools[name].annotations == mcp.READS, name
        assert tools[name].title and tools[name].output_schema, name


def test_sequences_toml_is_not_writable_over_mcp():
    assert "sequences.toml" not in mcp.WRITABLE
    assert not any("sequence" in w for w in mcp.WRITABLE)
