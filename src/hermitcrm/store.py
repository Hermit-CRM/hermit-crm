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

"""File store: reads and writes companies/<slug>/ and keeps an in-memory index.

Nothing here touches git or PIPELINE.md; ``on_write`` is the hook the caller
uses to commit with the message this module produces.
"""

from __future__ import annotations

import functools
import os
import shutil
import threading
import tomllib
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Callable, Sequence

import frontmatter
import yaml

try:  # not on Windows: there the in-process lock is all there is
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None

from . import attachments as attachments_mod
from . import dateformat
from .i18n import gettext as _
from . import fields as fields_mod
from .feedback import DEFAULT_ADDRESS as FEEDBACK_ADDRESS
from . import safewrite
from .frameworks import ID as FRAMEWORK_ID
from .attachments import Attachment, Incoming
from .paths import contained
from .stages import DEFAULT_STAGES, RULE_MODES, StageSet
from .models import (
    Channel,
    Company,
    Contact,
    Country,
    DEFAULT_CALL_OUTCOMES,
    DEFAULT_CALL_TYPES,
    DEFAULT_OUTCOMES,
    Direction,
    Interaction,
    InteractionSource,
    Role,
    Source,
    Task,
    StageChange,
    TaskStatus,
    ValidationError,
    company_from_dict,
    company_to_frontmatter,
    contact_from_dict,
    contact_to_frontmatter,
    dump_frontmatter,
    interaction_from_dict,
    interaction_to_frontmatter,
    is_outbound_call,
    match_choice,
    normalise_country,
    normalise_email,
    normalise_framework,
    normalise_language,
    normalise_linkedin,
    normalise_rule,
    normalise_website,
    parse_date,
    parse_datetime,
    parse_tags,
    slugify,
    unique_slug,
    valid_email,
)

DEFAULT_CONFIG = {
    # You: the name signs outreach drafts ({owner_first_name}).
    "owner_name": "",
    "owner_email": "",
    "port": 8765,
    # Address the web app binds to. 127.0.0.1 keeps it on this machine; 0.0.0.0
    # puts it on the network (your phone) and, since Hermit CRM has no password,
    # on that network's terms -- prefer a private one over open Wi-Fi.
    "host": "127.0.0.1",
    # Host names (not IP addresses) the web app answers to besides localhost,
    # e.g. a Tailscale name. Anything else is refused: that is what stops a
    # web page from reaching this app through DNS rebinding.
    "allowed_hosts": [],
    "silent_days": 14,
    # Follow-up radar (hermitcrm/followups.py). A message they sent counts as
    # owed after this many days; one you sent counts as unanswered after the
    # other. Reply-owed is deliberately the shorter of the two.
    "followup_reply_days": 1,
    "followup_nudge_days": 5,
    # Keep in touch (hermitcrm/followups.py): people outside an open deal you
    # have not spoken to in this many days.
    "keep_in_touch_days": 180,
    "push_enabled": True,
    "remote": "origin",
    # Where `hermitcrm backup` keeps its repository that only grows. Empty means
    # ~/.hermitcrm/backups/<folder>-<hash>.git; it must be outside the folder.
    "backup_dir": "",
    # Enrichment shells out to an AI CLI; see hermitcrm/enrich.py. "auto" picks the
    # first of claude, codex, gemini, grok on PATH. Empty command/model mean
    # the provider's own binary and default model.
    "welcome_done": [],
    "welcome_dismissed": False,
    # When the one-time disclaimer was ticked (hermitcrm/disclaimer.py).
    # Empty means it has not been; the web app shows it until it is.
    "disclaimer_accepted": "",
    # The outreach bot (hermitcrm/outreach.py, `hermitcrm outreach`). Research:
    # "scrape" (free: the website and LinkedIn pages, then one small AI call).
    # A contact messaged within the cooldown is left out of a batch; batches
    # go highest fit first by the company field outreach_fit_field, and the
    # preview counts companies at or above outreach_high_fit never contacted.
    "outreach_research": "scrape",
    "outreach_cooldown_days": 30,
    "outreach_fit_field": "fit_score",
    "outreach_high_fit": 65,
    "outreach_batch_size": 10,
    "outreach_critic_threshold": 2,
    "messaging_size_field": "fte_estimate",
    "messaging_team_field": "ae_count",
    "enrich_provider": "auto",
    "enrich_account": "subscription",
    "enrich_command": "",
    "enrich_model": "",
    "enrich_model_strong": "",
    # The outreach bot's scrape research and its critic read and score; they run on
    # this model (Claude: Haiku) unless you named your own enrich_model.
    "enrich_model_light": "",
    "enrich_timeout": 180,
    # Enrich and Ask the Hermit run on the "medium" model (Claude: Sonnet) unless this
    # says "strong" (Claude: Fable); "Retry with ..." always uses strong.
    "ai_tier": "medium",
    "ask_timeout": 300,
    # Look of the web app: light, dark or system (follow the OS setting).
    "theme": "light",
    # How dates read and are typed in the web app (Settings > Appearance): iso
    # (2026-12-31), dmy-dash (31-12-2026), dmy (31/12/2026) or mdy (12/31/2026).
    # Files and exports stay ISO whatever this says.
    "date_format": "iso",
    # The left navigation when a page opens (Settings > Appearance): expanded
    # (icons and labels) or collapsed (icons only). The browser remembers the
    # toggle; this is the start state, and --sidebar-start in theme.css beats it.
    "sidebar": "expanded",
    # The language of the web app (i18n.py): auto (the browser's
    # Accept-Language) or a language code with a compiled catalog. English is
    # the source language and the fallback.
    "language": "auto",
    # A message with no reply and no explicit outcome counts as the last
    # outcome after this many days (Messages tab).
    "message_window_days": 14,
    # Outcome choices for an interaction (Messages tab and the interaction form).
    # The first is what a detected reply counts as, the last what silence past
    # message_window_days counts as; empty outcome means "not yet known".
    "outcomes": list(DEFAULT_OUTCOMES),
    # Choices for an outbound call (channel call, direction out): what happened
    # on the line, and what the call was for. Both optional on the call.
    "call_outcomes": list(DEFAULT_CALL_OUTCOMES),
    "call_types": list(DEFAULT_CALL_TYPES),
    # Click to call (hermitcrm/calling.py): Hermit never places a call, it hands
    # the number to your own phone. my_numbers are your own numbers with country
    # code (a label after each if you like), shown as Call from; call_from is the
    # one in use (+ and digits, empty = the first). call_device: device (a tel:
    # link), qr (a code to scan) or link (call_link, with {number} or {digits}).
    "my_numbers": [],
    "call_from": "",
    "call_device": "device",
    "call_link": "",
    # Seconds to wait when the free "Fetch from URL" enrichment reads a page.
    "fetch_timeout": 10,
    # Largest file you can attach, in MB (1 to 90). A git host refuses a file over
    # 100 MB and history is never rewritten, so a mistake would stay in the folder.
    "attachment_max_mb": 25,
    # Client folders (hermitcrm/clientfiles.py): one folder on this computer that
    # holds a folder per company, `<root>/<company name>`, linked from the company
    # and contact pages. Nothing in it is copied or committed. Empty means off.
    "client_files_root": "",
    # BCC import (hermitcrm/bcc.py): mails BCC'd or forwarded to bcc_address.
    "bcc_address": "",
    "bcc_imap_host": "imap.gmail.com",
    "bcc_keychain_service": "crm-bcc",
    "bcc_lookback_days": 30,
    "bcc_create_companies": True,
    # Which attachments of BCC'd mail are kept: "documents", "all" (also pictures shown
    # inside the mail) or "off".
    "bcc_attachments": "documents",
    # Mail from these addresses is yours (outbound); recipients at these
    # domains (colleagues) are never logged.
    "my_addresses": [],
    "bcc_ignore_domains": [],
    # Calendar import (hermitcrm/calendar_sync.py). The ICS URL itself is a secret
    # (hermitcrm/secrets.py), never this file.
    "calendar_keychain_service": "crm-calendar",
    "calendar_keychain_account": "ics",
    "calendar_lookback_days": 30,
    "calendar_ignore_titles": [],
    "calendar_min_attendees": 2,
    # Check for a newer version at most once a day (hermitcrm/updates.py). Empty
    # update_url means PyPI; any URL answering {"version": "1.2.3"} also works, so a
    # static file on a download site is enough.
    "update_check": True,
    "update_url": "",
    # Where the Feedback form (Help -> Feedback) offers to mail a report: the
    # project's address by default (hermitcrm/feedback.py). An empty string written
    # out in config.toml means no mail links, only the text to copy.
    "feedback_email": FEEDBACK_ADDRESS,
    # The one card on Home that asks for feedback now and then (feedback.should_ask).
    # false hides it for good; the Feedback link in the footer stays.
    "feedback_prompt": True,
    # Sending approved outreach email from the app (hermitcrm/send.py, spec part
    # 08). Off until you turn it on in Settings > Sending. The app password is a
    # secret (hermitcrm/secrets.py: send_password), never this file.
    "send_enabled": False,
    "send_paused": False,
    "send_from": "",
    "send_smtp_host": "smtp.gmail.com",
    "send_smtp_port": 587,
    "send_smtp_user": "",
    "send_imap_host": "imap.gmail.com",
    "send_keychain_service": "hermitcrm-send",
    "send_window": "08:30-17:30",
    "send_days": ["mon", "tue", "wed", "thu", "fri"],
    "send_ramp": [10, 20, 30, 40],
    "send_daily_cap": 50,
    "send_min_gap_minutes": 3,
    "send_company_gap_hours": 24,
    "send_grace_minutes": 10,
    "send_overdue_minutes": 20,
    "send_attachment_max_mb": 10,
    "send_email_block_countries": [],
    "send_reply_scan_minutes": 10,
    "sequence_ooo_days": 7,
    # The LinkedIn session (hermitcrm/linkedin.py): you click Send, Hermit paces it.
    "linkedin_invites_per_day": 20,
    "linkedin_invites_per_week": 80,
    "linkedin_messages_per_day": 40,
    "linkedin_session_size": 10,
    "linkedin_gap_seconds": [45, 120],
    "linkedin_session_break_minutes": 120,
}


