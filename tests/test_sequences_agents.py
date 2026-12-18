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

"""Agents and sequences: the rules in CLAUDE.md and AGENTS.md (migration 29),
and the MCP undo tool, which leaves a sequence's commits to the person."""

from hermitcrm import datafolder, enrolments, mcp, migrations, seqrun, suppress
from outreach_fakes import git
from send_fakes import MARA, NOW, make_folder
from sequence_fakes import prepare, write_trial

WHO = "/".join(MARA)


def test_the_rules_are_in_a_new_folder_and_say_the_two_things_that_matter():
    assert datafolder.AGENT_SEQUENCE_RULES in datafolder.AGENT_RULES
    text = datafolder.AGENT_SEQUENCE_RULES
    assert "never approve or reapprove" in text and "sequences.toml" in text


def test_the_rules_name_move_only_when_asked_and_never_checked():
    text = datafolder.AGENT_SEQUENCE_RULES
    asked = text[text.index("- You enrol"):text.index("- You may edit")]
    assert "`move`" in asked and "only when the person asks" in asked
    assert "never `sequence move --checked`" in text
    assert datafolder.AGENT_SEQUENCE_RULES_OLD_BULLETS not in text


def test_migration_29_adds_them_once_to_the_files_that_exist(tmp_path):
    (tmp_path / "CLAUDE.md").write_text("# Rules\n\nSomething of the user's own.\n",
                                        encoding="utf-8")
    assert migrations.m29_agent_sequences(tmp_path, {}, write=False) == ["CLAUDE.md"]
    assert "hermitcrm sequence" not in (tmp_path / "CLAUDE.md").read_text(encoding="utf-8")
    assert migrations.m29_agent_sequences(tmp_path, {}, write=True) == ["CLAUDE.md"]
    text = (tmp_path / "CLAUDE.md").read_text(encoding="utf-8")
    assert "Something of the user's own." in text and "never approve or reapprove" in text
    assert migrations.m29_agent_sequences(tmp_path, {}, write=True) == []        # idempotent
    assert not (tmp_path / "AGENTS.md").exists()
    assert migrations.LATEST >= 29              # 30: out-of-office mail on enrolments


def test_migration_29_writes_the_current_rules_and_32_then_leaves_them(tmp_path):
    (tmp_path / "CLAUDE.md").write_text("# Rules\n", encoding="utf-8")
    migrations.m29_agent_sequences(tmp_path, {}, write=True)
    text = (tmp_path / "CLAUDE.md").read_text(encoding="utf-8")
    assert datafolder.AGENT_SEQUENCE_RULES in text
    assert migrations.m32_agent_sequence_move(tmp_path, {}, write=True) == []
    assert (tmp_path / "CLAUDE.md").read_text(encoding="utf-8") == text


def _tools(root, store):
    return {t.name: t for t in mcp.build_tools(root, store)}


def _call(tools, tool, **arguments):
    message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
               "params": {"name": tool, "arguments": arguments}}
    payload = mcp.handle(message, tools)["result"]
    return payload["content"][0]["text"], bool(payload.get("isError"))


def _commit_all(root, message="setup"):
    git(root, "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", message)


def _stopped(tmp_path):
    root, store, _ = make_folder(tmp_path)
    prepare(root, store)
    write_trial(root)
    _commit_all(root)
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    seqrun.approve(store, e.id, now=NOW)
    seqrun.stop(store, e.id)
    return root, store, e


def test_undo_refuses_a_sequence_commit_and_the_enrolment_stays_stopped(tmp_path):
    root, store, e = _stopped(tmp_path)
    sha = git(root, "rev-parse", "HEAD").strip()
    assert git(root, "log", "-1", "--format=%s").startswith("sequence:")
    text, failed = _call(_tools(root, store), "undo", sha=sha[:7])
    assert failed and text == mcp.UNDO_SEQUENCE
    assert git(root, "rev-parse", "HEAD").strip() == sha
    assert enrolments.get(root, e.id).state == "stopped"


def test_undo_refuses_an_opt_out_commit(tmp_path):
    root, store, _ = make_folder(tmp_path)
    _commit_all(root)
    (root / suppress.FILE).parent.mkdir(parents=True, exist_ok=True)
    (root / suppress.FILE).write_text('[[entry]]\nemail = "x@example.com"\n', encoding="utf-8")
    _commit_all(root, "outreach: opt out x@example.com")
    text, failed = _call(_tools(root, store), "undo", sha=git(root, "rev-parse", "HEAD").strip())
    assert failed and text == mcp.UNDO_SEQUENCE


def test_undo_still_takes_an_ordinary_commit_back(tmp_path):
    root, store, _ = _stopped(tmp_path)
    store.create_interaction(MARA[0], "note", "", body="Ordinary note\n")
    sha = git(root, "rev-parse", "HEAD").strip()
    text, failed = _call(_tools(root, store), "undo", sha=sha)
    assert not failed and "Undone in a new commit" in text, text
    assert git(root, "rev-parse", "HEAD").strip() != sha
