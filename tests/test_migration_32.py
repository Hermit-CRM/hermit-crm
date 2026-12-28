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

"""Format 32: existing folders' CLAUDE.md and AGENTS.md learn that an agent moves an
enrolment to another mailbox only when asked, and never with `--checked`. Only the
exact old bullets are replaced, once; a file the person edited is left alone."""

import difflib

from hermitcrm import datafolder, migrations
from hermitcrm.datafolder import (AGENT_RULES, AGENT_SEQUENCE_RULES,
                                  AGENT_SEQUENCE_RULES_OLD_BULLETS, init_folder)

NAMES = ("CLAUDE.md", "AGENTS.md")
NEW = AGENT_SEQUENCE_RULES[AGENT_SEQUENCE_RULES.index("- A sequence"):
                           AGENT_SEQUENCE_RULES.index("- You may edit")]
OLD = AGENT_SEQUENCE_RULES_OLD_BULLETS
OLD_RULES = AGENT_RULES.replace(NEW, OLD)


def run(root, write=True):
    return migrations.m32_agent_sequence_move(root, {}, write)


def put(root, text, names=NAMES):
    root.mkdir(parents=True, exist_ok=True)
    for n in names:
        (root / n).write_bytes(text.encode("utf-8"))


def read(root, n="CLAUDE.md"):
    return (root / n).read_bytes().decode("utf-8")


def test_the_new_bullets_are_part_of_the_rules():
    assert NEW in AGENT_RULES and OLD not in AGENT_RULES
    assert OLD in OLD_RULES and OLD_RULES != AGENT_RULES
    assert "`move`" in NEW and "never `sequence move --checked`" in NEW
    assert "move" not in OLD


def test_the_old_bullets_are_replaced(tmp_path):
    put(tmp_path, OLD_RULES)
    assert run(tmp_path) == list(NAMES)
    for n in NAMES:
        diff = [d for d in difflib.ndiff(OLD_RULES.splitlines(), read(tmp_path, n).splitlines())
                if d[0] in "+-"]
        assert {d[2:] for d in diff if d[0] == "-"} <= set(OLD.splitlines())
        assert {d[2:] for d in diff if d[0] == "+"} <= set(NEW.splitlines())
        assert read(tmp_path, n) == AGENT_RULES


def test_a_second_run_changes_nothing(tmp_path):
    put(tmp_path, OLD_RULES)
    run(tmp_path)
    assert run(tmp_path) == []
    assert read(tmp_path) == AGENT_RULES


def test_an_edited_bullet_is_left_alone(tmp_path):
    edited = OLD_RULES.replace("only when the person asks", "only when Alex Example asks")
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
    (tmp_path / ".hermitcrm-format").write_text("31\n")
    (tmp_path / "companies").mkdir()
    out = migrations.dry_run(tmp_path)
    assert "32. agents move an enrolment to another mailbox only when asked" in out
    assert "     CLAUDE.md" in out and "     AGENTS.md" in out


def test_a_folder_at_format_31_gets_the_new_bullets(tmp_path):
    root = init_folder(tmp_path / "crm")
    put(root, OLD_RULES)
    (root / ".hermitcrm-format").write_text("31\n")
    migrations.ensure_current(root)
    for n in NAMES:
        text = read(root, n)
        assert text.count(NEW) == 1 and OLD not in text
        assert text == AGENT_RULES


def test_a_folder_at_format_28_ends_with_the_new_bullets_once(tmp_path):
    root = init_folder(tmp_path / "crm")
    # An agent file as format 28 wrote it: no sequence rules yet (m29 writes the
    # current ones, m31 swaps the send bullet, and m32 then has nothing to do).
    send_new = datafolder.AGENT_SEND_RULES[datafolder.AGENT_SEND_RULES.index("- Never change"):
                                           datafolder.AGENT_SEND_RULES.index("- Pause is")]
    older = AGENT_RULES.replace("\n" + AGENT_SEQUENCE_RULES, "").replace(
        send_new, datafolder.AGENT_SEND_RULES_OLD_LINE)
    assert "`hermitcrm sequence`" not in older
    put(root, older)
    (root / ".hermitcrm-format").write_text("28\n")
    migrations.ensure_current(root)
    for n in NAMES:
        text = read(root, n)
        assert text.count(NEW) == 1 and OLD not in text


def test_a_new_folder_already_has_the_new_bullets(tmp_path):
    root = init_folder(tmp_path / "crm")
    for n in NAMES:
        assert read(root, n).count(NEW) == 1 and OLD not in read(root, n)
    assert migrations.pending(root) == []


def test_migration_32_is_registered():
    assert migrations.LATEST >= 32
    by = {m.version: m for m in migrations.MIGRATIONS}
    assert by[32].glob == "CLAUDE.md" and by[32].folder is migrations.m32_agent_sequence_move
