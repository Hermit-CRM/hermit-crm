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

"""Format 33: open tracking. Outreach items may record track_token, opens, opened
and open_last (absent until used: no item file changes). Existing folders'
CLAUDE.md and AGENTS.md learn that the `tracking_*` settings and the relay secret
are the person's. Only the exact bullet migration 31 wrote is replaced, once; a
file the person edited is left alone."""

import difflib

from hermitcrm import migrations
from hermitcrm.datafolder import (AGENT_RULES, AGENT_SEND_RULES, AGENT_SEND_RULES_M31_LINE,
                                  AGENT_SEND_RULES_OLD_LINE, init_folder)

NAMES = ("CLAUDE.md", "AGENTS.md")
NEW = AGENT_SEND_RULES[AGENT_SEND_RULES.index("- Never change"):
                       AGENT_SEND_RULES.index("- Pause is")]
OLD = AGENT_SEND_RULES_M31_LINE
OLD_RULES = AGENT_RULES.replace(NEW, OLD)


def run(root, write=True):
    return migrations.m33_agent_tracking(root, {}, write)


def put(root, text, names=NAMES):
    root.mkdir(parents=True, exist_ok=True)
    for n in names:
        (root / n).write_bytes(text.encode("utf-8"))


def read(root, n="CLAUDE.md"):
    return (root / n).read_bytes().decode("utf-8")


def test_the_new_bullet_names_the_tracking_settings_and_secret():
    assert NEW in AGENT_RULES and OLD not in AGENT_RULES
    assert OLD in OLD_RULES and OLD_RULES != AGENT_RULES
    assert "`tracking_*`" in NEW and "`tracking_secret`" in NEW and "mailboxes" in NEW
    assert "`track_opens`" in NEW
    assert "tracking" not in OLD and NEW not in OLD and OLD not in NEW


def test_the_old_bullet_is_replaced(tmp_path):
    put(tmp_path, OLD_RULES)
    assert run(tmp_path) == list(NAMES)
    for n in NAMES:
        diff = [d for d in difflib.ndiff(OLD_RULES.splitlines(), read(tmp_path, n).splitlines())
                if d[0] in "+-"]
        assert [d for d in diff if d[0] == "-"] == ["- " + l for l in OLD.splitlines()]
        assert [d for d in diff if d[0] == "+"] == ["+ " + l for l in NEW.splitlines()]
        assert read(tmp_path, n) == AGENT_RULES


def test_a_second_run_changes_nothing(tmp_path):
    put(tmp_path, OLD_RULES)
    run(tmp_path)
    assert run(tmp_path) == []
    assert read(tmp_path) == AGENT_RULES


def test_an_edited_bullet_a_crlf_file_and_both_present_are_left_alone(tmp_path):
    for text in (OLD_RULES.replace("without being asked", "unless Alex Example says so"),
                 OLD_RULES.replace("\n", "\r\n"),
                 OLD_RULES + "\n## Mine\n" + NEW):
        put(tmp_path, text)
        assert run(tmp_path) == []
        assert read(tmp_path) == text


def test_twice_present_is_replaced_once(tmp_path):
    put(tmp_path, OLD_RULES + "\n## Mine\n" + OLD)
    assert run(tmp_path) == list(NAMES)
    out = read(tmp_path)
    assert out.count(NEW) == 1 and out.endswith("## Mine\n" + OLD)


def test_a_dry_run_lists_both_files_and_writes_none(tmp_path):
    put(tmp_path, OLD_RULES)
    assert run(tmp_path, write=False) == list(NAMES)
    assert read(tmp_path) == OLD_RULES
    (tmp_path / ".hermitcrm-format").write_text("32\n")
    (tmp_path / "companies").mkdir()
    out = migrations.dry_run(tmp_path)
    assert "33. outreach items may record open tracking" in out
    assert "     CLAUDE.md" in out and "     AGENTS.md" in out


def test_a_folder_at_format_32_gets_the_new_bullet(tmp_path):
    root = init_folder(tmp_path / "crm")
    put(root, OLD_RULES)
    (root / ".hermitcrm-format").write_text("32\n")
    migrations.ensure_current(root)
    for n in NAMES:
        assert read(root, n) == AGENT_RULES


def test_a_folder_at_format_30_goes_through_m31_then_m33(tmp_path):
    root = init_folder(tmp_path / "crm")
    put(root, AGENT_RULES.replace(NEW, AGENT_SEND_RULES_OLD_LINE))
    (root / ".hermitcrm-format").write_text("30\n")
    migrations.ensure_current(root)
    for n in NAMES:
        assert read(root, n) == AGENT_RULES


def test_item_files_and_config_keep_their_bytes(tmp_path):
    root = init_folder(tmp_path / "crm", demo=True)
    (root / ".hermitcrm-format").write_text("32\n")
    before = {p: p.read_bytes() for p in root.rglob("*")
              if p.is_file() and ".git" not in p.parts and p.name != ".hermitcrm-format"
              and p.name not in NAMES}
    migrations.ensure_current(root)
    after = {p: p.read_bytes() for p in before}
    assert after == before
    assert (root / ".hermitcrm-format").read_text().strip() == "33"


def test_a_new_folder_already_has_the_new_bullet(tmp_path):
    root = init_folder(tmp_path / "crm")
    for n in NAMES:
        assert read(root, n).count(NEW) == 1 and OLD not in read(root, n)
    assert migrations.pending(root) == []


def test_latest_is_33():
    assert migrations.LATEST == 33
    by = {m.version: m for m in migrations.MIGRATIONS}
    assert by[33].glob == "CLAUDE.md" and by[33].folder is migrations.m33_agent_tracking
