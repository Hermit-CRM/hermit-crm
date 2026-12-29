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

"""Recent changes and undo: the CRM's own changelog, read from git.

Undo is `git revert`: a new commit that reverses an old one, so history is
only ever added to (the backup rules forbid rewriting it). PIPELINE.md is
generated and committed with every record change, so two changes far apart
nearly always touched it both; a revert whose only conflict is PIPELINE.md
writes it afresh instead of giving up.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import dateformat, pipeline
from .i18n import gettext

# The files an agent may write without asking (contract 4); config.toml counts
# only for the keys it may change, which commit subjects name.
EXTENSION_FILES = ("fields.toml", "layout.toml", "routines.toml", "theme.css",
                   "messages.toml", "MESSAGING.md")
CONFIG_KEYS = ("task_types", "outcomes", "silent_days")
# Commit subjects Hermit and agents write for changes worth listing.
SUBJECTS = ("ai: adjust:", "ai: bulk:", "bulk:", "routine:", 'Revert "')
IDENTITY = ["-c", "user.name=hermitcrm", "-c", "user.email=hermitcrm@localhost"]
_REVERTS = re.compile(r"This reverts commit ([0-9a-f]{7,40})")


class UndoError(Exception):
    """An undo that was refused or could not be done; the message says why."""

    def __init__(self, message: str, prompt: str = ""):
        super().__init__(message)
        self.prompt = prompt  # for a conflict: what to ask the agent instead


@dataclass
class Change:
    sha: str
    when: datetime
    subject: str
    files: list[str] = field(default_factory=list)
    merge: bool = False
    undone: bool = False
    first: bool = False   # the folder's first commit, which undo refuses

    @property
    def sha7(self) -> str:
        return self.sha[:7]

    @property
    def can_undo(self) -> bool:
        return not self.merge and not self.undone and not self.first

    @property
    def touched(self) -> str:
        """Which files, in a few words: the extension files by name, records by count."""
        named = [f for f in self.files if is_extension_file(f) or f == "config.toml"]
        companies = {f.split("/")[1] for f in self.files
                     if f.startswith("companies/") and f.count("/") >= 2}
        parts = named[:3] + ([f"{len(named) - 3} more files"] if len(named) > 3 else [])
        if companies:
            parts.append(f"{len(companies)} compan{'y' if len(companies) == 1 else 'ies'}")
        return ", ".join(parts)


def _git(root: Path, *args: str, check: bool = False) -> subprocess.CompletedProcess:
    proc = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True,
                          timeout=60)
    if check and proc.returncode != 0:
        raise UndoError((proc.stderr or proc.stdout).strip() or f"git {args[0]} failed")
    return proc


def is_extension_file(path: str) -> bool:
    return path in EXTENSION_FILES or (path.startswith("dashboards/")
                                       and path.endswith(".toml"))


def counts(subject: str, files: list[str]) -> bool:
    """Whether a commit belongs in Recent changes (contract 3)."""
    if subject.startswith(SUBJECTS):
        return True
    if any(is_extension_file(f) for f in files):
        return True
    return "config.toml" in files and (subject.startswith("ai:")
                                       or any(k in subject for k in CONFIG_KEYS))


def recent_changes(root: Path, limit: int = 20, scan: int = 500) -> list[Change]:
    """The newest `limit` commits that count, among the last `scan`."""
    proc = _git(Path(root), "log", f"--max-count={scan}", "--name-only",
                "--format=%x1e%H%x1f%ct%x1f%P%x1f%s%x1f%b%x1d")
    if proc.returncode != 0:
        return []
    changes, undone = [], set()
    for record in proc.stdout.split("\x1e")[1:]:
        head, _, names = record.partition("\x1d")
        try:
            sha, stamp, parents, subject, body = head.split("\x1f", 4)
        except ValueError:
            continue
        undone.update(_REVERTS.findall(body))
        files = [n.strip() for n in names.splitlines() if n.strip()]
        # The first commit is the folder being made, not a change to it.
        if not parents.split() or not counts(subject, files):
            continue
        changes.append(Change(sha=sha, when=datetime.fromtimestamp(int(stamp)),
                              subject=subject, files=files, merge=len(parents.split()) > 1))
    for change in changes:
        change.undone = any(change.sha.startswith(s) for s in undone)
    return changes[:limit]


def last_change(root: Path, path: str) -> Change | None:
    """The newest commit that touched `path` (relative to the folder), or
    None without git, when git fails or when the file has no commit yet.

    It runs on every dashboard page load, so it asks git for one commit and
    whether a later one reverts it, never a scan of the history.
    """
    root = Path(root)
    try:
        proc = _git(root, "log", "-1", "--format=%H%x1f%ct%x1f%P%x1f%s", "--", path)
        if proc.returncode != 0 or not proc.stdout.strip():
            return None
        sha, stamp, parents, subject = proc.stdout.strip().split("\x1f", 3)
        later = _git(root, "log", "-1", "--format=%H", "--fixed-strings",
                     f"--grep=This reverts commit {sha}", f"{sha}..HEAD")
    except Exception:  # git missing, timed out or odd output: the page shows no change
        return None
    return Change(sha=sha, when=datetime.fromtimestamp(int(stamp)), subject=subject,
                  files=[path], merge=len(parents.split()) > 1, first=not parents.split(),
                  undone=later.returncode == 0 and bool(later.stdout.strip()))


def when_text(when: datetime, now: datetime | None = None) -> str:
    """"just now", "12 min ago", "today 14:05", "yesterday", "3 Oct", "3 Oct 2025"."""
    now = now or datetime.now()
    seconds = (now - when).total_seconds()
    if 0 <= seconds < 60:
        return gettext("just now")
    if 0 <= seconds < 3600:
        return gettext("%(minutes)s min ago") % {"minutes": int(seconds // 60)}
    days = (now.date() - when.date()).days
    if days == 0:
        return gettext("today %(time)s") % {"time": f"{when:%H:%M}"}
    if days == 1:
        return gettext("yesterday")
    return dateformat.day_month(when) + ("" if when.year == now.year else f" {when.year}")


# ------------------------------------------------------------------------ undo


def is_commit_id(sha: str) -> bool:
    """A full or short commit id and nothing else: no branch, no `HEAD~1` and
    above all no `--option`, which git would act on. Check it before any git
    command gets a commit id from outside."""
    return re.fullmatch(r"[0-9a-fA-F]{4,40}", sha) is not None


def undo(store, sha: str) -> tuple[str, str]:
    """Revert one commit in a new commit; (new sha7, its subject).

    Refuses an unknown commit, a merge, the folder's first commit and a working
    tree with uncommitted changes to tracked files. A conflict is aborted, so
    the folder is exactly as it was. Holds the store's write lock throughout,
    so no other write lands in the middle.
    """
    root = Path(store.root)
    sha = (sha or "").strip()
    if not is_commit_id(sha):
        raise UndoError(f"Not undone: {sha or 'no commit'} is not a commit id.")
    with store.lock:
        found = _git(root, "rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}")
        if found.returncode != 0:
            raise UndoError(f"Not undone: there is no commit {sha} in this folder.")
        full = found.stdout.strip()
        if _git(root, "merge-base", "--is-ancestor", full, "HEAD").returncode != 0:
            raise UndoError(f"Not undone: commit {full[:7]} is not in this folder's history.")
        parents = _git(root, "rev-list", "--parents", "-n", "1", full).stdout.split()[1:]
        subject = _git(root, "log", "-1", "--format=%s", full).stdout.strip()
        if len(parents) > 1:
            raise UndoError(f"Not undone: {full[:7]} ({subject}) joins two lines of history "
                            "(a merge); undo the commits it brought in instead.")
        if not parents:
            raise UndoError(f"Not undone: {full[:7]} is the folder's first commit; undoing "
                            "it would remove everything.")
        dirty = [line[3:] for line in _git(root, "status", "--porcelain",
                                           "--untracked-files=no").stdout.splitlines()]
        if dirty:
            raise UndoError("Not undone: these files have changes that are not committed "
                            "yet: " + ", ".join(dirty[:5])
                            + (f" and {len(dirty) - 5} more" if len(dirty) > 5 else "")
                            + ". Commit or discard them first, then try again.")
        files = _git(root, "show", "--name-only", "--format=", full).stdout.split()
        records = any(f == "PIPELINE.md" or f.startswith("companies/") for f in files)

        reverted = _git(root, "revert", "--no-commit", full)
        if reverted.returncode != 0:
            unmerged = set(_git(root, "diff", "--name-only", "--diff-filter=U").stdout.split())
            if not unmerged or not unmerged <= {"PIPELINE.md"}:
                _abort(root)
                if unmerged:
                    ask = f"undo commit {full[:7]} ({subject})"
                    raise UndoError("Later changes touched the same lines, so this can't "
                                    f"be undone automatically. Ask your agent: {ask}",
                                    prompt=ask[:1].upper() + ask[1:])
                raise UndoError("Not undone: " + ((reverted.stderr or reverted.stdout)
                                                  .strip().splitlines() or ["git failed"])[0])
        staged = set(_git(root, "diff", "--cached", "--name-only").stdout.split())
        if not staged - {"PIPELINE.md"}:
            _abort(root)
            raise UndoError(f"Nothing to undo: the changes of {full[:7]} ({subject}) "
                            "are already gone.")
        try:
            if records:
                # PIPELINE.md is generated: write it from the records as they now are.
                store.load()
                pipeline.write(store)
                if (root / "PIPELINE.md").exists():
                    _git(root, "add", "PIPELINE.md", check=True)
            message = f'Revert "{subject}"\n\nThis reverts commit {full}.'
            _git(root, *IDENTITY, "commit", "--no-verify", "-q", "-m", message, check=True)
        except Exception as exc:
            _abort(root)
            raise UndoError(f"Not undone: {exc}") from exc
        new = _git(root, "rev-parse", "HEAD").stdout.strip()
    return new[:7], f'Revert "{subject}"'


def _abort(root: Path) -> None:
    """Back to how the folder was before the revert started."""
    if _git(root, "revert", "--abort").returncode != 0:
        _git(root, "revert", "--quit")



def undone_subject(subject: str) -> str:
    """What an undo took back, from the subject of the revert `undo` returns:
    'Revert "company: x updated"' gives 'company: x updated'."""
    if subject.startswith('Revert "') and subject.endswith('"'):
        return subject[len('Revert "'):-1]
    return subject


def by_agent(subject: str) -> bool:
    """An agent made it: AI-made commits start with "ai:" (AGENTS.md)."""
    return subject.startswith("ai:")


_VERBS = {"created": "added", "updated": "changed", "deleted": "deleted"}
_PLAIN = [
    (re.compile(r"company: \S+ stage (\S+) -> (\S+)(?:;.*)?"),
     lambda m: f"Stage {m[1]} \u2192 {m[2]}"),
    (re.compile(r"company: \S+ created"), lambda m: "Company added"),
    (re.compile(r"company: \S+ updated(?:;.*)?"), lambda m: "Company details changed"),
    (re.compile(r"company: \S+ next step (\w+)"), lambda m: f"Next step {m[1]}"),
    (re.compile(r"company: (\S+) merged into (\S+)"),
     lambda m: f"Company {m[1]} merged into {m[2]}"),
    (re.compile(r"contact: [^/\s]+/(\S+) (created|updated|deleted)"),
     lambda m: f"Contact {m[1]} {_VERBS[m[2]]}"),
    (re.compile(r"contact: [^/\s]+/(\S+) merged into (\S+)"),
     lambda m: f"Contact {m[1]} merged into {m[2]}"),
    (re.compile(r"interaction: \S+ deleted \S+"), lambda m: "Interaction deleted"),
    (re.compile(r"interaction: \S+ \S+ (?:outcome|files|updated).*"),
     lambda m: "Interaction changed"),
    (re.compile(r"interaction: \S+ (.+?) \d{4}-\d\d-\d\dT\d\d:\d\d"),
     lambda m: f"Logged: {m[1]}"),
    (re.compile(r"task: \S+ next step (\w+)"), lambda m: f"Next step {m[1]}"),
    (re.compile(r"task: \S+ (added|done|reopened|deleted|edited|retyped)"),
     lambda m: f"Task {m[1]}"),
]


def plain_subject(subject: str) -> str:
    """A commit subject in plain words: 'company: acme stage lead -> won' is
    'Stage lead \u2192 won', a revert is 'Undone: ...'. The "ai:" mark is left
    off (`by_agent` tells it); a subject no rule knows is shown as it is."""
    subject = subject.strip()
    inner = undone_subject(subject)
    if inner != subject:
        return "Undone: " + plain_subject(inner)
    if by_agent(subject):
        subject = subject[3:].strip()
    for pattern, words in _PLAIN:
        found = pattern.fullmatch(subject)
        if found:
            return words(found)
    return subject[:1].upper() + subject[1:]


# ------------------------------------------------------- history of one record

PER_PAGE = 50
# Changed on every write, so it would be in every entry and say nothing.
QUIET_FIELDS = ("updated",)
# Rebuilt from the records on every write, so it is in nearly every commit and
# is no change of its own: not counted among a commit's files elsewhere.
DERIVED_FILES = ("PIPELINE.md",)


@dataclass
class FieldChange:
    name: str
    before: str   # "" when the field was not there or empty
    after: str


@dataclass
class RecordChange:
    sha: str
    when: datetime
    subject: str
    merge: bool = False
    first: bool = False
    undone: bool = False
    fields: list[FieldChange] = field(default_factory=list)
    body_changed: bool = False     # the record's own text below the front matter
    added: bool = False            # the record's own file was made in this commit
    deleted: bool = False
    others: list[str] = field(default_factory=list)  # other files of the record, in words
    elsewhere: int = 0             # files of the same commit outside this record

    @property
    def sha7(self) -> str:
        return self.sha[:7]

    @property
    def words(self) -> str:
        return plain_subject(self.subject)

    @property
    def agent(self) -> bool:
        return by_agent(self.subject)

    @property
    def can_undo(self) -> bool:
        return not self.merge and not self.undone and not self.first


def _blobs(root: Path, specs: list[str]) -> list[str | None]:
    """The text of each `rev:path` (None where it does not exist), from one
    `git cat-file --batch` process however many there are."""
    if not specs:
        return []
    proc = subprocess.run(["git", "cat-file", "--batch"], cwd=root, capture_output=True,
                          input=("\n".join(specs) + "\n").encode("utf-8"), timeout=60)
    out, pos, texts = proc.stdout, 0, []
    for _ in specs:
        eol = out.find(b"\n", pos)
        if eol == -1:
            texts.append(None)
            continue
        header = out[pos:eol].split()
        pos = eol + 1
        if len(header) != 3 or header[1] != b"blob":
            texts.append(None)   # "<spec> missing", or not a file
            continue
        size = int(header[2])
        texts.append(out[pos:pos + size].decode("utf-8", errors="replace"))
        pos += size + 1
    return texts


def _show(value) -> str:
    """A front-matter value as one short line."""
    if value is None:
        return ""
    if isinstance(value, dict):
        return ", ".join(f"{k}: {_show(v)}" for k, v in value.items())
    if isinstance(value, list):
        return "; ".join(_show(v) for v in value)
    if isinstance(value, bool):
        return "yes" if value else "no"
    return str(value)


def _split(text: str | None) -> tuple[dict, str]:
    if text is None:
        return {}, ""
    from .store import split_file   # store imports this module's neighbours, not this one
    try:
        return split_file(text)
    except Exception:  # a file that did not parse at the time: compare it as text
        return {}, text


def field_changes(before: str | None, after: str | None) -> tuple[list[FieldChange], bool]:
    """Field by field, in the order the newer file has them, then fields that
    went; and whether the text below the front matter changed."""
    old, old_body = _split(before)
    new, new_body = _split(after)
    names = [k for k in new if k not in QUIET_FIELDS]
    names += [k for k in old if k not in new and k not in QUIET_FIELDS]
    changes = []
    for k in names:
        was, now = old.get(k), new.get(k)
        if _show(was) == _show(now):
            continue
        if isinstance(was, list) and isinstance(now, list):
            # A list (stage history, tasks): the items that went and that came.
            gone = [x for x in was if x not in now]
            came = [x for x in now if x not in was]
            if gone or came:
                was, now = gone, came
        changes.append(FieldChange(str(k), _show(was), _show(now)))
    return changes, old_body != new_body


_OTHER = {"A": "added", "D": "deleted", "M": "changed", "R": "renamed", "C": "copied"}


def _other_words(path: str, status: str) -> str:
    parts = path.split("/")
    name = parts[-1].removesuffix(".md")
    kind = parts[-2] if len(parts) >= 2 else ""
    what = {"interactions": "Interaction", "contacts": "Contact",
            "attachments": "File"}.get(kind, "File")
    return f"{what} {name} {_OTHER.get(status[:1], 'changed')}"


def record_history(root: Path, paths: list[str], main: str, page: int = 1,
                   per_page: int = PER_PAGE) -> tuple[list[RecordChange], bool]:
    """The commits that touched `paths` (relative to the folder), newest first,
    `per_page` at a time; and whether there are older ones. `main` is the
    record's own file, compared field by field; other files under `paths` are
    named in words, and files of the same commit outside `paths` are counted
    (`elsewhere`), because Undo reverses the whole commit and the page has to
    say so. Empty without git or when git fails."""
    root = Path(root)
    page = max(1, page)
    folders = tuple(p.rstrip("/") + "/" for p in paths)

    def inside(path: str) -> bool:
        return path in paths or path.startswith(folders)

    try:
        # --full-diff: every file of a commit that touched `paths`, not only those.
        proc = _git(root, "log", f"--skip={(page - 1) * per_page}",
                    f"--max-count={per_page + 1}", "--name-status", "--no-renames",
                    "--full-diff", "--format=%x1e%H%x1f%ct%x1f%P%x1f%s", "--", *paths)
        reverts = _git(root, "log", "--format=%b", "--fixed-strings",
                       "--grep=This reverts commit", "--", *paths)
    except Exception:  # git missing or timed out: the page says there is no history
        return [], False
    if proc.returncode != 0:
        return [], False
    undone = set(_REVERTS.findall(reverts.stdout)) if reverts.returncode == 0 else set()
    changes, touched = [], []
    for record in proc.stdout.split("\x1e")[1:]:
        head, _, names = record.partition("\n")
        try:
            sha, stamp, parents, subject = head.split("\x1f", 3)
        except ValueError:
            continue
        status = {}
        for line in names.splitlines():
            bits = line.split("\t")
            if len(bits) >= 2:
                status[bits[-1]] = bits[0]
        change = RecordChange(sha=sha, when=datetime.fromtimestamp(int(stamp)),
                              subject=subject, merge=len(parents.split()) > 1,
                              first=not parents.split(),
                              undone=any(sha.startswith(s) for s in undone))
        change.added = status.get(main, "").startswith("A")
        change.deleted = status.get(main, "").startswith("D")
        change.others = [_other_words(p, s) for p, s in sorted(status.items())
                         if p != main and inside(p)]
        change.elsewhere = sum(1 for p in status
                               if not inside(p) and p not in DERIVED_FILES)
        changes.append(change)
        touched.append(main in status or change.merge)
    more = len(changes) > per_page
    changes, touched = changes[:per_page], touched[:per_page]
    specs = []
    for change, hit in zip(changes, touched):
        if hit:
            specs += [f"{change.sha}^:{main}", f"{change.sha}:{main}"]
    texts = iter(_blobs(root, specs))
    for change, hit in zip(changes, touched):
        if hit:
            before, after = next(texts), next(texts)
            change.fields, change.body_changed = field_changes(before, after)
    return changes, more