@dataclass
class Problem:
    path: str
    message: str


def load_config(root: Path) -> dict:
    cfg = dict(DEFAULT_CONFIG)
    path = Path(root) / "config.toml"
    if path.exists():
        with open(path, "rb") as fh:
            cfg.update(tomllib.load(fh))
    return cfg


# ------------------------------------------------------------------ raw file io


def split_file(text: str) -> tuple[dict, str]:
    """Split raw file text into (front matter dict, body preserved byte for byte)."""
    nl = text.find("\n")
    if nl == -1 or text[:nl].rstrip("\r") != "---":
        return {}, text
    rest = text[nl + 1:]
    meta_text, body, start = rest, "", 0
    while True:
        eol = rest.find("\n", start)
        line = (rest[start:eol] if eol != -1 else rest[start:]).rstrip("\r")
        if line == "---":
            meta_text = rest[:start]
            body = rest[eol + 1:] if eol != -1 else ""
            break
        if eol == -1:
            break
        start = eol + 1
    # Metadata goes through python-frontmatter; the body is taken from the raw
    # text above because frontmatter strips trailing whitespace from content.
    try:
        meta = frontmatter.loads(f"---\n{meta_text}---\n").metadata if meta_text.strip() else {}
    except (yaml.YAMLError, ValueError) as exc:
        # ValueError: PyYAML turns `2026-13-45` into a date and fails on the month.
        # A field of your own (a renewal date) is exactly where that gets typed.
        raise ValidationError({"file": _("invalid YAML front matter: %(error)s") % {"error": exc}})
    return meta or {}, body


def build_file(meta: dict, body: str) -> str:
    return "---\n" + dump_frontmatter(meta) + "---\n" + body


def normalise_body(body: str | None) -> str:
    """For bodies coming from forms: LF line endings, exactly one trailing \\n."""
    body = (body or "").replace("\r\n", "\n").replace("\r", "\n")
    body = body.rstrip("\n")
    return body + "\n" if body else ""


# ----------------------------------------------------------------------- store


COMPANY_COPY_FIELDS = (
    "name", "slug", "website", "linkedin", "country", "source", "stage",
    "stage_changed", "lost_reason", "requalify_on", "value_eur_month",
    "product_oneliner", "next_step",
    "next_step_due", "next_step_status", "next_step_done_on", "next_step_type",
    "tags",
    "stage_history", "tasks", "created", "updated",
    "notes",
)
# Fields a merge lets you choose per side (everything but slug, timestamps and
# the stage history, which is always combined).
COMPANY_MERGE_FIELDS = tuple(
    f for f in COMPANY_COPY_FIELDS
    if f not in ("slug", "created", "updated", "stage_history", "tasks",
                 "next_step_done_on"))
CONTACT_COPY_FIELDS = (
    "first_name", "last_name", "slug", "title", "linkedin", "email", "phone",
    "role", "language", "tasks", "created", "updated", "notes",
)
CONTACT_MERGE_FIELDS = tuple(
    f for f in CONTACT_COPY_FIELDS if f not in ("slug", "created", "updated", "tasks"))
INTERACTION_COPY_FIELDS = (
    "id", "date", "channel", "direction", "contact", "subject", "framework",
    "approach", "lead_rule", "outcome", "call_outcome", "call_type", "source",
    "message_id", "attachments", "body",
)


class WriteLock:
    """One write at a time, across threads and across processes.

    The web app handles requests on a thread pool, and the daily sync, the CLI
    and the MCP server are other processes on the same folder. A write reads
    files, writes files and commits exactly the paths it touched; two of them
    interleaved could commit one's files under the other's message or pick the
    same interaction id. The thread lock is re-entrant (a batch holds it while
    its writes take it again); the file lock is `flock` on .git/hermitcrm.lock,
    inside .git so it is never a file in the data, and released by the OS if
    the process dies.
    """

    def __init__(self, root: Path):
        self._thread_lock = threading.RLock()
        self._depth = 0
        self._file = None
        self._path = Path(root) / ".git" / "hermitcrm.lock"

    def __enter__(self) -> "WriteLock":
        self._thread_lock.acquire()
        self._depth += 1
        if self._depth == 1 and fcntl is not None and self._path.parent.is_dir():
            try:
                self._file = open(self._path, "a")
                fcntl.flock(self._file, fcntl.LOCK_EX)
            except OSError:  # a read-only .git: the thread lock still holds
                self._release_file()
        return self

    def __exit__(self, *exc) -> None:
        self._depth -= 1
        if self._depth == 0:
            self._release_file()
        self._thread_lock.release()

    def _release_file(self) -> None:
        if self._file is not None:
            try:
                fcntl.flock(self._file, fcntl.LOCK_UN)
            finally:
                self._file.close()
                self._file = None


def _locked(method):
    """Run a Store method under the store's WriteLock."""
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        with self.lock:
            return method(self, *args, **kwargs)
    return wrapper


