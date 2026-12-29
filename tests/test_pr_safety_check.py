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

"""The PR safety check reads every line a pull request adds, whatever the lines
or the file names look like; and the release jobs that can publish run no
unpinned code."""

import importlib.util
import re
import subprocess
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / ".github/scripts/pr_safety_check.py"
spec = importlib.util.spec_from_file_location("pr_safety_check", SCRIPT)
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)

RUNS = 'subprocess.run("id", shell=True)\n'


def git(root, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                          cwd=root, capture_output=True, text=True, check=True).stdout


@pytest.fixture
def repo(tmp_path, monkeypatch):
    git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "old.py").write_text("a = 1\nb = 2\nc = 3\n")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "base")
    git(tmp_path, "switch", "-qc", "pr")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def findings(repo, files):
    for name, data in files.items():
        (repo / name).write_bytes(data.encode())
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "change")
    return checker.check("main", "pr")


@pytest.mark.parametrize("files", [
    {"b.py": RUNS},
    {"b.py": '"""\n++ /dev/null\n"""\n' + RUNS},
    {"b.py": '"""\n++ b/README.md\n@@ -0,0 +1,9 @@\n"""\n' + RUNS},
    {"é.py": RUNS},
    {'a"b\tc.py': RUNS},
    {"b.py": "x = '\u2028+++ /dev/null'\r+++ /dev/null\n" + RUNS},
    {"b.py": RUNS.rstrip("\n")},                                 # no line break at the end
    {"b.py": RUNS, ".gitattributes": "*.py -diff\n"},            # "treat it as binary"
    {"old.py": "a = 1\n-- b\n" + RUNS + "c = 3\n"},
], ids=["plain", "fake end of file", "fake header", "accent", "quote and tab", "odd line breaks",
        "no newline", "gitattributes", "changed file"])
def test_code_that_runs_programs_is_found(repo, files):
    assert any("runs other programs" in line for line in findings(repo, files))


def test_line_numbers_and_removed_lines(repo):
    (repo / "old.py").write_text("a = 1\n" + RUNS + "c = 3\n")
    git(repo, "commit", "-qam", "change")
    assert checker.added_lines("main", "pr") == {"old.py": [(2, RUNS.rstrip("\n"))]}
    assert checker.removed_line_numbers("main", "pr", "old.py") == [2]


def test_a_harmless_change_and_a_deleted_file_pass(repo):
    (repo / "old.py").unlink()
    assert findings(repo, {"new.py": "a = 1\n"}) == []


# ------------------------------------------------------------- the release

PINNED = re.compile(r"^[\w./-]+@[0-9a-f]{40}$")
UNPINNED_CODE = re.compile(r"install-check\.sh|release\.sh(?!.*--no-check)|pip install(?!.*--require-hashes)"
                           r"|latest/download")


def workflow(name):
    return yaml.safe_load((REPO / ".github/workflows" / name).read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", ["release.yml", "mcp-registry.yml"])
def test_a_job_that_can_publish_runs_nothing_unpinned(name):
    flow = workflow(name)
    assert flow["permissions"] == {"contents": "read"}
    trusted = [job for job in flow["jobs"].values()
               if "write" in (job.get("permissions") or {}).values() or job.get("outputs")]
    assert trusted
    for job in trusted:
        for step in job["steps"]:
            assert not UNPINNED_CODE.search(step.get("run", "")), step
    for job in flow["jobs"].values():
        for step in job["steps"]:
            assert "uses" not in step or PINNED.match(step["uses"]), step


def test_what_is_published_is_compared_with_what_was_built():
    jobs = workflow("release.yml")["jobs"]
    assert "check" in jobs["publish"]["needs"]
    for name in ("publish", "github-release"):
        assert "build" in jobs[name]["needs"]
        runs = [step.get("run", step.get("uses", "")) for step in jobs[name]["steps"]]
        verify = next(i for i, run in enumerate(runs) if "sha256sum --check --strict" in run)
        upload = next(i for i, run in enumerate(runs)
                      if "gh release create" in run or "pypi-publish" in run)
        assert verify < upload
