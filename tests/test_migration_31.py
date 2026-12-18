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

"""Format 31: existing folders' CLAUDE.md and AGENTS.md learn that the
`mailboxes` list in config.toml is the person's. Only the exact old bullet is
replaced, once; a file the person edited is left alone."""

import difflib

import pytest

from hermitcrm import datafolder, migrations
from hermitcrm.datafolder import (AGENT_RULES, AGENT_SEND_RULES, AGENT_SEND_RULES_M31_LINE,
                                  AGENT_SEND_RULES_OLD_LINE, init_folder)

NAMES = ("CLAUDE.md", "AGENTS.md")
# m31 writes its own frozen bullet; m33 later swaps that for the current one.
CURRENT = AGENT_SEND_RULES[AGENT_SEND_RULES.index("- Never change"):
                           AGENT_SEND_RULES.index("- Pause is")]
NEW = AGENT_SEND_RULES_M31_LINE
OLD = AGENT_SEND_RULES_OLD_LINE
OLD_RULES = AGENT_RULES.replace(CURRENT, OLD)
M31_RULES = AGENT_RULES.replace(CURRENT, NEW)


def run(root, write=True):
    return migrations.m31_agent_mailboxes(root, {}, write)


def put(root, text, names=NAMES):
    root.mkdir(parents=True, exist_ok=True)
    for n in names:
        (root / n).write_bytes(text.encode("utf-8"))


def read(root, n="CLAUDE.md"):
    return (root / n).read_bytes().decode("utf-8")


def test_the_new_bullet_is_part_of_the_rules():
    assert CURRENT in AGENT_RULES and OLD not in AGENT_RULES and NEW not in AGENT_RULES
    assert OLD in OLD_RULES and OLD_RULES != AGENT_RULES
    assert NEW in M31_RULES and M31_RULES != AGENT_RULES
    assert "mailboxes" in NEW and "mailboxes" in CURRENT


def test_m31s_bullet_is_frozen():
    """m31's output never changes when the current rules do (migration 33)."""
    assert NEW == ("- Never change the `send_*` and `linkedin_*` settings or the `mailboxes` "
                   "list in\n  config.toml, the sending passwords, `outreach/suppressed.toml` "
                   "or\n  `.git/hermitcrm-send.json` without being asked.\n")


def test_the_old_bullet_is_replaced(tmp_path):
    put(tmp_path, OLD_RULES)
    assert run(tmp_path) == list(NAMES)
    for n in NAMES:
        diff = [d for d in difflib.ndiff(OLD_RULES.splitlines(), read(tmp_path, n).splitlines())
                if d[0] in "+-"]
        assert [d for d in diff if d[0] == "-"] == ["- " + l for l in OLD.splitlines()]
        assert [d for d in diff if d[0] == "+"] == ["+ " + l for l in NEW.splitlines()]
        assert read(tmp_path, n) == M31_RULES


def test_a_second_run_changes_nothing(tmp_path):
    put(tmp_path, OLD_RULES)
    run(tmp_path)
    assert run(tmp_path) == []
    assert read(tmp_path) == M31_RULES


def test_an_edited_bullet_is_left_alone(tmp_path):
    edited = OLD_RULES.replace("without being asked", "unless Alex Example says so")
    put(tmp_path, edited)
    assert run(tmp_path) == []
    assert read(tmp_path) == edited


def test_old_and_new_both_present_is_left_alone(tmp_path):
    both = OLD_RULES + "\n## Mine\n" + NEW
    put(tmp_path, both)
    assert run(tmp_path) == []
    assert read(tmp_path) == both


def test_a_crlf_file_is_left_alone(tmp_path):
    crlf = OLD_RULES.replace("\n", "\r\n")
    put(tmp_path, crlf)
    assert run(tmp_path) == []
    assert read(tmp_path) == crlf


def test_twice_present_is_replaced_once(tmp_path):
    twice = OLD_RULES + "\n## Mine\n" + OLD
    put(tmp_path, twice)
    assert run(tmp_path) == list(NAMES)
    out = read(tmp_path)
    assert out.count(NEW) == 1 and out.count(OLD) == 1
    assert out.endswith("## Mine\n" + OLD)


def test_a_folder_without_the_files_is_fine(tmp_path):
    assert run(tmp_path) == []
    put(tmp_path, OLD_RULES, names=("AGENTS.md",))
    assert run(tmp_path) == ["AGENTS.md"]
    assert not (tmp_path / "CLAUDE.md").exists()


def test_a_dry_run_lists_both_files_and_writes_none(tmp_path):
    put(tmp_path, OLD_RULES)
    assert run(tmp_path, write=False) == list(NAMES)
    assert read(tmp_path) == OLD_RULES


def test_the_dry_run_report_lists_both_files(tmp_path):
    put(tmp_path, OLD_RULES)
    (tmp_path / ".hermitcrm-format").write_text("30\n")
    (tmp_path / "companies").mkdir()
    out = migrations.dry_run(tmp_path)
    assert "31. agents learn that the mailboxes list is the person's" in out
    assert "     CLAUDE.md" in out and "     AGENTS.md" in out


def test_a_folder_at_format_13_ends_with_the_new_bullet_once(tmp_path):
    root = init_folder(tmp_path / "crm")
    # An agent file as format 13 wrote it: no sending, no sequence rules.
    older = OLD_RULES.replace(AGENT_SEND_RULES.replace(CURRENT, OLD), "")
    older = older.replace(datafolder.AGENT_SEQUENCE_RULES, "")
    assert "hermitcrm help sending" not in older
    put(root, older)
    (root / ".hermitcrm-format").write_text("13\n")
    migrations.ensure_current(root)
    for n in NAMES:
        text = read(root, n)
        assert text.count(CURRENT) == 1 and OLD not in text and NEW not in text


def test_a_new_folder_already_has_the_new_bullet(tmp_path):
    root = init_folder(tmp_path / "crm")
    for n in NAMES:
        assert read(root, n).count(CURRENT) == 1 and OLD not in read(root, n)
    assert migrations.pending(root) == []


def test_migration_31_is_registered():
    assert migrations.LATEST >= 31
    by = {m.version: m for m in migrations.MIGRATIONS}
    assert by[31].glob == "CLAUDE.md" and by[31].folder is migrations.m31_agent_mailboxes