class Store:
    def __init__(
        self,
        root: Path,
        silent_days: int = 14,
        on_write: Callable[[str], None] | None = None,
        clock: Callable[[], datetime] | None = None,
        outcomes: list[str] | None = None,
        task_types: list[str] | None = None,
        stages: StageSet | None = None,
        stage_rules: str = "off",
        call_outcomes: list[str] | None = None,
        call_types: list[str] | None = None,
    ):
        self.root = Path(root)
        self.companies_dir = self.root / "companies"
        self.companies: dict[str, Company] = {}
        self.problems: list[Problem] = []
        self.silent_days = silent_days
        # Allowed interaction outcomes (config `outcomes`); "" is always allowed.
        self.outcomes = [str(o) for o in (outcomes or DEFAULT_OUTCOMES)]
        # Allowed call outcomes and call types of an outbound call (config
        # `call_outcomes` / `call_types`); "" is always allowed.
        self.call_outcomes = [str(o) for o in (call_outcomes or DEFAULT_CALL_OUTCOMES)]
        self.call_types = [str(t) for t in (call_types or DEFAULT_CALL_TYPES)]
        # Allowed task types (config task_types, by name); "" is always allowed.
        self.task_types = [str(t) for t in (task_types or [])]
        # The configured deal stages (config `stages`); the defaults without.
        self.stages = stages or DEFAULT_STAGES
        # Whether the stages' `to` lists are looked at: "off", "warn", "enforce"
        # (config `stage_rules`). Off, a move is checked only for a known stage.
        self.stage_rules = stage_rules if stage_rules in RULE_MODES else "off"
        # What "warn" said about the moves it let through, for the caller to show.
        self.notices: list[str] = []
        self.on_write = on_write
        self._touched: list[str] = []
        self._batch: list[str] | None = None
        self.lock = WriteLock(self.root)
        self.clock = clock

    # --- clock

    def now(self) -> datetime:
        dt = self.clock() if self.clock else datetime.now()
        return dt.replace(second=0, microsecond=0)

    def today(self) -> date:
        return self.now().date()

    # --- helpers

    def _touch(self, path: Path) -> None:
        """Record a file this write created, changed or removed, for the commit."""
        rel = self._rel(path)
        if rel not in self._touched:
            self._touched.append(rel)

    def take_touched(self) -> list[str]:
        """The paths written since the last call; the caller commits exactly these."""
        touched, self._touched = self._touched, []
        return touched

    def _rel(self, path: Path) -> str:
        try:
            return str(Path(path).relative_to(self.root))
        except ValueError:
            return str(path)

    def _problem(self, path: Path, message: str) -> None:
        self.problems.append(Problem(path=self._rel(path), message=message))

    def company_dir(self, slug: str) -> Path:
        return contained(self.companies_dir, slug)

    def contact_file(self, company_slug: str, slug: str) -> Path:
        folder = contained(self.company_dir(company_slug), "contacts")
        return contained(folder, f"{slug}.md")

    def interaction_file(self, company_slug: str, id: str) -> Path:
        folder = contained(self.company_dir(company_slug), "interactions")
        return contained(folder, f"{id}.md")

    def attachment_path(self, company_slug: str, file: str) -> Path:
        """Where a stored attachment lives; ValidationError for anything that is not
        a stored name (so never a path out of the folder)."""
        if not attachments_mod.is_stored_name(file):
            raise ValidationError({"file": _("%(file)r is not an attachment name")
                                          % {"file": file}})
        folder = contained(self.company_dir(company_slug), "attachments")
        return contained(folder, file)

    def attachment_limit(self) -> int:
        """The largest file in bytes: `attachment_max_mb`, 1 to 90."""
        try:
            mb = int(load_config(self.root).get("attachment_max_mb", 25))
        except (TypeError, ValueError, OSError, tomllib.TOMLDecodeError):
            mb = 25
        return max(1, min(90, mb)) * 1024 * 1024

    @_locked
    def add_files(self, company_slug: str, incoming: Sequence[Incoming]) -> list[Attachment]:
        """Write files into the company's attachments folder and return their
        references. Every size is checked before anything is written, so a refusal
        leaves nothing behind. The caller's commit picks the files up (`_touch`)."""
        # Not `_current`: that re-reads the company into the index, and the caller
        # (create_interaction, update_interaction) is holding the object it got.
        if not self.company_dir(company_slug).is_dir():
            raise ValidationError({"company": _("unknown company %(company)r") % {"company": company_slug}})
        limit = self.attachment_limit()
        for f in incoming:
            if len(f.data) > limit:
                raise ValidationError({"files": (
                    _("%(name)s is larger than %(limit)s MB (attachment_max_mb in "
                      "config.toml)") % {"name": attachments_mod.safe_name(f.name),
                                         "limit": limit // (1024 * 1024)})})
        out: list[Attachment] = []
        for f in incoming:
            att = attachments_mod.make(f.data, f.name)
            if att in out:
                continue
            path = self.attachment_path(company_slug, att.file)
            if not attachments_mod.intact(path):
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_name("." + path.name + ".part")  # a stored name never starts with "."
                tmp.write_bytes(f.data)
                os.replace(tmp, path)
            self._touch(path)
            out.append(att)
        return out

    def referenced_files(self, company_slug: str) -> dict[str, int]:
        """How many owners (interactions, outreach items) of this company use each
        stored file. A file with no owner left is deleted with the last one."""
        from . import outreach
        counts: dict[str, int] = {}
        company = self.companies.get(company_slug)
        owners = list(company.interactions) if company else []
        owners += [i for i in outreach.items(self.root) if i.company == company_slug]
        for owner in owners:
            for att in getattr(owner, "attachments", None) or []:
                counts[att.file] = counts.get(att.file, 0) + 1
        return counts

    def _drop_unreferenced(self, company_slug: str, files: Sequence[str]) -> None:
        """Delete stored files nothing refers to any more; git history keeps them."""
        if not files:
            return
        counts = self.referenced_files(company_slug)
        for file in dict.fromkeys(files):
            if counts.get(file):
                continue
            path = self.attachment_path(company_slug, file)
            if path.exists():
                self._touch(path)
                path.unlink()
        try:
            self.attachment_path(company_slug, files[0]).parent.rmdir()
        except OSError:
            pass  # not empty, or already gone

    def _notify(self, message: str) -> None:
        if self._batch is not None:
            self._batch.append(message)
            return
        if self.on_write:
            self.on_write(message)

    @contextmanager
    def batch(self, message: str):
        """Group several writes into one on_write call (one commit)."""
        ctx = {"message": message}  # callers may set ctx["message"] once counts are known
        with self.lock:  # another thread's write must not land in this batch
            if self._batch is not None:
                yield ctx
                return
            self._batch = []
            try:
                yield ctx
            finally:
                written = self._batch
                self._batch = None
            if written and self.on_write:
                self.on_write(ctx["message"])

    @_locked
    def notify(self, message: str, paths: Sequence[str] = ()) -> None:
        """Commit a write made outside companies/ (the BCC inbox)."""
        for path in paths:
            self._touch(self.root / path)
        self._notify(message)

    # --- loading

    @_locked
    def load(self) -> list[Problem]:
        # Built aside and swapped in whole: the web app reloads while other
        # requests read the index, and they must never see it half empty.
        companies: dict[str, Company] = {}
        self.problems = []
        if self.companies_dir.exists():
            for folder in sorted(p for p in self.companies_dir.iterdir() if p.is_dir()):
                company = self._parse_company_folder(folder)
                if company:
                    companies[company.slug] = company
        self.companies = companies
        return self.problems

    def _parse_company_folder(self, folder: Path) -> Company | None:
        slug = folder.name
        company_file = folder / "company.md"
        if not company_file.exists():
            self._problem(company_file, "company.md is missing")
            return None
        try:
            meta, body = split_file(company_file.read_text(encoding="utf-8"))
            company = company_from_dict(meta, body, slug, self.stages)
        except ValidationError as exc:
            self._problem(company_file, exc.args[0])
            return None
        if meta.get("slug") and str(meta["slug"]) != slug:
            self._problem(
                company_file,
                f"slug {meta['slug']!r} does not match folder {slug!r}; folder wins",
            )

        contacts_dir = folder / "contacts"
        if contacts_dir.is_dir():
            for path in sorted(contacts_dir.glob("*.md")):
                try:
                    cmeta, cbody = split_file(path.read_text(encoding="utf-8"))
                    contact = contact_from_dict(cmeta, cbody, path.stem)
                except ValidationError as exc:
                    self._problem(path, exc.args[0])
                    continue
                if cmeta.get("slug") and str(cmeta["slug"]) != path.stem:
                    self._problem(
                        path,
                        f"slug {cmeta['slug']!r} does not match file {path.stem!r}; "
                        "file name wins",
                    )
                company.contacts[contact.slug] = contact

        interactions_dir = folder / "interactions"
        if interactions_dir.is_dir():
            for path in sorted(interactions_dir.glob("*.md")):
                try:
                    imeta, ibody = split_file(path.read_text(encoding="utf-8"))
                    interaction = interaction_from_dict(imeta, ibody, path.stem)
                except ValidationError as exc:
                    self._problem(path, exc.args[0])
                    continue
                raw_files = imeta.get("attachments")
                if raw_files not in (None, "", []) and len(interaction.attachments) != (
                        len(raw_files) if isinstance(raw_files, list) else -1):
                    self._problem(path, "attachments: an entry is not readable (each needs "
                                        "a file, name, size and type)")
                if interaction.contact and interaction.contact not in company.contacts:
                    self._problem(
                        path,
                        f"contact {interaction.contact!r} is not a contact of {slug!r}",
                    )
                company.interactions.append(interaction)
        company.interactions.sort(key=lambda i: (i.date or datetime.min, i.id),
                                  reverse=True)
        return company

    @_locked
    def reload_company(self, slug: str) -> Company | None:
        prefix = self._rel(self.company_dir(slug))
        self.problems = [
            p for p in self.problems
            if not (p.path == prefix or p.path.startswith(prefix + "/"))
        ]
        folder = self.company_dir(slug)
        if not folder.is_dir():
            self.companies.pop(slug, None)
            return None
        company = self._parse_company_folder(folder)
        if company is None:
            self.companies.pop(slug, None)
            return None
        self.companies[slug] = company
        return company

    def _current(self, slug: str) -> Company | None:
        """The company as it is on disk now, for a write to start from.

        The web app, the daily sync job, the CLI and the MCP server are separate
        processes with their own index, and a git pull writes underneath all of
        them. A write that started from this process's index would put back
        whatever it last loaded: a sync run's new interaction and stage move
        were reverted by the next click in a web app started before it. So
        every write re-reads its company first. A company whose files no longer
        parse is unknown here rather than overwritten.
        """
        slug = str(slug or "")
        if not slug or slug.startswith(".") or "/" in slug or "\\" in slug:
            return None
        return self.reload_company(slug)

    # --- reading

    def get(self, slug: str, refresh: bool = False) -> Company | None:
        if refresh:
            return self.reload_company(slug)
        return self.companies.get(slug)

    def all(self) -> list[Company]:
        return sorted(self.companies.values(), key=lambda c: c.name.lower())

    def search(self, q: str) -> list[Company]:
        q = (q or "").strip().lower()
        if not q:
            return self.all()
        hits = []
        for c in self.companies.values():
            haystack = [c.name] + list(c.tags)
            for contact in c.contacts.values():
                haystack.append(contact.name)
                haystack.append(contact.email)
            haystack += [a.name for i in c.interactions for a in i.attachments]
            if any(q in (h or "").lower() for h in haystack):
                hits.append(c)
        return sorted(hits, key=lambda c: c.name.lower())

    # --- writing (low level, deterministic)

    @_locked
    def write_company(self, c: Company) -> Path:
        path = self.company_dir(c.slug) / "company.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        safewrite.write_text(path, build_file(company_to_frontmatter(c), c.notes))
        self._touch(path)
        return path

    @_locked
    def write_contact(self, company_slug: str, contact: Contact) -> Path:
        path = self.contact_file(company_slug, contact.slug)
        path.parent.mkdir(parents=True, exist_ok=True)
        safewrite.write_text(path, build_file(contact_to_frontmatter(contact), contact.notes))
        self._touch(path)
        return path

    @_locked
    def write_interaction(self, company_slug: str, it: Interaction) -> Path:
        path = self.interaction_file(company_slug, it.id)
        path.parent.mkdir(parents=True, exist_ok=True)
        safewrite.write_text(path, build_file(interaction_to_frontmatter(it), it.body))
        self._touch(path)
        return path

    # --- coercion for form input

    @staticmethod
    def _coerce_email(value: str | None) -> str:
        # Validate writes here; normalise_email also loads legacy files.
        value = normalise_email(value)
        if value and not valid_email(value):
            raise ValidationError({
                "email": _("email must contain exactly one @ with text on both sides"),
            })
        return value

    @staticmethod
    def _coerce_int(value, field_name: str) -> int | None:
        if value is None or value == "":
            return None
        try:
            return int(str(value).strip())
        except (TypeError, ValueError):
            raise ValidationError(
                {field_name: _("%(field)s must be a whole number, got %(value)r")
                             % {"field": field_name, "value": value}}
            )

    @staticmethod
    def _coerce_date(value, field_name: str) -> date | None:
        try:
            return parse_date(value)
        except ValidationError:
            raise ValidationError(
                {field_name: _("%(field)s must be %(hint)s, got %(value)r")
                             % {"field": field_name, "hint": dateformat.hint(),
                                "value": value}}
            )

    @staticmethod
    def _coerce_datetime(value, field_name: str) -> datetime | None:
        try:
            return parse_datetime(value)
        except ValidationError:
            raise ValidationError(
                {field_name: _("%(field)s must be %(hint)s, got %(value)r")
                             % {"field": field_name,
                                "hint": dateformat.hint_datetime(), "value": value}}
            )

    @staticmethod
    def _coerce_enum(value, enum, field_name: str, allow_empty: bool,
                     default: str = "") -> str:
        value = (value or "").strip() if isinstance(value, str) else (
            value.value if isinstance(value, enum) else str(value or "").strip()
        )
        if not value:
            if allow_empty:
                return default
            raise ValidationError({field_name: _("%(field)s is required")
                                                  % {"field": field_name}})
        allowed = [e.value for e in enum]
        if value not in allowed:
            raise ValidationError(
                {field_name: _("unknown %(field)s %(value)r (allowed: %(allowed)s)")
                             % {"field": field_name, "value": value,
                                "allowed": ", ".join(allowed)}}
            )
        return value

    @staticmethod
    def _coerce_framework(value, current: str = "") -> str:
        """Empty, the shape of a framework id, or unchanged (a hand-written value
        in the file, such as `our own thing`, must not block saving the rest of the
        form). The library is not asked: a message keeps the id of a framework
        removed after it went out."""
        value = normalise_framework(value)
        if value and value != normalise_framework(current) and not FRAMEWORK_ID.fullmatch(value):
            raise ValidationError(
                {"framework": _("a framework id: lower case letters, digits and hyphens")})
        return value

    @staticmethod
    def _coerce_rule(value, current: str = "") -> str:
        """Empty, shaped like a research rule id (`r08`), or unchanged."""
        text = str(value or "").strip().lower()
        if text and text != normalise_rule(current) and not normalise_rule(text):
            raise ValidationError(
                {"lead_rule": _("a rule id: lower case letters, digits and hyphens, like r08")})
        return text

    def _coerce_stage(self, value, current: str = "") -> str:
        """Empty (the entry stage), a configured stage, or unchanged (a stage
        removed in Settings stays on the companies that are in it)."""
        value = self.stages.resolve(str(value or "").strip())
        if not value:
            return self.stages.entry
        if value != current and value not in self.stages:
            raise ValidationError(
                {"stage": _("unknown stage %(value)r (allowed: %(allowed)s)")
                          % {"value": value, "allowed": ", ".join(self.stages.names)}})
        return value

    def move_allowed(self, old: str, new: str) -> bool:
        """Whether the rules would let a company move `old` -> `new` without a
        fuss: always, unless the rules are enforced and forbid it. For the moves
        Hermit makes by itself (the first touch advances the entry stage), which
        are skipped rather than refused."""
        return (self.stage_rules != "enforce"
                or self.stages.move_problem(old, new) is None)

    def _check_move(self, old: str, new: str, force: bool = False) -> bool:
        """Apply the stage rules to one move. Returns True when a rule was
        overridden with `force` (the commit message says so); "warn" records a
        notice and lets the move through; "enforce" raises a ValidationError
        that names the legal moves. Off, or no rule in the way, does nothing."""
        if self.stage_rules == "off":
            return False
        problem = self.stages.move_problem(old, new)
        if problem is None:
            return False
        if force:
            return True
        if self.stage_rules == "warn":
            self.notices.append(problem)
            return False
        raise ValidationError({"stage": problem})

    def take_notices(self) -> list[str]:
        """The warnings "warn" mode raised since the last call; the caller shows them."""
        notices, self.notices = self.notices, []
        return notices

    def stage_rule_warnings(self) -> list[str]:
        """`check` warnings: a recorded move that today's rules forbid. History
        is never rewritten; this only says so. Nothing when the rules are off."""
        if self.stage_rules == "off":
            return []
        out = []
        for slug in sorted(self.companies):
            for e in self.companies[slug].stage_history:
                problem = self.stages.move_problem(e.from_stage, e.to_stage)
                if problem:
                    when = f"{e.date:%Y-%m-%d}" if e.date else "undated"
                    out.append(f"companies/{slug}: stage_history {when}: {problem} "
                               "under the current stage rules")
        return out

    def _reason_rules(self, stage: str, reason: str, requalify_on):
        """What a stage does to `lost_reason` and `requalify_on`, by its role: a
        lost stage needs a reason, lost, closed and parked stages keep one, only
        a parked stage keeps a requalify date. A stage Settings no longer has
        keeps both as they are."""
        if self.stages.requires_reason(stage) and not reason:
            raise ValidationError(
                {"lost_reason": _("lost_reason is required when stage is %(stage)s")
                                % {"stage": stage}})
        if self.stages.is_known(stage):
            if not self.stages.keeps_reason(stage):
                reason = ""
            if not self.stages.keeps_requalify(stage):
                requalify_on = None
        return reason, requalify_on

    def _coerce_outcome(self, value, current: str = "") -> str:
        """Empty, one of the configured outcomes, or unchanged (a legacy value
        already in the file must not block saving the rest of the form)."""
        value = (value or "").strip()
        if value and value != current and value not in self.outcomes:
            raise ValidationError(
                {"outcome": _("unknown outcome %(value)r (allowed: %(allowed)s)")
                            % {"value": value, "allowed": ", ".join(self.outcomes)}}
            )
        return value

    def _coerce_call_fields(self, channel: str, direction: str, call_outcome, call_type,
                            current_outcome: str = "", current_type: str = "",
                            ) -> tuple[str, str]:
        """(call_outcome, call_type), each in its configured spelling. Only an
        outbound call has them: elsewhere a new value is refused and one carried
        over from before the channel or direction changed is cleared. A value
        no longer in Settings stays on the call that has it."""
        outbound = is_outbound_call(channel, direction)
        result = []
        for key, label, value, current, choices in (
                ("call_outcome", "call outcome", call_outcome, current_outcome,
                 self.call_outcomes),
                ("call_type", "call type", call_type, current_type, self.call_types)):
            value = match_choice(value, choices)
            if not outbound:
                if value and value != current:
                    raise ValidationError({key: _("a %(label)s is only for an outbound call")
                                                % {"label": label}})
                value = ""
            elif value and value != current and value not in choices:
                raise ValidationError(
                    {key: _("unknown %(label)s %(value)r (allowed: %(choices)s)")
                          % {"label": label, "value": value,
                             "choices": ", ".join(choices)}})
            result.append(value)
        return result[0], result[1]

    def _update_call_fields(self, old: Interaction, new: Interaction, fields: dict) -> None:
        """Set new.call_outcome / new.call_type for an edit. A value is only
        looked at when the edit gives it or the call stops being outbound; one
        the edit leaves alone stays byte for byte, so a hand-written spelling
        never blocks an unrelated change. On anything that was not and is not
        an outbound call the keys are not the form's to change: what the file
        holds stays, and only a new non-empty value is refused."""
        was_out = is_outbound_call(old.channel, old.direction)
        now_out = is_outbound_call(new.channel, new.direction)
        if now_out:
            if "call_outcome" not in fields and "call_type" not in fields:
                return
            new.call_outcome, new.call_type = self._coerce_call_fields(
                new.channel, new.direction,
                fields.get("call_outcome", old.call_outcome),
                fields.get("call_type", old.call_type), old.call_outcome, old.call_type)
            # The one the edit did not give stays as the file had it.
            if "call_outcome" not in fields:
                new.call_outcome = old.call_outcome
            if "call_type" not in fields:
                new.call_type = old.call_type
            return
        # Not outbound now: refuse a new value, clear one carried over from an
        # outbound call, keep one on a record that never was one.
        self._coerce_call_fields(new.channel, new.direction,
                                 fields.get("call_outcome", ""), fields.get("call_type", ""),
                                 old.call_outcome, old.call_type)
        if was_out:
            new.call_outcome = new.call_type = ""
        else:
            new.call_outcome, new.call_type = old.call_outcome, old.call_type

    def _coerce_type(self, value, current: str = "", key: str = "type") -> str:
        """Empty, one of the configured task types, or unchanged (a type deleted
        in Settings stays on the to-dos that have it)."""
        value = " ".join(str(value or "").split())
        if value and value != current and value not in self.task_types:
            allowed = ", ".join(self.task_types) or "none set up in Settings"
            raise ValidationError({key: _("unknown task type %(value)r (allowed: %(allowed)s)")
                                       % {"value": value, "allowed": allowed}})
        return value

    # --- mutations: company

    @_locked
    def create_company(
        self,
        name,
        website="",
        linkedin="",
        country="",
        source="other",
        stage="",
        lost_reason="",
        requalify_on=None,
        value_eur_month=None,
        product_oneliner="",
        next_step="",
        next_step_due=None,
        next_step_status="open",
        tags=None,
        notes="",
        custom=None,
        next_step_type="",
    ) -> Company:
        name = (name or "").strip()
        if not name:
            raise ValidationError({"name": _("name is required")})
        country = self._coerce_enum(normalise_country(country), Country, "country", True, "")
        source = self._coerce_enum(source, Source, "source", True, "other")
        stage = self._coerce_stage(stage)
        requalify_on = self._coerce_date(requalify_on, "requalify_on")
        lost_reason, requalify_on = self._reason_rules(
            stage, (lost_reason or "").strip(), requalify_on)
        now = self.now()
        taken = set(self.companies)
        if self.companies_dir.exists():
            taken |= {p.name for p in self.companies_dir.iterdir() if p.is_dir()}
        slug = unique_slug(slugify(name, strip_legal=True, default="company"), taken)
        company = Company(
            name=name,
            slug=slug,
            website=normalise_website(website),
            linkedin=normalise_linkedin(linkedin),
            country=country,
            source=source,
            stage=stage,
            stage_changed=now.date(),
            lost_reason=lost_reason,
            requalify_on=requalify_on,
            value_eur_month=self._coerce_int(value_eur_month, "value_eur_month"),
            product_oneliner=" ".join((product_oneliner or "").split()),
            next_step=(next_step or "").strip(),
            next_step_due=self._coerce_date(next_step_due, "next_step_due"),
            next_step_status=self._coerce_enum(next_step_status, TaskStatus,
                                               "next_step_status", True, "open"),
            next_step_type=self._coerce_type(next_step_type, key="next_step_type"),
            tags=parse_tags(tags),
            created=now,
            updated=now,
            stages=self.stages,
        )
        company.extra = fields_mod.apply({}, custom or {})
        if not company.has_next_step:
            company.next_step_status = TaskStatus.OPEN.value
        if company.next_step_done:
            company.next_step_done_on = now.date()
        if stage != self.stages.entry:
            # The entry stage is the implicit start; any other start is recorded.
            company.stage_history = [StageChange(now.date(), "", stage, lost_reason)]
        message = f"company: {slug} created"
        with self.batch(message):
            self.write_company(company)
            self.companies[slug] = company
            self._notify(message)
            # A company has no notes body any more (format 19): what you know
            # about an account is a note on its timeline.
            if normalise_body(notes):
                self.create_interaction(slug, Channel.NOTE.value, "", body=notes, date=now)
                company = self.companies[slug]  # reloaded by the write: holds the note
        return company

    @_locked
    def update_company(self, slug: str, message: str | None = None,
                       force: bool | str = False, keep_drafts: bool = False,
                       **fields) -> Company:
        """Update fields; `message` overrides the default commit message.
        `force=True` moves the company even where the stage rules forbid it; the
        override is named in the commit message and nowhere else. (Hermit's own
        sweeps pass a word instead: they skip the rules without saying so.)
        A move from an open stage to one that is not open (closed, parked, won,
        lost) skips the company's open outreach items in the same commit, with the
        skip reason `company-closed`, unless `keep_drafts`; the count is a notice
        (`take_notices`). Moving between two stages that are not open, or back to an
        open one, touches no item."""
        company = self._current(slug)
        if company is None:
            raise ValidationError({"slug": _("unknown company %(company)r") % {"company": slug}})
        old_stage = company.stage
        new = Company(**{k: getattr(company, k) for k in COMPANY_COPY_FIELDS})
        new.stages = self.stages
        new.extra = dict(company.extra)
        if "custom" in fields:
            new.extra = fields_mod.apply(new.extra, fields.pop("custom") or {})
        new.contacts = company.contacts
        new.interactions = company.interactions

        if "name" in fields:
            name = (fields["name"] or "").strip()
            if not name:
                raise ValidationError({"name": _("name is required")})
            new.name = name
        if "website" in fields:
            new.website = normalise_website(fields["website"])
        if "linkedin" in fields:
            new.linkedin = normalise_linkedin(fields["linkedin"])
        if "country" in fields:
            new.country = self._coerce_enum(normalise_country(fields["country"]), Country, "country",
                                            True, "")
        if "source" in fields:
            new.source = self._coerce_enum(fields["source"], Source, "source", True,
                                           "other")
        overridden = False
        if "stage" in fields:
            new.stage = self._coerce_stage(fields["stage"], company.stage)
            overridden = (self._check_move(company.stage, new.stage, bool(force))
                          and force is True)
        if "lost_reason" in fields:
            new.lost_reason = (fields["lost_reason"] or "").strip()
        if "requalify_on" in fields:
            new.requalify_on = self._coerce_date(fields["requalify_on"], "requalify_on")
        if "value_eur_month" in fields:
            new.value_eur_month = self._coerce_int(fields["value_eur_month"],
                                                   "value_eur_month")
        if "product_oneliner" in fields:
            new.product_oneliner = " ".join((fields["product_oneliner"] or "").split())
        if "next_step" in fields:
            new.next_step = (fields["next_step"] or "").strip()
        if "next_step_due" in fields:
            new.next_step_due = self._coerce_date(fields["next_step_due"],
                                                  "next_step_due")
        if "next_step_type" in fields:
            new.next_step_type = self._coerce_type(fields["next_step_type"],
                                                   company.next_step_type, "next_step_type")
        status_explicit = False
        if "next_step_status" in fields:
            status = self._coerce_enum(fields["next_step_status"], TaskStatus,
                                       "next_step_status", True, "open")
            status_explicit = status != company.next_step_status
            new.next_step_status = status
        # A rewritten next step is a new task: it starts open unless the caller
        # changed the status in the same write.
        if new.next_step != company.next_step and not status_explicit:
            new.next_step_status = TaskStatus.OPEN.value
        if not new.has_next_step:
            new.next_step_status = TaskStatus.OPEN.value
        if not new.next_step_done:
            new.next_step_done_on = None
        elif not company.next_step_done or new.next_step_done_on is None:
            new.next_step_done_on = self.today()
        if "tags" in fields:
            new.tags = parse_tags(fields["tags"])
        # `notes` adds a company-level note; it never rewrites a legacy body.
        note = normalise_body(fields.get("notes") or "")

        new.lost_reason, new.requalify_on = self._reason_rules(
            new.stage, new.lost_reason, new.requalify_on)

        now = self.now()
        new.updated = now
        stage_changed = new.stage != old_stage
        if stage_changed:
            new.stage_changed = now.date()
            # Append-only: a new list so the old Company object stays untouched.
            new.stage_history = list(company.stage_history) + [
                StageChange(now.date(), old_stage, new.stage, new.lost_reason)]

        if not message:
            if stage_changed:
                message = f"company: {slug} stage {old_stage} -> {new.stage}"
            elif set(fields) == {"next_step_status"} and status_explicit:
                word = "done" if new.next_step_done else "reopened"
                message = f"company: {slug} next step {word}"
            else:
                message = f"company: {slug} updated"
        if overridden:
            message += "; stage rule overridden"
        closing = (stage_changed and self.stages.is_open(old_stage)
                   and not self.stages.is_open(new.stage))
        leaving = closing and not keep_drafts
        with self.batch(message):
            self.write_company(new)
            self.companies[slug] = new
            self._notify(message)
            if note:
                self.create_interaction(slug, Channel.NOTE.value, "", body=note)
                new = self.companies[slug]  # reloaded by the write: holds the note
            if leaving:
                from . import outreach
                skipped = outreach.skip_open_for_company(
                    self, slug, note=f"company moved to {new.stage}")
                if skipped:
                    self.notices.append(
                        f"{len(skipped)} open outreach draft"
                        f"{'s' if len(skipped) != 1 else ''} skipped "
                        f"({new.name} is {new.stage})")
            if closing:
                # Its sequences stop (or pause, with keep_drafts) in this same commit.
                from . import seqrun
                seqrun.stop_for_stage(self, slug, new.stage, keep_drafts)
        return new

    @_locked
    def requalify_due(self, today: date | None = None) -> list[str]:
        """Put every parked company whose requalify date has arrived back into
        the entry stage. Idempotent; one commit for all of them."""
        today = today or self.today()
        candidates = sorted(c.slug for c in self.companies.values()
                            if c.requalify_due(today))
        # Another process may have moved a candidate on since this index loaded.
        due = [slug for slug in candidates
               if (c := self._current(slug)) is not None and c.requalify_due(today)]
        if not due:
            return []
        if len(due) == 1:
            until = self.companies[due[0]].requalify_on
            message = f"company: {due[0]} requalified (parked until {until:%Y-%m-%d})"
        else:
            message = f"company: requalified {', '.join(due)} (parked until today)"
        with self.batch(message):
            for slug in due:
                self.update_company(slug, stage=self.stages.entry)
        return due

    @_locked
    def backfill_stage_history(self, slug: str, history: list[StageChange]) -> Company:
        """Write a reconstructed history (hermitcrm backfill-history) for a company
        that has none yet. Existing entries are never rewritten."""
        company = self._current(slug)
        if company is None:
            raise ValidationError({"slug": _("unknown company %(company)r") % {"company": slug}})
        if company.stage_history:
            raise ValidationError({"stage_history": _("%(slug)s already has a stage history")
                                                    % {"slug": slug}})
        new = Company(**{k: getattr(company, k) for k in COMPANY_COPY_FIELDS})
        new.stages = self.stages
        new.extra = dict(company.extra)
        new.contacts = company.contacts
        new.interactions = company.interactions
        new.stage_history = sorted(history, key=lambda e: e.date)
        new.updated = self.now()
        self.write_company(new)
        self.companies[slug] = new
        self._notify(f"company: {slug} stage history backfilled")
        return new

    # --- stages (config `stages`): the set, and the sweeps that follow a change

    def set_stages(self, stages: StageSet) -> None:
        """Swap in a new stage set (after Settings or a hand edit of config.toml)
        and hand it to every loaded company."""
        self.stages = stages
        for company in self.companies.values():
            company.stages = stages

    def stage_counts(self) -> dict[str, int]:
        """Companies per stage name, configured or not."""
        counts: dict[str, int] = {}
        for company in self.companies.values():
            counts[company.stage] = counts.get(company.stage, 0) + 1
        return counts

    def off_board(self) -> list[Company]:
        """Companies in a stage config.toml does not list, by name."""
        return sorted((c for c in self.companies.values()
                       if not self.stages.is_known(c.stage)), key=lambda c: c.name.lower())

    def stage_warnings(self) -> list[str]:
        """`check` warnings: a company in a stage the settings do not have."""
        return [f"companies/{c.slug}: stage {c.stage!r} is not in config.toml stages"
                for c in self.off_board()]

    def stage_users(self, names) -> list[str]:
        """Slugs of the companies in one of `names`, or with one in their history."""
        names = set(names)
        return sorted(c.slug for c in self.companies.values()
                      if c.stage in names or any(e.from_stage in names or e.to_stage in names
                                                 for e in c.stage_history))

    def unwritten_histories(self) -> int:
        """How many companies have a stage history that is only implied."""
        return sum(1 for c in self.companies.values()
                   if not c.stage_history and c.stage_entries())

    @_locked
    def materialise_stage_history(self, label: str = "settings") -> int:
        """Write out the start of every history that is only implied, in one
        commit. An implied start is "created in the entry stage" and follows the
        entry stage, so it is written down before a change that moves the entry
        stage (stages.entry_moves) rather than silently re-dating old companies.
        `label` starts the commit subject ("settings", or "ai: adjust" from the CLI).
        Returns how many companies were written."""
        self.load()
        todo = []
        for slug in sorted(self.companies):
            company = self.companies[slug]
            entries = [] if company.stage_history else company.stage_entries()
            if entries:
                company.stage_history = entries
                todo.append(company)
        if not todo:
            return 0
        n = len(todo)
        with self.batch(f"{label}: stage history written out for {n} "
                        f"compan{'y' if n == 1 else 'ies'}"):
            for company in todo:
                self.write_company(company)
                self._notify(f"company: {company.slug} stage history written out")
        return n

    @_locked
    def rename_stages(self, renames: dict[str, str], label: str = "settings") -> int:
        """Put the new name on `stage` and on every `stage_history` from/to of
        every company, in one commit. All renames apply at once, so two stages
        can swap names. Returns how many companies changed."""
        renames = {o: n for o, n in renames.items() if o and n and o != n}
        if not renames:
            return 0
        self.load()
        todo = []
        for slug in sorted(self.companies):
            company = self.companies[slug]
            stage = renames.get(company.stage, company.stage)
            history = [StageChange(e.date, renames.get(e.from_stage, e.from_stage),
                                   renames.get(e.to_stage, e.to_stage), e.reason)
                       for e in company.stage_history]
            if stage != company.stage or history != company.stage_history:
                company.stage, company.stage_history = stage, history
                todo.append(company)
        if len(renames) == 1:
            (old, new), = renames.items()
            subject = f'{label}: stage "{old}" renamed to "{new}"'
        else:
            subject = f"{label}: stages renamed: " + ", ".join(
                f'"{o}" to "{n}"' for o, n in renames.items())
        n = len(todo)
        with self.batch(subject) as ctx:
            for company in todo:
                self.write_company(company)
                self._notify(f"company: {company.slug} stage renamed")
            ctx["message"] += f" ({n} compan{'y' if n == 1 else 'ies'})"
        return n

    @_locked
    def remove_stage(self, name: str, move_to: str, reason: str = "",
                     label: str = "settings") -> int:
        """Move every company in stage `name` to `move_to`, as an ordinary stage
        change each (the history keeps the move), in one commit. `reason` is for
        a target that needs one (a lost stage) and a company without its own.
        Returns how many companies moved."""
        if move_to not in self.stages:
            raise ValidationError(
                {"move_to": _("unknown stage %(value)r (allowed: %(allowed)s)")
                            % {"value": move_to, "allowed": ", ".join(self.stages.names)}})
        self.load()
        movers = sorted((c for c in self.companies.values() if c.stage == name),
                        key=lambda c: c.slug)
        reason = (reason or "").strip()
        if (movers and self.stages.requires_reason(move_to) and not reason
                and any(not c.lost_reason for c in movers)):
            raise ValidationError(
                {"lost_reason": _("a reason is needed to move companies to %(stage)s")
                                % {"stage": move_to}})
        if not movers:
            return 0
        n = len(movers)
        with self.batch(f'{label}: stage "{name}" removed, {n} '
                        f'compan{"y" if n == 1 else "ies"} moved to "{move_to}"'):
            for company in movers:
                self.update_company(
                    company.slug, stage=move_to,
                    lost_reason=company.lost_reason or reason,
                    message=f'company: {company.slug} stage {name} -> {move_to}',
                    force="sweep")   # the stage is going away: not a move the rules judge
        return n

    # --- merging

    @staticmethod
    def _merge_value(field_name: str, keep_value, drop_value, choice: str | None):
        if choice == "drop":
            return drop_value
        if choice == "both":
            if field_name == "tags":
                return sorted(set(keep_value) | set(drop_value))
            if field_name == "notes":
                parts = [p.strip("\n") for p in (keep_value, drop_value) if p.strip()]
                return "\n\n---\n\n".join(parts) + "\n" if parts else ""
        if choice == "keep":
            return keep_value
        return drop_value if keep_value in ("", None, []) else keep_value

    def _merge_extra(self, a_extra: dict, b_extra: dict, choices: dict) -> dict:
        """Unknown front-matter keys, which is where custom fields live.

        Without this a merge kept only the fields the app knows by name and
        silently dropped everything else -- including every field the user
        defined themselves.
        """
        out = {}
        a_extra, b_extra = a_extra or {}, b_extra or {}
        for key in sorted(set(a_extra) | set(b_extra)):
            value = self._merge_value(key, a_extra.get(key), b_extra.get(key),
                                      choices.get(key))
            if value not in (None, "", []):
                out[key] = value
        return out

    # ----------------------------------------------------------------- tasks

    def _task_owner(self, slug: str, contact: str = ""):
        """(company, record) -- the record is the company or one of its contacts."""
        company = self._current(slug)
        if company is None:
            raise ValidationError({"slug": _("unknown company %(company)r") % {"company": slug}})
        if not contact:
            return company, company
        person = company.contacts.get(contact)
        if person is None:
            raise ValidationError({"contact": _("unknown contact %(contact)r for %(record)r")
                                              % {"contact": contact, "record": slug}})
        return company, person

    def _write_owner(self, company: Company, record) -> None:
        if record is company:
            self.write_company(company)
        else:
            self.write_contact(company.slug, record)

    def _task_at(self, record, index: int, text: str = "") -> Task:
        """The task at `index`, checked against `text` when the caller passes it.

        A page loaded before another change moved the list would otherwise tick
        off or delete the wrong line without saying anything.
        """
        if not 0 <= index < len(record.tasks):
            raise ValidationError({"task": _("that task is no longer there; reload the page")})
        task = record.tasks[index]
        if text and " ".join(text.split()) != task.text:
            raise ValidationError({"task": _("that task has changed since the page was "
                                           "loaded; reload and try again")})
        return task

    @_locked
    def add_task(self, slug: str, text: str, due=None, contact: str = "",
                 message: str | None = None, type: str = "") -> Task:
        company, record = self._task_owner(slug, contact)
        text = " ".join((text or "").split())
        if not text:
            raise ValidationError({"text": _("a task needs a line of text")})
        task = Task(text=text, due=self._coerce_date(due, "due"),
                    type=self._coerce_type(type))
        record.tasks = [*record.tasks, task]
        record.updated = self.now()
        where = f"{slug}/{contact}" if contact else slug
        self._write_owner(company, record)
        self._notify(message or f"task: {where} added")
        return task

    @_locked
    def set_task_done(self, slug: str, index: int, done: bool = True,
                      contact: str = "", text: str = "") -> Task:
        company, record = self._task_owner(slug, contact)
        task = self._task_at(record, index, text)
        task.done = bool(done)
        task.done_on = self.today() if task.done else None
        record.updated = self.now()
        where = f"{slug}/{contact}" if contact else slug
        verb = "done" if task.done else "reopened"
        self._write_owner(company, record)
        self._notify(f"task: {where} {verb}")
        return task

    @_locked
    def delete_task(self, slug: str, index: int, contact: str = "",
                    text: str = "") -> Task:
        company, record = self._task_owner(slug, contact)
        task = self._task_at(record, index, text)
        record.tasks = [t for i, t in enumerate(record.tasks) if i != index]
        record.updated = self.now()
        where = f"{slug}/{contact}" if contact else slug
        self._write_owner(company, record)
        self._notify(f"task: {where} deleted")
        return task

    @_locked
    def set_todo_type(self, slug: str, index: int | None, type: str,
                      contact: str = "", text: str = "") -> None:
        """Retype one to-do: task `index` of the company or `contact`, or the
        next-step fields when `index` is None."""
        if index is None:
            self.update_company(slug, next_step_type=type,
                                message=f"task: {slug} next step retyped")
            return
        company, record = self._task_owner(slug, contact)
        task = self._task_at(record, index, text)
        task.type = self._coerce_type(type, task.type)
        record.updated = self.now()
        where = f"{slug}/{contact}" if contact else slug
        self._write_owner(company, record)
        self._notify(f"task: {where} retyped")

    @_locked
    def edit_todo(self, slug: str, index: int | None, new_text: str, due=None,
                  contact: str = "", text: str = "") -> None:
        """Change the text and due date of one open to-do: task `index` of the
        company or `contact`, or the next-step fields when `index` is None.
        `text` is what the page showed, so a stale page is refused. Nothing
        is written when nothing changes."""
        new_text = " ".join((new_text or "").split())
        if not new_text:
            raise ValidationError({"text": _("a task needs a line of text")})
        new_due = self._coerce_date(due, "due")
        if index is None:
            company = self._current(slug)
            if company is None:
                raise ValidationError({"slug": _("unknown company %(company)r") % {"company": slug}})
            if not company.has_next_step:
                raise ValidationError({"task": _("that task is no longer there; reload the page")})
            if text and " ".join(text.split()) != " ".join(company.next_step.split()):
                raise ValidationError({"task": _("that task has changed since the page was "
                                               "loaded; reload and try again")})
            if company.next_step_done:
                raise ValidationError({"task": _("reopen the task before editing it")})
            if (new_text, new_due) == (company.next_step, company.next_step_due):
                return
            self.update_company(slug, next_step=new_text, next_step_due=new_due,
                                message=f"task: {slug} next step edited")
            return
        company, record = self._task_owner(slug, contact)
        task = self._task_at(record, index, text)
        if task.done:
            raise ValidationError({"task": _("reopen the task before editing it")})
        if (new_text, new_due) == (task.text, task.due):
            return
        task.text, task.due = new_text, new_due
        record.updated = self.now()
        where = f"{slug}/{contact}" if contact else slug
        self._write_owner(company, record)
        self._notify(f"task: {where} edited")

    def type_names_in_use(self) -> list[str]:
        """Every type some to-do carries, sorted; the filters offer these too."""
        return sorted({t.type for c in self.companies.values() for t in c.todos()
                       if t.type})

    def rename_task_type(self, old: str, new: str) -> int:
        """Put `new` on every to-do typed `old`, in one commit. Returns the count."""
        count = 0
        with self.batch(f'settings: task type "{old}" renamed to "{new}"') as ctx:
            for company in list(self.companies.values()):
                changed = company.next_step_type == old
                if changed:
                    company.next_step_type = new
                    count += 1
                for t in company.tasks:
                    if t.type == old:
                        t.type, changed = new, True
                        count += 1
                if changed:
                    self.write_company(company)
                    self._notify(f"task: {company.slug} retyped")
                for person in company.contacts.values():
                    hit = [t for t in person.tasks if t.type == old]
                    for t in hit:
                        t.type = new
                    if hit:
                        count += len(hit)
                        self.write_contact(company.slug, person)
                        self._notify(f"task: {company.slug}/{person.slug} retyped")
            ctx["message"] += f" ({count} to-do{'s' if count != 1 else ''})"
        return count

    def open_tasks(self, today=None) -> list[tuple[Company, object, int, Task]]:
        """Every open task in the folder as (company, record, index, task).

        The store already holds every company with its contacts in memory, so
        this is a walk, not a query.
        """
        out = []
        for company in self.companies.values():
            for index, task in enumerate(company.tasks):
                if not task.done:
                    out.append((company, company, index, task))
            for person in company.contacts.values():
                for index, task in enumerate(person.tasks):
                    if not task.done:
                        out.append((company, person, index, task))
        return out

    def _move_attachments(self, drop: str, keep: str) -> None:
        """The dropped company's stored files join the kept company's. Content-
        addressed names cannot clash with different content, so a name that is
        already there is the same file."""
        source = self.company_dir(drop) / "attachments"
        for path in sorted(source.glob("*")) if source.is_dir() else []:
            target = self.attachment_path(keep, path.name)
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(path), str(target))
                self._touch(target)

    @_locked
    def merge_companies(self, keep: str, drop: str,
                        choices: dict[str, str] | None = None) -> Company:
        """Fold company `drop` into `keep`: fields per `choices` (keep | drop |
        both; default keeps the non-empty one), contacts and interactions moved,
        the dropped folder deleted. One commit."""
        choices = choices or {}
        a = self._current(keep)
        b = self._current(drop) if drop != keep else a
        if a is None:
            raise ValidationError({"keep": _("unknown company %(company)r") % {"company": keep}})
        if b is None:
            raise ValidationError({"drop": _("unknown company %(company)r") % {"company": drop}})
        if keep == drop:
            raise ValidationError({"drop": _("a company cannot be merged into itself")})
        merged = Company(**{k: getattr(a, k) for k in COMPANY_COPY_FIELDS})
        merged.stages = self.stages
        for field_name in COMPANY_MERGE_FIELDS:
            setattr(merged, field_name, self._merge_value(
                field_name, getattr(a, field_name), getattr(b, field_name),
                choices.get(field_name)))
        merged.extra = self._merge_extra(a.extra, b.extra, choices)
        # Tasks are not a field you pick a winner for: dropping one side's list
        # would lose work silently, so both survive.
        merged.tasks = [*a.tasks, *b.tasks]
        merged.lost_reason, merged.requalify_on = self._reason_rules(
            merged.stage, merged.lost_reason, merged.requalify_on)
        if not merged.has_next_step:
            merged.next_step_status = "open"
        # The done date follows whichever side's next step won.
        merged.next_step_done_on = next(
            (side.next_step_done_on for side in (a, b)
             if side.next_step == merged.next_step and side.next_step_done), None
        ) if merged.next_step_done else None
        created = [c for c in (a.created, b.created) if c]
        merged.created = min(created) if created else a.created
        merged.updated = self.now()
        # Both histories survive, oldest first (stable for same-day entries).
        # When the merged stage is not where the combined history ends (e.g. a
        # stage picked by hand, or no history yet), record the move from ours.
        merged.stage_history = sorted(a.stage_history + b.stage_history,
                                      key=lambda e: e.date)
        last = merged.stage_history[-1].to_stage if merged.stage_history else a.stage
        if merged.stage != last:
            merged.stage_history.append(StageChange(
                merged.updated.date(), last, merged.stage, merged.lost_reason))

        merged.contacts = dict(a.contacts)
        slug_map: dict[str, str] = {}
        for cslug, contact in b.contacts.items():
            new_slug = unique_slug(cslug, set(merged.contacts))
            moved = Contact(**{k: getattr(contact, k) for k in CONTACT_COPY_FIELDS})
            moved.slug = new_slug
            self.write_contact(keep, moved)
            merged.contacts[new_slug] = moved
            slug_map[cslug] = new_slug
        for it in b.interactions:
            moved = Interaction(**{k: getattr(it, k) for k in INTERACTION_COPY_FIELDS})
            moved.contact = slug_map.get(it.contact, it.contact) if it.contact else ""
            moved.id = self._interaction_id(keep, moved)
            self.write_interaction(keep, moved)
        self.write_company(merged)
        self._move_attachments(drop, keep)
        self._touch(self.company_dir(drop))
        shutil.rmtree(self.company_dir(drop))
        self.companies.pop(drop, None)
        self.reload_company(keep)
        self._notify(f"company: {drop} merged into {keep}")
        return self.companies[keep]

    @_locked
    def delete_sample(self, slug: str) -> Company:
        """Delete a sample company's folder. Anything without `sample: true` on
        disk is refused: there is deliberately no way to delete your own companies."""
        company = self._current(slug)
        if company is None or not company.is_sample:
            raise ValidationError({"slug": _("%(slug)r is not the sample account; Hermit "
                                             "CRM does not delete your own companies")
                                          % {"slug": slug}})
        self._touch(self.company_dir(slug))
        shutil.rmtree(self.company_dir(slug))
        self.companies.pop(slug, None)
        self._notify(f"sample: {slug} removed")
        return company

    @_locked
    def merge_contacts(self, company_slug: str, keep: str, drop: str,
                       choices: dict[str, str] | None = None) -> Contact:
        """Fold contact `drop` into `keep` within one company; interactions of
        `drop` are re-pointed (and renamed) to `keep`. One commit."""
        choices = choices or {}
        company = self._current(company_slug)
        if company is None:
            raise ValidationError({"company": _("unknown company %(company)r") % {"company": company_slug}})
        a = company.contacts.get(keep)
        b = company.contacts.get(drop)
        if a is None:
            raise ValidationError({"keep": _("unknown contact %(contact)r") % {"contact": keep}})
        if b is None:
            raise ValidationError({"drop": _("unknown contact %(contact)r") % {"contact": drop}})
        if keep == drop:
            raise ValidationError({"drop": _("a contact cannot be merged into itself")})
        merged = Contact(**{k: getattr(a, k) for k in CONTACT_COPY_FIELDS})
        merged.extra = self._merge_extra(a.extra, b.extra, choices)
        merged.tasks = [*a.tasks, *b.tasks]   # never chosen between; see above
        for field_name in CONTACT_MERGE_FIELDS:
            setattr(merged, field_name, self._merge_value(
                field_name, getattr(a, field_name), getattr(b, field_name),
                choices.get(field_name)))
        if not merged.first_name and not merged.last_name:
            raise ValidationError({"first_name": _("first name is required")})
        created = [c for c in (a.created, b.created) if c]
        merged.created = min(created) if created else a.created
        merged.updated = self.now()
        self.write_contact(company_slug, merged)
        for it in company.interactions:
            if it.contact != drop:
                continue
            moved = Interaction(**{k: getattr(it, k) for k in INTERACTION_COPY_FIELDS})
            moved.contact = keep
            old_path = self.interaction_file(company_slug, it.id)
            moved.id = self._interaction_id(company_slug, moved, exclude=it.id)
            self.write_interaction(company_slug, moved)
            if moved.id != it.id and old_path.exists():
                self._touch(old_path)
                old_path.unlink()
        dropped = self.contact_file(company_slug, drop)
        self._touch(dropped)
        dropped.unlink(missing_ok=True)
        self.reload_company(company_slug)
        self._notify(f"contact: {company_slug}/{drop} merged into {keep}")
        return self.companies[company_slug].contacts[keep]

    # --- mutations: contact

    @_locked
    def create_contact(self, company_slug: str, first_name, last_name="", title="",
                       linkedin="", email="", phone="", role="", notes="",
                       custom=None, language="") -> Contact:
        company = self._current(company_slug)
        if company is None:
            raise ValidationError({"company": _("unknown company %(company)r") % {"company": company_slug}})
        first_name = " ".join((first_name or "").split())
        last_name = " ".join((last_name or "").split())
        if not first_name and not last_name:
            raise ValidationError({"first_name": _("first name is required")})
        name = f"{first_name} {last_name}".strip()
        now = self.now()
        existing = set(company.contacts)
        contacts_dir = contained(self.company_dir(company_slug), "contacts")
        if contacts_dir.is_dir():
            existing |= {p.stem for p in contacts_dir.glob("*.md")}
        contact = Contact(
            first_name=first_name,
            last_name=last_name,
            slug=unique_slug(slugify(name, default="contact"), existing),
            title=(title or "").strip(),
            linkedin=normalise_linkedin(linkedin),
            email=self._coerce_email(email),
            phone=(phone or "").strip(),
            role=self._coerce_enum(role, Role, "role", True, ""),
            language=normalise_language(language),
            created=now,
            updated=now,
        )
        contact.extra = fields_mod.apply({}, custom or {})
        message = f"contact: {company_slug}/{contact.slug} created"
        with self.batch(message):
            self.write_contact(company_slug, contact)
            company.contacts[contact.slug] = contact
            self._notify(message)
            # A contact has no notes body any more (format 7): what you know
            # about a person is a note on their timeline.
            if normalise_body(notes):
                self.create_interaction(company_slug, Channel.NOTE.value, "",
                                        contact=contact.slug, body=notes, date=now)
        return contact

    @_locked
    def update_contact(self, company_slug: str, cslug: str, message: str | None = None,
                       **fields) -> Contact:
        company = self._current(company_slug)
        if company is None:
            raise ValidationError({"company": _("unknown company %(company)r") % {"company": company_slug}})
        contact = company.contacts.get(cslug)
        if contact is None:
            raise ValidationError({"contact": _("unknown contact %(contact)r") % {"contact": cslug}})
        new = Contact(**{k: getattr(contact, k) for k in (
            "first_name", "last_name", "slug", "title", "linkedin", "email", "phone",
            "role", "language", "tasks", "created", "updated", "notes")})
        new.extra = dict(contact.extra)
        if "custom" in fields:
            new.extra = fields_mod.apply(new.extra, fields.pop("custom") or {})
        if "first_name" in fields:
            new.first_name = " ".join((fields["first_name"] or "").split())
        if "last_name" in fields:
            new.last_name = " ".join((fields["last_name"] or "").split())
        if not new.first_name and not new.last_name:
            raise ValidationError({"first_name": _("first name is required")})
        if "title" in fields:
            new.title = (fields["title"] or "").strip()
        if "linkedin" in fields:
            new.linkedin = normalise_linkedin(fields["linkedin"])
        if "email" in fields:
            new.email = self._coerce_email(fields["email"])
        if "phone" in fields:
            new.phone = (fields["phone"] or "").strip()
        if "role" in fields:
            new.role = self._coerce_enum(fields["role"], Role, "role", True, "")
        if "language" in fields:
            new.language = normalise_language(fields["language"])
        note = normalise_body(fields.get("notes") or "")
        new.updated = self.now()
        message = message or f"contact: {company_slug}/{new.slug} updated"
        with self.batch(message):
            self.write_contact(company_slug, new)
            company.contacts[new.slug] = new
            self._notify(message)
            # `notes` adds a note interaction; it never rewrites a legacy body.
            if note:
                self.create_interaction(company_slug, Channel.NOTE.value, "",
                                        contact=new.slug, body=note)
        return new

    @_locked
    def delete_contact(self, company_slug: str, cslug: str) -> Contact:
        """Remove one contact file. Its interactions stay on the company with
        the contact cleared (front matter only; bodies are untouched), so the
        record of what happened survives. One commit for all of it."""
        company = self._current(company_slug)
        if company is None:
            raise ValidationError({"company": _("unknown company %(company)r") % {"company": company_slug}})
        contact = company.contacts.get(cslug)
        if contact is None:
            raise ValidationError({"contact": _("unknown contact %(contact)r") % {"contact": cslug}})
        linked = [i.id for i in company.interactions if i.contact == cslug]
        message = f"contact: {company_slug}/{cslug} deleted"
        if linked:
            message += f" ({len(linked)} interaction(s) kept without a contact)"
        with self.batch(message):
            for id in linked:
                self.update_interaction(company_slug, id, contact="")
            gone = self.contact_file(company_slug, cslug)
            self._touch(gone)
            gone.unlink(missing_ok=True)
            company.contacts.pop(cslug, None)
            self.reload_company(company_slug)  # the index may hold a newer object
            self._notify(message)
        return contact

    # --- mutations: interaction

    def _interaction_id(self, company_slug: str, it: Interaction,
                        exclude: str | None = None) -> str:
        base = it.base_id()
        candidate, n = base, 1
        while True:
            if candidate == exclude or not self.interaction_file(
                    company_slug, candidate).exists():
                return candidate
            n += 1
            candidate = f"{base}-{n}"

    @_locked
    def create_interaction(self, company_slug: str, channel, direction, subject="",
                           contact="", date=None, outcome="", body="",
                           source="manual", message_id="", custom=None,
                           approach="", framework="", lead_rule="",
                           call_outcome="", call_type="",
                           attachments: Sequence[Incoming | Attachment] = ()) -> Interaction:
        company = self._current(company_slug)
        if company is None:
            raise ValidationError({"company": _("unknown company %(company)r") % {"company": company_slug}})
        subject = (subject or "").strip()
        channel = self._coerce_enum(channel, Channel, "channel", False)
        direction = ("" if channel == Channel.NOTE.value
                     else self._coerce_enum(direction, Direction, "direction", False))
        contact = (contact or "").strip()
        if contact and contact not in company.contacts:
            raise ValidationError(
                {"contact": _("unknown contact %(contact)r for %(record)r") % {"contact": contact, "record": company_slug}}
            )
        when = self._coerce_datetime(date, "date") or self.now()
        call_outcome, call_type = self._coerce_call_fields(channel, direction,
                                                           call_outcome, call_type)
        it = Interaction(
            id="",
            date=when,
            channel=channel,
            direction=direction,
            contact=contact,
            subject=subject,
            framework=self._coerce_framework(framework),
            approach=(approach or "").strip(),
            lead_rule=self._coerce_rule(lead_rule),
            outcome=self._coerce_outcome(outcome),
            call_outcome=call_outcome,
            call_type=call_type,
            source=self._coerce_enum(source, InteractionSource, "source", False),
            message_id=(message_id or "").strip(),
            body=normalise_body(body),
        )
        it.extra = fields_mod.apply({}, custom or {})
        it.id = self._interaction_id(company_slug, it)
        for att in attachments:  # a reference to a file already stored must resolve
            if isinstance(att, Attachment) and not self.attachment_path(
                    company_slug, att.file).exists():
                raise ValidationError({"files": _("%(name)s is not in this company's files") % {"name": att.name}})
        message = (f"interaction: {company_slug} {it.label} "
                   f"{it.contact_label} {when:%Y-%m-%dT%H:%M}")
        # A logged interaction means contact was made: a prospect becomes
        # engaged, in the same commit as the interaction. A note is not contact.
        entry, target = self.stages.entry, self.stages.advance_target
        advance = (target is not None and company.stage == entry and it.is_touch
                   and self.move_allowed(entry, target))
        if advance:
            message += f"; stage {entry} -> {target}"
        # An outreach item marked ready is sent once you log the message, by
        # hand, BCC or the extension: same commit. It lends the interaction
        # its framework and approach when the interaction has none.
        from . import outreach
        sent = outreach.sent_by_interaction(self.root, company_slug, it)
        for item in sent:
            it.framework = it.framework or item.framework
            it.approach = it.approach or item.approach
            it.lead_rule = it.lead_rule or item.lead_rule
            message += f"; outreach {item.id} sent"
        stored = self.add_files(company_slug, [a for a in attachments if isinstance(a, Incoming)])
        it.attachments = [a for a in attachments if isinstance(a, Attachment)] + [
            a for a in stored if a not in attachments]
        if it.attachments:
            n = len(it.attachments)
            message += f"; {n} file{'s' if n != 1 else ''}"
        with self.batch(message):
            for item in sent:
                self._touch(self.root / outreach.write_item(self.root, item))
            self.write_interaction(company_slug, it)
            company.interactions.append(it)
            company.interactions.sort(key=lambda i: (i.date or datetime.min, i.id),
                                      reverse=True)
            self._notify(message)
            if advance:
                self.update_company(company_slug, stage=target)
        return it

    @_locked
    def update_interaction(self, company_slug: str, id: str,
                           add_files: Sequence[Incoming] = (),
                           remove_files: Sequence[str] = (), **fields) -> Interaction:
        company = self._current(company_slug)
        if company is None:
            raise ValidationError({"company": _("unknown company %(company)r") % {"company": company_slug}})
        old = next((i for i in company.interactions if i.id == id), None)
        if old is None:
            raise ValidationError({"id": _("unknown interaction %(id)r") % {"id": id}})
        new = Interaction(**{k: getattr(old, k) for k in INTERACTION_COPY_FIELDS})
        new.extra = dict(old.extra)
        new.attachments = list(old.attachments)
        gone = [f for f in remove_files if f]
        held = {a.file for a in old.attachments}
        for file in gone:
            if file not in held:
                raise ValidationError({"files": f"{file!r} is not attached to this interaction"})
        new.attachments = [a for a in new.attachments if a.file not in gone]
        if "custom" in fields:
            new.extra = fields_mod.apply(new.extra, fields.pop("custom") or {})
        if "date" in fields:
            when = self._coerce_datetime(fields["date"], "date")
            if when is None:
                raise ValidationError({"date": _("date is required")})
            new.date = when
        if "channel" in fields:
            new.channel = self._coerce_enum(fields["channel"], Channel, "channel", False)
        if new.channel == Channel.NOTE.value:
            new.direction = ""
        elif "direction" in fields:
            new.direction = self._coerce_enum(fields["direction"], Direction,
                                              "direction", False)
        elif not new.direction:
            raise ValidationError({"direction": _("direction is required")})
        if "contact" in fields:
            contact = (fields["contact"] or "").strip()
            if contact and contact not in company.contacts:
                raise ValidationError(
                    {"contact": _("unknown contact %(contact)r for %(record)r") % {"contact": contact, "record": company_slug}}
                )
            new.contact = contact
        if "subject" in fields:
            new.subject = (fields["subject"] or "").strip()
        if "framework" in fields:
            new.framework = self._coerce_framework(fields["framework"], old.framework)
        if "approach" in fields:
            new.approach = (fields["approach"] or "").strip()
        if "lead_rule" in fields:
            new.lead_rule = self._coerce_rule(fields["lead_rule"], old.lead_rule)
        if "outcome" in fields:
            new.outcome = self._coerce_outcome(fields["outcome"], old.outcome)
        self._update_call_fields(old, new, fields)
        if "body" in fields:
            new.body = normalise_body(fields["body"])

        # Last, after every field has been checked: a refused edit leaves no file behind.
        if add_files:
            new.attachments += [a for a in self.add_files(company_slug, add_files)
                                if a not in new.attachments]
        old_path = self.interaction_file(company_slug, old.id)
        desired = new.base_id()
        suffix = old.id[len(desired) + 1:]
        keeps_id = old.id == desired or (
            old.id.startswith(desired + "-") and suffix.isdigit()
        )
        if not keeps_id:
            new.id = self._interaction_id(company_slug, new, exclude=old.id)
        self.write_interaction(company_slug, new)
        if new.id != old.id and old_path.exists():
            self._touch(old_path)
            old_path.unlink()
        company.interactions = [i for i in company.interactions if i.id != old.id]
        company.interactions.append(new)
        company.interactions.sort(key=lambda i: (i.date or datetime.min, i.id),
                                  reverse=True)
        self._drop_unreferenced(company_slug, gone)
        if set(fields) == {"outcome"}:
            self._notify(f"interaction: {company_slug} {new.id} outcome "
                         f"{new.outcome or 'unknown'}")
        elif not fields and (gone or add_files):
            what = "changed" if gone and add_files else "removed" if gone else "added"
            self._notify(f"interaction: {company_slug} {new.id} files {what}")
        else:
            self._notify(f"interaction: {company_slug} {new.id} updated")
        return new

    @_locked
    def delete_interaction(self, company_slug: str, id: str) -> Interaction:
        """Remove one interaction file; the commit (the path is recorded for it)
        records the deletion. The company's list is updated in place, as
        update_interaction does, so pages see it gone at once."""
        company = self._current(company_slug)
        if company is None:
            raise ValidationError({"company": _("unknown company %(company)r") % {"company": company_slug}})
        it = next((i for i in company.interactions if i.id == id), None)
        if it is None:
            raise ValidationError({"id": _("unknown interaction %(id)r") % {"id": id}})
        gone = self.interaction_file(company_slug, id)
        self._touch(gone)
        gone.unlink(missing_ok=True)
        company.interactions = [i for i in company.interactions if i.id != id]
        self._drop_unreferenced(company_slug, [a.file for a in it.attachments])
        self._notify(f"interaction: {company_slug} deleted {id}")
        return it
