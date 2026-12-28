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

"""FastAPI application: server-rendered HTML over the Markdown file store.

Every mutation goes through ``Store``; the store's ``on_write`` hook
regenerates PIPELINE.md and commits, so the files on disk and git history stay
the single source of truth.
"""

from __future__ import annotations

import calendar
import dataclasses
import hashlib
import hmac
import ipaddress
import json
import logging
import platform as platform_info
import re
import socket
import subprocess
import sys
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from secrets import token_urlsafe
from typing import Callable
from urllib.parse import parse_qsl as _parse_qsl, quote, urlencode, urlparse

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import (FileResponse, HTMLResponse, JSONResponse, PlainTextResponse,
                               RedirectResponse, Response, StreamingResponse)
from fastapi.staticfiles import StaticFiles
from markupsafe import Markup, escape
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import QueryParams

from . import __version__, updates
from . import attachments as attachments_mod
from . import calling, clientfiles
from . import upgrade as upgrading
from . import templatecache
from fastapi.templating import Jinja2Templates

from . import (adjust, bcc, brief, calendar_sync, capture, conversation, dashboards, disclaimer,
               feedback,
               fields as custom, filters, followups, history, messaging, migrations,
               pipeline, reports, sample, welcome)
from . import feed as feed_mod
from . import layout, pages
from . import jobs as background
from . import playbook, textsource
from . import enrolments as seq_enrolments
from . import dateformat, i18n, schedule, scrape, secrets, task_types, usertheme, vcard
from . import stage_ops
from . import stages as stages_mod
from . import (exemplars, learning, linkedin, mailboxes, notes, outreach, routines, send,
               sendplan, sendqueue, seqrun, sequences, suppress)
from . import help as helpdocs
from . import tracking as tracking_mod
from . import setup as setup_steps
from .filters import Column
from .enrich import Enricher, EnrichError, model_label
from . import ask as asking
from . import ask_saved, ask_state
from .scrape import ScrapeError
from .importer import (
    CONTACT_COLUMNS,
    CONTACT_PREFIXES,
    MODES,
    alias_help,
    apply_import,
    decode_upload,
    parse_table,
    plan_import,
)
from .gitops import GitOps
from .i18n import N_, gettext as _, ngettext
from .paths import contained
from .models import (
    Channel,
    Company,
    DEFAULT_CALL_OUTCOMES,
    DEFAULT_CALL_TYPES,
    DEFAULT_OUTCOMES,
    Direction,
    Role,
    Country,
    Source,
    TaskStatus,
    Todo,
    ValidationError,
    fmt_date,
    fmt_datetime,
    normalise_email,
    normalise_website,
    safe_href,
    parse_date,
    slugify,
    split_name,
    is_outbound_call,
    with_interested,
)
from .stages import DEFAULT_STAGES, StageSet
from .store import (
    COMPANY_MERGE_FIELDS, CONTACT_MERGE_FIELDS, DEFAULT_CONFIG, Store, load_config,
    normalise_body,
)

logger = logging.getLogger("crm.web")

HERE = Path(__file__).resolve().parent
BASE_URL = "http://127.0.0.1:8765"

# FastAPI (0.142 on) has OpenTelemetry built in and runs it on every request once
# it believes a provider is set up. Hermit CRM sends no telemetry, so every part
# is off, including exporters configured from environment variables. It also
# keeps requests clear of that code: opentelemetry-api 1.46.0 renamed the default
# logger provider, FastAPI 0.165.1 took it for a configured one and crashed every
# request on a get_logger() call 1.46.0 no longer accepts.
NO_FASTAPI_TELEMETRY = {"tracing": False, "metrics": False, "logs": False,
                        "operation_spans": False, "auto_configure": False}

SOURCES = [s.value for s in Source]
COUNTRIES = [c.value for c in Country]
TASK_STATUSES = [t.value for t in TaskStatus]
ROLES = [r.value for r in Role]
CHANNELS = [c.value for c in Channel]
DIRECTIONS = [d.value for d in Direction]


def message_statuses(outcomes: list[str]) -> list[str]:
    """Every value the Messages tab can show: the config outcomes plus "unknown"."""
    return [o for o in outcomes if o] + ["unknown"]


def asset_version(folder: Path = HERE / "static") -> str:
    """The ?v= on static URLs: a hash of the files, not the version number, so an
    update within one version (a rebuilt tarball) never shows yesterday's
    stylesheet from the browser's cache."""
    digest = hashlib.sha256()
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        digest.update(path.relative_to(folder).as_posix().encode() + b"\0" + path.read_bytes())
    return digest.hexdigest()[:10]


# --------------------------------------------------------------------- filters


def custom_columns(defs: list, view: str) -> list[Column]:
    """Filterable columns for the user's own fields.

    `Column` already takes a getter, so a custom field needs no change to the
    filter engine at all: it reads out of `extra` and the whole operator
    syntax (`!foo`, `>5`, `-`, `*`) works on it unmodified.
    """
    return [_custom_column(d) for d in defs if d.shows_in(view)]


def _custom_column(d) -> Column:
    kinds = {"number": "number", "date": "date", "select": "enum", "text": "text"}
    return Column(d.key, d.label, kinds.get(d.type, "text"), options=list(d.options),
                  getter=lambda obj: (getattr(obj, "extra", None) or {}).get(d.key))


# The buttons the company page shows for the two default exit stages. A stage of
# another name gets its own name, capitalised.
EXIT_VERBS = {"disqualified": N_("Disqualify"), "temp-disqualified": N_("Temp disqualify")}


def stage_exits(stages: StageSet) -> list[dict]:
    """The stages the company page offers to move a company out of the
    pipeline into: every closed (not won or lost) and parked stage, in
    Settings order. `parked` ones also ask until when."""
    return [{"name": s.name, "parked": s.role == "parked",
             "label": _(EXIT_VERBS[s.name]) if s.name in EXIT_VERBS
             else s.name.replace("-", " ").capitalize()}
            for s in stages if s.role in ("closed", "parked")]


def stage_keeps(stages: StageSet, name: str) -> str:
    """What a stage keeps beside its name, for the company form to show only
    then: "" (nothing), "reason", or "reason requalify" (a parked stage)."""
    if not stages.keeps_reason(name):
        return ""
    return "reason requalify" if stages.keeps_requalify(name) else "reason"


def scope_columns(defs: list, scope: str) -> list[Column]:
    """Every custom field of one record type as a column, whatever its
    `show_in`: what layout.toml's `columns` may pick from."""
    return [_custom_column(d) for d in defs if d.applies_to == scope]


# The Companies list's last column: the website and LinkedIn links. It is not
# a filter, but layout.toml can move or drop it like any other column.
LINKS = Column("links", "links")


def _next_type(company) -> str:
    """The type of the company's open next step; "" when none or done."""
    todo = company.next_todo()
    return todo.type if todo and not todo.done else ""


def company_columns(defs: list | None = None,
                    type_options: list[str] | None = None,
                    stages: StageSet | None = None) -> list[Column]:
    return [
        Column("name", _("name")),
        Column("country", _("country"), "enum", COUNTRIES),
        Column("stage", _("stage"), "enum", (stages or DEFAULT_STAGES).names),
        Column("source", _("source"), "enum", SOURCES),
        *custom_columns(defs or [], "companies"),
        Column("tags", _("tags")),
        Column("last_touch", _("last touch"), "date"),
        # The next step is derived (the open to-do due first); the keys keep
        # their old names so bookmarked filters still work.
        Column("next_step", _("next step"), getter=lambda c: c.next_text),
        *([Column("next_type", _("next type"), "enum", [*type_options, task_types.NONE],
                  getter=lambda c: _next_type(c) or task_types.NONE)]
          if type_options else []),
        Column("next_step_due", _("due"), "date", getter=lambda c: c.next_due),
    ]


def board_columns(defs: list | None = None,
                  stages: StageSet | None = None) -> list[Column]:
    return [
        Column("stage", _("columns"), "enum", (stages or DEFAULT_STAGES).board),
        Column("name", _("name")),
        Column("country", _("country"), "enum", COUNTRIES),
        Column("source", _("source"), "enum", SOURCES),
        *custom_columns(defs or [], "board"),
        Column("tags", _("tags")),
        Column("next_step_due", _("due"), "date", getter=lambda c: c.next_due),
    ]


class TodoRow:
    """One line of the Tasks page: a company's to-do with the company attached.

    The next step is not a separate kind of record: it is the company's open
    to-do due first, so `is_next` is worked out here, per company.
    """

    def __init__(self, company: Company, todo: Todo, is_next: bool):
        self.company = company
        self.todo = todo
        self.is_next = is_next
        self.contact = todo.contact
        self.text = todo.text
        self.due = todo.due
        self.done_on = todo.done_on
        self.type = todo.type
        self.who = todo.contact.name if todo.contact else company.name
        self.company_name = company.name
        self.stage = company.stage
        self.status = "done" if todo.done else "open"

    @property
    def href(self) -> str:
        base = f"/companies/{self.company.slug}"
        return f"{base}/contacts/{self.contact.slug}" if self.contact else base


def todo_rows(companies, include_done: bool = False) -> list[TodoRow]:
    """Every to-do of `companies`, open first by due date (undated last)."""
    rows = []
    for company in companies:
        first = company.next_todo()
        todos = company.todos() if include_done else company.open_todos()
        for todo in todos:
            is_next = (first is not None and not first.done and not todo.done
                       and todo.key == first.key)
            rows.append(TodoRow(company, todo, is_next))
    rows.sort(key=lambda r: (r.todo.done, r.due is None, r.due or date.min,
                             r.company_name.lower()))
    return rows


def task_columns(type_options: list[str] | None = None,
                 stages: StageSet | None = None) -> list[Column]:
    """The Tasks table; a type column only once there are types to show."""
    cols = [
        Column("due", _("due"), "date"),
        Column("text", _("what")),
    ]
    if type_options:
        cols.append(Column("type", _("type"), "enum", [*type_options, task_types.NONE],
                           getter=lambda r: r.type or task_types.NONE))
    return cols + [
        Column("who", _("for")),
        Column("company_name", _("company")),
        Column("stage", _("stage"), "enum", (stages or DEFAULT_STAGES).names),
        Column("status", _("status"), "enum", ["open", "done"]),
        Column("done_on", _("done on"), "date"),
    ]


# The quick date chips on the Tasks page: key, label, test on (due, today).
TASK_WHEN = [
    ("overdue", N_("Overdue"), lambda d, t: d is not None and d < t),
    ("today", N_("Today"), lambda d, t: d == t),
    ("week", N_("Next 7 days"), lambda d, t: d is not None and t <= d <= t + timedelta(days=7)),
    ("later", N_("Later"), lambda d, t: d is not None and d > t + timedelta(days=7)),
    ("none", N_("No date"), lambda d, t: d is None),
]


async def read_uploads(request: Request, limit: int) -> list[attachments_mod.Incoming]:
    """The files of a submitted form (field `files`), read in 1 MB chunks so one
    over `limit` is refused as soon as it is too big. The browser sends an empty
    part when no file was chosen, and an empty file is not worth keeping: both
    are skipped, so is a field that is plain text."""
    out = []
    for upload in (await request.form()).getlist("files"):
        name = getattr(upload, "filename", "") or ""
        if not name or not hasattr(upload, "read"):
            continue
        chunks, size = [], 0
        while chunk := await upload.read(1 << 20):
            size += len(chunk)
            if size > limit:
                raise ValidationError({"files": (
                    _("%(name)s is larger than %(limit)s MB (attachment_max_mb in config.toml)")
                    % {"name": attachments_mod.safe_name(name), "limit": limit >> 20})})
            chunks.append(chunk)
        if size:
            out.append(attachments_mod.Incoming(name, b"".join(chunks)))
    return out


def attachment_json(company_slug: str, att) -> dict:
    return {"file": att.file, "name": att.name, "size": att.size, "type": att.type,
            "url": f"/companies/{company_slug}/attachments/{quote(att.file)}"}


def is_loopback(request: Request | None) -> bool:
    """The request comes from this computer itself, not a phone on the network.
    Only then may a page open files in their apps: the app opens them on the
    computer it runs on, which is no use to (and not for) anyone else."""
    host = getattr(getattr(request, "client", None), "host", "") or ""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def file_response(path: Path, name: str, download: bool = False) -> FileResponse:
    """A file for the browser. Only the harmless types open in a tab
    (attachments.INLINE_TYPES); everything else downloads, and none can run
    script on this origin."""
    kind = attachments_mod.media_type(name)
    inline = kind in attachments_mod.INLINE_TYPES and not download
    # A PDF viewer does not start inside a sandboxed document; the PDF is not
    # a page and has nothing to script on this origin.
    policy = "default-src 'none'" if kind == "application/pdf" \
        else "sandbox; default-src 'none'"
    return FileResponse(
        path, media_type=kind + ("; charset=utf-8" if kind == "text/plain" else ""),
        filename=name, content_disposition_type="inline" if inline else "attachment",
        headers={"X-Content-Type-Options": "nosniff", "Content-Security-Policy": policy,
                 "Cache-Control": "private, max-age=3600"})


def safe_back(back: str, default: str) -> str:
    """A same-site path (with its query) to return to; anything else is `default`.
    A flash left over from the last redirect is dropped."""
    back = (back or "").strip()
    if not back.startswith("/") or back.startswith("//") or "\\" in back:
        return default
    parts = urlparse(back)
    query = [(k, v) for k, v in _parse_qsl(parts.query) if k != "flash"]
    return parts.path + ("?" + urlencode(query) if query else "")


class ContactRow:
    """One row of the Contacts tab: a contact with its company attached."""

    def __init__(self, company: Company, contact):
        self.company = company
        self.contact = contact
        self.slug = contact.slug
        self.name = contact.name
        self.title = contact.title
        self.role = contact.role
        self.email = contact.email
        self.phone = contact.phone
        self.linkedin = contact.linkedin
        self.company_name = company.name
        self.company_slug = company.slug
        self.extra = contact.extra  # custom fields read from here
        self.last_touch = company.contact_last_touch(contact.slug)
        self.interaction_count = sum(
            1 for i in company.interactions if i.contact == contact.slug)


def contact_columns(defs: list | None = None) -> list[Column]:
    return [
        Column("name", _("name")),
        Column("company_name", _("company")),
        Column("title", _("title")),
        Column("email", _("email")),
        Column("phone", _("phone")),
        Column("linkedin", _("linkedin")),
        Column("last_touch", _("last touch"), "date"),
        Column("interaction_count", _("interactions"), "number"),
        *custom_columns(defs or [], "contacts"),
    ]


class MessageRow:
    """One outbound message on the Messages tab, with its derived outcome."""

    def __init__(self, company: Company, it, status: str, uses: int):
        self.company = company
        self.it = it
        self.id = it.id
        self.date = it.date
        self.company_name = company.name
        self.company_slug = company.slug
        self.contact = contact_label(company, it.contact)
        self.contact_slug = it.contact
        self.channel = it.channel
        self.subject = it.subject
        self.framework = it.framework
        self.body = it.body
        self.preview = " ".join(it.body.split())
        self.status = status
        self.explicit = it.outcome  # "" when the status was derived
        self.uses = uses
        self.country = company.country
        self.language = company.language
        self.stage = company.stage
        self.extra = it.extra  # custom fields read from here


def message_columns(statuses: list[str], defs: list | None = None,
                    stages: StageSet | None = None) -> list[Column]:
    return [
        Column("date", _("sent"), "date"),
        Column("company_name", _("company")),
        Column("contact", _("contact")),
        Column("channel", _("channel"), "enum", CHANNELS),
        Column("framework", _("framework")),
        Column("country", _("country"), "enum", COUNTRIES),
        Column("stage", _("stage"), "enum", (stages or DEFAULT_STAGES).names),
        Column("status", _("outcome"), "enum", statuses),
        Column("uses", _("uses"), "number"),
        *custom_columns(defs or [], "messages"),
        Column("body", _("message")),
    ]


def normalised_body(text: str) -> str:
    return " ".join((text or "").split()).lower()


# -------------------------------------------------------------------- listings
#
# What a list page shows for one query string, outside its route, so that a
# dashboard widget (dashboards.py) gets exactly the rows the page would: the
# widget's link opens the same query on the page.


@dataclasses.dataclass
class Listing:
    columns: list[Column]
    active: dict
    sort: str
    dir: str
    rows: list
    extra: dict = dataclasses.field(default_factory=dict)


def company_listing(store: Store, params, defs: list | None = None,
                    type_options: list[str] | None = None, q: str = "",
                    cols: list[Column] | None = None) -> Listing:
    """The Companies tab: search, filters, then the parked ones out unless
    asked for (`parked=1`) or filtered on, then the sort. `cols` overrides
    the default columns (the app passes layout.toml's)."""
    cols = cols or company_columns(defs, type_options, store.stages)
    active = filters.parse(params, cols)
    sort_key, sort_dir = filters.parse_sort(params, cols)
    companies = filters.apply(store.search(q), cols, active)
    show_parked = (params.get("parked") == "1"
                   or any(store.stages.is_parked(s) for s in active.get("stage", [])))
    hidden = 0
    if not show_parked:
        hidden = sum(1 for c in companies if c.is_parked)
        companies = [c for c in companies if not c.is_parked]
    companies = filters.sort_rows(companies, cols, sort_key, sort_dir)
    # The toggle names the parked stage(s), "temp disqualified" by default.
    parked_label = " / ".join(s.replace("-", " ") for s in store.stages.parked)
    return Listing(cols, active, sort_key, sort_dir, companies,
                   {"show_parked": show_parked, "hidden_parked": hidden,
                    "parked_label": parked_label})


def contact_listing(store: Store, params, defs: list | None = None, q: str = "",
                    cols: list[Column] | None = None) -> Listing:
    """The Contacts tab: every contact with its company, A to Z by default."""
    cols = cols or contact_columns(defs)
    active = filters.parse(params, cols)
    sort_key, sort_dir = filters.parse_sort(params, cols)
    needle = (q or "").strip().lower()
    rows = []
    for company in store.companies.values():
        for contact in company.contacts.values():
            row = ContactRow(company, contact)
            haystack = (row.name, row.email, row.title, row.company_name)
            if needle and not any(needle in (h or "").lower() for h in haystack):
                continue
            rows.append(row)
    rows = filters.apply(rows, cols, active)
    rows.sort(key=lambda r: (r.name.lower(), r.company_name.lower()))
    rows = filters.sort_rows(rows, cols, sort_key, sort_dir)
    return Listing(cols, active, sort_key, sort_dir, rows)


def message_listing(store: Store, params, today: date, window: int, outcomes: list[str],
                    defs: list | None = None, q: str = "") -> Listing:
    """The Messages tab: every message sent, newest first, with its outcome.
    `extra["counts"]` counts the outcomes before search and filters."""
    cols = message_columns(message_statuses(outcomes), defs, store.stages)
    active = filters.parse(params, cols)
    sort_key, sort_dir = filters.parse_sort(params, cols)
    needle = (q or "").strip().lower()
    uses = Counter(
        normalised_body(i.body) for c in store.companies.values()
        for i in c.interactions if i.is_message)
    rows = []
    for company in store.companies.values():
        for it in company.interactions:
            if not it.is_message:
                continue
            status = company.message_status(it, today, window, outcomes)
            rows.append(MessageRow(company, it, status, uses[normalised_body(it.body)]))
    counts = Counter(r.status for r in rows)
    if needle:
        rows = [r for r in rows if needle in r.preview.lower()
                or needle in r.company_name.lower() or needle in r.contact.lower()]
    rows = filters.apply(rows, cols, active)
    rows.sort(key=lambda r: (r.date or datetime.min), reverse=True)
    rows = filters.sort_rows(rows, cols, sort_key, sort_dir)
    return Listing(cols, active, sort_key, sort_dir, rows, {"counts": counts})


def task_listing(store: Store, params, type_options: list[str] | None,
                 today: date) -> Listing:
    """The Tasks tab: open tasks unless `f_status` says otherwise, then the
    date chips (`when`) and "next steps only" (`next=1`), then the sort.
    `extra` carries the chip counts the page shows."""
    cols = task_columns(type_options, store.stages)
    active = filters.parse(params, cols)
    if "status" not in active and "f_status" not in params:
        active["status"] = ["open"]      # open ones unless you ask for done
    rows = filters.apply(todo_rows(store.companies.values(), include_done=True),
                         cols, active)
    when = [w for w in params.getlist("when") if w in {k for k, _, _ in TASK_WHEN}]
    counts = {k: sum(1 for r in rows if test(r.due, today)) for k, _, test in TASK_WHEN}
    if when:
        tests = [test for k, _, test in TASK_WHEN if k in when]
        rows = [r for r in rows if any(t(r.due, today) for t in tests)]
    nexts = params.get("next") == "1"
    next_count = sum(1 for r in rows if r.is_next)
    if nexts:
        rows = [r for r in rows if r.is_next]
    sort_key, sort_dir = filters.parse_sort(params, cols)
    rows = filters.sort_rows(rows, cols, sort_key, sort_dir)
    return Listing(cols, active, sort_key, sort_dir, rows,
                   {"when": when, "counts": counts, "nexts": nexts, "next_count": next_count})


def sort_url_for(request: Request):
    """Builder for header links: keeps every filter, swaps sort/dir."""
    path = request.url.path

    def build(key: str, direction: str = "asc") -> str:
        params = [(k, v) for k, v in request.query_params.multi_items()
                  if k not in ("sort", "dir", "flash")]
        if key:
            params += [("sort", key), ("dir", direction)]
        return path + ("?" + urlencode(params) if params else "")
    return build


def merge_rows(keep, drop, fields, labels: dict | None = None,
               defs: list | None = None, legacy: tuple = ()) -> list[dict]:
    """Side-by-side rows for the merge page with the default choice filled in.

    Custom fields get a row like any other: a merge that silently kept one
    side's user-defined values would lose work without saying so. A `legacy`
    field (a company's old notes body) gets a row only while either side still
    has a value; notes now live as interactions, which move with the merge.
    """
    labels = dict(labels or {})
    fields = list(fields)
    custom_keys = set()
    for d in (defs or []):
        fields.append(d.key)
        labels[d.key] = d.label
        custom_keys.add(d.key)
    rows = []
    for key in fields:
        if key in custom_keys:
            a, b = (keep.extra or {}).get(key), (drop.extra or {}).get(key)
        else:
            a, b = getattr(keep, key), getattr(drop, key)
        if key in legacy and a in ("", None) and b in ("", None):
            continue
        empty_a = a in ("", None, [])
        rows.append({
            "key": key,
            "label": labels.get(key, key.replace("_", " ")),
            "keep": a, "drop": b,
            "default": "drop" if empty_a and b not in ("", None, []) else "keep",
            "both": key in ("tags", "notes"),
        })
    return rows


# --------------------------------------------------------------------- helpers


def company_matches(store: Store, name: str, website: str = "") -> list[Company]:
    """Existing companies a new one with this name or website would double:
    the same name ignoring case and legal suffixes (GmbH, BV, Ltd...), or the
    website's host among the company's domains (bcc.company_domains)."""
    key = slugify(name, strip_legal=True, default="")
    host = bcc._host(website) if website else ""
    hits = [c for c in store.companies.values()
            if (key and slugify(c.name, strip_legal=True, default="") == key)
            or (host and host in bcc.company_domains(c))]
    return sorted(hits, key=lambda c: c.name.lower())


def contact_matches(store: Store, name: str, email: str, company_slug: str = ""):
    """(company, contact) pairs a new contact would double: the same email
    anywhere, or the same name (ignoring case and accents) at `company_slug`."""
    email = normalise_email(email)
    key = slugify(name, default="")
    return [(c, ct) for c in store.companies.values() for ct in c.contacts.values()
            if (email and ct.email == email)
            or (key and c.slug == company_slug and slugify(ct.name, default="") == key)]


def duplicate_links(store: Store, name: str, email: str, company_slug: str,
                    company_name: str = "", website: str = "") -> list[dict]:
    """What the duplicate warning lists: contacts first, then (when a company
    would be created) the companies it is close to."""
    links = [{"label": f"{ct.name} at {c.name}" + (f" ({ct.email})" if ct.email else ""),
              "url": f"/companies/{c.slug}/contacts/{ct.slug}"}
             for c, ct in contact_matches(store, name, email, company_slug)]
    if not company_slug:
        links += [{"label": f"company {c.name}" + (f" ({c.website})" if c.website else ""),
                   "url": f"/companies/{c.slug}"}
                  for c in company_matches(store, company_name, website)]
    return links


def resolve_contact_company(store: Store, text: str, email: str) -> tuple[str, str]:
    """(slug, how) for a contact's company: an existing one by slug or name
    ("name"), else the one whose domain the email has ("domain", via
    bcc.match_address), else "" and "new"."""
    try:
        return bcc.resolve_company(store, text), "name"
    except ValidationError:
        pass
    email = normalise_email(email)
    if "@" in email:
        match = bcc.match_address(store, email)
        if match.company:
            return match.company, "domain"
    return "", "new"


def website_for_new_company(website: str, email: str) -> str:
    """The given website, else https://<email domain> unless that is freemail."""
    if website.strip():
        return normalise_website(website)
    domain = normalise_email(email).rpartition("@")[2]
    return f"https://{domain}" if domain and domain not in bcc.FREEMAIL else ""


def board_sort_key(c: Company):
    """PIPELINE.md order: next step due asc (empty last), then last_touch desc."""
    lt = c.last_touch
    due = c.next_due
    return (
        due is None,
        due or date.min,
        -(lt.timestamp() if lt else 0.0),
        c.name.lower(),
    )


def calendar_link(c: Company, todo: Todo | None = None) -> str:
    """All-day Google Calendar event on a to-do's due date (§8.1), by default
    the company's next step. '' when there is no due date."""
    todo = todo or c.next_todo()
    if todo is None or not todo.due:
        return ""
    start = todo.due
    end = start + timedelta(days=1)
    text = f"{c.name}: {todo.text}" if todo.text else c.name
    details = f"{todo.text}\n\n{BASE_URL}/companies/{c.slug}"
    return (
        "https://calendar.google.com/calendar/render?action=TEMPLATE"
        f"&text={quote(text, safe='')}"
        f"&dates={start:%Y%m%d}/{end:%Y%m%d}"
        f"&details={quote(details, safe='')}"
    )


def company_values(c: Company) -> dict:
    return {
        "name": c.name,
        "website": c.website,
        "linkedin": c.linkedin,
        "country": c.country,
        "source": c.source,
        "stage": c.stage,
        "lost_reason": c.lost_reason,
        "requalify_on": fmt_date(c.requalify_on),
        "value_eur_month": "" if c.value_eur_month is None else str(c.value_eur_month),
        "product_oneliner": c.product_oneliner,
        "next_step": c.next_step,
        "next_step_due": fmt_date(c.next_step_due),
        "next_step_status": c.next_step_status,
        "next_step_type": c.next_step_type,
        "tags": ", ".join(c.tags),
    }


def contact_values(c) -> dict:
    return {
        "first_name": c.first_name,
        "last_name": c.last_name,
        "title": c.title,
        "linkedin": c.linkedin,
        "email": c.email,
        "phone": c.phone,
        "role": c.role,
        "language": c.language,
    }


def sidebar_start(config: dict) -> str:
    """How the left navigation starts (config `sidebar`): expanded or collapsed.
    Anything else, a typo in config.toml included, reads as expanded."""
    value = str(config.get("sidebar") or "").strip().lower()
    return value if value in setup_steps.SIDEBAR_STATES else "expanded"


def contact_label(company: Company, slug: str) -> str:
    if not slug:
        return _("company")
    contact = company.contacts.get(slug)
    return contact.name if contact else slug


def goto(path: str) -> RedirectResponse:
    """Redirect to `path` when it stays on this site, to "/" when it could send
    the browser away.

    Every redirect goes through here. Callers build their paths from slugs and
    ids, or take a `back` through safe_back, so this is the check that still
    holds when one of them forgets: a scheme, a host, `//host`, a backslash
    (browsers read it as `/`) or a control character (they drop tabs and
    newlines, so a tab between two slashes is `//host`) sends it to "/".
    """
    if (path.startswith("/") and not path.startswith("//") and "\\" not in path
            and not any(ord(ch) < 32 for ch in path)
            and not urlparse(path).netloc and not urlparse(path).scheme):
        # "/" is ours and `path[1:]` follows it, so the target is on this site by
        # construction. The test above is the real guard; CodeQL does not read a
        # urlparse or startswith check, but it does read a fixed prefix.
        return RedirectResponse("/" + path[1:], status_code=303)
    return RedirectResponse("/", status_code=303)


# How much of a typed note travels in the address when a refused build comes back to
# the Generate panel (so it is not lost): the rest is cut.
OUTREACH_NOTE_CARRY = 1000


def flashed(path: str, message: str, anchor: str = "") -> RedirectResponse:
    url = f"{path}{'&' if '?' in path else '?'}flash={quote(message, safe='')}"
    if anchor:
        url += f"#{anchor}"
    return goto(url)


# ----------------------------------------------------------------- app factory


def build_enricher(config: dict) -> Enricher:
    """The AI CLI wrapper used by Enrich and Ask the Hermit, from config.toml."""
    return Enricher(
        provider=str(config.get("enrich_provider", "auto")),
        account=str(config.get("enrich_account", "subscription")),
        command=str(config.get("enrich_command", "")),
        model=str(config.get("enrich_model", "")),
        model_strong=str(config.get("enrich_model_strong", "")),
        model_light=str(config.get("enrich_model_light", "")),
        tier=str(config.get("ai_tier") or "medium"),
        timeout=float(config.get("enrich_timeout", 180)),
    )


# Where "Support Hermit" in the sidebar and in Settings points. A plain link:
# no widget script, so the CSP below stays as it is.
SUPPORT_URL = "https://ko-fi.com/gijsbos"

CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
       "script-src 'self' 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'")


_PLACEHOLDER = re.compile(r"\[([^\[\]]+)\]")


def placeholders(text: str) -> Markup:
    """A starter's text as HTML: escaped, each [placeholder] marked as the part
    to change (the request box keeps the brackets)."""
    return Markup(_PLACEHOLDER.sub(r'<span class="ph">\1</span>', str(escape(text))))


def safe_page(page: str) -> str:
    """A local path to answer questions about; anything else becomes /."""
    page = (page or "").strip()
    if not page.startswith("/") or page.startswith("//") or "\\" in page \
            or page.startswith("/ask") or page.startswith("/static"):
        return "/"
    return page


# ---------------------------------------------------------------- request guards
#
# Hermit CRM has no login, so the browser is the only thing between a web page
# you happen to have open and your CRM. Two checks close that gap:
#
# * Host: a page on attacker.example whose DNS answer flips to 127.0.0.1 (DNS
#   rebinding) talks to this app as if it were its own site, and could read
#   every page. Its requests carry `Host: attacker.example`. An IP address can
#   never be rebound, so IP literals always pass; names must be known.
# * Cross-site POST: any page can submit a form to 127.0.0.1:8765. Browsers
#   say where a request came from (Sec-Fetch-Site, else Origin, else Referer);
#   a write that another site started is refused. Requests with none of these
#   headers are not from a browser page (curl, scripts, tests) and pass.

# Host names accepted besides IP literals, `localhost` and config
# `allowed_hosts`. Tests add their client's "testserver" here.
EXTRA_HOST_NAMES: set[str] = set()
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
# The routes that take uploaded files (see upload_size_limit).
ATTACH_FORMS = re.compile(r"^/(companies/[^/]+/(interactions|attachments)(/|$)|outreach/[^/]+/attach$)")


def host_name(value: str) -> str:
    """The name in a Host header or URL netloc: lower case, no port, no brackets."""
    value = (value or "").strip().lower()
    if value.startswith("["):
        return value[1:].split("]", 1)[0]
    if value.count(":") == 1:
        return value.split(":", 1)[0]
    return value


def is_ip(name: str) -> bool:
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return False
    return True


def allowed_host_names(config: dict) -> set[str]:
    """Every host name (not IP) this app answers to."""
    names = {"localhost", *EXTRA_HOST_NAMES}
    names |= {str(h).strip().lower() for h in (config.get("allowed_hosts") or [])
              if str(h).strip()}
    bind = str(config.get("host") or "127.0.0.1").strip().lower()
    if bind and not is_ip(bind):
        names.add(bind)
    if bind in ("0.0.0.0", "::"):
        # On the network, your phone may use this machine's own name.
        machine = socket.gethostname().strip().lower()
        if machine:
            short = machine.split(".")[0]
            names |= {machine, short, f"{short}.local"}
    return names


def host_allowed(host_header: str, names: set[str]) -> bool:
    name = host_name(host_header)
    # No Host at all is not a browser, and so not a rebinding page.
    return not name or is_ip(name) or name in names


def cross_site(request: Request) -> bool:
    """True when the browser says another site's page sent this request."""
    site = request.headers.get("sec-fetch-site")
    if site:
        return site not in ("same-origin", "none")
    host = (request.headers.get("host") or "").strip().lower()
    origin = request.headers.get("origin")
    if origin is not None:
        return origin.strip() == "null" or urlparse(origin).netloc.lower() != host
    referer = request.headers.get("referer")
    if referer:
        return urlparse(referer).netloc.lower() != host
    return False


def record_version(root: Path, slug: str, cslug: str = "") -> str:
    """A short hash of a company's file (or a contact's), as a page showed it.

    The edit forms send it back, so a save made from a page opened before
    another process changed the record is caught instead of reverting it.
    """
    try:
        folder = contained(Path(root) / "companies", slug)
        path = contained(folder, "contacts", f"{cslug}.md") if cslug \
            else contained(folder, "company.md")
        return hashlib.sha1(path.read_bytes()).hexdigest()[:16]
    except (OSError, ValidationError):
        return ""


def changed_fields(submitted: dict, current: dict) -> list[str]:
    """Form fields whose submitted value is not what the record now holds."""
    def norm(value) -> str:
        return normalise_body(str(value or "")).strip()
    return [k for k in submitted if k in current and norm(submitted[k]) != norm(current[k])]


def submitted_only(values: dict, form) -> dict:
    """The values a form actually carried.

    A field the page does not show (layout.toml's hide_fields) is not in the
    form at all; leaving its key out keeps the stored value, where an empty
    default would clear it. Every field a page shows is always sent.
    """
    return {k: v for k, v in values.items() if k in form}


def stale_form_text(what: str, differ: list[str]) -> str:
    message = _("Not saved: this %(what)s changed after you opened the page (another tab, "
                "the daily import or a git pull).") % {"what": what}
    if differ:
        message += _(" It now differs from what you typed in: %(fields)s.") \
            % {"fields": ", ".join(differ)}
    return message + _(" The form keeps what you typed; check it against the record "
                       "and save again.")


def create_app(root: Path, config: dict | None = None,
               clock: Callable[[], datetime] | None = None) -> FastAPI:
    root = Path(root)
    config = dict(config) if config is not None else load_config(root)
    dateformat.set_style(config.get("date_format"))

    gitops = GitOps(
        root,
        push_enabled=bool(config.get("push_enabled", True)),
        remote=str(config.get("remote", "origin")),
    )

    def on_write(message: str) -> None:
        paths = store.take_touched()
        try:
            pipeline.write(store)
        except Exception:
            logger.exception("could not regenerate PIPELINE.md for %r", message)
        try:
            sha = gitops.commit(message, [*paths, "PIPELINE.md"])
            pages.live.record_write(app.state, sha, message)  # the Undo under the flash
            gitops.push_async()
        except Exception:  # GitOps never raises, but a write must never fail here
            logger.exception("git commit/push failed for %r", message)

    # Thresholds for the follow-up radar on the home page, as radar() names them.
    followup_days = {
        "reply_after": int(config.get("followup_reply_days",
                                      DEFAULT_CONFIG["followup_reply_days"])),
        "nudge_after": int(config.get("followup_nudge_days",
                                      DEFAULT_CONFIG["followup_nudge_days"])),
    }
    # Keep in touch on the home page; a dict so config_reloaded can update it.
    keep_in_touch_days = {"after": int(config.get("keep_in_touch_days",
                                                  DEFAULT_CONFIG["keep_in_touch_days"]))}
    outcomes = [str(o) for o in (config.get("outcomes") or DEFAULT_OUTCOMES)]
    # The call outcomes and call types of an outbound call: lists, so
    # config_reloaded can update them in place for the template globals.
    call_outcome_names = [str(o) for o in (config.get("call_outcomes")
                                           or DEFAULT_CALL_OUTCOMES)]
    call_type_names = [str(t) for t in (config.get("call_types") or DEFAULT_CALL_TYPES)]
    configured_types = task_types.from_config(config.get("task_types"))
    # `clock` is what makes "today" injectable: every route asks the store for
    # the date (store.today()/store.now()), so freezing it here freezes the
    # whole app. Tests pass a fixed clock; the app itself passes none.
    store = Store(root, silent_days=int(config.get("silent_days", 14)),
                  on_write=on_write, outcomes=outcomes, clock=clock,
                  task_types=task_types.names(configured_types),
                  stages=stages_mod.from_config(config.get("stages")),
                  stage_rules=stages_mod.rules_mode(config.get("stage_rules")),
                  call_outcomes=call_outcome_names, call_types=call_type_names)
    store.load()

    def load_custom_fields() -> list:
        """Field definitions, or none at all when fields.toml cannot be read.

        A broken fields.toml must not stop the app: the values it describes are
        in the files either way, and `hermitcrm check` is where the reason
        belongs.
        """
        try:
            return custom.load(root)
        except custom.FieldError:
            return []

    try:
        messages = messaging.load_messages(root)
    except Exception as exc:
        # A broken messages.toml (an agent's typo) must not stop the app from
        # starting: the shipped wording stands in, and the Make it yours page and
        # `hermitcrm check` name the problem. A later fix is picked up as usual.
        logger.warning("messages.toml not read, using the shipped wording: %s", exc)
        messages = messaging.default_messages()
    app = FastAPI(title="Hermit CRM", telemetry=NO_FASTAPI_TELEMETRY)
    app.state.messages = messages
    app.state.update_notice = updates.UpdateNotice()
    # One-click upgrade (upgrade.py). `hermitcrm serve` sets restart_server to the
    # function that stops uvicorn and re-executes the process; without it (tests,
    # another way of serving) the buttons give way to the command to type.
    app.state.disk_watch = updates.DiskWatch()
    app.state.upgrader = upgrading.Upgrader()
    app.state.restart_server = None
    app.state.task_types = configured_types  # config_saved replaces it after a save
    if config.get("start_update_check"):  # set by `hermitcrm serve`; tests stay offline
        app.state.update_notice.start(config)
    app.state.store = store
    app.state.root = root  # pages/_ctx.py: routes outside create_app reach it here
    app.state.custom_fields = load_custom_fields()
    app.state.gitops = gitops
    app.state.config = config
    app.state.enricher = build_enricher(config)
    app.state.jobs = background.JobRunner(root)  # Ask, batch drafting, enrich (pages/jobs.py)
    fetch_timeout = float(config.get("fetch_timeout", 10))
    app.state.fetcher = lambda url: scrape.fetch(url, timeout=fetch_timeout)
    message_window = int(config.get("message_window_days", 14))
    bcc_settings = bcc.settings_from_config(config)
    inbox = bcc.Inbox(root)
    app.state.bcc_settings = bcc_settings
    app.state.inbox = inbox
    app.state.open_mailbox = lambda: bcc.open_gmail(app.state.bcc_settings, root)
    cal_settings = calendar_sync.settings_from_config(config)
    app.state.calendar_settings = cal_settings
    # Settings page: a per-process CSRF token and test seams. setup_redirected
    # = True lets a test reach the dashboard while the walkthrough is unfinished.
    app.state.csrf_token = token_urlsafe(32)
    app.state.setup_redirected = False
    # The day of the folder's first commit (Home's feedback question); read on first
    # use, once per server start. A test sets a date here.
    app.state.folder_started = ...
    app.state.setup_runner = subprocess.run
    app.state.setup_platform = sys.platform
    app.state.folder_runner = subprocess.Popen   # client folders: open / show in Finder
    app.state.folder_platform = sys.platform
    app.state.setup_push = None
    app.state.setup_state = None
    app.state.os_store = None  # (platform, store); probing secret-tool costs a process
    app.state.schedule_home = None  # Path.home() unless a test points elsewhere
    app.state.send_smtp = None      # test seams for Settings > Sending and the Outreach
    app.state.send_imap = None      # send buttons: None means the real smtplib / imaplib
    cal_url_cache: dict[str, str] = {}

    def calendar_url(refresh: bool = False) -> str:
        """The secret ICS URL, looked up once (Keychain) and again on Import now."""
        if refresh or "url" not in cal_url_cache:
            cal_url_cache["url"] = calendar_sync.resolve_url(app.state.calendar_settings, root)
        return cal_url_cache["url"]

    app.state.calendar_url = calendar_url
    app.state.fetch_calendar = lambda url: calendar_sync.fetch_ics(url)

    def os_store() -> str:
        """'keychain', 'secret-service' or '' (none usable); probed once per process."""
        platform = app.state.setup_platform
        if app.state.os_store is None or app.state.os_store[0] != platform:
            try:
                found = secrets.os_store(platform, runner=app.state.setup_runner) or ""
            except Exception:
                logger.exception("secret store probe failed")
                found = ""
            app.state.os_store = (platform, found)
        return app.state.os_store[1]

    def current_setup_state(refresh: bool = False) -> dict:
        if refresh or app.state.setup_state is None:
            try:
                app.state.setup_state = setup_steps.setup_state(
                    root, config, runner=app.state.setup_runner,
                    platform=app.state.setup_platform, home=app.state.schedule_home)
            except Exception:
                logger.exception("setup state failed")
                app.state.setup_state = {"you": True, "bcc": True, "backup": True,
                                         "calendar": True, "remote": True}
        return app.state.setup_state

    def config_saved() -> None:
        """After any write to config.toml: re-read it, rebuild derived settings,
        and commit it.

        The commit lives here because every save has to come through here for
        the change to take effect at all, so a new setting cannot forget it.
        Re-reading first means the commit's push already uses a push_enabled or
        remote the save just changed.
        """
        config_reloaded()
        setup_steps.commit_config(root, store.notify)

    app.state.config_saved = config_saved   # pages/mailboxes.py: a save there commits too
    app.state.find_os_store = os_store      # the OS secret store, probed once per platform

    # What is wrong with a file the app re-reads while it runs, by file name:
    # the banner on every page, until the file is fixed.
    file_problems: dict[str, list[str]] = {}

    def derived_settings(cfg: dict) -> dict:
        """Everything the app works out from config.toml, built into one dict
        before any of it is used: a value of the wrong kind raises here, while
        the app still holds the settings it had."""
        outcome_names = [str(o) for o in (cfg.get("outcomes") or DEFAULT_OUTCOMES)]
        types = task_types.from_config(cfg.get("task_types"))
        stage_set = stages_mod.from_config(cfg.get("stages"))
        return {
            "bcc": bcc.settings_from_config(cfg),
            "calendar": calendar_sync.settings_from_config(cfg),
            "push_enabled": bool(cfg.get("push_enabled", True)),
            "remote": str(cfg.get("remote", "origin")),
            "silent_days": int(cfg.get("silent_days", 14)),
            "outcomes": outcome_names,
            "statuses": message_statuses(outcome_names),
            "call_outcomes": [str(o) for o in (cfg.get("call_outcomes")
                                               or DEFAULT_CALL_OUTCOMES)],
            "call_types": [str(t) for t in (cfg.get("call_types") or DEFAULT_CALL_TYPES)],
            "types": types,
            "type_names": task_types.names(types),
            "stages": stage_set,
            "stage_rules": stages_mod.rules_mode(cfg.get("stage_rules")),
            "message_window": int(cfg.get("message_window_days", 14)),
            "enricher": build_enricher(cfg),
            "custom_fields": load_custom_fields(),
            "followups": {
                "reply_after": int(cfg.get("followup_reply_days",
                                           DEFAULT_CONFIG["followup_reply_days"])),
                "nudge_after": int(cfg.get("followup_nudge_days",
                                           DEFAULT_CONFIG["followup_nudge_days"]))},
            "keep_in_touch": {"after": int(cfg.get("keep_in_touch_days",
                                                   DEFAULT_CONFIG["keep_in_touch_days"]))},
        }

    def config_reloaded() -> None:
        """Re-read config.toml and rebuild everything derived from it, without
        committing: a Settings save commits after this (config_saved), and an
        agent's edit is the agent's to commit.

        Nothing is replaced until the whole new file has been checked and every
        derived value built. A config.toml that does not parse, or holds a value
        of the wrong kind (`outcomes = 5`), keeps the settings the app had and
        puts the reason in the banner; `hermitcrm check` names the same line."""
        nonlocal message_window
        # The stamp first, whatever happens: a file that cannot be used is read
        # once, not again on every page.
        watched["config.toml"] = file_stamp("config.toml")
        problems = adjust.validate_config(root)
        # A near-miss key name (`silent_dayz`) is shown, but the rest still loads.
        derived = None
        if not adjust.blocking(problems):
            try:
                fresh = load_config(root)
                keep = {k: config[k] for k in ("start_update_check",) if k in config}
                derived = derived_settings({**fresh, **keep})
            except Exception as exc:  # OSError, ValueError, TypeError ...
                logger.warning("config.toml not used: %s", exc)
                problems.append(f"config.toml: a setting has a value of the wrong kind "
                                f"({type(exc).__name__}: {exc})")
        if problems:
            file_problems["config.toml"] = problems
        else:
            file_problems.pop("config.toml", None)
        if derived is None:
            return
        config.clear()
        config.update(fresh, **keep)
        dateformat.set_style(config.get("date_format"))
        app.state.bcc_settings = derived["bcc"]
        app.state.calendar_settings = derived["calendar"]
        gitops.push_enabled = derived["push_enabled"]
        gitops.remote = derived["remote"]
        store.silent_days = derived["silent_days"]
        # In place, so the routes and the template global that hold this list
        # see the new outcomes; the store keeps its own copy.
        outcomes[:] = derived["outcomes"]
        store.outcomes = list(outcomes)
        call_outcome_names[:] = derived["call_outcomes"]
        call_type_names[:] = derived["call_types"]
        store.call_outcomes = list(call_outcome_names)
        store.call_types = list(call_type_names)
        templates.env.globals["message_statuses"][:] = derived["statuses"]
        app.state.task_types = derived["types"]
        store.task_types = derived["type_names"]
        store.set_stages(derived["stages"])
        store.stage_rules = derived["stage_rules"]
        templates.env.globals["stages"][:] = derived["stages"].names
        message_window = derived["message_window"]
        app.state.enricher = derived["enricher"]
        app.state.custom_fields = derived["custom_fields"]
        followup_days.update(derived["followups"])
        keep_in_touch_days.update(derived["keep_in_touch"])
        cal_url_cache.clear()
        current_setup_state(refresh=True)
        watched[custom.FILENAME] = file_stamp(custom.FILENAME)

    def messages_reloaded() -> None:
        """Re-read messages.toml: the drafts and the labels the pages show. A
        file that does not read, or does not write a draft, keeps the wording
        the app had and puts the reason in the banner."""
        watched[messaging.MESSAGES_FILE] = file_stamp(messaging.MESSAGES_FILE)
        problems = adjust.validate_messages(root)
        fresh = None
        if not problems:
            try:
                fresh = messaging.load_messages(root)
                labels = (("signal_labels", messaging.signal_labels(fresh)),
                          ("language_names", messaging.language_names(fresh)))
            except Exception as exc:
                logger.warning("messages.toml not used: %s", exc)
                fresh = None
                problems.append(f"{messaging.MESSAGES_FILE}: file: cannot be used "
                                f"({type(exc).__name__}: {exc})")
        if problems:
            file_problems[messaging.MESSAGES_FILE] = problems
        else:
            file_problems.pop(messaging.MESSAGES_FILE, None)
        if fresh is None:
            return
        app.state.messages = fresh
        # In place: an imported macro module (macros.html) keeps the dicts it
        # was first given, so a new dict would never reach the drafts section.
        for name, value in labels:
            templates.env.globals[name].clear()
            templates.env.globals[name].update(value)

    def fields_reloaded() -> None:
        app.state.custom_fields = load_custom_fields()
        watched[custom.FILENAME] = file_stamp(custom.FILENAME)

    # Pickup without a restart: the files an agent may edit while the app runs,
    # with the (mtime, size) the app last read them at. A few stats per page.
    def file_stamp(name: str):
        try:
            st = (root / name).stat()
        except OSError:
            return None
        return (st.st_mtime_ns, st.st_size)

    watched = {name: file_stamp(name)
               for name in ("config.toml", messaging.MESSAGES_FILE, custom.FILENAME)}

    def pick_up_edits() -> None:
        """Re-read whichever watched file changed on disk since the app read it."""
        changed = [n for n in watched if file_stamp(n) != watched[n]]
        if "config.toml" in changed:
            config_reloaded()          # re-reads fields.toml too
        if messaging.MESSAGES_FILE in changed:
            messages_reloaded()
        if custom.FILENAME in changed and file_stamp(custom.FILENAME) != watched[custom.FILENAME]:
            fields_reloaded()

    def reload_everything() -> None:
        """What Reload does: the records, fields.toml and messages.toml again,
        and config.toml when it changed on disk (the config the app was started
        with may hold keys that are not in the file)."""
        pick_up_edits()
        store.load()
        fields_reloaded()
        messages_reloaded()
        app.state.index_head = gitops.last_commit_sha()

    def calendar_alert() -> str:
        last = inbox.last_run(calendar_sync.LAST_RUN_FILE)
        if not last or not app.state.calendar_url():
            return ""
        return bcc.run_alert(last, store.now(), "calendar import")

    app.state.index_head = gitops.last_commit_sha()

    def refresh_if_moved() -> None:
        """Reload the index when git HEAD moved since it was loaded.

        Every write by any Hermit CRM process (the daily sync, the CLI, the MCP
        server, another `serve`) is a commit, and so is a git pull; this app's
        own writes are too, which costs one reload (~0.1 s for 350 companies)
        on the page after a save. Writes re-read their record either way (see
        Store._current); this keeps the lists and the pipeline current.
        """
        head = gitops.last_commit_sha()
        if head and head != app.state.index_head:
            store.load()
            app.state.custom_fields = load_custom_fields()
            app.state.index_head = head

    @app.middleware("http")
    async def page_language(request: Request, call_next):
        # Which language this request renders in (i18n.py): the setting when it
        # names a language with a catalog, else the browser's Accept-Language,
        # else English. Set before any page renders and reset afterwards.
        token = i18n.set_language(i18n.resolve(config.get("language"),
                                               request.headers.get("accept-language")))
        try:
            return await call_next(request)
        finally:
            i18n.reset_language(token)

    @app.middleware("http")
    async def requalify_sweep(request: Request, call_next):
        # Parked companies whose "requalify on" date has arrived go back to
        # prospect the next time any page is opened (idempotent, one commit).
        # /jobs/ and /live/ are polled by scripts every second or so: a git process
        # per poll would cost more than the page it keeps current.
        if request.method == "GET" \
                and not request.url.path.startswith(("/static", "/jobs/", "/live/")) \
                and request.url.path != "/theme.css":
            try:
                pick_up_edits()
            except Exception:
                logger.exception("picking up edited files failed")
            try:
                refresh_if_moved()
            except Exception:
                logger.exception("index refresh failed")
            try:
                store.requalify_due()
            except Exception:
                logger.exception("requalify sweep failed")
            # Sequences move on when the app is opened too (at most every few
            # minutes; it never raises): a laptop may sleep through the job.
            from . import seqrun
            seqrun.run_on_view(store, app.state.config)
            # A server that stays up for weeks still hears of a release.
            app.state.update_notice.tick(app.state.config)
        return await call_next(request)

    @app.middleware("http")
    async def content_security_policy(request: Request, call_next):
        # Pages may only use this app's own files. That is what makes a user's
        # theme.css safe: it cannot load, or send anything to, another host.
        response = await call_next(request)
        if response.headers.get("content-type", "").startswith("text/html"):
            response.headers.setdefault("Content-Security-Policy", CSP)
        return response

    def can_restart() -> bool:
        return app.state.restart_server is not None

    def plain(page: str, status: int, **headers: str) -> HTMLResponse:
        """A string-built page (upgrade.py) with the same CSP as every other page."""
        return HTMLResponse(page, status_code=status,
                            headers={"Content-Security-Policy": CSP, **headers})

    @app.middleware("http")
    async def upgrade_gate(request: Request, call_next):
        # While an upgrade replaces the files, this process is old code reading
        # new templates: it must not answer pages (see upgrade.py).
        path = request.url.path
        if app.state.upgrader.busy and not path.startswith("/static/") \
                and path not in ("/upgrade", "/upgrade/status"):
            if request.method == "GET":
                return plain(upgrading.upgrading_page(app.state.upgrader.status()), 503,
                             **{"Retry-After": "2"})
            return PlainTextResponse(_("Hermit CRM is upgrading. Try again in a moment."),
                                     status_code=503)
        return await call_next(request)

    @app.exception_handler(Exception)
    async def server_error(request: Request, exc: Exception):
        # What the 500 would have said, unless the files are newer than this
        # process: then that is the reason, and the page says so and offers the fix.
        on_disk = app.state.disk_watch.newer()
        if on_disk:
            why = upgrading.blocked(app.state.config, can_restart())
            return plain(upgrading.stale_page(__version__, on_disk, app.state.csrf_token, why),
                         500)
        return PlainTextResponse(_("Internal Server Error"), status_code=500)

    host_names = allowed_host_names(config)

    @app.middleware("http")  # registered last, so it runs first
    async def request_guard(request: Request, call_next):
        host = request.headers.get("host", "")
        if not host_allowed(host, host_names):
            logger.warning("refused request for unknown host %r", host)
            return PlainTextResponse(
                _("Hermit CRM does not answer to the host name %(host)s. "
                  "If that name is yours, add it to allowed_hosts in config.toml and "
                  "restart.") % {"host": repr(host_name(host))}, status_code=400)
        if request.method in UNSAFE_METHODS and cross_site(request):
            logger.warning("refused cross-site %s %s", request.method, request.url.path)
            return PlainTextResponse(
                _("Refused: this change was sent from another website's page. Make it "
                  "from Hermit CRM itself."), status_code=403)
        return await call_next(request)

    @app.middleware("http")
    async def upload_size_limit(request: Request, call_next):
        # A form that attaches files can carry a few big ones; this refuses a request
        # that says it is far bigger before a byte of it is parsed. Each file is
        # checked against attachment_max_mb again as it is read.
        if request.method == "POST" and ATTACH_FORMS.match(request.url.path):
            size = request.headers.get("content-length", "")
            if size.isdigit() and int(size) > store.attachment_limit() * 4 + (1 << 20):
                return PlainTextResponse(
                    _("Too much at once: attach fewer or smaller files "
                      "(attachment_max_mb in config.toml sets the limit for each)."),
                    status_code=413)
        return await call_next(request)

    app.mount("/static", StaticFiles(directory=str(HERE / "static")), name="static")

    @app.get("/theme.css", include_in_schema=False)
    def user_theme_css() -> Response:
        """<data folder>/theme.css as written: the user's own look (Help > Settings)."""
        found = usertheme.path(root)
        if found is None:
            raise HTTPException(status_code=404,
                                detail=_("no theme.css in the data folder"))
        return Response(found.read_bytes(), media_type="text/css",
                        headers={"Cache-Control": "no-cache"})

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon_ico() -> RedirectResponse:
        """Browsers ask for /favicon.ico regardless of the <link> tags; point them at ours."""
        return RedirectResponse("/static/favicon.svg", status_code=301)
    def task_type_options() -> list[str]:
        """Configured types in Settings order, then types only the data still has."""
        configured = task_types.names(app.state.task_types)
        return configured + [n for n in store.type_names_in_use() if n not in configured]

    def listing(scope: str, params, q: str = "") -> Listing:
        """What the list page for `scope` shows for the query `params`: the
        pages and the dashboard widgets both ask here."""
        # Companies and Contacts filter on every column layout.toml can show;
        # "shown" is what the page draws as columns.
        if scope == "companies":
            cols, shown = list_columns("companies", [
                *company_columns(app.state.custom_fields, task_type_options(),
                                 store.stages), Column(LINKS.key, _("links"))])
            found = company_listing(store, params, q=q, cols=cols)
            found.extra["shown"] = shown
            return found
        if scope == "contacts":
            cols, shown = list_columns("contacts", contact_columns(app.state.custom_fields))
            found = contact_listing(store, params, q=q, cols=cols)
            found.extra["shown"] = shown
            return found
        if scope == "messages":
            return message_listing(store, params, store.today(), message_window, outcomes,
                                   app.state.custom_fields, q)
        return task_listing(store, params, task_type_options(), store.today())

    def upgrade_banner() -> dict:
        """What the nav and Settings say about versions: '' (nothing), 'restart' or 'available'.

        'restart' wins: when the files are newer than this process, installing
        again would change nothing, and a restart is what fixes the pages.
        """
        on_disk = app.state.disk_watch.newer()
        if on_disk:
            why = upgrading.blocked(app.state.config, can_restart())
            return {"kind": "restart", "version": on_disk, "running": __version__,
                    "can": not why, "why_not": why, "command": ""}
        notice = app.state.update_notice
        if notice.available:
            plan = upgrading.install_plan(app.state.config, can_restart())
            return {"kind": "available", "version": notice.available, "can": plan.ok,
                    "why_not": plan.why_not, "command": notice.hint}
        return {"kind": ""}

    def ui_date(value) -> str:
        """A date field's value: an ISO date (or `date`) shown in the chosen
        format; text the person typed, even a bad date, comes back as typed."""
        if isinstance(value, (date, datetime)):
            return dateformat.fmt(value)
        text = str(value or "").strip()
        try:
            return dateformat.fmt(datetime.strptime(text, "%Y-%m-%d").date())
        except ValueError:
            return text

    def ui_datetime(value) -> str:
        if isinstance(value, datetime):
            return dateformat.fmt_dt(value)
        text = str(value or "").strip()
        for pattern in ("%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S"):
            try:
                return dateformat.fmt_dt(datetime.strptime(text, pattern))
            except ValueError:
                continue
        return ui_date(text) if len(text) == 10 else text

    templates = Jinja2Templates(directory=str(HERE / "templates"))
    # Compiled once per process, not once per app (templatecache.py).
    templates.env.bytecode_cache = templatecache.SHARED
    # {% trans %} blocks and _() in the templates (i18n.py). The language is per
    # request; a string with no catalog entry stays the English it is written in.
    i18n.install_jinja(templates.env)
    app.state.templates = templates  # modules that add page globals (yours_pins) reach it here
    templates.env.globals.update(
        upgrade_banner=upgrade_banner,
        boot_id=lambda: app.state.upgrader.boot,
        upgrade_csrf=lambda: app.state.csrf_token,
        # What the pages show and the fields take: the date format chosen in
        # Settings. Files, exports and URLs keep ISO (models.fmt_date).
        fmt_date=dateformat.fmt,
        fmt_datetime=dateformat.fmt_dt,
        ui_date=ui_date,
        ui_datetime=ui_datetime,
        date_style=dateformat.style,
        date_hint=dateformat.hint,
        date_hint_datetime=dateformat.hint_datetime,
        preview=followups.first_line,
        stage_exits=stage_exits,
        open_drafts=lambda slug: sum(1 for i in outreach.items(root)
                                     if i.company == slug and i.is_open),
        disqualify_stage=lambda slug: outreach.disqualify_stage(store, slug),
        sequence_lines=lambda slug, cslug="": seqrun.record_lines(store, slug, cslug),
        sequence_of=lambda eid: seq_enrolments.get(root, eid) if eid else None,
        # "From <address> (mailbox <id>)" for an email with a box; "" without a list
        mail_from=lambda item: mailboxes.from_line(app.state.config, item),
        company_name=lambda slug: (store.get(slug).name if store.get(slug) else slug),
        stage_keeps=lambda name: stage_keeps(store.stages, name),
        stages=list(store.stages.names),   # config_reloaded keeps it current in place
        sources=SOURCES,
        countries=COUNTRIES,
        task_statuses=TASK_STATUSES,
        roles=ROLES,
        channels=CHANNELS,
        directions=DIRECTIONS,
        contact_label=contact_label,
        feed_label=feed_mod.label,
        month_year=dateformat.month_year,
        month_year_short=dateformat.month_year_short,
        weekday_short=dateformat.weekday_short,
        calendar_link=calendar_link,
        signals=messaging.SIGNALS,
        signal_labels=messaging.signal_labels(messages),
        language_names=messaging.language_names(messages),
        outcomes=outcomes,
        call_outcomes=call_outcome_names,   # config_reloaded keeps both current in place
        call_types=call_type_names,
        message_statuses=message_statuses(outcomes),
        hermitcrm_version=__version__,
        support_url=SUPPORT_URL,
        asset_version=asset_version(),
        update_notice=app.state.update_notice,
        render_markdown=helpdocs.render,
        record_version=lambda slug, cslug="": record_version(root, slug, cslug),
        custom_fields_for=lambda scope: custom.for_scope(app.state.custom_fields, scope),
        # layout.toml, re-read when it changes: a page's sections in order, and
        # the fields a record page hides (a field with an error always shows).
        layout_sections=lambda page: layout.load(root).sections(page),
        layout_side=lambda page, side: layout.load(root).side(page, side),
        layout_hidden=lambda page, errors=None: layout.load(root).hidden(page, errors),
        task_types=lambda: app.state.task_types,
        type_names=task_type_options,
        type_colour=lambda name: task_types.colour_of(app.state.task_types, name),
        palette=task_types.PALETTE,
        # The sidebar's pinned dashboards (dashboards/*.toml with pin = true).
        yours_pins=lambda: dashboards.pins(root),
    )

    templates.env.filters["slug"] = slugify  # CSS class names from outcome values
    templates.env.filters["filesize"] = attachments_mod.human_size
    templates.env.globals["attach_max_mb"] = lambda: store.attachment_limit() >> 20
    templates.env.globals["send_attachment_mb"] = lambda: outreach.attachment_limit_bytes(root) >> 20
    templates.env.globals["attachment_flags"] = outreach.attachment_flags
    from . import assist  # the after-contact chips and Settings section (assist.py)
    templates.env.globals["after_contact"] = assist.PageHelper(app)

    def company_files(slug: str) -> list:
        """The files already on a company's notes, newest first: what "attach again" offers."""
        company = store.get(slug)
        return [a for a, _ in attachments_mod.files_of(company.interactions)] if company else []

    templates.env.globals["company_files"] = company_files
    templates.env.filters["href"] = safe_href  # stored URLs: http(s) or nothing
    templates.env.filters["day_span"] = sendplan.compact_days  # "Mon, Tue, Wed" as "Mon–Wed"
    templates.env.filters["placeholders"] = placeholders  # a starter's [placeholders]
    templates.env.filters["inline"] = lambda text: Markup(helpdocs.inline(str(text or "")))
    # The sidebar's pinned dashboards (contract 6): the dashboards module
    # registers the real one under the same name.
    templates.env.globals.setdefault("yours_pins", lambda: [])
    # Where "or describe it" links open the hub: /yours?starter=<id>#describe.
    templates.env.globals["starter_link"] = (
        lambda starter_id: f"/yours?starter={quote(starter_id)}#describe")
    templates.env.globals["settings_starters"] = adjust.SETTINGS_STARTERS
    templates.env.globals["tel_href"] = calling.tel_href  # "tel:" + only + and digits
    # A table row's call links (Contacts table, company page): read the live config.
    templates.env.globals["call_links"] = lambda phone, company_slug, contact_slug: (
        calling.links(phone, config, f"/companies/{company_slug}/contacts/{contact_slug}"))
    templates.env.globals["reports_starter"] = adjust.REPORTS_STARTER

    def starter_values(company=None) -> dict:
        """The starters' {slots} from this folder's data, worked out once per
        commit (the data only changes with one), plus the company on screen."""
        key = (app.state.index_head, id(app.state.custom_fields),
               config.get("followup_nudge_days"), config.get("message_window_days"))
        if starter_cache.get("key") != key:
            starter_cache.update(key=key, values=adjust.prefill(
                store, app.state.custom_fields, config))
        values = starter_cache["values"]
        return {**values, **adjust.company_values(company)} if company is not None else values

    starter_cache: dict = {}

    def adjust_context(request: Request, ctx: dict) -> dict:
        """The Adjust tab: who gets the request, the page it is about, and the
        starters that fit the page."""
        kind = adjust.page_kind(request.url.path)
        if kind == "dashboard" and ctx.get("missing"):
            kind = "other"   # no such dashboard: nothing on screen to change
        company = ctx.get("company") if kind in ("company", "contact") else None
        on_hub = request.url.path == "/yours"
        values = starter_values(company)
        if kind == "dashboard":
            slug = request.url.path.rstrip("/").rsplit("/", 1)[-1]
            values = {**values, "dashboard": slug, "dashboard_file": f"dashboards/{slug}.toml"}
        return {
            "handoff": adjust.agent_info(config, root),
            "adjust_path": "" if on_hub else adjust.page_path(request.url.path,
                                                               request.url.query),
            "page_starters": adjust.starters_for(kind, values),
        }

    def off_board_stages() -> dict[str, int]:
        """Stage -> companies, for companies in a stage Settings does not list
        (removed by hand in config.toml); empty when all is well."""
        counts: dict[str, int] = {}
        for company in store.companies.values():
            if not store.stages.is_known(company.stage):
                counts[company.stage] = counts.get(company.stage, 0) + 1
        return counts

    def render(request: Request, name: str, ctx: dict, status_code: int = 200):
        bcc_alert = bcc.run_alert(inbox.last_run(), store.now())
        inbox_alert = bcc_alert or calendar_alert()
        ask_saved_all = ask_saved.load(root)
        ask_asked = ask_state.load(root)
        ask_saved_ranked = ask_state.ranked(ask_saved_all, ask_asked.uses)
        context = {
            "flash": request.query_params.get("flash", ""),
            "q": request.query_params.get("q", ""),
            "errors": {},
            "today": store.today(),
            "sort": "", "dir": "asc", "sort_url": sort_url_for(request),
            "inbox_count": inbox.count(),
            "inbox_alert": inbox_alert,
            # The red "!" on Settings jumps to the section of the import that failed.
            "inbox_alert_anchor": "bcc" if bcc_alert else "calendar",
            "enricher": app.state.enricher,
            "setup_pending": setup_steps.pending(current_setup_state()),
            "csrf_token": app.state.csrf_token,
            # The one-time acknowledgement, over every page until it is ticked.
            "disclaimer_pending": not disclaimer.accepted(config),
            "disclaimer_points": disclaimer.POINTS,
            "help_topic": helpdocs.topic_for(request.url.path),
            "theme": str(config.get("theme") or "light"),
            "language": i18n.normalise_setting(config.get("language")),
            "current_language": i18n.current(),
            "sidebar": sidebar_start(config),
            "user_theme": usertheme.path(root) is not None,
            "ask_page": safe_page(adjust.page_path(request.url.path, request.url.query)),
            # Saved questions and recent ones: every page's Ask panel offers them, so
            # this is read on every render (both cache on the file's modification time).
            "ask_saved": [s.as_json() for s in ask_saved_ranked],
            "ask_saved_error": ask_saved.read(root)[1],
            "ask_recent": [r.as_json() for r in ask_state.unsaved(ask_asked, ask_saved_all)],
            "ask_uses": ask_asked.uses,
            "model_label": model_label,
            "samples": sample.samples(store),
            "file_problems": [line for lines in file_problems.values() for line in lines],
            "off_board": off_board_stages(),
            "send_banner": send_banner(),
        }
        context.update(ctx)
        # Undo for the write the flash reports (pages/live.py, templates/undo_form.html);
        # a write without a flash of its own gets one saying what was done.
        context.setdefault("undo_write",
                           pages.live.undo_offer(app.state, request, context["flash"]))
        if context["undo_write"] and not context["flash"]:
            context["flash"] = context["undo_write"]["note"]
        context.update(adjust_context(request, context))
        return templates.TemplateResponse(request, name, context,
                                          status_code=status_code)

    app.state.render = render  # pages/_ctx.py: the full page context for routes outside here

    def send_banner() -> dict | None:
        """The red banner on every page when sending stopped by itself (a login that
        fails, the daily quota, a bounce spike), or one mailbox of a list did
        (send.send_banner). Never raises: a page must always render."""
        try:
            return send.send_banner(root, config, store.now())
        except Exception:
            logger.exception("could not read the sending state")
            return None

    def need_company(slug: str, refresh: bool = False) -> Company:
        company = store.get(slug, refresh=refresh)
        if company is None:
            raise HTTPException(status_code=404,
                                detail=_("unknown company %(slug)s") % {"slug": repr(slug)})
        return company

    def custom_defs(scope: str) -> list:
        return custom.for_scope(app.state.custom_fields, scope)

    def list_columns(view: str, default: list[Column]) -> tuple[list[Column], list[Column]]:
        """(the columns filters and sorting accept, the columns shown) for the
        Companies or Contacts list, with layout.toml applied. Filters keep
        working on every default column, shown or not, so a bookmark does too."""
        known = {c.key for c in default}
        extra = [c for c in scope_columns(app.state.custom_fields, layout.LIST_SCOPE[view])
                 if c.key not in known]
        shown = layout.pick_columns(layout.load(root), view, default, extra)
        usable = [c for c in default if c.key != LINKS.key]
        return usable + [c for c in shown if c.key not in known], shown

    def _task_back(request: Request, slug: str, contact: str, back: str = "") -> str:
        """Back to the page the task was ticked on, not always the company; a
        posted `back` keeps the Tasks page's filters."""
        referer = urlparse(request.headers.get("referer", "")).path
        default = referer or (f"/companies/{slug}/contacts/{contact}" if contact
                              else f"/companies/{slug}")
        return safe_back(back, default)

    def with_custom(values: dict, record, scope: str) -> dict:
        """Form values plus this record's custom fields, named as the form names
        them (`custom_<key>`), so one dict drives the whole form."""
        extra = getattr(record, "extra", None) or {}
        out = dict(values)
        for d in custom_defs(scope):
            out.setdefault(f"custom_{d.key}", d.display(extra.get(d.key)))
        return out

    async def custom_submitted(request: Request, scope: str) -> tuple[dict, dict, dict]:
        """(values for the store, values to re-render, errors) from a submitted form."""
        defs = custom_defs(scope)
        if not defs:
            return {}, {}, {}
        form = await request.form()
        # Only the fields the form carried: a hidden one keeps its value.
        raw = {d.key: form[f"custom_{d.key}"] for d in defs if f"custom_{d.key}" in form}
        values, errors = custom.coerce_all(defs, raw)
        return (values,
                {f"custom_{k}": v for k, v in raw.items()},
                {f"custom_{k}": v for k, v in errors.items()})

    def address_subject(text: str) -> str:
        """A subject given in the address (the Call menu's "Log this call"):
        control characters dropped, cut to 200 characters."""
        return re.sub(r"[\x00-\x1f\x7f]", "", str(text or ""))[:200]

    def interaction_values(company: Company, contact: str | None = None,
                           form: dict | None = None, channel: str = "",
                           body: str = "", subject: str = "") -> dict:
        if form is not None:
            return form
        if contact is None:
            contact = company.latest_contact_slug
            if not contact and len(company.contacts) == 1:   # nobody else to pick
                contact = next(iter(company.contacts))
        if contact and contact not in company.contacts:
            contact = ""
        return {
            "channel": channel if channel in CHANNELS else "linkedin",
            "direction": "out",
            "contact": contact or "",
            "date": fmt_datetime(store.now()),
            "subject": address_subject(subject),
            "outcome": "",
            "call_outcome": "",
            "call_type": "",
            "body": body or "",
        }

    # ------------------------------------------------------------------- home

    # What each part of the app is for, in one line, for someone who has just
    # opened it. Kept here rather than in the template because the home page
    # and the help index should not drift apart.
    AREAS = [
        ("/pipeline", "Pipeline", "pipeline",
         "Every open deal as a card, in the stage it has reached."),
        ("/calendar", "Calendar", "calendar",
         "What is due when, and your task list."),
        ("/companies", "Companies", "companies",
         "Every account as a table you can filter and sort."),
        ("/contacts", "Contacts", "contacts",
         "Every person, with the company they belong to."),
        ("/messages", "Messages", "messages",
         "What you sent, and whether it was answered."),
        ("/outreach", "Outreach", "outreach",
         "A batch of researched first messages to review, approve and send."),
        ("/sequences", "Sequences", "sequences",
         "A series of emails, calls and messages to one person, spaced over days."),
        ("/learning", "Learning", "learning",
         "What your edits and the replies teach the outreach bot, as lessons you accept."),
        ("/extension", "Extension", "capture",
         "Save the page you are looking at as a company or a contact."),
        ("/reports", "Reports", "reports",
         "Activity, funnel and outcomes over a period you choose."),
        ("/ask", "Ask the Hermit", "ask",
         "A question about the page you are on, or the whole CRM."),
        ("/yours", "Make it yours", "yours",
         "Describe a change and your own AI agent builds it: a field, a look, a dashboard."),
    ]

    adjusted_cache: dict = {}

    def adjusted() -> bool:
        """Whether the folder has something made with Make it yours (the
        welcome step). The files are a few stats; the git log for an
        "ai: adjust:" commit runs again only after a commit."""
        if adjust.has_adjusted_files(root):
            return True
        head = app.state.index_head
        if adjusted_cache.get("head") != head or "value" not in adjusted_cache:
            adjusted_cache.update(head=head, value=adjust.has_adjust_commit(root))
        return adjusted_cache["value"]

    def welcome_steps() -> list:
        return welcome.steps(store, config, current_setup_state(),
                             app.state.enricher.available, adjusted=adjusted())

    @app.get("/welcome", response_class=HTMLResponse)
    def welcome_page(request: Request):
        all_steps = welcome_steps()
        done, total = welcome.progress(all_steps)
        return render(request, "welcome.html", {
            "steps": all_steps, "done": done, "total": total,
            "dismissed": bool(config.get("welcome_dismissed")),
            **inbox_context(),
        })

    @app.post("/welcome/tick")
    def welcome_tick(request: Request, csrf_token: str = Form(""), key: str = Form(""),
                     done: str = Form("")):
        """Tick (or untick) a step the app cannot see happen."""
        check_csrf(csrf_token)
        if key not in welcome.MANUAL:
            return flashed("/welcome", _("That step ticks itself when it is done"))
        ticked = [k for k in (config.get("welcome_done") or []) if k != key]
        if done:
            ticked.append(key)
        setup_steps.set_config_values(root / "config.toml", {"welcome_done": ticked})
        config_saved()
        return goto("/welcome#" + key)

    @app.post("/welcome/dismiss")
    def welcome_dismiss(request: Request, csrf_token: str = Form(""),
                        dismissed: str = Form("")):
        """A toggle's default is its off value: an empty form field never reaches
        the handler -- FastAPI puts the default in its place -- so a default of
        "1" would make the off button switch the thing back on."""
        check_csrf(csrf_token)
        setup_steps.set_config_values(root / "config.toml",
                                      {"welcome_dismissed": bool(dismissed)})
        config_saved()
        return flashed("/" if dismissed else "/welcome",
                       _("Getting started stays under Help") if dismissed
                       else _("Getting started is the home page again"))

    # ------------------------------------------------------------ sample account

    @app.post("/sample")
    def sample_add(request: Request, csrf_token: str = Form("")):
        check_csrf(csrf_token)
        try:
            done = sample.add(store)
        except sample.SampleError as exc:
            return flashed("/", str(exc))
        extras = [sample.label(f) + (_(", pinned in the sidebar") if f == sample.DASHBOARD
                                      else _(", paused"))
                  for f in done.files]
        return flashed(f"/companies/{done.companies[0].slug}",
                       _("The sample account is loaded")
                       + (_(", with %(extras)s") % {"extras": sample.and_list(extras)}
                          if extras else "")
                       + _(". Look around; the bar at the top removes it when you are done."))

    @app.get("/sample/remove", response_class=HTMLResponse)
    def sample_remove_page(request: Request):
        plan = sample.plan_removal(root)
        return render(request, "sample_remove.html", {
            "extras": [{"label": sample.label(f), "file": f,
                        "url": sample.DASHBOARD_URL if f == sample.DASHBOARD
                        else sample.ROUTINE_URL} for f in plan.files],
            "kept": plan.kept})

    @app.post("/sample/remove")
    def sample_remove(request: Request, csrf_token: str = Form("")):
        check_csrf(csrf_token)
        done = sample.remove(store)
        if not done.what:
            return flashed("/", _("There is no sample account to remove"))
        return flashed("/", _("Removed the sample: %(what)s.") % {"what": sample.and_list(done.what)}
                       + " "
                       + " ".join(done.kept + [_("You can load it again from Getting started.")]))

    @app.post("/disclaimer/accept")
    def disclaimer_accept(request: Request, csrf_token: str = Form(""),
                          accepted: str = Form(""), back: str = Form("/")):
        """Tick the one-time disclaimer. The time goes in config.toml, nowhere else."""
        check_csrf(csrf_token)
        if not accepted:
            return goto(safe_page(back))
        setup_steps.set_config_values(root / "config.toml",
                                      {disclaimer.KEY: disclaimer.stamp()})
        config_saved()
        # The box is ticked once per data folder, which makes this the first
        # start: a new user goes straight into the walkthrough with the tour
        # running, without having to find the "Show me around" button.
        if welcome.should_show(config, welcome_steps()):
            return goto("/welcome?tour=1")
        return goto(safe_page(back))

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request):
        # Until every step is done or "Don't open this at startup" is clicked,
        # the walkthrough is the home page: every visit to / lands on it, and
        # ?tour=1 goes along so "Show me around" still starts the tour.
        all_steps = welcome_steps()
        # The same test decides whether home keeps its beginner block, so there
        # is one switch for the two of them: "Hide the tutorial" is /welcome/dismiss.
        intro = welcome.should_show(config, all_steps)
        if intro and not app.state.setup_redirected:
            query = request.url.query
            return goto("/welcome" + ("?" + query if query else ""))
        return home_page(request, intro=intro, all_steps=all_steps)

    def home_page(request: Request, status_code: int = 200, intro=None, all_steps=None,
                  **extra):
        """Home; also re-rendered with a "Log at company" error for the To file list."""
        if all_steps is None:
            all_steps = welcome_steps()
            intro = welcome.should_show(config, all_steps)
        today = store.today()
        report = build_report(reports.period_for("30d", today), today, sequences=False)
        return render(request, "home.html", {
            "today": today,
            "feedback_ask": feedback_ask(today, intro),
            # What to do now: the Today queue (today.py), first 25 rows.
            **pages.today.queue_context(store, config, back="/"),
            "totals": report["activity"]["totals"],
            "previous": report["activity"]["previous"],
            "funnel": report["funnel"],
            "delta": reports.delta,
            "areas": [(href, _(label), kind, _(line))
                      for href, label, kind, line in AREAS],
            "intro": intro,
            "steps_done": welcome.progress(all_steps)[0],
            "steps_total": len(all_steps),
            "counts": {
                "companies": len(store.companies),
                "contacts": sum(len(c.contacts) for c in store.companies.values()),
                "interactions": sum(len(c.interactions) for c in store.companies.values()),
            },
            "no_companies": not store.companies,
            # To file: the review queue, mail and meetings no company matched.
            **inbox_context(),
            # Drafts from routines and today's brief, next to To file.
            **routines_home(),
            **extra,
        }, status_code=status_code)

    def folder_started():
        """The day of the data folder's first commit, read once per server start."""
        if app.state.folder_started is ...:
            app.state.folder_started = gitops.first_commit_date()
        return app.state.folder_started

    def feedback_ask(today, intro) -> bool:
        """Whether Home carries the one feedback question (feedback.should_ask), and
        the first day it did. Never raises: a damaged state file or a git that cannot
        answer hides the card, never Home."""
        try:
            state = feedback.load_state(root)
            show, after = feedback.should_ask(
                today,
                sum(len(c.interactions) for c in store.companies.values()
                    if not c.is_sample),
                folder_started(), state,
                enabled=bool(config.get("feedback_prompt", True)), intro=bool(intro))
            if after != state:
                feedback.save_state(root, after)
            return show
        except Exception:
            logger.exception("the feedback question on Home failed")
            return False

    @app.post("/feedback/later")
    def feedback_later(request: Request, csrf_token: str = Form("")):
        """Ask me later: quiet for feedback.LATER_DAYS. A date in .git, so no commit."""
        check_csrf(csrf_token)
        feedback.save_state(root, feedback.later(store.today()))
        return flashed("/", _("I will ask again in %(days)s days. Feedback is at the foot "
                              "of every page if something comes up sooner.")
                       % {"days": feedback.LATER_DAYS})

    def routines_home() -> dict:
        """Home's routine parts; a broken routines.toml or draft never breaks Home."""
        try:
            return routines.home_context(store, config)
        except Exception:
            logger.exception("routines on Home failed")
            return {"routine_drafts": [], "routine_briefs": []}

    # ------------------------------------------------------------------ board

    @app.get("/pipeline", response_class=HTMLResponse)
    def board(request: Request):
        today = store.today()
        stages = store.stages
        cols = board_columns(app.state.custom_fields, stages)
        active = filters.parse(request.query_params, cols)
        sort_key, sort_dir = filters.parse_sort(request.query_params, cols)
        shown_stages = active.get("stage") or stages.board
        card_filters = {k: v for k, v in active.items() if k != "stage"}
        companies = filters.apply(store.companies.values(), cols, card_filters)

        def ordered(cards):
            cards = sorted(cards, key=board_sort_key)
            return filters.sort_rows(cards, cols, sort_key, sort_dir)

        columns = [
            {"stage": stage, "companies": ordered(c for c in companies if c.stage == stage)}
            for stage in stages.board if stage in shown_stages
        ]
        closed = {
            stage: ordered(c for c in companies if c.stage == stage)
            for stage in stages.closed_lists
        }
        hidden = layout.load(root).hidden_columns("companies")
        radar = followups.radar(store, today, **followup_days)
        return render(request, "board.html", {
            "columns": columns, "closed": closed, "today": today,
            "followups": radar, "radar_rows_by_slug": {r.slug: r for r in radar},
            "filter_columns": [c for c in cols if c.key not in hidden], "active": active,
            "sort": sort_key, "dir": sort_dir,
            "no_companies": not store.companies,
        })

    # ------------------------------------------------------------------ today

    # /today is pages/today.py: the Today queue without the rest of Home.

    # --------------------------------------------------------------- calendar

    @app.get("/calendar", response_class=HTMLResponse)
    def calendar_view(request: Request, month: str = ""):
        today = store.today()
        try:
            first = datetime.strptime(month, "%Y-%m").date() if month else today.replace(day=1)
        except ValueError:
            first = today.replace(day=1)
        first = first.replace(day=1)
        prev_month = (first - timedelta(days=1)).replace(day=1)
        next_month = (first + timedelta(days=32)).replace(day=1)
        rows = todo_rows(c for c in store.companies.values() if not c.is_closed)
        silent = sorted(
            (c for c in store.companies.values()
             if c.is_active and c.silent_days(today) >= store.silent_days),
            key=lambda c: (-c.silent_days(today), c.name.lower()),
        )
        by_day: dict[date, list[TodoRow]] = {}
        for row in rows:
            if row.due:
                by_day.setdefault(row.due, []).append(row)
        weeks = [
            [{"date": d, "rows": by_day.get(d, [])} for d in week]
            for week in calendar.Calendar(firstweekday=0).monthdatescalendar(
                first.year, first.month)
        ]
        return render(request, "calendar.html", {
            "today": today,
            "first": first,
            "prev_month": prev_month,
            "next_month": next_month,
            "weeks": weeks,
            "due_now": sum(1 for r in rows if r.due and r.due <= today),
            "silent": silent,
            "silent_threshold": store.silent_days,
            "upcoming": brief.briefs(store, inbox, store.now()),
            "calendar_last_run": inbox.last_run(calendar_sync.LAST_RUN_FILE),
        })

    # ------------------------------------------------------------------ tasks

    def _tasks_page(request: Request, params, form_error: str = "",
                    form: dict | None = None, status_code: int = 200):
        """Every to-do in one table: the date chips, then one filter per column.
        `form_error` and `form` put a refused Add task back next to its form."""
        today = store.today()
        found = listing("tasks", params)
        cols, active, rows = found.columns, found.active, found.rows
        sort_key, sort_dir = found.sort, found.dir
        when, counts = found.extra["when"], found.extra["counts"]
        nexts, next_count = found.extra["nexts"], found.extra["next_count"]

        def with_params(drop: tuple, add: list) -> str:
            kept = [(k, v) for k, v in params.multi_items()
                    if k not in drop and k not in ("flash", "closed")]
            query = urlencode(kept + add)
            return "/tasks" + ("?" + query if query else "")

        chips = [{"key": k, "label": i18n.gettext(label), "count": counts[k], "on": k in when,
                  "url": with_params(("when",), [("when", w) for w in when if w != k]
                                     + ([] if k in when else [("when", k)]))}
                 for k, label, _ in TASK_WHEN]
        return render(request, "tasks.html", {
            "today": today, "rows": rows, "filter_columns": cols, "active": active,
            "sort": sort_key, "dir": sort_dir, "chips": chips, "when": when,
            "all_url": with_params(("when",), []),
            "nexts": nexts, "next_count": next_count,
            "next_url": with_params(("next",), [] if nexts else [("next", "1")]),
            "here": with_params((), []),
            "companies": store.all(),
            "form_error": form_error, "form": form or {},
            "sort_url": lambda key, d: with_params(("sort", "dir"),
                                                   [("sort", key), ("dir", d)]),
        }, status_code=status_code)

    @app.get("/tasks", response_class=HTMLResponse)
    def tasks_view(request: Request):
        return _tasks_page(request, request.query_params)

    @app.post("/tasks")
    @app.post("/calendar/task")   # the form's old home; kept for open tabs
    def task_create(request: Request, text: str = Form(""), company: str = Form(""),
                    contact: str = Form(""), due: str = Form(""), back: str = Form(""),
                    type: str = Form("")):
        """Create a task: pick the company, optionally the person (slug or name)."""
        back = safe_back(back, "/tasks")

        def refused(message: str):
            # From the Tasks page the message goes next to the form, with what
            # was typed still in it; the old calendar form gets a flash.
            path, _sep, query = back.partition("?")
            if path != "/tasks":
                return flashed(back, message, "task-list")
            form = {"text": text, "company": company, "contact": contact, "due": due,
                    "type": type}
            return _tasks_page(request, QueryParams(query), message, form, 400)

        try:
            slug = bcc.resolve_company(store, company)
        except ValidationError:
            return refused(_("No company called %(company)s") % {"company": repr(company)})
        contact = " ".join(contact.split())
        people = store.companies[slug].contacts if slug in store.companies else {}
        if contact and contact not in people:
            # "jane", "Roe" or "Jane Roe" all do, as long as one person answers.
            wanted = contact.lower()
            named = [p.slug for p in people.values()
                     if wanted in (p.name.lower(), p.first_name.lower(), p.last_name.lower())]
            if len(named) != 1:
                known = ", ".join(p.name for p in people.values()) or _("nobody yet")
                why = _("more than one person") if named else _("nobody")
                return refused(_("%(why)s at %(company)s is called %(contact)s; "
                                 "people there: %(people)s")
                               % {"why": why, "company": store.companies[slug].name,
                                  "contact": repr(contact), "people": known})
            contact = named[0]
        try:
            store.add_task(slug, text, due=due, contact=contact, type=type)
        except ValidationError as exc:
            return refused("; ".join(exc.errors.values()))
        return flashed(back, _("Task created"), "task-list")

    @app.post("/calendar/import")
    def calendar_import(request: Request, back: str = Form("/calendar")):
        # "/inbox" is the old name of the review queue; its import button is under
        # Settings > Calendar now.
        back = "/settings" if back in ("/inbox", "/settings") else "/calendar"
        anchor = "calendar" if back == "/settings" else ""
        url = app.state.calendar_url(refresh=True)
        if not url:
            return flashed(back, _("Calendar import failed: %(reason)s")
                           % {"reason": calendar_sync.setup_hint(app.state.calendar_settings)},
                           anchor)
        fetch = app.state.fetch_calendar
        from . import assist  # after-contact suggestions for what it logs (off: nothing)
        watch = assist.Watch(store, config)
        try:
            result = calendar_sync.run_calendar(store, inbox, app.state.calendar_settings, True,
                                                lambda: fetch(url))
        except calendar_sync.CalendarError as exc:
            logger.warning("calendar import failed: %s", exc)
            return flashed(back,
                           _("Calendar import failed: %(reason)s") % {"reason": exc}, anchor)
        except Exception as exc:
            logger.exception("calendar import crashed")
            return flashed(back, _("Calendar import failed: %(reason)s")
                           % {"reason": f"{type(exc).__name__}: {exc}"}, anchor)
        after = watch.queue(jobs=app.state.jobs, enricher=app.state.enricher)
        return flashed(back, _("Calendar import: %(summary)s")
                       % {"summary": result.summary() + (f"; {after}" if after else "")},
                       anchor)

    # ---------------------------------------------------------------- import

    def _import_page(request: Request, text: str, mode: str = "", errors=None,
                     status_code: int = 200):
        return render(request, "import.html", {
            "text": text, "mode": mode, "modes": MODES, "errors": errors or {},
            "company_aliases": alias_help("companies"),
            "contact_aliases": alias_help("contacts"),
            "prefixes": CONTACT_PREFIXES,
            "prefixed_columns": sorted(set(CONTACT_COLUMNS)),
        }, status_code=status_code)

    @app.get("/import", response_class=HTMLResponse)
    def import_form(request: Request, mode: str = ""):
        return _import_page(request, "", mode if mode in MODES else "")

    def _import_text(text: str, upload) -> str:
        if upload is not None and getattr(upload, "filename", ""):
            from .importer import MAX_FILE_BYTES
            # One byte past the cap is enough to refuse it; never the whole file.
            return decode_upload(upload.file.read(MAX_FILE_BYTES + 1))
        return text

    def _form_mapping(form, text: str) -> dict | None:
        """Per-column choices posted as map_<index>; dropped when the mode changed."""
        if form.get("prev_mode") and form.get("prev_mode") != form.get("mode"):
            return None
        headers, _unused = parse_table(text)
        mapping = {h: str(form[f"map_{i}"]) for i, h in enumerate(headers)
                   if h and f"map_{i}" in form}
        return mapping or None

    @app.get("/export.zip")
    def export_zip(profile: str = "generic", excel: bool = False):
        """Everything as a zip of CSVs, streamed. Reads only: no write, no commit."""
        from hermitcrm import export
        if profile not in export.PROFILES:
            return PlainTextResponse(
                _("unknown profile %(profile)s") % {"profile": repr(profile)}, status_code=400)
        name = export.default_name(store)
        return StreamingResponse(
            export.zip_chunks(store, app.state.custom_fields, profile, excel),
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{name}"',
                     "Cache-Control": "no-store"})

    @app.post("/import/preview", response_class=HTMLResponse)
    async def import_preview(request: Request):
        form = await request.form()
        text = str(form.get("text") or "")
        mode = str(form.get("mode") or "")
        try:
            text = _import_text(text, form.get("file"))
            plan = plan_import(store, text, mode=mode or None,
                               mapping=_form_mapping(form, text),
                               defs=app.state.custom_fields)
        except ValidationError as exc:
            return _import_page(request, text, mode, exc.errors, status_code=400)
        return render(request, "import_preview.html",
                      {"plan": plan, "text": text, "modes": MODES})

    @app.post("/import")
    async def import_apply(request: Request):
        form = await request.form()
        text = str(form.get("text") or "")
        mode = str(form.get("mode") or "")
        try:
            plan = plan_import(store, text, mode=mode or None,
                               mapping=_form_mapping(form, text),
                               defs=app.state.custom_fields)
        except ValidationError as exc:
            return _import_page(request, text, mode, exc.errors, status_code=400)
        counts = apply_import(store, plan)
        if plan.mode == "contacts":
            message = _("Imported: %(contacts)s contacts created, %(contacts_updated)s "
                        "updated, %(companies)s companies created, %(companies_updated)s "
                        "updated, %(skipped)s rows skipped") % {
                            "contacts": counts["contacts"],
                            "contacts_updated": counts["contacts_updated"],
                            "companies": counts["created"],
                            "companies_updated": counts["updated"],
                            "skipped": counts["skipped"]}
        else:
            message = _("Imported: %(companies)s companies created, %(companies_updated)s "
                        "updated, %(contacts)s contacts created, %(skipped)s rows skipped") % {
                            "companies": counts["created"],
                            "companies_updated": counts["updated"],
                            "contacts": counts["contacts"],
                            "skipped": counts["skipped"]}
        if counts["failed"]:
            message += _(", %(count)s rows failed") % {"count": counts["failed"]}
        return flashed("/companies", message)

    # ---------------------------------------------------------------- enrich

    def _proposal_page(request: Request, company: Company, proposal, action: str,
                       title: str, back: str, retry: str = "", enricher=None):
        return render(request, "enrich_preview.html", {
            "company": company, "proposal": proposal, "action": action,
            "title": title, "back": back, "retry": retry, "ran": enricher,
        })

    def tiered(request: Request) -> Enricher:
        tier = request.query_params.get("tier", "")
        enricher = app.state.enricher
        return enricher.with_tier(tier) if tier else enricher

    @app.post("/companies/{slug}/enrich", response_class=HTMLResponse)
    def company_enrich(request: Request, slug: str):
        """Enrich as a background job; when it is done /jobs/<id> shows the same
        preview page (or the same message) this route used to show itself."""
        company = need_company(slug, refresh=True)
        enricher = tiered(request)
        defs = custom_defs('company')

        def propose(report):
            report(_("Looking up %(name)s") % {"name": company.name})
            return {"proposal": dataclasses.asdict(enricher.propose_company(company, defs))}

        job = app.state.jobs.start("enrich", _("Enrich %(name)s") % {"name": company.name}, propose,
                                   back=f"/companies/{slug}",
                                   params={"slug": slug,
                                           "tier": request.query_params.get("tier", "")})
        return goto(f"/jobs/{job.id}")

    def company_enrich_done(request: Request, job):
        """/jobs/<id> for an enrich job: the preview, or the message on the company page."""
        if job.active:
            return None   # the job page, with its progress
        slug = job.params.get("slug", "")
        back = f"/companies/{slug}"
        company = store.get(slug)
        app.state.jobs.mark_seen(job)
        if company is None:
            return flashed("/companies",
                           _("Not enriched: %(slug)s is no longer in the CRM") % {"slug": slug})
        if job.state != "done":
            return flashed(back, job.error)    # the EnrichError text, as before
        from .enrich import Proposal
        try:
            proposal = Proposal(**job.result["proposal"])
        except (KeyError, TypeError):
            return flashed(back, _("Enrichment found nothing it could verify"))
        if not proposal.missing:
            return flashed(back, _("Nothing to enrich: every field is set"))
        if not proposal.fields:
            return flashed(back, _("Enrichment found nothing it could verify") +
                           (f": {proposal.notes}" if proposal.notes else ""))
        tier = job.params.get("tier", "")
        enricher = app.state.enricher.with_tier(tier) if tier else app.state.enricher
        return _proposal_page(request, company, proposal, f"{back}/enrich/apply",
                              _("Enrich %(name)s") % {"name": company.name}, back,
                              retry=f"{back}/enrich", enricher=enricher)

    app.state.jobs.views["enrich"] = company_enrich_done

    @app.post("/companies/{slug}/enrich/apply")
    async def company_enrich_apply(request: Request, slug: str):
        need_company(slug)
        form = await request.form()
        chosen = {key: form.get(key, "") for key in form.getlist("apply")}
        if not chosen:
            return flashed(f"/companies/{slug}", _("Nothing applied"))
        try:
            store.update_company(slug, message=f"ai: company {slug} enriched", **chosen)
        except ValidationError as exc:
            return flashed(f"/companies/{slug}", "; ".join(exc.errors.values()))
        return flashed(f"/companies/{slug}",
                       _("Enriched: %(fields)s") % {"fields": ", ".join(sorted(chosen))})

    @app.post("/companies/{slug}/fetch", response_class=HTMLResponse)
    def company_fetch(request: Request, slug: str, url: str = Form("")):
        """Free enrichment: read the website or LinkedIn page itself."""
        company = need_company(slug, refresh=True)
        url = (url or "").strip() or company.website or company.linkedin
        if not url:
            return flashed(f"/companies/{slug}",
                           _("Give a website or LinkedIn URL to fetch"))
        try:
            proposal = scrape.propose_from_url(
                company, url, fetcher=app.state.fetcher,
                custom_keys={d.key for d in custom_defs('company')})
        except ScrapeError as exc:
            return flashed(f"/companies/{slug}", str(exc))
        if not proposal.missing:
            return flashed(f"/companies/{slug}", _("Nothing to enrich: every field is set"))
        if not proposal.fields:
            return flashed(f"/companies/{slug}",
                           _("The page gave nothing for the empty fields")
                           + (f" ({proposal.notes})" if proposal.notes else ""))
        return _proposal_page(request, company, proposal,
                              f"/companies/{slug}/enrich/apply",
                              _("Fetched from %(url)s") % {"url": url}, f"/companies/{slug}")

    @app.post("/companies/{slug}/contacts/{cslug}/enrich", response_class=HTMLResponse)
    def contact_enrich(request: Request, slug: str, cslug: str):
        company = need_company(slug, refresh=True)
        contact = company.contacts.get(cslug)
        if contact is None:
            raise HTTPException(
                status_code=404,
                detail=_("unknown contact %(contact)s") % {"contact": repr(cslug)})
        back = f"/companies/{slug}/contacts/{cslug}"
        try:
            enricher = tiered(request)
            proposal = enricher.propose_contact(company, contact,
                                                custom_defs('contact'))
        except EnrichError as exc:
            return flashed(back, str(exc))
        if not proposal.missing:
            return flashed(back, _("Nothing to enrich: every field is set"))
        if not proposal.fields and not proposal.sources:
            return flashed(back, _("Enrichment found nothing it could verify") +
                           (f": {proposal.notes}" if proposal.notes else ""))
        # Nothing verified but sources found (say, a profile at another
        # company): show the page, so the notes and links can be checked by hand.
        return _proposal_page(request, company, proposal, f"{back}/enrich/apply",
                              _("Enrich %(name)s") % {"name": contact.name}, back,
                              retry=f"{back}/enrich", enricher=enricher)

    @app.post("/companies/{slug}/contacts/{cslug}/enrich/apply")
    async def contact_enrich_apply(request: Request, slug: str, cslug: str):
        company = need_company(slug)
        back = f"/companies/{slug}/contacts/{cslug}"
        if cslug not in company.contacts:
            raise HTTPException(status_code=404,
                                detail=_("unknown contact %(contact)s") % {"contact": repr(cslug)})
        form = await request.form()
        chosen = {key: form.get(key, "") for key in form.getlist("apply")}
        if not chosen:
            return flashed(back, _("Nothing applied"))
        try:
            store.update_contact(slug, cslug,
                                 message=f"ai: contact {slug}/{cslug} enriched", **chosen)
        except ValidationError as exc:
            return flashed(back, "; ".join(exc.errors.values()))
        return flashed(back, _("Enriched: %(fields)s") % {"fields": ", ".join(sorted(chosen))})

    # -------------------------------------------------------------- companies

    @app.get("/companies", response_class=HTMLResponse)
    def companies_list(request: Request, q: str = ""):
        found = listing("companies", request.query_params, q)
        active, companies = found.active, found.rows
        sort_key, sort_dir, shown = found.sort, found.dir, found.extra["shown"]
        show_parked, hidden = found.extra["show_parked"], found.extra["hidden_parked"]
        toggle = [(k, v) for k, v in request.query_params.multi_items()
                  if k not in ("parked", "flash")]
        if not show_parked:
            toggle.append(("parked", "1"))
        return render(request, "companies.html", {
            "companies": companies, "q": q, "filter_columns": shown, "active": active,
            "sort": sort_key, "dir": sort_dir, "show_parked": show_parked,
            "hidden_parked": hidden, "parked_label": found.extra["parked_label"],
            "toggle_url": "/companies" + ("?" + urlencode(toggle) if toggle else ""),
        })

    @app.get("/contacts", response_class=HTMLResponse)
    def contacts_list(request: Request, q: str = ""):
        found = listing("contacts", request.query_params, q)
        return render(request, "contacts.html", {
            "rows": found.rows, "q": q, "filter_columns": found.extra["shown"],
            "active": found.active, "sort": found.sort, "dir": found.dir,
        })

    # --------------------------------------------------------------- messages

    @app.get("/messages", response_class=HTMLResponse)
    def messages_list(request: Request, q: str = ""):
        found = listing("messages", request.query_params, q)
        return render(request, "messages.html", {
            "rows": found.rows, "q": q, "filter_columns": found.columns,
            "active": found.active, "sort": found.sort, "dir": found.dir,
            "counts": found.extra["counts"], "window": message_window,
        })

    def report_span(period: str, params, today) -> reports.Period:
        """The period of a /reports query (custom reads from/to); raises
        ValueError or ValidationError for a bad name or dates."""
        start = parse_date(params.get("from", "")) if period == "custom" else None
        end = parse_date(params.get("to", "")) if period == "custom" else None
        return reports.period_for(period, today, start, end)

    def report_error(exc: Exception) -> str:
        return "; ".join(exc.errors.values()) if isinstance(exc, ValidationError) else str(exc)

    def build_report(span: reports.Period, today, sequences: bool = True) -> dict:
        """The report of the Reports page. `sequences=False` for a page that
        does not show the Sequences section (home, a dashboard's report
        widget): it reads every outreach item, so those pages skip it."""
        return reports.build(store, span, today, message_window, config.get("outcomes"),
                             config=config, sequences=sequences)

    def learning_blocks(report: dict) -> dict:
        """The "Style profile" and "Outreach quality" blocks of the Reports page,
        added to `report["learning"]`. Their numbers register their rows in the
        report's registry (reports.Rows), so /reports/rows serves them like any
        other number. All approaches; not limited to the period."""
        rows = report["rows"]
        sigs = learning.signals(store, config=config)

        def row_of(s) -> reports.Row:
            company = store.get(s.company)
            contact = company.contacts.get(s.contact) if company is not None else None
            name = contact.name if contact else s.contact
            return reports.Row("contact", s.company, company.name if company else s.company,
                               name, cslug=s.contact, contact=name, date=s.reviewed_at,
                               stage=company.stage if company else "",
                               status=s.top_rung or s.state,
                               note=_("%(count)s words changed") % {"count": s.edit_words})

        by_id = {s.item_id: s for s in sigs}
        style = [{"text": p.text, "hits": p.hits, "of": p.of,
                  "key": rows.put(f"learning.pattern:{p.feature}.{p.direction}",
                                  _("Drafts where you %(pattern)s") % {
                                      "pattern": learning.PATTERN_WORDS[(p.feature, p.direction)]},
                                  [row_of(by_id[i]) for i in p.item_ids if i in by_id])}
                 for p in learning.patterns(sigs)]
        quality = []
        for dimension in learning.DIMENSIONS:
            cells = []
            for r in learning.rates(sigs, dimension):
                sent = [s for s in sigs if "sent" in s.rungs
                        and (getattr(s, dimension) or "-") == r.value]
                cells.append({"row": r, "key": rows.put(
                    f"learning.rate:{dimension}:{r.value}",
                    f"Sent outreach, {dimension} {r.value}", [row_of(s) for s in sent])})
            if cells:
                quality.append({"dimension": dimension, "cells": cells})
        report["learning"] = {"reviewed": len(sigs), "style": style, "quality": quality,
                              "too_few": learning.TOO_FEW}
        return report

    @app.get("/reports", response_class=HTMLResponse)
    def reports_page(request: Request, period: str = "30d"):
        today = store.today()
        params = request.query_params
        error = ""
        try:
            span = report_span(period, params, today)
        except (ValueError, ValidationError) as exc:
            error = report_error(exc)
            period, span = "30d", reports.period_for("30d", today)
        from_value = params.get("from", "") or fmt_date(span.start)
        to_value = params.get("to", "") or fmt_date(span.end)
        return render(request, "reports.html", {
            "report": learning_blocks(build_report(span, today)),
            "period": period, "periods": reports.PERIODS, "error": error,
            "from_value": from_value, "to_value": to_value,
            "delta": reports.delta,
            # Query string the number links carry so the rows page shows the same period.
            "rows_query": reports.period_query(period, from_value, to_value),
        })

    @app.get("/reports/rows", response_class=HTMLResponse)
    def report_rows_page(request: Request, key: str = "", period: str = "30d"):
        """The rows behind one number of the report: `key` as registered by
        reports.Rows for the same period."""
        today = store.today()
        params = request.query_params
        try:
            span = report_span(period, params, today)
        except (ValueError, ValidationError) as exc:
            raise HTTPException(status_code=400, detail=report_error(exc))
        report = build_report(span, today)
        if key.startswith("learning."):
            learning_blocks(report)
        registry = report["rows"]
        if key not in registry:
            raise HTTPException(status_code=404,
                                detail=_("unknown report key %(key)s") % {"key": repr(key)})
        rows = registry.get(key)
        return render(request, "report_rows.html", {
            "key": key, "title": registry.label(key), "rows": rows,
            "columns": reports.row_columns(rows), "report": report, "period": period,
            "back": "/reports?" + reports.period_query(period, params.get("from", ""),
                                                      params.get("to", "")),
        })

    # ------------------------------------------------------------ dashboards

    def dashboard_report(period: str) -> tuple[dict, str]:
        """The report behind a dashboard's report widget, and the query its
        numbers carry to /reports/rows. `all` is a custom period from the
        first day in the data."""
        today = store.today()
        span = dashboard_span(period)
        if period == "all":
            query = reports.period_query("custom", fmt_date(span.start), fmt_date(today))
        else:
            query = reports.period_query(period)
        # dashboards.SECTIONS has no "sequences": a widget never shows it.
        return build_report(span, today, sequences=False), query

    def dashboard_span(period: str) -> reports.Period:
        """The days a dashboard period covers, ending today; `all` runs from
        the first day in the data."""
        today = store.today()
        if period == "all":
            return reports.Period(min(dashboards.first_day(store) or today, today), today)
        return reports.period_for(period, today)

    @app.get("/d/{slug}", response_class=HTMLResponse)
    def dashboard_page(request: Request, slug: str):
        """A dashboard from dashboards/<slug>.toml: its widgets that work, and
        a list of what is wrong with the rest (never a 500)."""
        dash = dashboards.get(root, slug)
        if dash is None:
            return render(request, "dashboard.html", {
                "missing": slug, "others": dashboards.load_all(root)}, status_code=404)
        columns = dashboards.columns_for(app.state.custom_fields, task_type_options(),
                                         message_statuses(outcomes), store.stages)
        built: dict[str, tuple[dict, str]] = {}

        def report_for(period: str) -> tuple[dict, str]:
            if period not in built:  # two widgets on one period build it once
                built[period] = dashboard_report(period)
            return built[period]

        shown = dashboards.view(dash, columns, app.state.custom_fields, listing, report_for,
                                dashboard_span)
        try:   # where it came from; never a reason for the page to fail
            change = history.last_change(root, dash.file)
        except Exception:
            logger.exception("last change of %s", dash.file)
            change = None
        return render(request, "dashboard.html", {
            **shown, "delta": reports.delta, "change": change,
            "change_when": history.when_text(change.when, store.now()) if change else ""})

    @app.post("/companies/{slug}/interactions/{id}/outcome")
    def interaction_outcome(request: Request, slug: str, id: str,
                            outcome: str = Form("")):
        """Set the outcome of a sent message from the Messages tab buttons
        (one of the config outcomes, or empty for not yet known)."""
        company = need_company(slug)
        if not any(i.id == id for i in company.interactions):
            raise HTTPException(status_code=404,
                                detail=_("unknown interaction %(id)s") % {"id": repr(id)})
        try:
            store.update_interaction(slug, id, outcome=outcome)
        except ValidationError as exc:
            return flashed("/messages", "; ".join(exc.errors.values()))
        back = urlparse(request.headers.get("referer", "")).path or "/messages"
        return flashed(back, _("Message marked %(outcome)s")
                       % {"outcome": outcome or _("unknown")})

    @app.post("/companies/{slug}/interactions/{id}/flip-direction")
    def interaction_flip_direction(request: Request, slug: str, id: str,
                                   back: str = Form("")):
        """Swap in/out on one interaction: the way out of a radar row that
        mistook who wrote. Only the direction changes; the body is not touched."""
        company = need_company(slug)
        it = next((i for i in company.interactions if i.id == id), None)
        if it is None:
            raise HTTPException(status_code=404,
                                detail=_("unknown interaction %(id)s") % {"id": repr(id)})
        back = safe_back(back, "/pipeline")
        if it.is_note or not it.direction:
            return flashed(back, _("A note has no direction to flip"))
        now = Direction.IN.value if it.direction == Direction.OUT.value else Direction.OUT.value
        try:
            store.update_interaction(slug, id, direction=now)
        except ValidationError as exc:
            return flashed(back, "; ".join(exc.errors.values()))
        return flashed(back, _("Logged as one you sent") if now == Direction.OUT.value
                       else _("Logged as one they sent"))

    # --------------------------------------------------------------- extension

    def bookmarklet_for(request: Request) -> str:
        """The bookmarklet, pointed at whatever address this app is answering on.

        Built from the request rather than from config, so a `serve --host`
        session hands out a bookmarklet that works from the phone that asked.
        """
        return capture.bookmarklet(str(request.base_url).rstrip("/"))

    def conversation_bookmarklet_for(request: Request) -> str:
        """"Hermit: conversation", pointed at the address this app answers on."""
        return capture.conversation_bookmarklet(str(request.base_url).rstrip("/"))

    @app.get("/extension", response_class=HTMLResponse)
    def extension_page(request: Request):
        return render(request, "extension.html", {
            "bookmarklet": bookmarklet_for(request),
            "conversation_bookmarklet": conversation_bookmarklet_for(request),
            "base": str(request.base_url).rstrip("/"),
        })

    @app.get("/capture", include_in_schema=False)
    def capture_moved():
        """Bookmarklets already sitting in someone's bar point here."""
        return goto("/extension")

    @app.get("/capture/new", include_in_schema=False)
    def capture_new_moved(url: str = ""):
        # `old=1`: this bookmark predates page reading and sends only the address.
        return goto(("/extension/new?url=" + quote(url, safe="") + "&old=1") if url
                    else "/extension")

    def outreach_add_page(request: Request, found, cslug: str, page: dict):
        """"Add to research": the bookmarklet read a profile whose contact has an
        open outreach item. A drafted card gets a page to trim what was read and
        add it; a researching or ready one says why it cannot take research now.
        None when there is no open item or nothing was read (today's way).
        Nothing is written here."""
        pieces = capture.page_pieces(page)
        if not any(text for _, _, text in pieces):
            return None
        open_items = [i for i in outreach.items(root)
                      if i.company == found.existing.slug and i.contact == cslug and i.is_open]
        if not open_items:
            return None
        item = next((i for i in open_items if i.state == "drafted"), open_items[0])
        contact = found.existing.contacts[cslug]
        return render(request, "outreach_add.html", {
            "item": item, "contact": contact, "company": found.existing, "pieces": pieces,
            "url": found.url, "ai_problem": outreach_ai_problem(),
            "back": f"/outreach?tab={outreach_tab(item)}#item-{item.id}"})

    @app.get("/extension/new", response_class=HTMLResponse)
    def extension_new(request: Request, url: str = ""):
        """Read a page and open the new-company form with it filled in.

        A GET, because that is what a bookmarklet can open in a tab; it only
        reads the page and renders a form, and writes nothing.
        """
        if not (url or "").strip():
            return goto("/extension")
        page = dict(request.query_params)
        try:
            if page.get("v") and scrape.PERSON_URL.search(url):
                # read in your own logged-in tab by the bookmarklet: no fetch
                found = capture.from_page(store, url, page)
            else:
                found = capture.from_url(
                    store, url, fetcher=app.state.fetcher,
                    custom_keys={d.key for d in custom_defs('company')})
        except ScrapeError as exc:
            return flashed("/extension",
                           _("Could not read that page: %(reason)s") % {"reason": exc})
        found.old_bookmark = bool(page.get("old")) and not page.get("v")
        if found.kind == "person":
            if found.existing is not None:
                cslug = capture.contact_slug_in(found.existing, found.url)
                if cslug and page.get("v"):
                    # Someone you have: a card waiting for research can take this page.
                    card = outreach_add_page(request, found, cslug, page)
                    if card is not None:
                        return card
                where = (f"/companies/{found.existing.slug}/contacts/{cslug}" if cslug
                         else f"/companies/{found.existing.slug}")
                return flashed(where,
                               _("%(name)s is already in the CRM")
                               % {"name": found.name or _("That profile")})
            return _global_contact_page(request, found.contact_values, capture=found)
        if found.existing is not None:
            return flashed(f"/companies/{found.existing.slug}",
                           _("%(name)s is already in the CRM")
                           % {"name": found.existing.name})
        return render(request, "company_new.html",
                      {"values": with_custom(found.values, None, "company"),
                       "capture": found})

    # ------------------------------------------- a LinkedIn conversation (bookmarklet)
    # The bookmark reads the conversation in the person's own LinkedIn tab and
    # hands it to the receiver page (static/conversation.js) by postMessage. The
    # server keeps nothing between the preview and the import: both are sent the
    # conversation again and read it afresh, so what is written is always what the
    # server planned from the payload, never what a rendered row said.

    # The content cap is conversation.MAX_TOTAL_BYTES; the rest is JSON around it.
    conversation_request_limit = conversation.MAX_TOTAL_BYTES + (256 << 10)

    async def conversation_body(request: Request) -> dict:
        """The JSON object the request carried.

        Read in pieces and refused (413) once it passes the cap, whatever
        Content-Length says or leaves out; a body that is not a JSON object is a 400.
        """
        declared = request.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > conversation_request_limit:
            raise HTTPException(status_code=413,
                                detail=_("this conversation is too big to import"))
        chunks, total = [], 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > conversation_request_limit:
                raise HTTPException(status_code=413,
                                    detail=_("this conversation is too big to import"))
            chunks.append(chunk)
        try:
            data = json.loads(b"".join(chunks))
        except (ValueError, RecursionError):
            raise HTTPException(status_code=400,
                                detail=_("this is not a conversation Hermit can read"))
        if not isinstance(data, dict):
            raise HTTPException(status_code=400,
                                detail=_("this is not a conversation Hermit can read"))
        return data

    def conversation_contact(value) -> tuple[str, str] | None:
        """`company/contact` as the picker sends it, or None when it is not that."""
        if not isinstance(value, str):
            return None
        company_slug, _sep, contact_slug = value.partition("/")
        if not company_slug or not contact_slug or "/" in contact_slug:
            return None
        return company_slug, contact_slug

    def conversation_problem(exc: Exception) -> str:
        """Why a plan or an import was refused, in words for the person. A slug that
        is not a name inside the data folder is a contact that does not exist."""
        if isinstance(exc, ValidationError):
            return _("unknown contact: %(reason)s") % {"reason": "; ".join(exc.errors.values())}
        return str(exc)

    def conversation_answers(thread, raw) -> dict:
        """The dates the person gave for the headings Hermit could not read.

        Keyed by the heading's place in `thread.needs_date`; an answer that does not
        read as a date, or names a place there is not, leaves the question open.
        """
        found: dict = {}
        for key, value in (raw.items() if isinstance(raw, dict) else ()):
            if not (isinstance(key, str) and key.isdigit() and isinstance(value, str)):
                continue
            if int(key) >= len(thread.needs_date):
                continue
            text = value.strip()
            try:
                answer = (datetime.fromisoformat(text).replace(tzinfo=None)
                          if ("T" in text or " " in text) else date.fromisoformat(text))
            except ValueError:
                continue
            found[thread.needs_date[int(key)]] = answer
        return found

    def conversation_directions(raw) -> dict:
        return {int(k): v for k, v in (raw.items() if isinstance(raw, dict) else ())
                if isinstance(k, str) and k.isdigit() and v in ("in", "out")}

    def conversation_everyone() -> list[tuple[str, str]]:
        people = [(f"{company.slug}/{contact.slug}", f"{contact.name} ({company.name})")
                  for company in store.companies.values() for contact in company.contacts.values()]
        return sorted(people, key=lambda p: (p[1].casefold(), p[0]))

    def conversation_view(data: dict) -> dict:
        """Everything the review fragment shows for this request. Writes nothing."""
        view: dict = {"error": "", "thread": None, "chosen": "", "how": "", "candidates": [],
                      "contacts": [], "plan": None, "problem": "", "questions": [],
                      "review_rows": [], "selected": 0, "first": None, "last": None,
                      "stage_change": "", "outreach_sent": [], "company_name": "",
                      "create_url": ""}
        now = store.now()
        try:
            thread = conversation.parse(data.get("payload"), now)
        except conversation.ConversationError as exc:
            view["error"] = str(exc)
            return view
        view["thread"] = thread
        everyone = conversation_everyone()
        view["contacts"] = everyone
        who = {value: label for value, label in everyone}
        # The new-contact form opens with what the thread knows. The header links the
        # member id (/in/ACoAAA...), which is no address to keep; a vanity one is.
        vanity = next((u for u in thread.profile_urls
                       if not u[len(conversation.PROFILE_PREFIX):].startswith("ACo")), "")
        values = capture.Capture(url=vanity, kind="person", name=thread.name,
                                 person=scrape.PersonFacts(name=thread.name)).contact_values
        view["create_url"] = "/contacts/new?" + urlencode(
            {k: v for k, v in values.items() if k in ("name", "linkedin") and v})
        picked = conversation_contact(data.get("contact"))
        if picked is not None:
            view["how"] = "chosen"
            chosen = picked
        else:
            found = conversation.match(store, thread)
            if found.candidates:
                view["candidates"] = [(f"{c}/{k}", who[f"{c}/{k}"]) for c, k in found.candidates
                                      if f"{c}/{k}" in who]
                return view
            if found.kind == "none":
                return view
            view["how"], chosen = found.kind, (found.company, found.contact)
        view["chosen"] = f"{chosen[0]}/{chosen[1]}"
        try:
            made = conversation.plan(
                store, chosen[0], chosen[1], thread, now,
                dates=conversation_answers(thread, data.get("dates")),
                directions=conversation_directions(data.get("directions")),
                owner_name=str(config.get("owner_name") or ""))
        except (conversation.ConversationError, ValidationError) as exc:
            view["problem"], view["chosen"], view["how"] = conversation_problem(exc), "", ""
            return view
        view["plan"] = made
        view["company_name"] = store.get(made.company).name
        view["stage_change"] = made.stage_change.replace(" -> ", _(" to "))
        view["outreach_sent"] = made.outreach_sent
        ticks = data.get("ticks") if isinstance(data.get("ticks"), dict) else {}
        by_index = {r.index: r for r in made.rows}
        selected = set(made.default_selection)
        for key, on in ticks.items():
            row = by_index.get(int(key)) if isinstance(key, str) and key.isdigit() else None
            if row is not None and row.status in ("new", "maybe") and isinstance(on, bool):
                (selected.add if on else selected.discard)(row.index)
        for question_index, heading in enumerate(thread.needs_date):
            first = next(m for m in thread.messages if m.when is None and m.heading == heading)
            answer = conversation_answers(thread, data.get("dates")).get(heading)
            if isinstance(answer, datetime):
                shown = f"{answer:%Y-%m-%dT%H:%M}"
            else:
                shown = answer.isoformat() if answer else ""
            view["questions"].append({"index": question_index, "heading": heading,
                                      "moment": first.clock is None, "value": shown})
        labels = {"logged": _("already logged"),
                  "maybe": _("may already be logged (same words, same direction, within a day)"),
                  "ask": _("who sent this? Pick a direction"), "undated": _("needs a date")}
        today_limit = now + conversation.FUTURE_GRACE
        for row in made.rows:
            message = row.message
            warning = ""
            if row.suspect:
                if message.date_conflict:
                    warning = _("check the date: the page's own time says another day")
                elif message.when and message.when > today_limit:
                    warning = _("check the date: this is in the future")
                else:
                    warning = _("check the date: this looks far too old")
            text = message.text.strip()
            view["review_rows"].append({
                "row": row, "label": labels.get(row.status, ""), "warning": warning,
                "tickable": row.status in ("new", "maybe"),
                "checked": row.index in selected,
                "long": "\n" in text or len(text) > 90})
        view["selected"] = sum(1 for r in view["review_rows"] if r["checked"])
        dated = [r.message.when for r in made.rows if r.message.when]
        if dated:
            view["first"], view["last"] = min(dated), max(dated)
        return view

    @app.get("/extension/conversation", response_class=HTMLResponse)
    def extension_conversation(request: Request):
        """The page the conversation bookmark opens: a shell. It reads and writes
        nothing and carries no conversation text; the script in it asks the
        LinkedIn tab that opened it for the conversation."""
        return render(request, "conversation_import.html", {})

    @app.post("/extension/conversation/preview", response_class=HTMLResponse)
    async def extension_conversation_preview(request: Request):
        """What importing this conversation would do, as a fragment. Writes nothing."""
        view = conversation_view(await conversation_body(request))
        return HTMLResponse(templates.get_template("conversation_review.html").render(
            {**view, "fmt_datetime": dateformat.fmt_dt, "preview": followups.first_line}))

    @app.post("/extension/conversation")
    async def extension_conversation_import(request: Request):
        """Log the ticked messages, one commit, and go to the contact."""
        data = await conversation_body(request)
        check_csrf(str(data.get("csrf_token") or ""))
        picked = conversation_contact(data.get("contact"))
        if picked is None:
            raise HTTPException(status_code=400,
                                detail=_("choose who this conversation is with"))
        ticked = data.get("ticked")
        if not isinstance(ticked, list) or any(
                type(n) is not int or n < 0 for n in ticked):
            raise HTTPException(status_code=400,
                                detail=_("the ticked messages are not a list of numbers"))
        try:
            thread = conversation.parse(data.get("payload"), store.now())
            made = conversation.plan(
                store, picked[0], picked[1], thread, store.now(),
                dates=conversation_answers(thread, data.get("dates")),
                directions=conversation_directions(data.get("directions")),
                owner_name=str(config.get("owner_name") or ""))
            result = conversation.apply(store, made, ticked)
        except (conversation.ConversationError, ValidationError) as exc:
            raise HTTPException(status_code=400, detail=conversation_problem(exc))
        logged = sum(1 for r in made.rows if r.status == "logged")
        message = ngettext("%(count)s message imported", "%(count)s messages imported",
                           len(result.ids)) % {"count": len(result.ids)}
        if logged:
            message += _(", %(count)s already logged") % {"count": logged}
        from . import assist  # after-contact suggestions: "" and no AI call when off
        after = assist.after_logged(store, config, [(picked[0], i) for i in result.ids],
                                    jobs=app.state.jobs, enricher=app.state.enricher)
        message += f"; {after}" if after else ""
        return flashed(f"/companies/{picked[0]}/contacts/{picked[1]}", message)

    @app.get("/companies/new", response_class=HTMLResponse)
    def company_new(request: Request):
        values = {
            "name": "", "website": "", "linkedin": "", "country": "", "source": "other",
            "stage": store.stages.entry, "lost_reason": "", "requalify_on": "",
            "value_eur_month": "",
            "product_oneliner": "",
            "next_step": "", "next_step_due": "", "next_step_status": "open",
            "next_step_type": "", "tags": "", "notes": "",
        }
        return render(request, "company_new.html",
                      {"values": with_custom(values, None, "company")})

    @app.post("/companies")
    async def company_create(
        request: Request,
        name: str = Form(""),
        website: str = Form(""),
        linkedin: str = Form(""),
        country: str = Form(""),
        source: str = Form("other"),
        stage: str = Form(""),
        lost_reason: str = Form(""),
        requalify_on: str = Form(""),
        value_eur_month: str = Form(""),
        product_oneliner: str = Form(""),
        next_step: str = Form(""),
        next_step_due: str = Form(""),
        next_step_status: str = Form("open"),
        tags: str = Form(""),
        notes: str = Form(""),
    ):
        values = {
            "name": name, "website": website, "linkedin": linkedin,
            "country": country, "source": source, "stage": stage,
            "lost_reason": lost_reason, "requalify_on": requalify_on,
            "value_eur_month": value_eur_month, "product_oneliner": product_oneliner,
            "next_step": next_step,
            "next_step_due": next_step_due, "next_step_status": next_step_status,
            "tags": tags, "notes": notes,
        }
        form = await request.form()
        if "next_step_type" in form:   # absent when no types are set up: keep the stored one
            values["next_step_type"] = str(form["next_step_type"])
        extra, shown, custom_errors = await custom_submitted(request, "company")
        if custom_errors:
            return render(request, "company_new.html",
                          {"values": {**values, **shown}, "errors": custom_errors},
                          status_code=400)
        try:
            company = store.create_company(custom=extra, **values)
        except ValidationError as exc:
            return render(request, "company_new.html",
                          {"values": {**values, **shown}, "errors": exc.errors},
                          status_code=400)
        return flashed(f"/companies/{company.slug}", _("Company created"))

    def company_notes_context(company: Company, request: Request | None = None) -> dict:
        """The files and note counts company.html shows, for every way it is rendered."""
        return {"files": attachments_mod.files_of(company.interactions),
                "folder": folder_context(company, request),
                "note_counts": {cs: len(notes.contact_notes(company, cs))
                                for cs in company.contacts}}

    def company_context(request: Request, company: Company, **extra) -> dict:
        """Everything company.html needs, for every way it is rendered: the page
        itself, and the edit form sent back (a stale version, or errors), which
        passes its own `values` and `errors` in `extra`."""
        q = request.query_params
        move_anyway = q.get("move_anyway", "")
        built = feed_mod.build(company)
        today = store.today()
        owed = []
        for cslug, person in company.contacts.items():
            row = followups.for_contact(company, cslug, today, **followup_days)
            if row is not None and row.kind == followups.REPLY:
                owed.append((person, row))
        return {
            "company": company,
            **company_notes_context(company, request),
            "values": with_custom(company_values(company), company, "company"),
            "interaction": interaction_values(company, channel=q.get("channel", "")),
            "feed": built,
            "show": feed_mod.shown(q.get("show", ""), built),
            # A reply you owe, per person: worked out, never stored (followups.py).
            "owed": owed,
            "compose": q.get("compose") == "log" or bool(q.get("channel")),
            "editing": bool(q.get("edit")),
            "focus": q.get("focus", ""),
            "focus_stage": q.get("stage", ""),
            # A board move the stage rules refused: offers "Move anyway".
            "move_anyway": move_anyway if move_anyway in store.stages else "",
            "others": sorted((c for c in store.companies.values() if c.slug != company.slug),
                             key=lambda c: c.name.lower()),
            **extra,
        }

    @app.get("/companies/{slug}", response_class=HTMLResponse)
    def company_page(request: Request, slug: str):
        company = need_company(slug, refresh=True)
        return render(request, "company.html", company_context(request, company))

    @app.post("/companies/{slug}")
    async def company_update(
        request: Request,
        slug: str,
        name: str = Form(""),
        website: str = Form(""),
        linkedin: str = Form(""),
        country: str = Form(""),
        source: str = Form("other"),
        stage: str = Form(""),
        lost_reason: str = Form(""),
        requalify_on: str = Form(""),
        value_eur_month: str = Form(""),
        product_oneliner: str = Form(""),
        next_step: str = Form(""),
        next_step_due: str = Form(""),
        next_step_status: str = Form("open"),
        tags: str = Form(""),
        version: str = Form(""),
    ):
        company = need_company(slug)
        values = {
            "name": name, "website": website, "linkedin": linkedin,
            "country": country, "source": source, "stage": stage,
            "lost_reason": lost_reason, "requalify_on": requalify_on,
            "value_eur_month": value_eur_month, "product_oneliner": product_oneliner,
            "next_step": next_step,
            "next_step_due": next_step_due, "next_step_status": next_step_status,
            "tags": tags,
        }
        # No `notes`: company text is dated notes now, and update_company(notes=)
        # would add one on every save.
        form = await request.form()
        if "next_step_type" in form:   # absent when no types are set up: keep the stored one
            values["next_step_type"] = str(form["next_step_type"])
        values = submitted_only(values, form)  # a hidden field keeps its value
        extra, shown, custom_errors = await custom_submitted(request, "company")
        if version and version != record_version(root, slug):
            current = need_company(slug, refresh=True)
            return render(request, "company.html", company_context(
                request, current,
                values={**with_custom(company_values(current), current, "company"),
                        **values, **shown},
                flash=stale_form_text(_("company"),
                                      changed_fields(values, company_values(current))),
                editing=True,
            ), status_code=409)
        try:
            if custom_errors:
                raise ValidationError(custom_errors)
            store.take_notices()    # only this save's warning is shown
            store.update_company(slug, custom=extra, force=bool(form.get("force")), **values)
        except ValidationError as exc:
            return render(request, "company.html", company_context(
                request, company,
                values={**with_custom(company_values(company), company, "company"),
                        **values, **shown},
                errors=exc.errors,
                focus="lost_reason" if "lost_reason" in exc.errors else "",
                focus_stage=values.get("stage", ""),
            ), status_code=400)
        return flashed(f"/companies/{slug}", "; ".join([_("Saved"), *store.take_notices()]))

    @app.post("/companies/{slug}/next-step")
    def company_next_step_status(request: Request, slug: str,
                                 status: str = Form("open"), back: str = Form("")):
        """Mark the to-do kept in the next_step fields done, or reopen it."""
        need_company(slug)
        try:
            store.update_company(slug, next_step_status=status)
        except ValidationError as exc:
            return flashed(f"/companies/{slug}", "; ".join(exc.errors.values()))
        back = safe_back(back, urlparse(request.headers.get("referer", "")).path
                         or f"/companies/{slug}")
        word = _("Task done") if status == TaskStatus.DONE.value else _("Task reopened")
        return flashed(back, word, "tasks" if back.startswith("/companies/") else "")

    @app.post("/companies/{slug}/next-step/delete")
    def company_next_step_delete(request: Request, slug: str, back: str = Form("")):
        """Delete the to-do kept in the next_step fields (the Delete button)."""
        need_company(slug)
        back = safe_back(back, f"/companies/{slug}")
        store.update_company(slug, next_step="", next_step_due="",
                             message=f"task: {slug} next step deleted")
        return flashed(back, _("Task deleted"),
                       "tasks" if back.startswith("/companies/") else "")

    @app.post("/companies/{slug}/task")
    def company_task(request: Request, slug: str, next_step: str = Form(""),
                     next_step_due: str = Form("")):
        """The old "Save next step" form, kept for open tabs. It used to
        overwrite the next step; now it adds a task, and the next step is
        whichever task is due first."""
        need_company(slug)
        back = urlparse(request.headers.get("referer", "")).path or f"/companies/{slug}"
        try:
            store.add_task(slug, next_step, due=next_step_due)
        except ValidationError as exc:
            return flashed(back, "; ".join(exc.errors.values()), "tasks")
        return flashed(back, _("Task added"), "tasks")

    @app.post("/companies/{slug}/tasks")
    def task_add(request: Request, slug: str, text: str = Form(""),
                 due: str = Form(""), contact: str = Form(""), back: str = Form(""),
                 type: str = Form("")):
        back = _task_back(request, slug, contact, back)
        try:
            store.add_task(slug, text, due=due, contact=contact, type=type)
        except ValidationError as exc:
            return flashed(back, "; ".join(exc.errors.values()), "tasks")
        return flashed(back, _("Task added"), "tasks")

    @app.post("/companies/{slug}/todo-type")
    def todo_type(request: Request, slug: str, index: str = Form(""), contact: str = Form(""),
                  text: str = Form(""), type: str = Form(""), back: str = Form("")):
        """Retype one to-do from its row; an empty `index` is the next-step fields."""
        need_company(slug)
        back = _task_back(request, slug, contact, back)
        try:
            store.set_todo_type(slug, int(index) if index.strip() else None, type,
                                contact=contact, text=text)
        except ValidationError as exc:
            return flashed(back, "; ".join(exc.errors.values()), "tasks")
        except ValueError:
            return flashed(back, _("that task is no longer there; reload the page"), "tasks")
        return flashed(back, _("Type saved"), "tasks")

    @app.post("/companies/{slug}/todo-edit")
    def todo_edit(request: Request, slug: str, index: str = Form(""), contact: str = Form(""),
                  text: str = Form(""), new_text: str = Form(""), due: str = Form(""),
                  back: str = Form("")):
        """Change the text and due date of one to-do from its row; an empty
        `index` is the next-step fields."""
        need_company(slug)
        back = _task_back(request, slug, contact, back)
        try:
            store.edit_todo(slug, int(index) if index.strip() else None, new_text,
                            due=due, contact=contact, text=text)
        except ValidationError as exc:
            return flashed(back, "; ".join(exc.errors.values()), "tasks")
        except ValueError:
            return flashed(back, _("that task is no longer there; reload the page"), "tasks")
        return flashed(back, _("Task saved"), "tasks")

    @app.post("/companies/{slug}/tasks/{index}/done")
    def task_done(request: Request, slug: str, index: int, done: str = Form(""),
                  contact: str = Form(""), text: str = Form(""), back: str = Form("")):
        back = _task_back(request, slug, contact, back)
        try:
            store.set_task_done(slug, index, bool(done), contact=contact, text=text)
        except ValidationError as exc:
            return flashed(back, "; ".join(exc.errors.values()), "tasks")
        return flashed(back, _("Task done") if done else _("Task reopened"), "tasks")

    @app.post("/companies/{slug}/tasks/{index}/delete")
    def task_delete(request: Request, slug: str, index: int, contact: str = Form(""),
                    text: str = Form(""), back: str = Form("")):
        back = _task_back(request, slug, contact, back)
        try:
            store.delete_task(slug, index, contact=contact, text=text)
        except ValidationError as exc:
            return flashed(back, "; ".join(exc.errors.values()), "tasks")
        return flashed(back, _("Task deleted"), "tasks")

    @app.post("/companies/{slug}/disqualify")
    def company_disqualify(request: Request, slug: str, stage: str = Form(""),
                           reason: str = Form(""), requalify_on: str = Form(""),
                           skip_drafts: str = Form(""), asked_drafts: str = Form("")):
        """Move a company into a closed or parked stage (disqualify, temp
        disqualify until a date, ...), or requalify it into the entry stage. Its
        open outreach drafts are skipped with it, unless the form asked about them
        (`asked_drafts`) and `skip_drafts` was left unticked."""
        need_company(slug)
        stages = store.stages
        if not (stages.role_of(stage) in ("closed", "parked") or stage == stages.entry):
            return flashed(f"/companies/{slug}",
                           _("unknown stage %(stage)s") % {"stage": repr(stage)})
        store.take_notices()
        try:
            store.update_company(slug, stage=stage, lost_reason=reason,
                                 requalify_on=requalify_on,
                                 keep_drafts=bool(asked_drafts) and not skip_drafts)
        except ValidationError as exc:
            return flashed(f"/companies/{slug}", "; ".join(exc.errors.values()))
        word = _("Requalified") if stage == stages.entry else stage.replace("-", " ").capitalize()
        if stages.is_parked(stage) and requalify_on:
            word = _("%(stage)s until %(date)s") % {"stage": word, "date": requalify_on}
        return flashed(f"/companies/{slug}", "; ".join([word, *store.take_notices()]))

    @app.get("/companies/{slug}/merge", response_class=HTMLResponse)
    def company_merge_form(request: Request, slug: str, drop: str = ""):
        keep = need_company(slug, refresh=True)
        other = store.get(drop) if drop else None
        if drop and other is None:  # the picker also takes a company name
            try:
                other = store.get(bcc.resolve_company(store, drop))
                drop = other.slug
            except ValidationError:
                other = None
        if drop and (other is None or drop == slug):
            return flashed(f"/companies/{slug}",
                           _("cannot merge %(drop)s into %(keep)s")
                           % {"drop": repr(drop), "keep": slug})
        if other is None:
            return flashed(f"/companies/{slug}", _("Pick a company to merge in first"))
        return render(request, "merge.html", {
            "title": _("Merge %(other)s into %(keep)s")
                     % {"other": other.name, "keep": keep.name},
            "action": f"/companies/{slug}/merge",
            "keep_label": _("%(name)s (%(slug)s, kept)")
                          % {"name": keep.name, "slug": keep.slug},
            "drop_label": _("%(name)s (%(slug)s, removed)")
                          % {"name": other.name, "slug": other.slug},
            "rows": merge_rows(keep, other, COMPANY_MERGE_FIELDS,
                               defs=custom_defs("company"), legacy=("notes",)),
            "drop": drop,
            "back": f"/companies/{slug}",
            "note": _("%(contacts)s contacts and %(interactions)s interactions of "
                      "%(other)s move to %(keep)s; the folder companies/%(folder)s "
                      "is deleted (history stays in git).") % {
                          "contacts": len(other.contacts),
                          "interactions": len(other.interactions),
                          "other": other.name, "keep": keep.name, "folder": other.slug},
        })

    @app.post("/companies/{slug}/merge")
    async def company_merge(request: Request, slug: str):
        need_company(slug)
        form = await request.form()
        drop = form.get("drop", "")
        choices = {k[7:]: v for k, v in form.items() if k.startswith("choice_")}
        try:
            store.merge_companies(slug, drop, choices)
        except ValidationError as exc:
            return flashed(f"/companies/{slug}", "; ".join(exc.errors.values()))
        return flashed(f"/companies/{slug}",
                       _("Merged %(drop)s into %(keep)s") % {"drop": drop, "keep": slug})

    @app.get("/companies/{slug}/contacts/{cslug}/merge", response_class=HTMLResponse)
    def contact_merge_form(request: Request, slug: str, cslug: str, drop: str = ""):
        company = need_company(slug, refresh=True)
        keep = company.contacts.get(cslug)
        if keep is None:
            raise HTTPException(
                status_code=404,
                detail=_("unknown contact %(contact)s") % {"contact": repr(cslug)})
        back = f"/companies/{slug}/contacts/{cslug}"
        other = company.contacts.get(drop) if drop else None
        if drop and other is None:  # the picker also takes a contact name
            other = next((c for c in company.contacts.values()
                          if c.name.lower() == drop.strip().lower()), None)
            drop = other.slug if other else drop
        if other is None or drop == cslug:
            return flashed(back, _("Pick another contact of this company to merge in"))
        return render(request, "merge.html", {
            "title": _("Merge %(other)s into %(keep)s")
                     % {"other": other.name, "keep": keep.name},
            "action": f"{back}/merge",
            "keep_label": _("%(name)s (%(slug)s, kept)")
                          % {"name": keep.name, "slug": keep.slug},
            "drop_label": _("%(name)s (%(slug)s, removed)")
                          % {"name": other.name, "slug": other.slug},
            "rows": merge_rows(keep, other, CONTACT_MERGE_FIELDS,
                               defs=custom_defs("contact")),
            "drop": drop,
            "back": back,
            "note": _("Interactions logged for %(other)s are re-pointed to %(keep)s.")
                    % {"other": other.name, "keep": keep.name},
        })

    @app.post("/companies/{slug}/contacts/{cslug}/merge")
    async def contact_merge(request: Request, slug: str, cslug: str):
        need_company(slug)
        back = f"/companies/{slug}/contacts/{cslug}"
        form = await request.form()
        drop = form.get("drop", "")
        choices = {k[7:]: v for k, v in form.items() if k.startswith("choice_")}
        try:
            store.merge_contacts(slug, cslug, drop, choices)
        except ValidationError as exc:
            return flashed(back, "; ".join(exc.errors.values()))
        return flashed(back,
                       _("Merged %(drop)s into %(keep)s") % {"drop": drop, "keep": cslug})

    @app.post("/companies/{slug}/stage")
    def company_stage(request: Request, slug: str, stage: str = Form(""),
                      back: str = Form(""), force: str = Form("")):
        company = need_company(slug)
        if store.stages.requires_reason(stage) and company.stage != stage:
            # A lost stage needs a reason: send the user to the form instead.
            # The first lost stage is what the form selects, so only another
            # one has to be named.
            first = store.stages.with_role("lost")[0]
            pick = "" if stage == first else "&" + urlencode({"stage": stage})
            return goto(f"/companies/{slug}?focus=lost_reason{pick}")
        store.take_notices()    # only this move's warning is shown
        try:
            store.update_company(slug, stage=stage, force=bool(force))
        except ValidationError as exc:
            message = "; ".join(exc.errors.values())
            if "is not allowed (" in message:    # the stage rules: offer "Move anyway"
                return flashed(f"/companies/{slug}?" + urlencode({"move_anyway": stage}),
                               message)
            return flashed(f"/companies/{slug}", message)
        # Back to the board it was moved on, filters kept: "/" is Home now.
        notices = store.take_notices()
        if notices:
            return flashed(safe_back(back, "/pipeline"), "; ".join(notices))
        return goto(safe_back(back, "/pipeline"))

    # --------------------------------------------------------------- contacts

    GLOBAL_CONTACT_BLANK = {"name": "", "email": "", "title": "", "linkedin": "",
                            "company": "", "website": "", "company_linkedin": ""}

    def _global_contact_page(request: Request, values: dict, errors=None,
                             duplicates=None, status_code: int = 200, capture=None):
        return render(request, "contact_new.html", {
            "company": None, "values": values, "errors": errors or {},
            "duplicates": duplicates or [], "companies": store.all(),
            "capture": capture,
        }, status_code=status_code)

    @app.get("/contacts/new", response_class=HTMLResponse)
    def global_contact_new(request: Request):
        # A link may open the form with some of it filled in (the conversation
        # review's "Create contact"). It only fills the form; nothing is written.
        values = {key: request.query_params.get(key, "")[:300] for key in GLOBAL_CONTACT_BLANK}
        return _global_contact_page(request, values)

    @app.post("/contacts")
    def global_contact_create(
        request: Request,
        name: str = Form(""),
        email: str = Form(""),
        title: str = Form(""),
        linkedin: str = Form(""),
        company: str = Form(""),
        website: str = Form(""),
        company_linkedin: str = Form(""),
        force: str = Form(""),
    ):
        """New contact anywhere: the company is found by name or slug, else by
        the email's domain, else created (default stage). Possible duplicates
        stop the write once; "Create anyway" (force=1) goes through.

        `company_linkedin` comes from a captured profile and only ever goes on
        a company created here, cleaned by scrape.company_page_url: it never
        rewrites a company you already have."""
        values = {"name": name, "email": email, "title": title, "linkedin": linkedin,
                  "company": company, "website": website,
                  "company_linkedin": company_linkedin}
        errors = {}
        if not name.strip():
            errors["name"] = _("name is required")
        if not company.strip():
            errors["company"] = _("company is required")
        if errors:
            return _global_contact_page(request, values, errors, status_code=400)
        slug, how = resolve_contact_company(store, company, email)
        new_site = website_for_new_company(website, email) if not slug else ""
        duplicates = duplicate_links(store, name, email, slug, company, new_site)
        if duplicates and not force:
            return _global_contact_page(request, values, duplicates=duplicates)
        first_name, last_name = split_name(name)
        try:
            with store.batch("") as ctx:
                if not slug:
                    slug = store.create_company(
                        company, website=new_site,
                        linkedin=scrape.company_page_url(company_linkedin)).slug
                contact = store.create_contact(slug, first_name, last_name, title=title,
                                               linkedin=linkedin, email=email)
                ctx["message"] = f"contact: {slug}/{contact.slug} created" + (
                    f" with company {slug}" if how == "new" else "")
        except ValidationError as exc:
            return _global_contact_page(request, values, exc.errors, status_code=400)
        note = {"name": "", "domain": _(" (company matched by email domain)"),
                "new": _(" with company %(name)s") % {"name": store.get(slug).name}}[how]
        return flashed(f"/companies/{slug}/contacts/{contact.slug}",
                       _("Contact created") + note)

    @app.get("/companies/{slug}/contacts/new", response_class=HTMLResponse)
    def contact_new(request: Request, slug: str):
        company = need_company(slug)
        values = {"first_name": "", "last_name": "", "title": "", "linkedin": "",
                  "email": "", "phone": "", "role": "", "language": ""}
        return render(request, "contact_new.html",
                      {"company": company, "values": values})

    @app.post("/companies/{slug}/contacts")
    async def contact_create(
        request: Request,
        slug: str,
        first_name: str = Form(""),
        last_name: str = Form(""),
        title: str = Form(""),
        linkedin: str = Form(""),
        email: str = Form(""),
        phone: str = Form(""),
        role: str = Form(""),
        language: str = Form(""),
        force: str = Form(""),
    ):
        company = need_company(slug)
        values = {"first_name": first_name, "last_name": last_name, "title": title,
                  "linkedin": linkedin, "email": email, "phone": phone, "role": role,
                  "language": language}
        extra, shown, custom_errors = await custom_submitted(request, "contact")
        values.update(shown)
        duplicates = duplicate_links(store, f"{first_name} {last_name}", email, slug)
        if duplicates and not force:
            return render(request, "contact_new.html",
                          {"company": company, "values": values, "duplicates": duplicates})
        try:
            if custom_errors:
                raise ValidationError(custom_errors)
            contact = store.create_contact(slug, custom=extra,
                                           **{k: v for k, v in values.items()
                                              if not k.startswith("custom_")})
        except ValidationError as exc:
            return render(request, "contact_new.html",
                          {"company": company, "values": values,
                           "errors": exc.errors}, status_code=400)
        return flashed(f"/companies/{slug}/contacts/{contact.slug}",
                       _("Contact created"))

    def contact_summary(company: Company, contact, interactions: list, today) -> dict:
        """The three facts on top of a contact page: last touch, who is waiting
        on whom (the radar's own rule, so Home and this page agree), and the
        history in numbers. Notes are not touches. The open tasks are in
        Upcoming, just below."""
        touches = sorted((i for i in interactions if i.date and i.is_touch),
                         key=lambda i: i.date)
        last = touches[-1] if touches else None
        return {
            "last": last,
            "last_days": (today - last.date.date()).days if last else None,
            "waiting": followups.for_contact(
                company, contact.slug, today, **followup_days,
                enrolled=bool(seq_enrolments.open_for(store.root, company.slug, contact.slug))),
            "count": len(touches),
            "count_in": sum(i.direction == Direction.IN.value for i in touches),
            "count_out": sum(i.direction == Direction.OUT.value for i in touches),
            "first": touches[0] if touches else None,
            "has_outbound": any(i.direction == Direction.OUT.value for i in touches),
        }

    def outreach_hint() -> str:
        """Why Generate outreach cannot run, for the button's tooltip: "" when it can.
        A hint never breaks the page."""
        try:
            return outreach_ai_problem()
        except Exception:
            return ""

    def phone_card(company: Company, contact) -> dict:
        """Save to phone: the contact's QR code, or why there is none."""
        try:
            svg = vcard.qr_svg(vcard.card(contact, company))
        except vcard.CardError as exc:
            return {"svg": "", "problem": str(exc)}
        # Paths only, drawn by segno: none of the contact's text is in the markup.
        return {"svg": Markup(svg), "problem": ""}

    def call_menu(company: Company, contact, call_open: bool = False) -> dict:
        """The Call menu: calling.menu for the contact's and the company's phone
        (a company custom field with the key `phone`), with where "Log this
        call" goes. A QR code is paths drawn by segno, so it is safe as Markup."""
        company_phone = company.extra.get("phone")
        found = calling.menu(contact.phone, "" if company_phone is None else str(company_phone),
                             config, qr=lambda text: Markup(vcard.qr_svg(text)))
        if "quick-add" in layout.load(root).sections("contact"):
            base, anchor = "?channel=call", "#quick-add"
        else:
            base = (f"/companies/{company.slug}/interactions/new?contact="
                    f"{quote(contact.slug, safe='')}&channel=call")
            anchor = ""
        for row in found["contact"] + found["company"]:
            row["log"] = f"{base}&subject={quote(row['subject'], safe='')}{anchor}"
        found.update(open=call_open, log_base=base + anchor,
                     next=f"/companies/{company.slug}/contacts/{contact.slug}",
                     details=calling.parse_numbers(contact.phone))
        return found

    def contact_context(request: Request, company: Company, contact, values=None,
                        channel: str = "", editing: bool = False, subject: str = "",
                        call_open: bool = False, **extra) -> dict:
        """Everything contact.html needs. A form sent back (errors, a stale
        version) passes its `values` and opens the Edit box. The feed is the
        person's own (with the notes about the whole company), or with
        ?scope=all everyone's; Upcoming is always only theirs."""
        q = request.query_params
        interactions = [i for i in company.interactions if i.contact == contact.slug]
        scope = q.get("scope", "") if q.get("scope", "") in feed_mod.SCOPES else "own"
        built = feed_mod.build(company, contact.slug, scope)
        summary = contact_summary(company, contact, interactions, store.today())
        waiting = summary["waiting"]
        return {
            "company": company,
            "contact": contact,
            "values": values or with_custom(contact_values(contact), contact, "contact"),
            "interactions": interactions,
            "files": attachments_mod.files_of(interactions),
            "folder": folder_context(company, request),
            "interaction": interaction_values(company, contact=contact.slug, channel=channel,
                                              subject=subject),
            "summary": summary,
            "feed": built,
            "tasks_feed": built if scope == "own" else feed_mod.build(company, contact.slug),
            "show": feed_mod.shown(q.get("show", ""), built),
            "scope": scope,
            # A reply owed heads Upcoming; it is worked out, never stored.
            "owed": [(contact, waiting)] if waiting and waiting.kind == followups.REPLY else [],
            "compose": q.get("compose") == "log" or bool(channel),
            "editing": editing or values is not None,
            "outreach_open": next((i for i in outreach.items(root)
                                   if i.is_open and i.company == company.slug
                                   and i.contact == contact.slug), None),
            "outreach_problem": outreach_hint(),
            "phone_card": phone_card(company, contact),
            "call": call_menu(company, contact, call_open),
            **extra,
        }

    @app.get("/companies/{slug}/contacts/{cslug}", response_class=HTMLResponse)
    def contact_page(request: Request, slug: str, cslug: str):
        company = need_company(slug, refresh=True)
        contact = company.contacts.get(cslug)
        if contact is None:
            raise HTTPException(
                status_code=404,
                detail=_("unknown contact %(contact)s") % {"contact": repr(cslug)})
        # "Add note" links here with ?channel=note, so the log form needs no script.
        channel = request.query_params.get("channel", "")
        return render(request, "contact.html", contact_context(
            request, company, contact, channel=channel,
            subject=request.query_params.get("subject", ""),
            call_open=request.query_params.get("call") == "1",
            editing=bool(request.query_params.get("edit"))))

    @app.post("/companies/{slug}/contacts/{cslug}")
    async def contact_update(
        request: Request,
        slug: str,
        cslug: str,
        first_name: str = Form(""),
        last_name: str = Form(""),
        title: str = Form(""),
        linkedin: str = Form(""),
        email: str = Form(""),
        phone: str = Form(""),
        role: str = Form(""),
        language: str = Form(""),
        version: str = Form(""),
    ):
        company = need_company(slug)
        contact = company.contacts.get(cslug)
        if contact is None:
            raise HTTPException(
                status_code=404,
                detail=_("unknown contact %(contact)s") % {"contact": repr(cslug)})
        values = {"first_name": first_name, "last_name": last_name, "title": title,
                  "linkedin": linkedin, "email": email, "phone": phone, "role": role,
                  "language": language}
        values = submitted_only(values, await request.form())  # a hidden field keeps its value
        extra, shown, custom_errors = await custom_submitted(request, "contact")
        if version and version != record_version(root, slug, cslug):
            current = need_company(slug, refresh=True)
            person = current.contacts.get(cslug)
            if person is None:
                raise HTTPException(
                    status_code=404,
                    detail=_("unknown contact %(contact)s") % {"contact": repr(cslug)})
            return render(request, "contact.html", contact_context(
                request, current, person,
                values={**with_custom(contact_values(person), person, "contact"),
                        **values, **shown},
                flash=stale_form_text(_("contact"),
                                      changed_fields(values, contact_values(person)))),
                status_code=409)
        try:
            if custom_errors:
                raise ValidationError(custom_errors)
            store.update_contact(slug, cslug, custom=extra, **values)
        except ValidationError as exc:
            return render(request, "contact.html", contact_context(
                request, company, contact,
                values={**with_custom(contact_values(contact), contact, "contact"),
                        **values, **shown},
                errors=exc.errors), status_code=400)
        return flashed(f"/companies/{slug}/contacts/{cslug}", _("Saved"))

    @app.post("/companies/{slug}/contacts/{cslug}/opt-out")
    async def contact_opt_out(slug: str, cslug: str, csrf_token: str = Form(""),
                              back: str = Form("")):
        """They asked not to be written to: the address on the suppression list, every
        open outreach item for them skipped. Nothing more is sent to it."""
        check_csrf(csrf_token)
        need_company(slug)
        back = safe_back(back, f"/companies/{slug}/contacts/{cslug}")
        try:
            text = await run_in_threadpool(sendqueue.opt_out, store, slug, cslug)
        except (outreach.OutreachError, suppress.SuppressError) as exc:
            text = _("Not done: %(reason)s") % {"reason": exc}
        return flashed(back, text)

    @app.post("/companies/{slug}/contacts/{cslug}/delete")
    def contact_delete(request: Request, slug: str, cslug: str):
        """Delete one contact (the browser asked for confirmation); its
        interactions stay on the company without a contact."""
        company = need_company(slug)
        contact = company.contacts.get(cslug)
        if contact is None:
            raise HTTPException(
                status_code=404,
                detail=_("unknown contact %(contact)s") % {"contact": repr(cslug)})
        kept = sum(1 for i in company.interactions if i.contact == cslug)
        store.delete_contact(slug, cslug)
        note = _("; %(count)s interaction(s) kept on %(company)s") % {
            "count": kept, "company": company.name} if kept else ""
        return flashed(f"/companies/{slug}",
                       _("Contact %(name)s deleted") % {"name": contact.name} + note)

    # ----------------------------------------------------------- interactions

    @app.get("/companies/{slug}/interactions/new", response_class=HTMLResponse)
    def interaction_new(request: Request, slug: str, contact: str = "",
                        channel: str = "", body: str = "", whole: str = "",
                        subject: str = ""):
        company = need_company(slug, refresh=True)
        # `whole=1` (the "note for the whole company" links) starts on no contact.
        who = "" if whole and channel == "note" else (contact or None)
        return render(request, "interaction_new.html", {
            "company": company,
            "interaction": interaction_values(company, contact=who,
                                              channel=channel, body=body, subject=subject),
        })

    @app.get("/companies/{slug}/attachments/{file}")
    def attachment_get(slug: str, file: str, download: int = 0):
        """A stored attachment, if something still refers to it. Only the harmless
        types open in the browser (attachments.INLINE_TYPES); everything else
        downloads, and none can run script on this origin."""
        company = need_company(slug, refresh=True)
        try:
            path = store.attachment_path(slug, file)
        except ValidationError:
            raise HTTPException(status_code=404, detail=_("no such file")) from None
        if file not in store.referenced_files(slug) or not path.is_file():
            raise HTTPException(status_code=404, detail=_("no such file"))
        name = next((a.name for i in company.interactions for a in i.attachments
                     if a.file == file), file[attachments_mod.HASH_LEN + 1:])
        return file_response(path, name, bool(download))

    # ---------------------------------------------------------- client folders
    # A folder per company on this computer (clientfiles.py), linked, never
    # copied or committed. Opening and revealing only answer this computer
    # itself; the GET serves the file to a phone instead.

    def folder_root() -> Path | None:
        found = clientfiles.root(config)
        return None if found is None or clientfiles.root_problem(found, root) else found

    def folder_context(company: Company, request: Request | None) -> dict | None:
        """What the Files section shows about the company's client folder; None
        when client folders are off (or the root is unusable: Settings says why)."""
        base = folder_root()
        if base is None:
            return None
        found = clientfiles.find_folder(base, company)
        listing = clientfiles.list_files(found) if found is not None else None
        return {"path": str(found or clientfiles.expected_folder(base, company)),
                "root": str(base), "root_exists": base.is_dir(),
                "exists": found is not None,
                "files": listing.files if listing else [],
                "total": listing.total if listing else 0,
                "truncated": bool(listing and listing.truncated),
                "local": is_loopback(request)}

    def company_folder(slug: str) -> tuple[Company, Path]:
        company = need_company(slug, refresh=True)
        found = clientfiles.find_folder(folder_root(), company)
        if found is None:
            raise HTTPException(status_code=404,
                                detail=_("no client folder for this company"))
        return company, found

    def folder_back(slug: str, back: str) -> str:
        return safe_back(back, f"/companies/{slug}")

    def need_local(request: Request) -> None:
        if not is_loopback(request):
            raise HTTPException(status_code=403, detail=_(
                "Files open on the computer Hermit runs on, so this only works there. "
                "From here, click the file's name to download it."))

    @app.post("/companies/{slug}/folder/open")
    def folder_open(request: Request, slug: str, path: str = Form(""), back: str = Form("")):
        """Open one file in its own app, as a double-click in Finder would. A
        folder, an app or a script is shown in Finder instead, never run."""
        need_local(request)
        _company, folder = company_folder(slug)
        try:
            target = clientfiles.resolve(folder, path)
        except ValueError:
            raise HTTPException(status_code=404, detail=_("no such file")) from None
        if target == folder:
            raise HTTPException(status_code=404, detail=_("no such file"))
        cmd = clientfiles.open_command(target, app.state.folder_platform)
        clientfiles.run(cmd, runner=app.state.folder_runner)
        verb = _("Shown in Finder") if "-R" in cmd or cmd[0] == "explorer" \
            or target.is_dir() else _("Opened")
        return flashed(folder_back(slug, back), f"{verb}: {target.name}", anchor="files")

    @app.post("/companies/{slug}/folder/reveal")
    def folder_reveal(request: Request, slug: str, path: str = Form(""),
                      back: str = Form("")):
        """Show the company's folder (or one file in it) in Finder."""
        need_local(request)
        _company, folder = company_folder(slug)
        try:
            target = clientfiles.resolve(folder, path)
        except ValueError:
            raise HTTPException(status_code=404, detail=_("no such file")) from None
        clientfiles.run(clientfiles.reveal_command(target, app.state.folder_platform),
                        runner=app.state.folder_runner)
        return flashed(folder_back(slug, back),
                       _("Shown in Finder: %(name)s") % {"name": target.name},
                       anchor="files")

    @app.post("/companies/{slug}/folder/create")
    def folder_create(request: Request, slug: str, back: str = Form("")):
        """Make the company's folder under the root. Nothing is committed: the
        folder is outside the data folder."""
        company = need_company(slug, refresh=True)
        back = folder_back(slug, back)
        base = clientfiles.root(config)
        problem = clientfiles.root_problem(base, root) if base is not None else _(
            "Client folders are off: set the folder in Settings > Your CRM first.")
        if problem:
            return flashed(back, problem, anchor="files")
        if not base.is_dir():
            return flashed(back, _("The client folders root %(root)s does not exist. "
                                   "Make it in Finder (or fix it in Settings), then try again.")
                           % {"root": base}, anchor="files")
        existed = clientfiles.find_folder(base, company) is not None
        try:
            made = clientfiles.create(base, company)
        except (OSError, ValueError) as exc:
            return flashed(back, _("The folder could not be made: %(reason)s") % {"reason": exc},
                           anchor="files")
        return flashed(back, (_("Folder already there: %(path)s") if existed
                              else _("Folder created: %(path)s")) % {"path": made},
                       anchor="files")

    @app.get("/companies/{slug}/folder/file")
    def folder_file(slug: str, path: str = "", download: int = 0):
        """One file from the client folder, for a device that cannot open it in
        an app (a phone): served like an attachment."""
        _company, folder = company_folder(slug)
        try:
            target = clientfiles.resolve(folder, path)
        except ValueError:
            raise HTTPException(status_code=404, detail=_("no such file")) from None
        if not target.is_file():
            raise HTTPException(status_code=404, detail=_("no such file"))
        return file_response(target, target.name, bool(download))

    @app.post("/companies/{slug}/interactions")
    async def interaction_create(
        request: Request,
        slug: str,
        channel: str = Form(""),
        direction: str = Form("out"),
        contact: str = Form(""),
        date: str = Form(""),
        subject: str = Form(""),
        outcome: str = Form(""),
        call_outcome: str = Form(""),
        call_type: str = Form(""),
        body: str = Form(""),
        back: str = Form(""),
    ):
        company = need_company(slug)
        if not is_outbound_call(channel, direction):
            # Hidden on the form, but a <select> still submits what it had.
            call_outcome = call_type = ""
        values = {"channel": channel, "direction": direction, "contact": contact,
                  "date": date, "subject": subject, "outcome": outcome,
                  "call_outcome": call_outcome, "call_type": call_type, "body": body}
        extra, shown, custom_errors = await custom_submitted(request, "interaction")
        try:
            errors = dict(custom_errors)
            if not contact.strip() and channel != Channel.NOTE.value:
                errors["contact"] = _("pick a contact: only a note can be about the "
                                      "whole company")
            if errors:
                raise ValidationError(errors)
            incoming = await read_uploads(request, store.attachment_limit())
            created = store.create_interaction(slug, custom=extra, attachments=incoming,
                                               **values)
        except ValidationError as exc:
            values.update(shown)
            return render(request, "interaction_new.html", {
                "company": company,
                "interaction": values,
                "errors": exc.errors,
            }, status_code=400)
        # Back to the page it was logged on (the company page says so); else the
        # person's page, or the company's for a note about the whole company.
        back = safe_back(back, f"/companies/{slug}/contacts/{created.contact}"
                         if created.contact else f"/companies/{slug}")
        done = _("Note added") if created.is_note else _("Interaction logged")
        n = len(created.attachments)
        if n:
            done += ngettext(" with %(count)s file", " with %(count)s files", n) % {"count": n}
        from . import assist  # after-contact suggestions: "" and no AI call when off
        after = assist.after_logged(store, config, [(slug, created.id)],
                                    jobs=app.state.jobs, enricher=app.state.enricher)
        return flashed(back, done + (f"; {after}" if after else ""), anchor=f"i-{created.id}")

    @app.get("/companies/{slug}/interactions/{id}/edit", response_class=HTMLResponse)
    def interaction_edit(request: Request, slug: str, id: str):
        company = need_company(slug, refresh=True)
        it = next((i for i in company.interactions if i.id == id), None)
        if it is None:
            raise HTTPException(status_code=404,
                                detail=_("unknown interaction %(id)s") % {"id": repr(id)})
        values = {
            "channel": it.channel, "direction": it.direction, "contact": it.contact,
            "date": fmt_datetime(it.date), "subject": it.subject,
            "outcome": it.outcome, "call_outcome": it.call_outcome,
            "call_type": it.call_type, "body": it.body,
        }
        return render(request, "interaction_edit.html",
                      {"company": company, "id": id, "interaction": values,
                       "attachments": it.attachments})

    @app.post("/companies/{slug}/interactions/{id}/edit")
    async def interaction_save(
        request: Request,
        slug: str,
        id: str,
        channel: str = Form(""),
        direction: str = Form("out"),
        contact: str = Form(""),
        date: str = Form(""),
        subject: str = Form(""),
        outcome: str = Form(""),
        call_outcome: str = Form(""),
        call_type: str = Form(""),
        body: str = Form(""),
    ):
        company = need_company(slug)
        current = next((i for i in company.interactions if i.id == id), None)
        if current is None:
            raise HTTPException(status_code=404,
                                detail=_("unknown interaction %(id)s") % {"id": repr(id)})
        if not is_outbound_call(channel, direction):
            # Hidden on the form, but a <select> still submits what it had.
            call_outcome = call_type = ""
        values = {"channel": channel, "direction": direction, "contact": contact,
                  "date": date, "subject": subject, "outcome": outcome,
                  "call_outcome": call_outcome, "call_type": call_type, "body": body}
        extra, shown, custom_errors = await custom_submitted(request, "interaction")
        try:
            if custom_errors:
                raise ValidationError(custom_errors)
            incoming = await read_uploads(request, store.attachment_limit())
            saved = store.update_interaction(slug, id, custom=extra, add_files=incoming,
                                             **values)
        except ValidationError as exc:
            return render(request, "interaction_edit.html", {
                "company": company, "id": id, "interaction": values,
                "attachments": current.attachments, "errors": exc.errors,
            }, status_code=400)
        return flashed(f"/companies/{slug}", _("Interaction updated"),
                       anchor=f"i-{saved.id}")

    def interaction_home(company: Company, it) -> str:
        return (f"/companies/{company.slug}/contacts/{it.contact}" if it.contact
                else f"/companies/{company.slug}")

    @app.post("/companies/{slug}/attachments")
    async def company_attach(request: Request, slug: str, contact: str = Form(""),
                             back: str = Form("")):
        """Files dropped on a company or contact page (or chosen in its Files
        box) are kept in a new note: subject the file names, no body, about the
        person when the page is theirs."""
        company = need_company(slug, refresh=True)
        contact = contact.strip()
        wants_json = "application/json" in request.headers.get("accept", "")
        home = f"/companies/{slug}/contacts/{contact}" if contact in company.contacts \
            and contact else f"/companies/{slug}"
        try:
            if contact and contact not in company.contacts:
                raise ValidationError({"contact": _("unknown contact %(contact)s")
                                       % {"contact": repr(contact)}})
            incoming = await read_uploads(request, store.attachment_limit())
            if not incoming:
                raise ValidationError({"files": _("choose a file to attach")})
            names = ", ".join(attachments_mod.safe_name(f.name) for f in incoming)
            subject = "Files: " + names
            note = store.create_interaction(
                slug, "note", "", contact=contact, attachments=incoming,
                subject=subject if len(subject) <= 120 else subject[:119] + "…")
        except ValidationError as exc:
            message = "; ".join(exc.errors.values())
            if wants_json:
                return JSONResponse({"ok": False, "error": message}, status_code=400)
            return flashed(safe_back(back, home), message)
        if wants_json:
            return JSONResponse({"ok": True, "id": note.id, "attachments": [
                attachment_json(slug, a) for a in note.attachments]})
        n = len(note.attachments)
        return flashed(safe_back(back, home),
                       ngettext("%(count)s file kept in a new note",
                                "%(count)s files kept in a new note", n) % {"count": n},
                       anchor=f"i-{note.id}")

    @app.post("/companies/{slug}/interactions/{id}/attachments")
    async def interaction_attach(request: Request, slug: str, id: str,
                                 back: str = Form("")):
        """Add files to a note or interaction that exists: the picker on its edit
        page, or a file dropped on it in the timeline (`Accept: application/json`)."""
        company = need_company(slug, refresh=True)
        it = next((i for i in company.interactions if i.id == id), None)
        if it is None:
            raise HTTPException(status_code=404,
                                detail=_("unknown interaction %(id)s") % {"id": repr(id)})
        wants_json = "application/json" in request.headers.get("accept", "")
        try:
            incoming = await read_uploads(request, store.attachment_limit())
            if not incoming:
                raise ValidationError({"files": _("choose a file to attach")})
            saved = store.update_interaction(slug, id, add_files=incoming)
        except ValidationError as exc:
            message = "; ".join(exc.errors.values())
            if wants_json:
                return JSONResponse({"ok": False, "error": message}, status_code=400)
            return flashed(safe_back(back, interaction_home(company, it)), message)
        if wants_json:
            return JSONResponse({"ok": True, "attachments": [
                attachment_json(slug, a) for a in saved.attachments]})
        return flashed(safe_back(back, interaction_home(company, it)), _("File attached"),
                       anchor=f"i-{saved.id}")

    @app.post("/companies/{slug}/interactions/{id}/attachments/{file}/delete")
    def interaction_detach(slug: str, id: str, file: str, back: str = Form("")):
        company = need_company(slug, refresh=True)
        it = next((i for i in company.interactions if i.id == id), None)
        if it is None:
            raise HTTPException(status_code=404,
                                detail=_("unknown interaction %(id)s") % {"id": repr(id)})
        try:
            store.update_interaction(slug, id, remove_files=[file])
        except ValidationError:
            raise HTTPException(status_code=404, detail=_("no such file")) from None
        return flashed(safe_back(back, f"/companies/{slug}/interactions/{id}/edit"),
                       _("File removed"))

    @app.post("/companies/{slug}/interactions/{id}/delete")
    def interaction_delete(request: Request, slug: str, id: str):
        """Delete one interaction (the browser asked for confirmation). Back to
        the page it was on, unless that page was the interaction itself."""
        company = need_company(slug)
        if not any(i.id == id for i in company.interactions):
            raise HTTPException(status_code=404,
                                detail=_("unknown interaction %(id)s") % {"id": repr(id)})
        store.delete_interaction(slug, id)
        back = urlparse(request.headers.get("referer", "")).path
        if not back or back.startswith(f"/companies/{slug}/interactions/"):
            back = f"/companies/{slug}"
        return flashed(back, _("Interaction deleted"))

    # --------------------------------------------------- settings (+ inbox)

    def inbox_context(**extra) -> dict:
        ctx = {
            "items": inbox.items(),
            "last_run": inbox.last_run(),
            "calendar_last_run": inbox.last_run(calendar_sync.LAST_RUN_FILE),
            "bcc_address": app.state.bcc_settings.address,
            "companies": sorted(store.all(), key=lambda c: c.name.lower()),
        }
        ctx.update(extra)
        return ctx

    def schedule_status() -> dict:
        """The daily job's status; never raises (the page must always render)."""
        try:
            ctx = schedule.Context(data_dir=root, home=app.state.schedule_home or Path.home(),
                                   platform=app.state.setup_platform,
                                   runner=app.state.setup_runner)
            state = schedule.status(ctx)
        except Exception as exc:  # launchctl/systemctl missing, unreadable plist, ...
            logger.warning("schedule status failed: %s", exc)
            state = {"installed": False,
                     "lines": [_("could not check: %(reason)s") % {"reason": exc}]}
        state["install_command"] = f"hermitcrm --data {root} schedule install --serve"
        return state

    def local_backup_status() -> dict:
        """`hermitcrm backup status` for the Backup section; never raises."""
        from . import backup

        try:
            return backup.status(root, config, home=app.state.schedule_home)
        except Exception as exc:
            logger.warning("backup status failed: %s", exc)
            return {"level": "warn", "summary": _("could not check: %(reason)s")
                    % {"reason": exc}, "lines": [],
                    "dest": "", "last_ok": None, "age_minutes": None, "size": ""}

    def access_facts() -> dict:
        """The two front doors the Settings page cannot switch on for you.

        A phone needs the app bound to something other than loopback, and an MCP
        client needs a command to spawn; both are terminal-side. The page can
        only tell you what to type, but Settings is where you look for it.
        """
        from .cli import reachable_address  # cli imports web, so import it late

        host = str(config.get("host") or DEFAULT_CONFIG["host"])
        port = str(config.get("port") or DEFAULT_CONFIG["port"])
        binary = Path(sys.executable).with_name("hermitcrm")
        command = str(binary) if binary.exists() else "hermitcrm"
        return {
            "host": host,
            "port": port,
            "on_network": host not in ("127.0.0.1", "localhost", "::1"),
            "lan_url": "http://%s:%s" % (reachable_address("0.0.0.0"), port),
            "serve_command": "%s --data %s serve --host 0.0.0.0" % (command, root),
            "mcp_command": "%s --data %s mcp" % (command, root),
            "mcp_config": json.dumps(
                {"mcpServers": {"hermitcrm": {"command": command,
                                              "args": ["--data", str(root), "mcp"]}}},
                indent=2),
        }

    def settings_context(**extra) -> dict:
        from . import autopilot  # Settings, Autopilot (its route: pages/assist.py)
        from . import connect  # Connect your AI: text only, it writes nothing

        state = current_setup_state()
        owner = str(config.get("owner_email") or "")
        bcc_address = str(config.get("bcc_address") or "")
        enricher = app.state.enricher
        try:
            data_format = migrations.current_format(root)
        except Exception:
            data_format = None
        ctx = {
            "state": state,
            "you": {"name": str(config.get("owner_name") or ""),
                    "addresses": ", ".join(config.get("my_addresses") or [])
                    or owner},
            "bcc_form": {"address": bcc_address or setup_steps.suggest_bcc_address(owner),
                         "imap_host": (str(config.get("bcc_imap_host") or "")
                                       if bcc_address else "")
                         or setup_steps.imap_host_for(bcc_address or owner)},
            "gmail_filter": (setup_steps.gmail_filter_text(bcc_address)
                             if bcc_address else ""),
            "os_store": os_store(),
            "os_store_label": secrets.STORE_LABELS.get(os_store() or "", ""),
            "is_windows": app.state.setup_platform.startswith("win"),
            "remote_url": setup_steps.remote_url(root, str(config.get("remote") or "origin"),
                                                 app.state.setup_runner),
            "remote_warning": "",
            "form_errors": {},
            "enrich_form": {"provider": str(config.get("enrich_provider") or "auto"),
                            "account": str(config.get("enrich_account") or "subscription"),
                            "command": str(config.get("enrich_command") or ""),
                            "model": str(config.get("enrich_model") or ""),
                            "model_strong": str(config.get("enrich_model_strong") or ""),
                            "tier": str(config.get("ai_tier") or "medium"),
                            "timeout": str(config.get("enrich_timeout") or 180)},
            "tier_models": {t: enricher.model_for(t) for t in setup_steps.AI_TIERS},
            "themes": setup_steps.THEMES,
            "date_formats": setup_steps.DATE_FORMATS,
            "date_format": dateformat.style(),
            "language_choices": i18n.choices(),
            "sidebar_states": setup_steps.SIDEBAR_STATES,
            "theme_file": usertheme.status(root),
            "theme_example": usertheme.EXAMPLE,
            "fields_form": {"toml": (root / custom.FILENAME).read_text(encoding="utf-8")
                            if (root / custom.FILENAME).exists() else ""},
            "custom_field_defs": app.state.custom_fields,
            "playbook_status": playbook_status(),
            "learning_form": {"distill": learning.mode(config),
                              "exemplars": exemplars.mode(config),
                              "lessons": learning.scope(config)},
            "client_files": client_files_status(),
            "messaging_form": {
                "size_field": str(config.get("messaging_size_field") or ""),
                "team_field": str(config.get("messaging_team_field") or "")},
            "company_field_keys": [d.key for d in app.state.custom_fields
                                   if d.applies_to == "company"],
            "field_types": custom.TYPES,
            "field_scopes": custom.SCOPES,
            "field_views": custom.VIEWS_FOR_SCOPE,
            "mail_providers": bcc.MAIL_PROVIDERS,
            "send_form": setup_steps.send_form_values(config),
            "send_providers": send.PROVIDERS,
            "send_weekdays": sendplan.WEEKDAYS,
            "send_status": send_strip(bool(config.get("send_enabled"))),
            "send_password_stored": send.password_stored(
                send.settings_from_config(config), root,
                runner=app.state.setup_runner, platform=app.state.setup_platform),
            "send_cap_note": send.cap_warning(
                send.settings_from_config(config).daily_cap),
            "send_problems": list(send.settings_from_config(config).problems),
            "send_mailboxes": [b.id for b in mailboxes.load(config).boxes]
            if "mailboxes" in config else [],
            "tracking_form": setup_steps.tracking_form_values(config),
            # Looked up only while tracking is on: with it off, no secret is read.
            "tracking_secret_stored": tracking_mod.from_config(config).on and bool(
                tracking_mod.secret(root, runner=app.state.setup_runner,
                                    platform=app.state.setup_platform)),
            "enrich_providers": setup_steps.ENRICH_PROVIDERS,
            "enrich_accounts": setup_steps.ENRICH_ACCOUNTS,
            "enrich_status": {"available": enricher.available,
                              "provider": enricher.provider_name,
                              "reason": "" if enricher.available
                              else enricher.unavailable_reason()},
            "autopilot_form": autopilot.settings_form(config, root),
            "outcomes_form": {"outcomes": "\n".join(
                                  setup_steps.parse_outcomes(config.get("outcomes") or [])),
                              "message_window_days": str(config.get("message_window_days")
                                                         or 14),
                              "silent_days": str(config.get("silent_days") or 14)},
            "calls_form": {"call_outcomes": "\n".join(call_outcome_names),
                           "call_types": "\n".join(call_type_names)},
            "calling_form": calling_form_default(),
            "calling_from": calling.current_from(config),
            "call_device_labels": calling.DEVICE_LABELS,
            "outcomes_offer": with_interested(
                setup_steps.parse_outcomes(config.get("outcomes") or [])),
            "task_types_form": {"rows": app.state.task_types},
            "stages_form": stages_form_default(),
            "agent_choices": [("", _("the tool above (%(tool)s)") % {"tool": (
                                   adjust.AGENTS[adjust.agent_for({**config, adjust.AGENT_KEY: ""})]
                                  ["label"] or _("copy the prompt"))}),
                              *((k, v["label"] or _("none: copy the prompt"))
                                for k, v in adjust.AGENTS.items())],
            "schedule": schedule_status(),
            "local_backup": local_backup_status(),
            "access": access_facts(),
            "connect": connect.for_folder(root, app.state.setup_platform),
            "about": {"version": __version__, "data_dir": str(root),
                      "data_format": data_format, "latest_format": migrations.LATEST,
                      "update_check": bool(config.get("update_check", True)),
                      "update_note": updates.note(app.state.update_notice.result)},
        }
        if ctx["remote_url"]:
            ctx["remote_warning"] = setup_steps.private_warning(ctx["remote_url"])
        ctx["send_job"] = ctx["schedule"]
        ctx.update(inbox_context())
        ctx.update(extra)
        return ctx

    def calling_form_default() -> dict:
        numbers = config.get("my_numbers")
        return {"my_numbers": "\n".join(str(n) for n in numbers)
                if isinstance(numbers, list) else "",
                "call_device": calling.device(config),
                "call_link": str(config.get("call_link") or "")}

    def client_files_status() -> dict:
        raw = str(config.get(clientfiles.CONFIG_KEY) or "")
        base = clientfiles.root(config)
        return {"raw": raw, "path": str(base or ""),
                "exists": bool(base and base.is_dir()),
                "problem": clientfiles.root_problem(base, root)}

    def playbook_status() -> dict:
        pb = playbook.load(root)
        found = playbook.gaps(pb)
        return {"approaches": [o.name for o in pb.approaches],
                "ready": [o.name for o in playbook.ready_approaches(pb)],
                "problem": "; ".join(found.get("", []))}

    def stages_form_default() -> dict:
        counts = store.stage_counts()
        return {"rows": [{"name": s.name, "old": s.name, "role": s.role,
                          "valued": s.valued, "count": counts.get(s.name, 0),
                          "to": None if s.to is None else list(s.to)}
                         for s in store.stages],
                "roles": stages_mod.ROLES, "confirm": None,
                "rule_modes": stages_mod.RULE_MODES, "rule_mode": store.stage_rules}

    def settings_page(request: Request, status_code: int = 200, **extra):
        return render(request, "settings.html", settings_context(**extra),
                      status_code=status_code)

    def check_csrf(token: str) -> None:
        if not hmac.compare_digest(str(token or ""), app.state.csrf_token):
            raise HTTPException(status_code=403,
                                detail=_("invalid or missing CSRF token; "
                                         "reload the settings page and try again"))

    app.state.check_csrf = check_csrf  # pages/_ctx.py

    def setup_done(result, anchor: str) -> RedirectResponse:
        config_saved()
        return flashed("/settings", result.text() or _("Saved"), anchor=anchor)

    def setup_invalid(request: Request, result, step: str, **extra):
        return settings_page(request, status_code=400,
                             form_errors={step: result.errors}, **extra)

    @app.get("/settings", response_class=HTMLResponse)
    def settings_view(request: Request):
        return settings_page(request)

    @app.get("/setup")
    def setup_redirect(request: Request):
        """The old Setup page is the Settings page now."""
        return RedirectResponse("/settings", status_code=301)

    @app.get("/inbox")
    def inbox_redirect(request: Request):
        """The old Inbox page is the To file list on Home now."""
        return RedirectResponse("/#to-file", status_code=301)

    # The POST paths keep their /setup/... names and also answer under /settings/...

    @app.post("/settings/you")
    @app.post("/setup/you")
    def setup_you(request: Request, csrf_token: str = Form(""), name: str = Form(""),
                  addresses: str = Form("")):
        check_csrf(csrf_token)
        result = setup_steps.save_you(root, name, addresses)
        if not result.ok:
            return setup_invalid(request, result, "you",
                                 you={"name": name, "addresses": addresses})
        return setup_done(result, "you")

    @app.post("/settings/bcc")
    @app.post("/setup/bcc")
    def setup_bcc(request: Request, csrf_token: str = Form(""), address: str = Form(""),
                  imap_host: str = Form(""), password: str = Form(""),
                  keychain: str = Form("")):
        check_csrf(csrf_token)
        result = setup_steps.save_bcc(root, address, imap_host, password,
                                      use_keychain=bool(keychain),
                                      runner=app.state.setup_runner,
                                      platform=app.state.setup_platform)
        if not result.ok:
            return setup_invalid(request, result, "bcc",
                                 bcc_form={"address": address, "imap_host": imap_host})
        return setup_done(result, "bcc")

    @app.post("/settings/bcc/test")
    @app.post("/setup/bcc/test")
    def setup_bcc_test(request: Request, csrf_token: str = Form("")):
        check_csrf(csrf_token)
        result = setup_steps.test_bcc(root, config, open_mailbox=app.state.open_mailbox,
                                      store=store)
        return flashed("/settings", result.text(), anchor="bcc")

    @app.post("/settings/send")
    def setup_send(request: Request, csrf_token: str = Form(""), enabled: str = Form(""),
                   from_addr: str = Form(""), smtp_host: str = Form(""),
                   smtp_port: str = Form("587"), smtp_user: str = Form(""),
                   imap_host: str = Form(""), password: str = Form(""),
                   keychain: str = Form(""), window: str = Form(""),
                   days: list[str] = Form([]), daily_cap: str = Form(""), ramp: str = Form(""),
                   min_gap: str = Form(""), company_gap_hours: str = Form(""),
                   countries: str = Form("")):
        check_csrf(csrf_token)
        form = {"enabled": bool(enabled), "from_addr": from_addr, "smtp_host": smtp_host,
                "smtp_port": smtp_port, "smtp_user": smtp_user, "imap_host": imap_host,
                "window": window, "days": days, "daily_cap": daily_cap, "ramp": ramp,
                "min_gap": min_gap, "company_gap_hours": company_gap_hours,
                "countries": countries, "per_mailbox": "mailboxes" in config}
        result = setup_steps.save_send(root, form, password, use_keychain=bool(keychain),
                                       runner=app.state.setup_runner,
                                       platform=app.state.setup_platform)
        if not result.ok:
            return setup_invalid(request, result, "send", send_form=form)
        return setup_done(result, "send")

    @app.post("/settings/send/tracking")
    def setup_tracking(request: Request, csrf_token: str = Form(""), enabled: str = Form(""),
                       understood: str = Form(""), hosts: str = Form(""),
                       countries: str = Form(""), secret: str = Form(""),
                       keychain: str = Form("")):
        """Settings > Sending > Open tracking: off by default; on only with the tick."""
        check_csrf(csrf_token)
        form = {"enabled": bool(enabled), "understood": bool(understood), "hosts": hosts,
                "countries": countries}
        result = setup_steps.save_tracking(root, form, secret, use_keychain=bool(keychain),
                                           runner=app.state.setup_runner,
                                           platform=app.state.setup_platform)
        if not result.ok:
            shown = {**setup_steps.tracking_form_values(config), **form,
                     "on": False}
            return setup_invalid(request, result, "tracking", tracking_form=shown)
        # #send, not #tracking: the Settings tabs open by section id, and the
        # tracking block sits inside the Sending section.
        return setup_done(result, "send")

    @app.post("/settings/send/test")
    async def setup_send_test(csrf_token: str = Form(""), mailbox: str = Form("")):
        """Send a test to myself: the server's exact reply on failure. `mailbox`: one
        mailbox of a list (by default the heir)."""
        check_csrf(csrf_token)
        result = await run_in_threadpool(
            lambda: send.send_test(root, dict(config), smtp_factory=app.state.send_smtp,
                                   imap_factory=app.state.send_imap, box_id=mailbox.strip()))
        return flashed("/settings", result.text(), anchor="send")

    @app.post("/settings/send/job")
    def setup_send_job(csrf_token: str = Form(""), action: str = Form("on")):
        """Turn scheduled sending on or off: install or remove the worker job."""
        check_csrf(csrf_token)
        sched = schedule_status()
        ctx = schedule.Context(data_dir=root, home=app.state.schedule_home or Path.home(),
                               platform=app.state.setup_platform, runner=app.state.setup_runner)
        if action == "off":
            lines = schedule.remove(ctx, only_send=True)
            current_setup_state(refresh=True)
            return flashed("/settings",
                           _("Scheduled sending is off: %(lines)s") % {"lines": "; ".join(lines)},
                           anchor="send")
        if sched.get("send_elsewhere"):
            return flashed("/settings", (
                _("Not started: this computer already sends the queue of %(folder)s, "
                  "and there is one sending job per computer. Run hermitcrm --data "
                  "%(data)s schedule install --send to move it here.")
                % {"folder": sched["send_elsewhere"], "data": root}), anchor="send")
        try:
            lines = schedule.install(ctx, backup=False, sync=False, send=True)
        except Exception as exc:  # ScheduleError, launchctl missing, ...
            logger.warning("send schedule install failed: %s", exc)
            return flashed("/settings",
                           _("The job could not be installed: %(error)s") % {"error": str(exc)[:300]},
                           anchor="send")
        current_setup_state(refresh=True)
        if app.state.setup_platform.startswith("win"):
            return flashed("/settings",
                           _("To send the queue every few minutes, run this in a "
                             "terminal: %(command)s")
                           % {"command": " ".join(l for l in lines if l.startswith("schtasks"))},
                           anchor="send")
        return flashed("/settings",
                       _("Scheduled sending is on: the queue is checked every %(minutes)s "
                         "minutes while this computer is awake.")
                       % {"minutes": schedule.SEND_EVERY}, anchor="send")

    @app.post("/settings/backup")
    @app.post("/setup/backup")
    def setup_backup(request: Request, csrf_token: str = Form(""), url: str = Form("")):
        check_csrf(csrf_token)
        result = setup_steps.save_backup(root, url, config, runner=app.state.setup_runner,
                                         push=app.state.setup_push)
        if result.errors.get("url"):
            return setup_invalid(request, result, "backup")
        return setup_done(result, "backup")

    @app.post("/settings/backup/local")
    def settings_backup_local(request: Request, csrf_token: str = Form("")):
        """Run the first local backup and schedule it every 5 minutes.

        Only the backup job: the daily sync stays whatever it was. The job has
        one slot per machine, so one that belongs to another folder is left
        alone rather than quietly moved here.
        """
        from . import backup

        check_csrf(csrf_token)
        sched = schedule_status()
        if sched.get("backup_elsewhere"):
            return flashed("/settings", (
                _("Not started: this computer already backs up %(folder)s "
                  "every few minutes, and there is one backup job per computer. Run "
                  "hermitcrm --data %(data)s schedule install to move it here; that "
                  "folder is then no longer backed up.")
                % {"folder": sched["backup_elsewhere"], "data": root}),
                anchor="backup")
        outcome = backup.run(root, config, home=app.state.schedule_home, push_remote=False)
        if outcome.code == 2:
            return flashed("/settings",
                           _("The first backup failed: %(error)s")
                           % {"error": " ".join(outcome.lines)[:300]}, anchor="backup")
        try:
            ctx = schedule.Context(data_dir=root, home=app.state.schedule_home or Path.home(),
                                   platform=app.state.setup_platform,
                                   runner=app.state.setup_runner)
            lines = schedule.install(ctx, backup=True, sync=False)
        except Exception as exc:  # ScheduleError, launchctl missing, ...
            logger.warning("backup schedule install failed: %s", exc)
            current_setup_state(refresh=True)
            return flashed("/settings",
                           _("The first backup is made, but the job that repeats "
                             "it could not be installed: %(error)s") % {"error": str(exc)[:300]},
                           anchor="backup")
        current_setup_state(refresh=True)
        if app.state.setup_platform.startswith("win"):
            return flashed("/settings",
                           _("The first backup is made. To repeat it every 5 "
                             "minutes, run this in a terminal: %(command)s")
                           % {"command": " ".join(l for l in lines if l.startswith("schtasks"))},
                           anchor="backup")
        return flashed("/settings", _("Local backups started: one now, then every 5 minutes."),
                       anchor="backup")

    @app.post("/settings/calendar")
    @app.post("/setup/calendar")
    def setup_calendar(request: Request, csrf_token: str = Form(""), url: str = Form("")):
        check_csrf(csrf_token)
        result = setup_steps.save_calendar(root, url, config,
                                           fetch=app.state.fetch_calendar, store=store)
        if result.errors.get("url"):
            return setup_invalid(request, result, "calendar")
        return setup_done(result, "calendar")

    def fields_saved(result) -> None:
        """Reload and commit fields.toml ("settings: field acv added")."""
        app.state.custom_fields = load_custom_fields()
        what = result.messages[0].rstrip(".")
        store.notify("settings: " + what[:1].lower() + what[1:], [custom.FILENAME])

    @app.post("/settings/fields")
    async def settings_fields(request: Request, csrf_token: str = Form(""),
                              fields_toml: str = Form("")):
        check_csrf(csrf_token)
        result = setup_steps.save_fields(root, fields_toml)
        if not result.ok:
            return setup_invalid(request, result, "fields",
                                 fields_form={"toml": fields_toml})
        fields_saved(result)
        return flashed("/settings", result.text(), anchor="fields")

    @app.post("/settings/fields/add")
    async def settings_fields_add(request: Request, csrf_token: str = Form(""),
                                  key: str = Form(""), label: str = Form(""),
                                  type: str = Form("text"),
                                  applies_to: str = Form("company"),
                                  options: str = Form(""), help: str = Form(""),
                                  messaging: str = Form("")):
        # An unticked checkbox sends nothing, so absent means "no"; a default of
        # "on" made the box impossible to untick.
        check_csrf(csrf_token)
        form = await request.form()
        result = setup_steps.add_field(root, key, label, type, applies_to, options,
                                       show_in=form.getlist("show_in") or ["detail"],
                                       help=help, messaging=bool(messaging))
        if not result.ok:
            return setup_invalid(request, result, "fields")
        fields_saved(result)
        return flashed("/settings", result.text(), anchor="fields")

    @app.post("/settings/client-folders")
    def settings_client_folders(request: Request, csrf_token: str = Form(""),
                                client_files_root: str = Form("")):
        check_csrf(csrf_token)
        result = setup_steps.save_client_files_root(root, client_files_root)
        if not result.ok:
            return setup_invalid(request, result, "client-folders")
        return setup_done(result, "client-folders")

    @app.post("/settings/messaging")
    def settings_messaging(request: Request, csrf_token: str = Form(""),
                           size_field: str = Form(""), team_field: str = Form("")):
        check_csrf(csrf_token)
        result = setup_steps.save_messaging_fields(root, size_field, team_field)
        if not result.ok:
            return setup_invalid(request, result, "messaging")
        config_saved()
        return flashed("/settings", result.text(), anchor="messaging")

    # ------------------------------------------------ Settings > Playbook

    def playbook_text() -> str:
        path = root / playbook.FILENAME
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            return ""

    def playbook_page(request: Request, approach_name: str = "", index: int | None = None,
                      values: dict | None = None, status_code: int = 200, **extra):
        raw = playbook.parse(playbook_text()) if (root / playbook.FILENAME).exists() \
            else playbook.Playbook()
        # A file from before the approaches is shown as it will be once saved.
        pb = playbook.parse(playbook.upgrade_text(raw.text)) if not raw.error else raw
        approaches = pb.approaches
        current = 0
        if approach_name:
            current = next((i for i, o in enumerate(approaches)
                            if o.name.lower() == approach_name.lower()), 0)
        elif index is not None and 0 <= index < len(approaches):
            current = index
        enricher = app.state.enricher
        ctx = {"pb_error": raw.error, "exists": raw.exists, "set_up": raw.set_up,
               "foreign": raw.has_front and not raw.error and not raw.set_up,
               "approaches": approaches, "current": current, "errors": {}, "notice": "",
               "approach_gaps": [playbook.approach_gaps(o) for o in approaches],
               "source_url": "", "source_text": "", "draft_open": False,
               "draft_error": "", "voice_error": "", "dirty": False, "rename": False,
               "sent_count": len(playbook.sent_emails(store)),
               "ai": {"available": enricher.available, "provider": enricher.provider_name,
                      "reason": "" if enricher.available
                      else enricher.unavailable_reason()}}
        if approaches:
            approach = approaches[current]
            parts = playbook.completeness(approach)
            values = values if values is not None else playbook.form_values(approach)
            ctx.update({"approach": approach, "parts": parts,
                        "filled": sum(ok for _, ok in parts),
                        "gaps": playbook.approach_gaps(approach), "values": values,
                        "range_fields": playbook.range_fields(root),
                        "range_rows": playbook.range_rows(values)})
        ctx.update(extra)
        return render(request, "playbook.html", ctx, status_code=status_code)

    def playbook_commit(message: str, paths=None) -> None:
        try:
            gitops.commit(message, [playbook.FILENAME])
            gitops.push_async()
        except Exception:  # the file is saved; git can catch up
            logger.exception("could not commit %s", playbook.FILENAME)

    def playbook_url(name: str = "", rename: bool = False) -> str:
        approaches = playbook.load(root).approaches
        i = next((i for i, o in enumerate(approaches) if o.name.lower() == name.lower()), 0)
        return f"/settings/playbook?approach={i}" + ("&rename=1" if rename else "")

    async def playbook_form(request: Request) -> tuple[dict, dict]:
        """(the posted text fields, the uploaded files) after the CSRF check."""
        form = await request.form()
        check_csrf(str(form.get("csrf_token") or ""))
        values, files = {}, {}
        for key, value in form.multi_items():
            if hasattr(value, "read"):
                files[key] = value
            elif key != "csrf_token":
                values[key] = str(value)
        return values, files

    @app.get("/settings/playbook", response_class=HTMLResponse)
    def settings_playbook(request: Request, approach: int = 0, rename: int = 0):
        return playbook_page(request, index=approach, rename=bool(rename))

    @app.post("/settings/playbook", response_class=HTMLResponse)
    async def settings_playbook_save(request: Request):
        values, _files = await playbook_form(request)
        name = values.get("approach", "")
        raw = playbook.parse(playbook_text())
        if raw.error or (raw.has_front and not raw.set_up):
            return playbook_page(request, name, values=values, status_code=400)
        try:
            text, errors = playbook.save_form(playbook_text(), name, values)
        except playbook.PlaybookError as exc:
            return flashed("/settings/playbook", str(exc))
        if errors:
            return playbook_page(request, name, values=values, status_code=400,
                                 errors=errors, dirty=True)
        new_name = playbook.from_form(values)[0]["name"] or name
        if playbook.write(root, text):
            playbook_commit(f"playbook: {new_name}")
            return flashed(playbook_url(new_name), _("Saved %(name)s") % {"name": new_name})
        return flashed(playbook_url(new_name), _("Nothing changed"))

    @app.post("/settings/playbook/draft", response_class=HTMLResponse)
    async def settings_playbook_draft(request: Request):
        values, files = await playbook_form(request)
        name = values.get("approach", "")
        url = values.get("source_url", "").strip()
        pasted = values.get("source_text", "").strip()
        keep = {"source_url": url, "source_text": pasted, "draft_open": True, "dirty": True}
        try:
            parts = []
            upload = files.get("source_file")
            if upload is not None and getattr(upload, "filename", ""):
                # One byte over the limit is enough to refuse it, and parsing a
                # PDF takes long enough to belong off the event loop.
                data = await upload.read(textsource.MAX_FILE_BYTES + 1)
                parts.append(await run_in_threadpool(textsource.read_file, upload.filename, data))
            if url:
                parts.append(await run_in_threadpool(textsource.read_website, url))
            if pasted:
                parts.append(pasted)
            proposal = await run_in_threadpool(
                playbook.propose, app.state.enricher, "\n\n".join(parts), name)
        except (textsource.SourceError, EnrichError) as exc:
            return playbook_page(request, name, values=values, status_code=400,
                                 draft_error=str(exc), **keep)
        if not proposal:
            return playbook_page(request, name, values=values, draft_error=(
                _("The AI found nothing it could use in that text.")), **keep)
        # The proposal fills the boxes it has an answer for; the rest keep what
        # is in the form. Nothing is written until Save.
        merged = {**values, **proposal}
        return playbook_page(request, name, values=merged, notice=(
            _("Proposed by %(agent)s: %(count)s boxes filled from what you gave. "
              "Check each one, change what is not right, then Save. Nothing is saved yet.")
            % {"agent": app.state.enricher.provider_name or _("your AI CLI"),
               "count": len(proposal)}), **keep)

    @app.post("/settings/playbook/voice", response_class=HTMLResponse)
    async def settings_playbook_voice(request: Request):
        values, _files = await playbook_form(request)
        name = values.get("approach", "")
        try:
            proposal = await run_in_threadpool(
                playbook.propose_voice, app.state.enricher, playbook.sent_emails(store))
        except EnrichError as exc:
            return playbook_page(request, name, values=values, status_code=400,
                                 voice_error=str(exc), dirty=True)
        return playbook_page(request, name, values={**values, **proposal}, dirty=True,
                             notice=_("Voice proposed from your sent emails, in the Voice "
                                      "box. Check it, then Save. Nothing is saved yet."))

    @app.post("/settings/playbook/new")
    def settings_playbook_new(request: Request, csrf_token: str = Form(""),
                              name: str = Form(""), copy_from: str = Form("")):
        check_csrf(csrf_token)
        try:
            text = playbook.add_approach(playbook_text(), name, copy_from=copy_from)
        except playbook.PlaybookError as exc:
            return flashed("/settings/playbook", _("Not created: %(reason)s") % {"reason": exc})
        name = " ".join(name.split())
        playbook.write(root, text)
        playbook_commit(f"playbook: new approach {name}")
        return flashed(playbook_url(name), _("Created the approach %(name)s") % {"name": name}
                       + (_(", a copy of %(name)s") % {"name": copy_from} if copy_from else ""))

    @app.post("/settings/playbook/duplicate")
    def settings_playbook_duplicate(request: Request, csrf_token: str = Form(""),
                                    approach: str = Form("")):
        check_csrf(csrf_token)
        text = playbook_text()
        name = playbook.copy_name(playbook.parse(playbook.upgrade_text(text)), approach)
        try:
            text = playbook.add_approach(text, name, copy_from=approach)
        except playbook.PlaybookError as exc:
            return flashed("/settings/playbook", _("Not copied: %(reason)s") % {"reason": exc})
        playbook.write(root, text)
        playbook_commit(f"playbook: {name}")
        return flashed(playbook_url(name, rename=True),
                       _("Created %(name)s. Give it its own name above and change what differs.")
                       % {"name": name})

    @app.post("/settings/playbook/delete")
    def settings_playbook_delete(request: Request, csrf_token: str = Form(""),
                                 approach: str = Form("")):
        check_csrf(csrf_token)
        try:
            text = playbook.delete_approach(playbook_text(), approach)
        except playbook.PlaybookError as exc:
            return flashed("/settings/playbook",
                           _("Not deleted: %(reason)s") % {"reason": exc})
        playbook.write(root, text)
        playbook_commit(f"playbook: deleted approach {approach}")
        return flashed("/settings/playbook",
                       _("Deleted the approach %(name)s; it stays in the git history.")
                       % {"name": approach})

    @app.post("/settings/playbook/upgrade")
    def settings_playbook_upgrade(request: Request, csrf_token: str = Form("")):
        check_csrf(csrf_token)
        return flashed("/settings/playbook", playbook.upgrade(root, commit=playbook_commit))

    @app.post("/settings/enrichment")
    def settings_enrichment(request: Request, csrf_token: str = Form(""),
                            provider: str = Form("auto"), command: str = Form(""),
                            model: str = Form(""), timeout: str = Form("180"),
                            model_strong: str = Form(""), tier: str = Form("medium"),
                            account: str = Form("subscription")):
        check_csrf(csrf_token)
        result = setup_steps.save_enrichment(root, provider, command, model, timeout,
                                             model_strong=model_strong, tier=tier,
                                             account=account)
        if not result.ok:
            return setup_invalid(request, result, "enrichment",
                                 enrich_form={"provider": provider, "command": command,
                                              "model": model, "timeout": timeout,
                                              "model_strong": model_strong, "tier": tier,
                                              "account": account})
        config_saved()
        enricher = app.state.enricher
        note = (_(" In use: %(tool)s.") % {"tool": enricher.provider_name}
                if enricher.available
                else _(" Unavailable: %(reason)s") % {"reason": enricher.unavailable_reason()})
        return flashed("/settings", result.text() + note, anchor="enrichment")

    @app.post("/settings/adjust-agent")
    def settings_adjust_agent(request: Request, csrf_token: str = Form(""),
                              agent: str = Form("")):
        """Which agent Make it yours hands requests to (adjust_agent)."""
        check_csrf(csrf_token)
        agent = agent.strip().lower()
        if agent and agent not in adjust.AGENTS:
            result = setup_steps.StepResult(ok=False, errors={
                "agent": _("Pick one of %(agents)s, or follow the tool.")
                % {"agents": ", ".join(adjust.AGENTS)}})
            return setup_invalid(request, result, "enrichment")
        setup_steps.set_config_values(root / "config.toml", {adjust.AGENT_KEY: agent})
        config_saved()
        info = adjust.agent_info(config, root)
        if info["how"] == "link":
            what = _("opens %(tool)s.") % {"tool": info["label"]}
        elif info["how"] == "command":
            what = _("gives you a command for %(tool)s.") % {"tool": info["label"]}
        else:
            what = _("gives you a prompt to copy.")
        return flashed("/settings", _("Make it yours now %(what)s") % {"what": what},
                       anchor="enrichment")

    @app.post("/settings/appearance")
    def settings_appearance(request: Request, csrf_token: str = Form(""),
                            theme: str = Form("")):
        check_csrf(csrf_token)
        result = setup_steps.save_theme(root, theme)
        if not result.ok:
            return setup_invalid(request, result, "appearance")
        return setup_done(result, "appearance")

    @app.post("/settings/date-format")
    def settings_date_format(request: Request, csrf_token: str = Form(""),
                             date_format: str = Form("")):
        check_csrf(csrf_token)
        result = setup_steps.save_date_format(root, date_format)
        if not result.ok:
            return setup_invalid(request, result, "appearance")
        return setup_done(result, "appearance")

    @app.post("/settings/sidebar")
    def settings_sidebar(request: Request, csrf_token: str = Form(""),
                         sidebar: str = Form("")):
        check_csrf(csrf_token)
        result = setup_steps.save_sidebar(root, sidebar)
        if not result.ok:
            return setup_invalid(request, result, "appearance")
        return setup_done(result, "appearance")

    @app.post("/settings/language")
    def settings_language(request: Request, csrf_token: str = Form(""),
                          language: str = Form("")):
        check_csrf(csrf_token)
        result = setup_steps.save_language(root, language)
        if not result.ok:
            return setup_invalid(request, result, "appearance")
        return setup_done(result, "appearance")

    # ------------------------------------------------------------ ask hermit

    async def page_html(page: str) -> str:
        """Render a local GET page in-process, exactly as the browser saw it."""
        path, _sep, query = page.partition("?")
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
                 "method": "GET", "scheme": "http", "path": path, "raw_path": path.encode(),
                 "query_string": query.encode(), "root_path": "",
                 "headers": [(b"host", b"127.0.0.1")], "client": ("127.0.0.1", 0),
                 "server": ("127.0.0.1", 80)}
        chunks: list[bytes] = []
        status = {"code": 500}

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
            elif message["type"] == "http.response.body":
                chunks.append(message.get("body", b""))

        await app(scope, receive, send)
        if status["code"] >= 400:
            return ""
        return b"".join(chunks).decode("utf-8", "replace")

    def ask_tier(tier: str) -> str:
        """Ask the Hermit answers on its own mid-size model unless ai_tier says strong."""
        return "ask" if tier == "medium" else tier

    def ask_page_view(request: Request, page: str, status_code: int = 200, **extra):
        enricher = app.state.enricher
        ctx = {"ask_page": page, "question": "", "answer": None, "error": "", "tried": "",
               "job": None,
               "ai": {"available": enricher.available, "provider": enricher.provider_name,
                      "reason": "" if enricher.available else enricher.unavailable_reason(),
                      "medium": enricher.model_for("medium"),
                      "ask": enricher.model_for("ask"),
                      "strong": enricher.model_for("strong"),
                      "tier": ask_tier(enricher.tier)}}
        ctx.update(extra)
        asked = ctx["answer"].question if ctx["answer"] else ctx["question"]
        ctx["question_saved"] = bool(asked.strip()) and ask_saved.question_id(asked) in {
            s.id for s in ask_saved.load(root)}
        return render(request, "ask.html", ctx, status_code=status_code)

    @app.get("/ask", response_class=HTMLResponse)
    def ask_form(request: Request, page: str = "/", job: str = ""):
        if job:
            return ask_job_view(request, safe_page(page), job)
        return ask_page_view(request, safe_page(page))

    @app.post("/ask", response_class=HTMLResponse)
    async def ask_post(request: Request, csrf_token: str = Form(""), question: str = Form(""),
                       page: str = Form("/"), scope: str = Form("auto"),
                       tier: str = Form("")):
        """Start the answer as a background job and go to the Ask page, which shows its
        progress and then the answer (pages/jobs.py, jobs.py). What fails before any AI
        runs (no question, no AI CLI) is said at once, as before."""
        check_csrf(csrf_token)
        page = safe_page(page)
        enricher = app.state.enricher.with_tier(tier) if tier else app.state.enricher
        enricher = enricher.with_tier(ask_tier(enricher.tier))  # a copy: the timeout changes below
        # Before the (slow, fallible) ask: a question that failed is still a recent.
        ask_state.record(root, question, scope)
        asked = " ".join((question or "").split())
        if not asked or not enricher.available:
            reason = _("Type a question first.") if not asked else enricher.unavailable_reason()
            return ask_page_view(request, page, question=question, error=reason,
                                 tried=enricher.model, status_code=400 if not asked else 502)
        html = await page_html(page)   # the page as the browser saw it: before the job
        scope = scope if scope in ("crm", "deep") else "auto"
        timeout = float(config.get("ask_timeout") or 300)
        run = enricher.runner

        def answer(report):
            def reporting(prompt, schema, **kwargs):   # ask.py's two steps, as progress
                report(_("Looking through the whole CRM") if kwargs.get("tools")
                       else _("Reading this page"))
                return run(prompt, schema, **kwargs)

            enricher.runner = reporting
            found = asking.ask(enricher, question, page, html, root, scope, timeout,
                               store=store)
            return {"answer": dataclasses.asdict(found)}

        job = app.state.jobs.start(
            "ask", _("Ask: %(question)s")
            % {"question": asked if len(asked) <= 60 else asked[:57] + "..."}, answer,
            back=page, params={"question": question, "page": page, "model": enricher.model})
        return goto(f"/ask?job={job.id}&page={quote(page, safe='')}")

    def ask_job_view(request: Request, page: str, job_id: str):
        """The Ask page for a question that runs (or ran) as a job: progress, the
        answer, or the error it ended with."""
        job = app.state.jobs.get(job_id)
        if job is None or job.kind != "ask":
            return ask_page_view(request, page, error=_("That answer is no longer kept "
                                                        "(Hermit keeps the last 50 jobs). "
                                                        "Ask again."))
        question = job.params.get("question", "")
        if job.active:
            return ask_page_view(request, page, question=question, job=job,
                                 tried=job.params.get("model", ""))
        app.state.jobs.mark_seen(job)
        if job.state == "done":
            try:
                found = asking.Answer(**job.result["answer"])
            except (KeyError, TypeError):   # a hand-edited or older jobs file
                found = None
            if found is not None:
                return ask_page_view(request, page, question=question, answer=found)
        return ask_page_view(request, page, question=question, error=job.error,
                             tried=job.params.get("model", ""))

    # The badge links every job to /jobs/<id>; an Ask job opens on the Ask page.
    app.state.jobs.views["ask"] = lambda request, job: goto(
        f"/ask?job={job.id}&page={quote(job.params.get('page') or '/', safe='')}")

    def wants_json(request: Request) -> bool:
        return "application/json" in request.headers.get("accept", "")

    def saved_back(page: str, message: str) -> RedirectResponse:
        """Back to the Ask page's list, on the same page the question was asked from."""
        return flashed(f"/ask?page={quote(safe_page(page), safe='')}", message, "saved")

    @app.post("/ask/saved")
    def ask_saved_add(request: Request, csrf_token: str = Form(""), question: str = Form(""),
                      scope: str = Form("auto"), page: str = Form("/")):
        """Keep a question. askbook.js asks for JSON and stays on the page (the
        answer on screen took minutes); without it the Ask page comes back with
        the question in the box."""
        check_csrf(csrf_token)
        page = safe_page(page)
        try:
            saved = ask_saved.save(store, question, scope)
        except ask_saved.AskSavedError as exc:
            if wants_json(request):
                return JSONResponse({"ok": False, "error": exc.message}, status_code=400)
            return ask_page_view(request, page, question=question, error=exc.message,
                                 prefill=True, status_code=400)
        if wants_json(request):
            return JSONResponse({"ok": True, "saved": saved.as_json()})
        return ask_page_view(request, page, question=saved.text, prefill=True,
                             flash=_("Saved."))

    @app.post("/ask/saved/{ident}/edit")
    def ask_saved_edit(ident: str, csrf_token: str = Form(""), text: str = Form(""),
                       scope: str = Form("auto"), page: str = Form("/")):
        check_csrf(csrf_token)
        if not ask_saved.ID_PATTERN.match(ident):
            raise HTTPException(404)
        try:
            ask_saved.replace(store, ident, text, scope)
        except ask_saved.AskSavedError as exc:
            return saved_back(page, exc.message)
        return saved_back(page, _("Saved."))

    @app.post("/ask/saved/{ident}/delete")
    def ask_saved_delete(ident: str, csrf_token: str = Form(""), page: str = Form("/")):
        check_csrf(csrf_token)
        if not ask_saved.ID_PATTERN.match(ident):
            raise HTTPException(404)
        try:
            ask_saved.remove(store, ident)
        except ask_saved.AskSavedError as exc:
            return saved_back(page, exc.message)
        return saved_back(page, _("Removed."))

    @app.post("/settings/outcomes")
    def settings_outcomes(request: Request, csrf_token: str = Form(""),
                          outcomes: str = Form(""), message_window_days: str = Form("14"),
                          silent_days: str = Form("14")):
        check_csrf(csrf_token)
        result = setup_steps.save_outcomes(root, outcomes, message_window_days, silent_days)
        if not result.ok:
            return setup_invalid(request, result, "outcomes",
                                 outcomes_form={"outcomes": outcomes,
                                                "message_window_days": message_window_days,
                                                "silent_days": silent_days})
        return setup_done(result, "outcomes")

    @app.post("/settings/calls")
    def settings_calls(request: Request, csrf_token: str = Form(""),
                       call_outcomes: str = Form(""), call_types: str = Form("")):
        check_csrf(csrf_token)
        result = setup_steps.save_calls(root, call_outcomes, call_types)
        if not result.ok:
            return setup_invalid(request, result, "calls",
                                 calls_form={"call_outcomes": call_outcomes,
                                             "call_types": call_types})
        return setup_done(result, "calls")

    @app.post("/settings/calling")
    def settings_calling(request: Request, csrf_token: str = Form(""),
                         my_numbers: str = Form(""), call_device: str = Form("device"),
                         call_link: str = Form("")):
        check_csrf(csrf_token)
        result = setup_steps.save_calling(root, my_numbers, call_device, call_link,
                                          call_from=str(config.get("call_from") or ""))
        if not result.ok:
            return setup_invalid(request, result, "calling",
                                 calling_form={"my_numbers": my_numbers,
                                               "call_device": call_device,
                                               "call_link": call_link})
        return setup_done(result, "calling")

    @app.post("/settings/calling/choose")
    def settings_calling_choose(csrf_token: str = Form(""), call_from: str | None = Form(None),
                                call_device: str | None = Form(None), next: str = Form("")):
        """Call from / Device on a contact's Call menu: switch, then back to that
        page with the menu open. Only a choice the menu offers is written."""
        check_csrf(csrf_token)
        result = setup_steps.choose_calling(root, config, call_from=call_from,
                                            call_device=call_device)
        if not result.ok:
            return flashed("/settings", _("That choice is not on offer."), anchor="calling")
        config_saved()
        back = safe_back(next, "")
        if not back:
            return goto("/settings#calling")
        return goto(back + ("&" if "?" in back else "?") + "call=1")

    @app.post("/settings/task-types")
    def settings_task_types(request: Request, csrf_token: str = Form(""),
                            name: list[str] = Form([]), colour: list[str] = Form([]),
                            old: list[str] = Form([]), delete: str = Form(""),
                            move: str = Form("")):
        check_csrf(csrf_token)
        types, renames, errors = task_types.plan_rows(name, colour, old, delete, move)
        if errors:
            result = setup_steps.StepResult(ok=False, errors=errors)
            return setup_invalid(request, result, "task-types")
        setup_steps.save_task_types(root, types)
        config_saved()        # store.task_types first, so renamed values validate
        done = [_("%(old)s to %(new)s (%(count)s)") % {"old": o, "new": n,
                                                       "count": store.rename_task_type(o, n)}
                for o, n in renames.items()]
        message = _("Task types saved") + (_("; renamed %(renamed)s")
                                           % {"renamed": ", ".join(done)} if done else "")
        return flashed("/settings", message, anchor="task-types")

    @app.post("/settings/stages")
    def settings_stages(request: Request, csrf_token: str = Form(""),
                        name: list[str] = Form([]), role: list[str] = Form([]),
                        valued: list[str] = Form([]), old: list[str] = Form([]),
                        delete: str = Form(""), move: str = Form(""),
                        move_to: str = Form(""), move_reason: str = Form(""),
                        restrict: list[str] = Form([]), to: list[str] = Form([]),
                        stage_rules: str = Form("")):
        check_csrf(csrf_token)
        counts = store.stage_counts()
        before = store.stages
        # The rule columns are in the form only on a page that shows them; a post
        # without any (an older page, a script) leaves every rule as it is.
        has_rules_form = bool(stage_rules)
        new, renames, removed, errors = stages_mod.plan_rows(
            name, role, valued, old, before, delete, move,
            restrict=restrict if has_rules_form else None, to_boxes=to)
        if has_rules_form and stage_rules not in stages_mod.RULE_MODES:
            errors = {**errors, "stages": _("Stage rules must be off, warn or enforce.")}

        def form_back(error: str = "", confirm: dict | None = None):
            """The form as it was submitted, with an error or the move-to question."""
            rows = [{"name": stages_mod.clean(n) or n.strip(), "old": stages_mod.clean(o),
                     "role": r, "valued": str(i) in valued,
                     "count": counts.get(stages_mod.clean(o), 0),
                     "to": ([b.split(":", 1)[1] for b in to if b.startswith(f"{i}:")]
                            if str(i) in restrict else None)}
                    for i, (n, r, o) in enumerate(
                        zip(name, role + ["open"] * len(name), old + [""] * len(name)))]
            form = {"rows": rows, "roles": stages_mod.ROLES, "confirm": confirm,
                    "rule_modes": stages_mod.RULE_MODES,
                    "rule_mode": stage_rules or store.stage_rules}
            # The page script scrolls to the error box, so there is always one.
            result = setup_steps.StepResult(
                ok=False, errors={"stages": error or _("Check the stages below.")})
            return setup_invalid(request, result, "stages", stages_form=form)

        if errors:
            return form_back(errors["stages"])
        change = stage_ops.Change(before, new, renames, removed,
                                  stages_mod.clean(move_to), move_reason)
        why, ask = stage_ops.blockers(store, change)
        if why or ask:       # a role that needs reasons, or "where do they go?"
            if ask:
                ask["index"] = delete
            return form_back(why, ask)
        mode_file = root / "config.toml"
        before_bytes = mode_file.read_bytes() if mode_file.exists() else None
        try:
            if has_rules_form and stage_rules != store.stage_rules:
                setup_steps.set_config_values(mode_file, {"stage_rules": stage_rules})
            parts = stage_ops.apply(store, root, change, config_reloaded)
        except Exception:
            if before_bytes is not None:
                mode_file.write_bytes(before_bytes)
            config_reloaded()
            raise
        return flashed("/settings", _("Stages saved")
                       + ("; " + "; ".join(parts) if parts else ""), anchor="stages")

    # Review queue (the former /inbox, "To file" on Home): BCC and calendar items
    # waiting for a company. Import now lives under Settings > BCC capture.

    @app.post("/bcc/import")
    def bcc_import(request: Request):
        from . import assist  # after-contact suggestions for what it logs (off: nothing)
        watch = assist.Watch(store, config)
        try:
            result = bcc.run_bcc(store, inbox, app.state.bcc_settings, True,
                                 app.state.open_mailbox)
        except bcc.BccError as exc:
            logger.warning("BCC import failed: %s", exc)
            return flashed("/settings",
                           _("BCC import failed: %(reason)s") % {"reason": exc}, anchor="bcc")
        except Exception as exc:
            logger.exception("BCC import crashed")
            return flashed("/settings",
                           _("BCC import failed: %(reason)s")
                           % {"reason": f"{type(exc).__name__}: {exc}"}, anchor="bcc")
        after = watch.queue(jobs=app.state.jobs, enricher=app.state.enricher)
        return flashed("/settings", _("BCC import: %(summary)s")
                       % {"summary": result.summary() + (f"; {after}" if after else "")},
                       anchor="bcc")

    @app.post("/inbox/{item_id}/assign")
    def inbox_assign(request: Request, item_id: str, company: str = Form(""),
                     first_name: str = Form(""), last_name: str = Form("")):
        if inbox.get(item_id) is None:
            raise HTTPException(status_code=404,
                                detail=_("unknown inbox item %(id)s") % {"id": repr(item_id)})
        existed = set(store.companies)
        try:
            slug, it = bcc.assign(store, inbox, item_id, company, first_name, last_name)
        except ValidationError as exc:
            return home_page(request, status_code=400, errors=exc.errors)
        note = "" if slug in existed else (
            _(" (new company %(name)s)") % {"name": store.get(slug).name})
        from . import assist  # after-contact suggestions: "" and no AI call when off
        after = assist.after_logged(store, config, [(slug, it.id)], jobs=app.state.jobs,
                                    enricher=app.state.enricher)
        note += f"; {after}" if after else ""
        return flashed("/", _("Logged at %(where)s") % {"where": f"{slug}/{it.contact}"} + note,
                       anchor="to-file")

    @app.post("/inbox/{item_id}/discard")
    def inbox_discard(request: Request, item_id: str):
        try:
            item = bcc.discard(store, inbox, item_id)
        except ValidationError:
            raise HTTPException(status_code=404,
                                detail=_("unknown inbox item %(id)s") % {"id": repr(item_id)})
        return flashed("/", _("Discarded %(address)s") % {"address": item.address},
                       anchor="to-file")

    # --------------------------------------------------------------- routines
    # routines.toml (hermitcrm/routines.py): a preview page per routine, on/off,
    # "Try the AI on the first one", and closing the drafts shown on Home. The
    # hub at /yours lists them; these pages are where its links go.

    def need_routine(name: str):
        loaded = routines.load(root, config)
        if name not in loaded.names:
            raise HTTPException(status_code=404,
                                detail=_("unknown routine %(name)s") % {"name": repr(name)})
        return loaded, loaded.get(name)

    def routine_page(request: Request, name: str, status_code: int = 200, **extra):
        loaded, routine = need_routine(name)
        state = routines.read_state(root).get(name)
        ctx = {"name": name, "routine": routine,
               "problems": routines.problems_for(loaded, name),
               "last_run": routines.last_run_text(state),
               "waiting": [d for d in routines.drafts(root) if d.routine == name],
               "picks": [], "brief": None, "tried": None, "tried_pick": None,
               "try_error": "", "ai_problem": ""}
        if routine is not None:
            ctx["description"] = routines.describe(routine, config)
            if routine.action == "draft":
                ctx["ai_problem"] = routines.ai_problem(app.state.enricher)
            try:
                if routine.action == "brief":
                    ctx["brief"] = routines.make_brief(store, config, store.now())
                    ctx["routine_briefs"] = [{"title": routine.title, "name": name,
                                              **ctx["brief"]}]
                else:
                    ctx["picks"] = routines.select(store, routine, config)
            except Exception as exc:  # the page still says what the routine is
                logger.exception("routine preview %s failed", name)
                ctx["try_error"] = _("Preview failed: %(reason)s") \
                    % {"reason": f"{type(exc).__name__}: {exc}"}
        ctx.update(extra)
        return render(request, "routine.html", ctx, status_code=status_code)

    @app.get("/yours/routines", response_class=HTMLResponse)
    def routines_index(request: Request):
        loaded = routines.load(root, config)
        state = routines.read_state(root)
        valid = {r.name: r for r in loaded.routines}
        rows = [{"name": n, "routine": valid.get(n),
                 "last_run": routines.last_run_text(state.get(n))} for n in loaded.names]
        drafting = any(r.action == "draft" for r in loaded.routines)
        return render(request, "routines.html", {
            "present": loaded.present, "rows": rows, "problems": loaded.errors,
            "ai_problem": routines.ai_problem(app.state.enricher) if drafting else "",
            "waiting": len(routines.drafts(root))})

    @app.get("/yours/routines/{name}", response_class=HTMLResponse)
    def routine_preview(request: Request, name: str):
        return routine_page(request, name)

    @app.post("/yours/routines/{name}/on")
    def routine_on(request: Request, name: str, csrf_token: str = Form("")):
        return routine_switch(request, name, "on", csrf_token)

    @app.post("/yours/routines/{name}/off")
    def routine_off(request: Request, name: str, csrf_token: str = Form("")):
        return routine_switch(request, name, "off", csrf_token)

    def routine_switch(request: Request, name: str, switch: str, csrf_token: str):
        """Flip `paused` in routines.toml (that one line), one commit."""
        check_csrf(csrf_token)
        need_routine(name)
        try:
            changed = routines.set_paused(store, name, switch == "off", config)
        except routines.RoutineError as exc:
            return routine_page(request, name, status_code=400, try_error=str(exc))
        if switch == "on":
            text = _("On: it runs every morning after the daily sync. Drafts appear on "
                     "Home; nothing is sent.") if changed else _("Already on.")
        else:
            text = _("Paused: it no longer runs.") if changed else _("Already paused.")
        return flashed(f"/yours/routines/{name}", text)

    @app.post("/yours/routines/{name}/try", response_class=HTMLResponse)
    async def routine_try(request: Request, name: str, csrf_token: str = Form("")):
        check_csrf(csrf_token)
        loaded, routine = need_routine(name)
        if routine is None or routine.action != "draft":
            return routine_page(request, name, status_code=400,
                                try_error=_("Only a routine that drafts, with no problems, "
                                            "can try the AI."))
        enricher = app.state.enricher.with_tier("medium")
        try:
            pick, answer = await run_in_threadpool(routines.try_first, store, routine,
                                                   enricher, config)
        except routines.RoutineError as exc:  # no AI CLI set up
            return routine_page(request, name, status_code=400,
                                try_error=_("Cannot try the AI: %(reason)s") % {"reason": exc})
        except (routines.Rejected, EnrichError) as exc:
            return routine_page(request, name, status_code=502,
                                try_error=_("The AI did not give a usable draft: %(reason)s")
                                % {"reason": exc})
        if pick is None:
            return routine_page(request, name,
                                try_error=_("Nothing to try: nobody would get a draft now."))
        return routine_page(request, name, tried=answer, tried_pick=pick)

    @app.post("/yours/routines/{name}/drafts/{draft_id}/{what}")
    def routine_draft_close(request: Request, name: str, draft_id: str, what: str,
                            csrf_token: str = Form(""), subject: str = Form(""),
                            body: str = Form(""), back: str = Form("")):
        """"I sent it" logs the draft (as edited) as an outbound message; Discard
        drops it. Either way one commit, and the routine will not write it again."""
        check_csrf(csrf_token)
        if what not in ("sent", "discard"):
            raise HTTPException(status_code=404,
                                detail=_("unknown action %(action)s") % {"action": repr(what)})
        draft = routines.get_draft(root, draft_id)
        if draft is None or draft.routine != name:
            raise HTTPException(status_code=404,
                                detail=_("unknown draft %(draft)s") % {"draft": repr(draft_id)})
        back = safe_back(back, "/")
        sent = what == "sent"
        if sent and not body.strip():
            return flashed(back, _("Not logged: the message is empty."),
                           anchor="routine-drafts")
        try:
            routines.close_draft(store, draft_id, sent=sent,
                                 subject=subject if sent else None,
                                 body=body if sent else None)
        except ValidationError as exc:
            return flashed(back, _("Not logged: %(reason)s")
                           % {"reason": "; ".join(exc.errors.values())},
                           anchor="routine-drafts")
        company = store.get(draft.company)
        contact = company.contacts.get(draft.contact) if company else None
        who = contact.name if contact else (company.name if company else draft.record)
        return flashed(back, _("Logged the message to %(name)s as sent") % {"name": who}
                       if sent else _("Draft for %(name)s discarded") % {"name": who},
                       anchor="routine-drafts")

    # ---------------------------------------------------------------- outreach
    # The Outreach page (spec part 04): build a batch, review each card, mark it
    # ready, skip or send it by hand. Every write is outreach.py's (one commit
    # per step); this layer reads forms and renders. A batch is built one
    # contact per request, so cards appear as they finish with no background
    # work: the page sends the next request itself while `left` > 0.

    # Replies to interest first: that is where deals leak. Its tab holds the
    # replies owed (outreach.replies) and the open reply-to-interest drafts;
    # Drafts holds the first touches.
    OUTREACH_TABS = (("replies", N_("Replies to interest"), ("researching", "drafted")),
                     ("follow-ups", N_("Follow-ups"), ("researching", "drafted")),
                     ("drafts", N_("Drafts"), ("researching", "drafted")),
                     ("ready", N_("Ready"), ("ready", "failed")),
                     ("scheduled", N_("Scheduled"), ("planned", "queued")),
                     ("sent", N_("Sent"), ("sent", "logged")),
                     ("skipped", N_("Skipped"), ("skipped",)))

    OUTREACH_KIND_TAB = {outreach.REPLY: "replies", outreach.FOLLOW_UP: "follow-ups"}

    def in_tab(item, tab: str) -> bool:
        states = next(s for t, _, s in OUTREACH_TABS if t == tab)
        if tab in ("replies", "follow-ups", "drafts"):
            return item.state in states and OUTREACH_KIND_TAB.get(item.kind, "drafts") == tab
        return item.state in states

    # A sequence's mail is not a draft to edit or a ready card to schedule: it is
    # approved and released with its enrolment. Its open states show on the
    # Scheduled tab only (a manual email step on its day: "yours to send").
    SEQUENCE_HIDDEN_TABS = ("replies", "follow-ups", "drafts", "ready")

    def on_tab(item, tab: str) -> bool:
        if item.enrolment:
            if tab in SEQUENCE_HIDDEN_TABS:
                return False
            if tab == "scheduled":
                return item.state in ("planned", "queued", "ready", "failed")
        return in_tab(item, tab)

    def outreach_tab(item) -> str:
        return next((t for t, _, _ in OUTREACH_TABS if on_tab(item, t)), "scheduled")

    def outreach_where(text: str) -> list[str]:
        """The filter box: conditions separated by ";" (`stage=prospect;
        country=DE`), each as `hermitcrm outreach --where` takes it."""
        return [part.strip() for part in str(text or "").split(";") if part.strip()]

    def outreach_card(item, known: dict | None = None) -> dict:
        company = store.get(item.company)
        contact = company.contacts.get(item.contact) if company is not None else None
        fit_field = str(config.get("outreach_fit_field")
                        or outreach.CONFIG_DEFAULTS["outreach_fit_field"])
        reply = next((i for i in company.interactions if i.id == item.reply_to), None) \
            if company is not None and item.reply_to else None
        proposals = [(k, v) for k, v in sorted(item.proposals.items())
                     if outreach.proposal_open(company, contact, k)]
        shown = (notes.card(company, item.contact, item, store.today())
                 if company is not None and contact is not None else
                 {"rows": [], "newer": 0, "legacy": []})
        return {"item": item, "company": company, "contact": contact,
                "proposals": proposals, "notes": shown,
                "fit": outreach.fit_value(company, fit_field) if company else None,
                "fit_field": fit_field, "reply": reply,
                "steps": outreach.edit_steps(item),
                "followed": followed_lessons(item),
                "modeled": modeled_on(item, known)}

    def modeled_on(item, known: dict | None) -> list[dict]:
        """The 'Modeled on' line of a card: the earlier messages that were
        shown to the drafter as examples (`exemplars_used`), each a label and a
        link. Empty when none were, or when the index cannot be read."""
        if not getattr(item, "exemplars_used", None) or known is None:
            return []
        try:
            return [{"label": label, "url": f"/outreach?tab={outreach_tab(other)}#item-{other.id}"}
                    for label, other_id in exemplars.model_label(store, item.exemplars_used, known)
                    for other in [outreach.get_item(root, other_id)] if other is not None]
        except Exception:
            logger.exception("could not build the Modeled on line")
            return []

    def exemplar_index_for(shown) -> dict | None:
        """The exemplar index by id, built once for a page and only when a shown
        card has examples to label."""
        if not any(getattr(i, "exemplars_used", None) for i in shown):
            return None
        try:
            return {e.id: e for e in exemplars.index(store, config=config)}
        except Exception:
            logger.exception("could not build the exemplar index")
            return None

    def followed_lessons(item) -> dict:
        """The lessons that were in the draft's prompt (`lessons_used`): how many,
        and the texts of those the playbook still has (a retired one is counted
        but cannot be shown)."""
        ids = list(getattr(item, "lessons_used", None) or [])
        if not ids:
            return {"count": 0, "texts": []}
        try:
            known = {x.id: x.text for x in learning.lessons(root, item.approach)}
        except Exception:   # a playbook that does not load: show the count only
            known = {}
        return {"count": len(ids), "texts": [known[i] for i in ids if i in known]}

    def since_last_time() -> str:
        """The Outreach header line (learning.since_line), "" with too little
        to say or when learning cannot be read: the page never depends on it."""
        try:
            sigs = learning.signals(store, config=config)
            cutoff = (store.today() - timedelta(days=14)).isoformat()
            fresh = sum(1 for p in learning.proposals(root, status="accepted")
                        if str(p.decided or "")[:10] >= cutoff)
            return learning.since_line(learning.trend(sigs, 3), fresh)
        except Exception:
            logger.exception("could not build the Since last time line")
            return ""

    def outreach_replies(every) -> list:
        """The replies owed for the Replies tab, each with its open item (if
        any). A reply you or the AI found not interested is listed last."""
        open_by = {i.record: i for i in every if i.is_open}
        rows = [{"reply": r, "item": open_by.get(r.record)} for r in outreach.replies(store)]
        rows.sort(key=lambda row: row["reply"].verdict == "not-interested")
        return rows

    def outreach_due(every) -> list:
        """The follow-ups due that have no open item yet, oldest first (the
        radar's "waiting on them", per person)."""
        open_by = {i.record for i in every if i.is_open}
        return [f for f in outreach.due_followups(store, config=config)
                if f"{f.company.slug}/{f.contact.slug}" not in open_by]

    def outreach_ai_problem(tier: str = "medium") -> str:
        enricher = app.state.enricher.with_tier(tier)
        if not enricher.available:
            return _("The AI CLI is not available: %(reason)s") \
                % {"reason": enricher.unavailable_reason()}
        return routines.ai_problem(enricher)

    def outreach_level() -> str:
        """The folder's research level (`outreach_research`), scrape unless it names
        another one that exists."""
        level = str(config.get("outreach_research") or "").strip().lower()
        return level if level in outreach.LEVELS else "scrape"

    def outreach_form(params) -> dict:
        try:
            limit = int(params.get("limit") or 0)
        except ValueError:
            limit = 0
        default_limit = int(config.get("outreach_batch_size")
                            or outreach.CONFIG_DEFAULTS["outreach_batch_size"])
        try:
            left = max(0, int(params.get("left") or 0))
        except ValueError:
            left = 0
        channel = params.get("channel", "email")
        kind = params.get("kind", "")
        level = params.get("research", "")
        raw = params.getlist("include_closed") if hasattr(params, "getlist") \
            else params.get("include_closed") or []
        include = sorted({r.strip() for r in ([raw] if isinstance(raw, str) else raw)
                          if isinstance(r, str) and r.count("/") == 1 and r.strip()})
        return {"where": params.get("where", ""), "include": include,
                "research": level if level in outreach.LEVELS else outreach_level(),
                "kind": kind if kind in outreach.BUILT_KINDS and kind != outreach.REPLY
                else outreach.FIRST_TOUCH,
                "channel": channel if channel in outreach.CHANNELS else "email",
                "limit": limit if limit > 0 else default_limit,
                "strong": params.get("strong", "") in ("1", "on", "true"),
                "left": left, "batch": params.get("batch", ""),
                "approach": params.get("approach", "").strip()}

    def outreach_query(form: dict, **extra) -> str:
        values = {"where": form["where"], "channel": form["channel"],
                  "limit": form["limit"], "strong": "1" if form["strong"] else "",
                  "left": form["left"] or "", "batch": form["batch"],
                  "approach": form["approach"],
                  "kind": form["kind"] if form["kind"] != outreach.FIRST_TOUCH else "",
                  "research": form["research"] if form["research"] != outreach_level()
                  else "",
                  "include_closed": form["include"],
                  **extra}
        return urlencode({k: v for k, v in values.items() if v not in ("", None, 0, [])},
                         doseq=True)

    def outreach_generate(value: str, every: list, params=None):
        """The Generate panel of /outreach?contact=<company>/<contact>: None unless
        both exist. Nothing here runs the AI or writes. `params`: the page's query;
        with `refused=1` (a build the engine refused, sent back here) the panel
        keeps what was chosen and says what can be overridden."""
        slug, _sep, cslug = (value or "").partition("/")
        company = store.get(slug) if slug and cslug and "/" not in cslug else None
        contact = company.contacts.get(cslug) if company is not None else None
        if contact is None:
            return None
        open_item = next((i for i in every if i.is_open and i.company == slug
                          and i.contact == cslug), None)
        params = params if params is not None else {}
        refusal, form = None, outreach_form(params)
        refused = params.get("refused") == "1"
        # A refused build comes back with its draft type as it was (a reply included).
        asked = params.get("kind", "")
        kind = asked if asked in outreach.BUILT_KINDS else outreach.FIRST_TOUCH
        if refused and open_item is None:
            try:   # the same pick again, no AI and no writes: the reason is not taken
                found = outreach.select(   # from the address
                    store, kind=kind, channel=form["channel"],
                    approach=form["approach"], contacts=[f"{slug}/{cslug}"], config=config)
            except outreach.OutreachError:
                found = None
            cand = found.excluded[0] if found is not None and found.excluded else None
            if cand is not None and cand.overridable:
                refusal = {"reason": cand.reason, "lifts": cand.lifts}
        return {"company": company, "contact": contact, "record": f"{slug}/{cslug}",
                "refusal": refusal,
                "pick": {"signal": params.get("signal", ""),
                         "language": params.get("language", ""),
                         "note": params.get("note", "")[:OUTREACH_NOTE_CARRY]},
                "kind": (kind if refused
                         else outreach.kind_for(store, company, contact, config=config)),
                "language": messaging.draft_language(company, contact,
                                                     messages=app.state.messages),
                "notes": notes.rows(company, cslug, store.today()),
                # An approach whose framework leads with a gap cannot get one from
                # research; with a fresh gap note in hand the panel skips research.
                "gap_approaches": outreach.gap_approaches(root),
                "gap_ready": outreach.has_fresh_gap(company, cslug, store.today()),
                "stage_note": ("" if store.stages.is_open(company.stage) else
                               _("%(company)s is %(stage)s, so a first touch or "
                                 "follow-up here is drafted on purpose: the card carries a "
                                 "warning, and you decide if it goes out. A reply to someone "
                                 "who wrote to you needs no warning.")
                               % {"company": company.name, "stage": company.stage}),
                "open_item": open_item,
                "open_tab": outreach_tab(open_item) if open_item else ""}

    @app.get("/outreach", response_class=HTMLResponse)
    def outreach_page(request: Request):
        params = request.query_params
        form = outreach_form(params)
        tab = params.get("tab", "drafts")
        if tab not in {t for t, _, _ in OUTREACH_TABS}:
            tab = "drafts"
        every = outreach.items(root)
        shown = [i for i in every if on_tab(i, tab)]
        if tab in ("drafts", "replies"):   # the oldest draft first: review in the order built
            shown.reverse()
        elif tab == "scheduled":           # the next to go out first
            shown.sort(key=lambda i: (i.send_at is None, i.send_at or datetime.max, i.id))
        reply_rows = outreach_replies(every)
        waiting = [r for r in reply_rows if r["item"] is None
                   and (r["reply"].interested or r["reply"].to_confirm)]
        due_rows = outreach_due(every)
        counts = {t: sum(1 for i in every if on_tab(i, t)) for t, _, _ in OUTREACH_TABS}
        counts["replies"] += len(waiting)
        counts["follow-ups"] += len(due_rows)
        send_on = bool(config.get("send_enabled"))
        send_info = send_strip(send_on)
        schedule_preview, schedule_error = None, ""
        if send_on and tab == "ready" and params.get("schedule") == "all":
            try:
                found = sendqueue.schedule_all_ready(store, dry_run=True)
                schedule_preview = {
                    "rows": [{"item": i, "at": found.times.get(i.id),
                              "who": next((c.name for c in [
                                  (store.get(i.company).contacts.get(i.contact)
                                   if store.get(i.company) else None)] if c), i.contact)}
                             for i in found.scheduled],
                    "refused": list(found.refused.items())}
            except (outreach.OutreachError, send.SendError) as exc:
                schedule_error = str(exc)
        preview, preview_error = None, ""
        if params.get("preview"):
            try:
                preview = outreach.select(store, where=outreach_where(form["where"]),
                                          channel=form["channel"], kind=form["kind"],
                                          limit=form["limit"], approach=form["approach"],
                                          config=config, include_closed=form["include"])
            except outreach.OutreachError as exc:
                preview_error = str(exc)
        fix_request = adjust.filter_help_request("Outreach", form["where"],
                                                 preview_error) if preview_error else ""
        note_requests = [adjust.filter_help_request("Outreach", form["where"], n)
                         for n in (preview.notes if preview else [])]
        ready, gate = outreach._ready_approaches(root)
        gen = outreach_generate(params.get("contact", ""), every, params)
        if (gen and not gen["open_item"] and "research" not in params
                and params.get("refused") != "1"   # a refused pick keeps what was chosen
                and form["approach"] in gen["gap_approaches"] and gen["gap_ready"]):
            form = {**form, "research": outreach.NO_RESEARCH}   # the gap is already in the notes
        known = exemplar_index_for(shown)
        about = {i.id: outreach.about_for_item(root, i) for i in shown
                 if i.state in ("drafted", "ready")}   # the cards that show the line
        return render(request, "outreach.html", {
            "approaches": [a.name for a in ready],
            "tabs": [(t, i18n.gettext(label), counts[t]) for t, label, _ in OUTREACH_TABS
                     if t != "scheduled" or send_on or counts[t]],
            "send": send_info, "send_on": send_on, "li": linkedin_strip(),
            "schedule_preview": schedule_preview, "schedule_error": schedule_error,
            "ready_email": sum(1 for i in every if i.state == "ready" and i.channel == "email"),
            "tab": tab, "cards": [outreach_card(i, known) for i in shown],
            "gen": gen,
            "reply_rows": [r for r in reply_rows if r["item"] is None] if tab == "replies"
            else [],
            "due_rows": due_rows if tab == "follow-ups" else [],
            "done_rows": outreach.done_followups(store, config=config)
            if tab == "follow-ups" else [],
            "nudge_days": outreach.nudge_days(config),
            "replies_waiting": len(waiting),
            "replies_unchecked": sum(1 for r in reply_rows if r["reply"].unchecked),
            "form": form, "preview": preview, "preview_error": preview_error,
            "fix_request": fix_request, "note_requests": note_requests,
            "gate": gate, "ai_problem": outreach_ai_problem(),
            "skip_reasons": outreach.MANUAL_SKIP_REASONS,
            "channels": outreach.CHANNELS, "levels": outreach.LEVELS,
            "built_levels": outreach.BUILT_LEVELS,
            "ai_web_problem": app.state.enricher.web_only_problem(),
            "critic_scores": outreach.CRITIC_SCORES, "about": about,
            "continue_query": outreach_query(form) if form["left"] else "",
            "since_line": since_last_time(),
            "edit_tags": outreach.EDIT_TAGS,
            "chip_words": outreach.REASON_CHIP_WORDS,
        })

    @app.post("/outreach/build")
    async def outreach_build(request: Request, csrf_token: str = Form(""),
                             where: str = Form(""), channel: str = Form("email"),
                             limit: str = Form(""), strong: str = Form(""),
                             left: str = Form(""), batch: str = Form(""),
                             contact: str = Form(""), back: str = Form(""),
                             kind: str = Form(outreach.FIRST_TOUCH),
                             approach: str = Form(""), research: str = Form(""),
                             signal: str = Form(""), note: str = Form(""),
                             language: str = Form(""), override: str = Form(""),
                             include_closed: list[str] = Form([])):
        """Research and draft. Without `contact` ("Build queue"): one background job
        builds the whole batch, one draft (one commit) per contact, and /jobs/<id>
        shows "n of total". `contact` ("company/contact"): the Generate panel (with
        its signal, note and language), or a reply on the Replies tab (`kind`
        reply-to-interest), drafted in this request as before.
        `override=1` (the panel's Generate anyway) lifts a refusal that is a judgement
        (the approach's ideal customer), for that one contact only."""
        check_csrf(csrf_token)
        building = None if contact else next(
            (j for j in app.state.jobs.active() if j.kind == "outreach-batch" and j.active),
            None)
        if building is not None:   # two batches at once would pick the same people
            return flashed(f"/jobs/{building.id}",
                           _("A batch is already building: here is "
                             "its progress. Start the next one when it is done."))
        if kind not in outreach.BUILT_KINDS or (kind == outreach.REPLY and not contact):
            kind = outreach.FIRST_TOUCH
        form = outreach_form({"where": where, "channel": channel, "limit": limit,
                              "strong": strong, "left": left, "batch": batch,
                              "approach": approach, "kind": kind, "research": research,
                              "include_closed": include_closed})
        if not left.strip():   # the first click: the whole batch is still to build
            form["left"] = form["limit"]
        back = safe_back(back, "/outreach") if contact else "/outreach"
        stop = {**form, "left": 0}
        try:
            level = outreach.research_level(config, form["research"])
            selection = await run_in_threadpool(      # its warnings are saved on the item
                i18n.english()(outreach.select), store, where=outreach_where(form["where"]),
                channel=form["channel"], kind=kind, limit=1 if contact else form["left"],
                approach=form["approach"],
                contacts=[contact] if contact else None, config=config,
                include_closed=form["include"], override=override == "1" and bool(contact))
        except outreach.OutreachError as exc:
            return flashed(back if contact else f"/outreach?{outreach_query(stop)}",
                           _("Not built: %(reason)s") % {"reason": exc})
        if selection.gate:
            return flashed(back, _("Not built: %(reason)s") % {"reason": selection.gate})
        if not selection.picked and contact and selection.excluded:
            cand = selection.excluded[0]
            text = _("Not built: %(reason)s.") % {"reason": i18n.stored(cand.reason)}
            if cand.overridable:   # back to the panel with what was chosen, and the button
                # `kind` is carried as typed: the page form turns a reply into a first touch.
                carry = outreach_query(stop, contact=contact, language=language,
                                       signal=signal, note=note.strip()[:OUTREACH_NOTE_CARRY],
                                       kind="" if kind == outreach.FIRST_TOUCH else kind,
                                       refused="1")
                # No flash: the panel's own box (at its top) says the reason once,
                # with the button; a banner above it would be the same warning twice.
                return goto(f"/outreach?{carry}")
            if cand.never_lifted:
                text += _(" This cannot be overridden: do-not-contact, the suppression list "
                          "and disqualifier tags are never lifted.")
            return flashed(back, text)
        if not selection.picked:
            why = ""
            if selection.stage_left_out and not contact:   # nothing else to draft: say why
                n = len(selection.stage_left_out)
                why += (_(" (%(count)s left out because their company is not open; Preview "
                          "lists them and lets you include them on purpose)") % {"count": n})
            done = (_("Nothing to build") if not form["batch"]
                    else _("Batch done: nobody else to draft"))
            return flashed(back if contact else f"/outreach?{outreach_query(stop)}",
                           f"{done}{why}.")
        tier = "strong" if form["strong"] else "medium"
        blocked = outreach_ai_problem(tier)
        if blocked:
            return flashed(back, _("Not built: %(reason)s") % {"reason": blocked})
        enricher = app.state.enricher.with_tier(tier)
        if level == "ai-web" and enricher.web_only_problem():
            return flashed(back,
                           _("Not built: %(reason)s") % {"reason": enricher.web_only_problem()})
        pick = ""
        if contact:   # the Generate panel: what you checked by hand becomes notes first
            if language in messaging.language_names(app.state.messages):
                pick = language
            who = selection.picked[0]
            said = ([f"Signal (LinkedIn insights, checked {store.today():%Y-%m-%d}): {signal}."]
                    if signal and signal in messaging.SIGNALS else [])
            said += [note.strip()] if note.strip() else []
            try:
                for text in said:
                    await run_in_threadpool(notes.add_note, store, who.company.slug,
                                            who.contact.slug, text)
            except outreach.OutreachError as exc:
                return flashed(back, _("Not built: %(reason)s") % {"reason": exc})
        researcher = outreach.researcher_for(
            level, enricher, fetcher=getattr(app.state, "outreach_fetcher", None),
            today=store.today(), timeout=float(config.get("fetch_timeout", 10)),
            escalate=True)
        drafter = outreach.AIDrafter(store, enricher, config)
        critic = outreach.AICritic(store, enricher)
        batch_id = form["batch"] or f"{store.now():%Y-%m-%dT%H%M}-{form['channel']}"
        if not contact:
            return outreach_batch_job(selection, researcher, drafter, critic, form, batch_id)
        try:
            result = await run_in_threadpool(outreach.build, store, selection, researcher,
                                              drafter, config, None, batch_id, critic, pick)
        except outreach.OutreachError as exc:
            return flashed(back, _("Not built: %(reason)s") % {"reason": exc})
        item = result.items[0]
        line = (_("%(who)s: drafted") % {"who": selection.picked[0].who}
                if item.state == "drafted" else
                _("%(who)s: skipped (%(reason)s)")
                % {"who": selection.picked[0].who, "reason": item.skip_note})
        remaining = 0 if contact else max(0, form["left"] - 1)
        # The panel's pick is for this one person: it is not carried into the batch bar.
        query = outreach_query({**form, "left": remaining, "batch": batch_id,
                                **({"approach": ""} if contact else {})},
                               tab=outreach_tab(item))
        if remaining:
            line += _(". Building the next one (%(count)s left)…") % {"count": remaining}
        return flashed(f"/outreach?{query}", line, anchor=f"item-{item.id}")

    def outreach_batch_job(selection, researcher, drafter, critic, form: dict,
                           batch_id: str) -> RedirectResponse:
        """Start the job that builds every picked contact of a batch: the same
        `outreach.build` the one-contact path calls, once per person, so each draft is
        still its own commits. One contact failing is a line in the result; the
        batch goes on with the next."""
        picked = list(selection.picked)
        total = len(picked)
        left_out = len(selection.stage_left_out)

        def build_all(report):
            lines, drafted, tab = [], 0, ""
            for n, cand in enumerate(picked):
                report(_("Drafting for %(who)s") % {"who": cand.who}, done=n, total=total)
                try:
                    one = outreach.build(store, dataclasses.replace(selection, picked=[cand]),
                                         researcher, drafter, config, None, batch_id, critic)
                except Exception as exc:   # this contact only: the batch goes on
                    if not isinstance(exc, (outreach.OutreachError, EnrichError)):
                        logger.exception("batch %s: building %s failed", batch_id, cand.who)
                    lines.append(_("%(who)s: not built (%(reason)s)")
                                 % {"who": cand.who, "reason": exc})
                    continue
                item = one.items[0]
                if item.state == "drafted":
                    drafted += 1
                    tab = tab or outreach_tab(item)
                lines.append(_("%(who)s: drafted") % {"who": cand.who}
                             if item.state == "drafted" else
                             _("%(who)s: skipped (%(reason)s)")
                             % {"who": cand.who, "reason": item.skip_note})
                report(f"{cand.who}: {item.state}", done=n + 1, total=total)
            if left_out:
                lines.append(_("%(count)s left out because their company is not open; "
                               "Preview lists them and lets you include them on purpose.")
                             % {"count": left_out})
            query = outreach_query({**form, "left": 0, "batch": batch_id},
                                   tab=tab or "drafts")
            return {"lines": lines, "drafted": drafted, "link": f"/outreach?{query}",
                    "link_text": _("Review the drafts") if drafted else _("Open Outreach")}

        job = app.state.jobs.start(
            "outreach-batch",
            ngettext("Build %(count)s %(channel)s draft",
                     "Build %(count)s %(channel)s drafts", total)
            % {"count": total, "channel": form["channel"]},
            build_all, back="/outreach", params={"batch": batch_id})
        return goto(f"/jobs/{job.id}")

    @app.post("/outreach/note")
    async def outreach_contact_note(csrf_token: str = Form(""), contact: str = Form(""),
                                    note: str = Form(""), back: str = Form("")):
        """A note about a person from the Generate panel: the same note you would add
        on their page, used by the next draft."""
        check_csrf(csrf_token)
        slug, _sep, cslug = contact.partition("/")
        back = safe_back(back, "/outreach")
        try:
            await run_in_threadpool(notes.add_note, store, slug, cslug, note)
        except outreach.OutreachError as exc:
            return flashed(back, str(exc))
        return flashed(back, _("Note saved. It is on their page and the next draft uses it."))

    @app.post("/outreach/replies/check")
    async def outreach_check_replies(request: Request, csrf_token: str = Form("")):
        """Check replies: the AI (no tools) judges each reply owed that was not
        logged as interested nor checked before. One commit; you confirm."""
        check_csrf(csrf_token)
        blocked = outreach_ai_problem()
        if blocked:
            return flashed("/outreach?tab=replies",
                           _("Not checked: %(reason)s") % {"reason": blocked})
        result = await run_in_threadpool(outreach.check_replies, store,
                                         app.state.enricher.with_tier("medium"))
        found = sum(1 for r in result.checked if r.verdict == "interested")
        text = (ngettext("Checked %(count)s reply", "Checked %(count)s replies",
                         len(result.checked)) % {"count": len(result.checked)}
                + (_(": %(found)s looks interested. Confirm each one.") if found == 1
                   else _(": %(found)s look interested. Confirm each one.")) % {"found": found}
                if result.checked else _("No new replies to check."))
        if result.failed:
            text += (_(" %(count)s could not be checked (%(reason)s); try again later.")
                     % {"count": len(result.failed), "reason": result.failed[0][1]})
        return flashed("/outreach?tab=replies", text)

    @app.post("/outreach/followups/done")
    async def outreach_followup_done(request: Request, csrf_token: str = Form(""),
                                     followup: str = Form("")):
        """You followed this one up elsewhere, or let it go: it leaves the tab."""
        check_csrf(csrf_token)
        try:
            row = await run_in_threadpool(outreach.mark_followup_done, store, followup,
                                          None, config)
        except outreach.OutreachError as exc:
            return flashed("/outreach?tab=follow-ups", str(exc))
        return flashed("/outreach?tab=follow-ups",
                       _("%(name)s: marked done. It comes back only after a newer "
                         "message of yours goes unanswered; undo it under Done.")
                       % {"name": row.contact.name})

    @app.post("/outreach/followups/reopen")
    async def outreach_followup_reopen(request: Request, csrf_token: str = Form(""),
                                       followup: str = Form("")):
        """Take a done mark away: the row is back on the tab."""
        check_csrf(csrf_token)
        try:
            row = await run_in_threadpool(outreach.reopen_followup, store, followup,
                                          None, config)
        except outreach.OutreachError as exc:
            return flashed("/outreach?tab=follow-ups", str(exc))
        if row is None:   # it had moved on already: only the old mark is gone
            return flashed("/outreach?tab=follow-ups", _("Reopened."))
        return flashed("/outreach?tab=follow-ups",
                       _("%(name)s: back on the list.") % {"name": row.contact.name},
                       anchor=f"due-{row.interaction.id}")

    @app.post("/outreach/replies/confirm")
    async def outreach_confirm_reply(request: Request, csrf_token: str = Form(""),
                                     reply: str = Form(""), answer: str = Form("")):
        """You decide about one reply: interested (answer=yes) or not (no)."""
        check_csrf(csrf_token)
        if answer not in ("yes", "no"):
            raise HTTPException(status_code=400, detail=_("answer yes or no"))
        try:
            found = await run_in_threadpool(outreach.confirm_reply, store, reply,
                                            answer == "yes")
        except outreach.OutreachError as exc:
            return flashed("/outreach?tab=replies", str(exc))
        text = (_("%(name)s: interested. Draft a reply when you are ready.")
                % {"name": found.contact.name} if found.interested
                else _("%(name)s: not interested.") % {"name": found.contact.name})
        return flashed("/outreach?tab=replies", text, anchor=f"reply-{found.interaction.id}")

    def send_strip(on: bool) -> dict:
        """The numbers on the strip at the top of the Outreach page."""
        if not on:
            return {"enabled": False}
        try:
            info = sendqueue.status(store, send.settings_from_config(config))
            info["line"] = sendqueue.strip_line(info)
            return info
        except Exception as exc:
            logger.exception("could not read the sending status")
            return {"enabled": True,
                    "line": _("Email: could not read the status (%(reason)s)") % {"reason": exc},
                    "paused": False, "paused_by": "", "missing": "", "queued": 0,
                    "sent_today": 0, "cap": 0, "next": None, "overdue": 0}

    @app.post("/outreach/send/pause")
    def outreach_send_pause(csrf_token: str = Form("")):
        """The kill switch: effective from the next tick."""
        check_csrf(csrf_token)
        sendqueue.pause(store)
        config_reloaded()
        return flashed("/outreach", _("Sending is paused. Nothing goes out from the next "
                                      "tick; Resume lifts it."))

    @app.post("/outreach/send/resume")
    def outreach_send_resume(csrf_token: str = Form(""), mailbox: str = Form("")):
        """Resume: everything, or (`mailbox`) one mailbox of a list."""
        check_csrf(csrf_token)
        try:
            lifted = sendqueue.resume(store, mailbox.strip())
        except outreach.OutreachError as exc:
            return flashed("/outreach", _("Not resumed: %(reason)s") % {"reason": exc})
        config_reloaded()
        if lifted:
            return flashed("/outreach", _("Resumed: %(items)s.") % {"items": "; ".join(lifted)})
        return flashed("/outreach",
                       _("Mailbox %(mailbox)s was not paused.") % {"mailbox": mailbox.strip()}
                       if mailbox.strip() else _("Sending was not paused."))

    @app.post("/outreach/schedule-all")
    async def outreach_schedule_all(csrf_token: str = Form("")):
        """Confirm the times the Ready tab showed: every ready email, in one go."""
        check_csrf(csrf_token)
        try:
            result = await run_in_threadpool(sendqueue.schedule_all_ready, store)
        except (outreach.OutreachError, send.SendError) as exc:
            return flashed("/outreach?tab=ready", _("Not scheduled: %(reason)s") % {"reason": exc})
        n = len(result.scheduled)
        text = ngettext("Scheduled %(count)s email.", "Scheduled %(count)s emails.", n) % {"count": n}
        if result.refused:
            text += _(" %(count)s could not be scheduled (see each card).") \
                % {"count": len(result.refused)}
        return flashed("/outreach?tab=scheduled" if result.scheduled else "/outreach?tab=ready",
                       text)

    # ------------------------------------------------------- LinkedIn session
    # Option A of spec part 08: nothing here talks to LinkedIn. The page copies the
    # text, opens the profile in a new tab and waits; the person sends it on
    # linkedin.com and says what happened. Hermit paces and logs.

    def linkedin_strip() -> dict:
        """The LinkedIn numbers on the Outreach strip; never raises."""
        try:
            cfg = linkedin.settings_from_config(config)
            have = linkedin.counters(store, store.now(), cfg)
            return {"invites_today": have.invites_today, "invites_per_day": cfg.invites_per_day,
                    "invites_week": have.invites_week, "invites_per_week": cfg.invites_per_week,
                    "messages_today": have.messages_today, "messages_per_day": cfg.messages_per_day,
                    "queue": len(linkedin.queue(store, store.now())), "ok": True}
        except Exception:
            logger.exception("could not read the LinkedIn counters")
            return {"ok": False}

    @app.get("/outreach/linkedin", response_class=HTMLResponse)
    def linkedin_page(request: Request):
        now = store.now()
        cfg = linkedin.settings_from_config(config)
        session = linkedin.Session.load(root)
        have = linkedin.counters(store, now, cfg, session)
        found = linkedin.next_card(store, now, cfg, session)
        ok, why = linkedin.can_start(session, now, cfg)
        card = found.card
        company = store.get(card.item.company) if card else None
        contact = company.contacts.get(card.item.contact) if company else None
        rows = []
        for row in linkedin.waiting(store, now):
            c = store.get(row["item"].company)
            row["contact"] = c.contacts.get(row["item"].contact) if c else None
            rows.append(row)
        return render(request, "outreach_linkedin.html", {
            "cfg": cfg, "have": have, "session": session, "card": card, "company": company,
            "contact": contact, "reason": found.reason, "wait": found.wait,
            "can_start": ok, "why_not": why, "waiting": rows, "reasons": linkedin.REASONS,
            "next_session": linkedin.next_session_at(session, cfg),
            "reminder_days": linkedin.WAITING_REMINDER_DAYS})

    @app.post("/outreach/linkedin/start")
    def linkedin_start(csrf_token: str = Form("")):
        check_csrf(csrf_token)
        try:
            linkedin.start(store, store.now(), linkedin.settings_from_config(config))
        except outreach.OutreachError as exc:
            return flashed("/outreach/linkedin", str(exc))
        return flashed("/outreach/linkedin", _("Session started. One card at a time: send it "
                                               "on LinkedIn yourself, then say what happened."))

    @app.post("/outreach/linkedin/end")
    def linkedin_end(csrf_token: str = Form("")):
        check_csrf(csrf_token)
        linkedin.end(store, store.now())
        return flashed("/outreach/linkedin", _("Session ended."))

    @app.post("/outreach/linkedin/{item_id}/{what}")
    async def linkedin_action(item_id: str, what: str, csrf_token: str = Form(""),
                              reason: str = Form("other"), note: str = Form("")):
        check_csrf(csrf_token)
        if what not in ("sent", "already", "not-connected", "failed", "accepted", "withdrawn"):
            raise HTTPException(status_code=404,
                                detail=_("unknown action %(action)s") % {"action": repr(what)})
        if outreach.get_item(root, item_id) is None:
            raise HTTPException(status_code=404, detail=_("unknown outreach item %(id)s") % {"id": repr(item_id)})
        now, cfg = store.now(), linkedin.settings_from_config(config)
        try:
            if what == "sent":
                await run_in_threadpool(linkedin.sent, store, item_id, now, cfg)
                text = (_("Logged: the message is on the contact exactly as you sent it.")
                        + ("" if linkedin.Session.load(root).active else _(" That was the last "
                                                                          "card of this session.")))
            elif what == "already":
                item = await run_in_threadpool(linkedin.already_connected, store, item_id, now,
                                               cfg)
                text = (_("Already connected: the card is now the message to send.") if item.pitch
                        else _("Already connected: this step of the sequence is skipped."))
            elif what == "not-connected":
                text = await run_in_threadpool(linkedin.not_connected, store, item_id, now, cfg)
            elif what == "failed":
                text = await run_in_threadpool(linkedin.couldnt_send, store, item_id, reason,
                                               note, now, cfg)
            elif what == "accepted":
                await run_in_threadpool(linkedin.accepted, store, item_id, now)
                text = (_("Accepted: their message is in the queue.")
                        if outreach.get_item(root, item_id).pitch else _("Accepted: noted."))
            else:
                await run_in_threadpool(linkedin.withdrawn, store, item_id, now)
                text = _("Withdrawn: it leaves the waiting list.")
        except (outreach.OutreachError, sequences.SequenceError) as exc:
            return flashed("/outreach/linkedin", str(exc))
        enrolment = outreach.get_item(root, item_id).enrolment
        if enrolment:          # a step done or skipped: the sequence moves on now
            await run_in_threadpool(lambda: seqrun.run(root, store=store, only=enrolment))
        return flashed("/outreach/linkedin", text)

    @app.post("/outreach/{item_id}/page")
    async def outreach_item_page(item_id: str, csrf_token: str = Form(""), url: str = Form(""),
                                 top: str = Form(""), about: str = Form(""), act: str = Form("")):
        """Add to research: what the bookmarklet read on the contact's own LinkedIn
        profile, as trimmed on the Add page, becomes findings on the card. One AI
        call (no tools); the page text itself is not kept."""
        check_csrf(csrf_token)
        item = outreach.get_item(root, item_id)
        if item is None:
            raise HTTPException(status_code=404, detail=_("unknown outreach item %(id)s") % {"id": repr(item_id)})
        back = f"/outreach?tab={outreach_tab(item)}"
        anchor = f"item-{item.id}"
        company = store.get(item.company)
        contact = company.contacts.get(item.contact) if company is not None else None
        if contact is None or not capture.same_profile(contact.linkedin, url):
            return flashed(back,
                           _("Not added: that page is not this contact's LinkedIn profile."),
                           anchor=anchor)
        blocked = outreach_ai_problem()
        if blocked:
            return flashed(back, _("Not added: %(reason)s") % {"reason": blocked}, anchor=anchor)
        text = capture.page_text({"top": top, "about": about, "act": act})
        try:
            item, added = await run_in_threadpool(
                outreach.add_page, store, item.id, scrape.profile_url(url), text,
                app.state.enricher.with_tier("medium"))
        except outreach.OutreachError as exc:
            return flashed(back, _("Not added: %(reason)s") % {"reason": exc}, anchor=anchor)
        say = (ngettext("Added %(count)s note from LinkedIn. Regenerate "
                        "to use them.", "Added %(count)s notes from LinkedIn. Regenerate "
                        "to use them.", added) % {"count": added} if added else
               _("Nothing usable on that page that the notes do not already have."))
        return flashed(f"/outreach?tab={outreach_tab(item)}", say, anchor=anchor)

    @app.post("/outreach/{item_id}/attach")
    async def outreach_attach(request: Request, item_id: str):
        """Add files to a draft or ready email: files chosen, dropped or pasted on the
        card, and/or "attach again" for a file already on the company."""
        form = await request.form()
        check_csrf(str(form.get("csrf_token") or ""))
        item = outreach.get_item(root, item_id)
        if item is None:
            raise HTTPException(status_code=404, detail=_("unknown outreach item %(id)s") % {"id": repr(item_id)})
        back, anchor = f"/outreach?tab={outreach_tab(item)}", f"files-{item.id}"
        try:
            incoming = await read_uploads(request, store.attachment_limit())
            reuse = [str(v) for v in form.getlist("reuse") if str(v).strip()]
            if not incoming and not reuse:
                raise outreach.OutreachError(_("choose a file to attach"))
            item = await run_in_threadpool(outreach.set_attachments, store, item.id,
                                           incoming, (), reuse)
        except (outreach.OutreachError, ValidationError) as exc:
            message = "; ".join(exc.errors.values()) if isinstance(exc, ValidationError) \
                else str(exc)
            return flashed(back, _("Not attached: %(reason)s") % {"reason": message},
                           anchor=anchor)
        n = len(incoming) + len(reuse)
        return flashed(f"/outreach?tab={outreach_tab(item)}",
                       ngettext("Attached %(count)s file.", "Attached %(count)s files.", n)
                       % {"count": n}, anchor=anchor)

    @app.post("/outreach/{item_id}/detach")
    async def outreach_detach(item_id: str, csrf_token: str = Form(""), file: str = Form("")):
        check_csrf(csrf_token)
        item = outreach.get_item(root, item_id)
        if item is None:
            raise HTTPException(status_code=404, detail=_("unknown outreach item %(id)s") % {"id": repr(item_id)})
        anchor = f"files-{item.id}"
        try:
            item = await run_in_threadpool(outreach.set_attachments, store, item.id,
                                           (), [file], ())
        except outreach.OutreachError as exc:
            return flashed(f"/outreach?tab={outreach_tab(item)}",
                           _("Not removed: %(reason)s") % {"reason": exc}, anchor=anchor)
        return flashed(f"/outreach?tab={outreach_tab(item)}", _("File taken off this email."),
                       anchor=anchor)

    OUTREACH_ACTIONS = ("check", "ready", "unready", "regenerate", "skip", "sent", "note",
                        "proposal", "schedule", "unschedule", "send-now", "front", "retry")

    @app.post("/outreach/{item_id}/{what}")
    async def outreach_action(request: Request, item_id: str, what: str,
                              csrf_token: str = Form(""), subject: str | None = Form(None),
                              body: str | None = Form(None), pitch: str | None = Form(None),
                              reason: str = Form(""), note: str = Form(""),
                              strong: str = Form(""), add: str = Form(""),
                              key: str = Form(""), tags: list[str] = Form([]),
                              disqualify: str = Form(""), back: str = Form("")):
        check_csrf(csrf_token)
        if what not in OUTREACH_ACTIONS:
            raise HTTPException(status_code=404,
                                detail=_("unknown action %(action)s") % {"action": repr(what)})
        item = outreach.get_item(root, item_id)
        if item is None:
            raise HTTPException(status_code=404, detail=_("unknown outreach item %(id)s") % {"id": repr(item_id)})
        anchor = f"item-{item.id}"
        tracked = len(item.edits)

        def edit_text(added: int, note: str) -> str:
            if added:
                return _(" The change is kept as a tracked edit.")
            return (_(" The text did not change, so the explainer was not kept.")
                    if " ".join((note or "").split()) else "")

        try:
            if what == "check":
                with i18n.english():              # saved as a flag on the item
                    why_not = outreach_ai_problem()   # "" when the AI can be asked
                item, found = await run_in_threadpool(
                    outreach.save_text, store, item.id, subject, body, pitch,
                    None if why_not else outreach.AICritic(store, app.state.enricher.with_tier("medium")),
                    config, why_not, note, tags=tags)
                text = (_("Saved. Checks passed.") if not found else
                        ngettext("Saved. %(count)s check still fails (see the card).",
                                 "Saved. %(count)s checks still fail (see the card).",
                                 len(found)) % {"count": len(found)})
                text += edit_text(len(item.edits) - tracked, note)
            elif what == "ready":
                item, found = await run_in_threadpool(
                    lambda: outreach.mark_ready(store, item_id, subject=subject, body=body,
                                                pitch=pitch, note=note, tags=tags))
                how = (_("Ready. Schedule it or send it now from the Ready tab.")
                       if config.get("send_enabled") and item.channel == "email" else
                       _("Ready to send. Send it yourself, then log it: logging it marks it sent."))
                text = (how + (_(" Warning: %(warnings)s.") % {"warnings": "; ".join(found)}
                               if found else "")
                        + edit_text(len(item.edits) - tracked, note))
            elif what == "unready":
                item = await run_in_threadpool(outreach.unready, store, item.id)
                text = _("Back to draft: edit it, then mark it ready again.")
            elif what == "regenerate":
                tier = "strong" if strong else "medium"
                blocked = outreach_ai_problem(tier)
                if blocked:
                    return flashed(f"/outreach?tab={outreach_tab(item)}",
                                   _("Not regenerated: %(reason)s") % {"reason": blocked},
                                   anchor=anchor)
                enricher = app.state.enricher.with_tier(tier)
                drafter = outreach.AIDrafter(store, enricher, config)
                item = await run_in_threadpool(outreach.redraft, store, item.id, drafter,
                                               config, outreach.AICritic(store, enricher),
                                               note)
                text = (_("Regenerated.") if item.state == "drafted" else
                        _("The AI gave no usable draft; skipped (%(reason)s).")
                        % {"reason": item.skip_note})
            elif what == "skip":
                moved = ""
                store.take_notices()
                if disqualify and (reason or "").strip().lower() == "bad-fit":
                    item, moved = await run_in_threadpool(
                        outreach.skip_and_disqualify, store, item.id, note)
                else:
                    item = await run_in_threadpool(outreach.skip, store, item.id, reason, note)
                text = (_("Skipped: %(reason)s.") % {"reason": item.skip_reason}
                        + (_(" %(company)s is now %(stage)s.")
                           % {"company": store.get(item.company).name, "stage": moved}
                           if moved else "")
                        + "".join(f" {n}." for n in store.take_notices()))
            elif what == "sent":
                item = await run_in_threadpool(outreach.mark_sent, store, item.id)
                text = _("Marked sent (nothing was logged).")
            elif what == "proposal":
                item = await run_in_threadpool(outreach.accept_proposal, store, item.id, key)
                text = _("Saved the %(key)s to the record.") % {"key": key}
            elif what == "schedule":
                result = await run_in_threadpool(sendqueue.schedule, store, [item.id])
                item = outreach.get_item(root, item.id) or item
                at = result.times.get(item.id)
                text = (_("Scheduled: it goes out %(weekday)s %(date)s, %(time)s.")
                        % {
                            "weekday": dateformat.weekday_short(at), "date": dateformat.fmt(at),
                           "time": f"{at:%H:%M}"}
                        if result.scheduled and at
                        else _("Scheduled, but there is no free slot in the next "
                               "%(days)s days.") % {"days": sendplan.HORIZON_DAYS}
                        if result.scheduled
                        else _("Not scheduled: %(reason)s.")
                        % {"reason": result.refused.get(item.id, _("unknown reason"))})
            elif what == "unschedule":
                item = await run_in_threadpool(sendqueue.unschedule, store, item.id)
                text = _("Unscheduled: back on the Ready tab.")
            elif what == "front":
                item = await run_in_threadpool(sendqueue.move_to_front, store, item.id)
                text = _("Moved to the front: it goes out %(weekday)s %(date)s, %(time)s.") % {
                    "weekday": dateformat.weekday_short(item.send_at),
                        "date": dateformat.fmt(item.send_at),
                    "time": f"{item.send_at:%H:%M}"}
            elif what == "retry":
                item = await run_in_threadpool(sendqueue.retry, store, item.id)
                text = _("Back on the Ready tab: schedule it or send it now.")
            elif what == "send-now":
                out = await run_in_threadpool(
                    lambda: send.send_now(store, item.id, smtp_factory=app.state.send_smtp,
                                          imap_factory=app.state.send_imap))
                item = out.item
                text = {"sent": _("Sent and logged."),
                        "recovered": _("It had already gone out; logged now."),
                        "held": _("Not sent: %(why)s") % {"why": out.detail} + ".",
                        "paused": _("Not sent: %(why)s") % {"why": out.detail},
                        "retry": out.detail,
                        "failed": _("Not sent: %(why)s") % {"why": out.detail},
                        }.get(out.kind, out.detail)
                if out.warnings:
                    text += _(" Warning: %(warnings)s.") % {"warnings": "; ".join(out.warnings)}
            else:   # note: what you know about them, kept on their page like any note
                if item.state != "drafted":
                    raise outreach.OutreachError(
                        _("%(id)s is %(state)s; only a drafted item can take a note")
                        % {"id": item.id, "state": item.state})
                await run_in_threadpool(notes.add_note, store, item.company, item.contact, add)
                text = _("Note saved. Regenerate to use it.")
        except (outreach.OutreachError, send.SendError) as exc:
            if back and what == "send-now":        # Send now on Today comes back there
                return flashed(safe_back(back, "/today"),
                               _("Not sent: %(why)s") % {"why": exc})
            return flashed(f"/outreach?tab={outreach_tab(item)}", str(exc), anchor=anchor)
        if back and what == "send-now":
            return flashed(safe_back(back, "/today"), text)
        return flashed(f"/outreach?tab={outreach_tab(item)}", text, anchor=anchor)

    # ---------------------------------------------------------------- learning
    # The Learning page (spec 2026-10-18-learning-approaches): the phase banner,
    # the efficiency trend, proposals to accept or reject, the lessons with their
    # scoreboard and the suggestion cards. Every write is learning.py's (one
    # commit each); this layer reads forms, renders, and turns an error into a
    # flash.

    def learning_pick(value: str) -> str:
        names = [a.name for a in playbook.load(root).approaches]
        value = (value or "").strip()
        return value if value in names else learning.default_approach(root)

    def learning_url(approach: str) -> str:
        return "/learning" + (f"?approach={quote(approach, safe='')}" if approach else "")

    def learning_links(ids, by_id: dict) -> list[dict]:
        """Outreach items as links to their cards: [{id, label, url}]."""
        out = []
        for item_id in ids:
            item = by_id.get(item_id)
            if item is None:
                continue
            company = store.get(item.company)
            contact = company.contacts.get(item.contact) if company is not None else None
            out.append({"id": item_id, "label": contact.name if contact else item.contact,
                        "url": f"/outreach?tab={outreach_tab(item)}#item-{item_id}"})
        return out

    def learning_context(approach: str) -> dict:
        names = [a.name for a in playbook.load(root).approaches]
        ctx = {"approaches": names, "approach": approach, "learning_error": ""}
        if not approach:
            return ctx
        sigs = learning.signals(store, approach, config)
        st = learning.status(store, approach, config)
        by_id = {i.id: i for i in outreach.items(root)}
        current = learning.lessons(root, approach)
        text_of = {x.id: x.text for x in current}
        scores = learning.scoreboard(store, approach, sigs, config)
        groups = []
        for part in learning.PARTS:
            rows = []
            for score in (x for x in scores if x.lesson.part == part):
                used = [s.item_id for s in sigs if score.lesson.id in s.lessons_used]
                rows.append({"score": score, "lesson": score.lesson,
                             "links": learning_links(used[-8:], by_id), "n_used": len(used)})
            groups.append({"part": part, "title": learning.PART_TITLES[part], "rows": rows})
        pending = [{"proposal": p, "replaced": [text_of[i] for i in p.replaces if i in text_of],
                    "links": learning_links(p.cites, by_id)} for p in st.pending]
        found = learning.suggestions(store, sigs, config)
        suggestions = [{"suggestion": x, "links": learning_links(x.evidence[:8], by_id)}
                       for x in found]
        state_dir = root / learning.DIR
        ctx.update(example_context(approach, sigs, by_id))
        ctx.update({
            "status": st, "banner": st.banner, "stats": learning.trend(sigs),
            "since": learning.since_line(learning.trend(sigs)),
            "pending": pending, "groups": groups, "suggestions": suggestions,
            "mode": st.mode, "can_move": hasattr(learning, "move"),
            "parts": [(k, learning.PART_TITLES[k]) for k in learning.PARTS],
            "pack_written": (state_dir / learning.PACK_FILE).exists(),
            "pack_path": f"{learning.DIR}/{learning.PACK_FILE}",
            "answer_path": f"{learning.DIR}/{learning.PROPOSALS_FILE}",
            "answer_there": (state_dir / learning.PROPOSALS_FILE).exists(),
            "ai_problem": outreach_ai_problem("strong") if st.mode == "hermit" else "",
        })
        return ctx

    def example_context(approach: str, sigs, by_id: dict) -> dict:
        """The examples section (approach C): the setting, the exemplars with
        their marks. Any failure here shows as a note, so
        the rest of the page still loads."""
        out = {"example_error": "", "example_mode": exemplars.mode(config), "examples": [],
               "example_counts": {}, "example_count": exemplars.count(config)}
        try:
            found = exemplars.index(store, approach, config, sigs)
            out["example_counts"] = {
                "outcome": sum(1 for e in found if e.kind == "outcome"),
                "correction": sum(1 for e in found if e.kind == "correction"),
                "pinned": sum(1 for e in found if e.mark == "pin"),
                "excluded": sum(1 for e in found if e.mark == "exclude")}
            out["examples"] = [{"e": e, "links": learning_links([e.item_id], by_id)}
                               for e in found[:30]]
        except Exception as exc:
            logger.exception("could not build the examples section")
            out["example_error"] = _("The examples could not be read: %(reason)s") \
                % {"reason": exc}
        return out

    @app.post("/learning/exemplar")
    def learning_exemplar(csrf_token: str = Form(""), approach: str = Form(""),
                          exemplar: str = Form(""), mark: str = Form("")):
        check_csrf(csrf_token)

        def work(name: str) -> str:
            done = exemplars.set_mark(store, exemplar, mark, config)
            return {"pin": _("Pinned: it leads when it is close enough."),
                    "exclude": _("Excluded: it will not be shown again."),
                    "clear": _("Back to normal.")}[mark] + f" ({done.label})"
        return learning_act(approach, work)

    @app.get("/learning", response_class=HTMLResponse)
    def learning_page(request: Request):
        approach = learning_pick(request.query_params.get("approach", ""))
        try:
            ctx = learning_context(approach)
        except (learning.LearningError, EnrichError) as exc:
            ctx = {"approaches": [a.name for a in playbook.load(root).approaches],
                   "approach": approach, "learning_error": str(exc)}
        return render(request, "learning.html", ctx)

    def learning_act(approach: str, work: Callable[[str], str]) -> RedirectResponse:
        """Run one learning write for the picked approach and come back to the
        page with its message; a LearningError or EnrichError is the message."""
        approach = learning_pick(approach)
        back = learning_url(approach)
        if not approach:
            return flashed(back, _("There is no approach in the playbook yet"))
        try:
            text = work(approach)
        except (learning.LearningError, EnrichError) as exc:
            return flashed(back, str(exc))
        return flashed(back, text)

    @app.post("/learning/run")
    def learning_run(csrf_token: str = Form(""), approach: str = Form("")):
        """Run now (hermit: one strong-tier AI call) or write the evidence pack
        (handoff), by the `learning_distill` setting."""
        check_csrf(csrf_token)

        def work(name: str) -> str:
            result = learning.run(store, name, app.state.enricher, config)
            text = result.message or result.status
            if result.problems:
                text += _(". Left out: %(count)s (%(first)s)") % {
                    "count": len(result.problems), "first": result.problems[0]}
            return text[:1].upper() + text[1:] if text else _("Done")
        return learning_act(approach, work)

    @app.post("/learning/import")
    def learning_import(csrf_token: str = Form(""), approach: str = Form("")):
        check_csrf(csrf_token)

        def work(name: str) -> str:
            result = learning.import_proposals(store, name)
            text = result.message
            if result.problems:
                text += _(". Left out: %(count)s (%(first)s)") % {
                    "count": len(result.problems), "first": result.problems[0]}
            return text[:1].upper() + text[1:]
        return learning_act(approach, work)

    @app.post("/learning/accept")
    def learning_accept(csrf_token: str = Form(""), approach: str = Form(""),
                        proposal: str = Form(""), text: str = Form("")):
        check_csrf(csrf_token)

        def work(name: str) -> str:
            done = learning.accept(store, proposal, text.strip() or None)
            return _("Accepted: %(text)s") % {"text": done.text} if done.text else _("Accepted")
        return learning_act(approach, work)

    @app.post("/learning/reject")
    def learning_reject(csrf_token: str = Form(""), approach: str = Form(""),
                        proposal: str = Form("")):
        check_csrf(csrf_token)
        return learning_act(approach, lambda name: (
            _("Rejected: %(text)s. It will not be proposed again.")
            % {"text": learning.reject(store, proposal).text}))

    @app.post("/learning/retire")
    def learning_retire(csrf_token: str = Form(""), approach: str = Form(""),
                        lesson: str = Form("")):
        check_csrf(csrf_token)
        return learning_act(approach, lambda name: (
            _("Retired: %(text)s") % {"text": learning.retire(store, name, lesson).text}))

    @app.post("/learning/move")
    def learning_move(csrf_token: str = Form(""), approach: str = Form(""),
                      lesson: str = Form(""), part: str = Form("")):
        check_csrf(csrf_token)
        return learning_act(approach, lambda name: (
            _("Moved to %(part)s: %(text)s")
            % {"part": learning.PART_TITLES.get(part, part),
               "text": learning.move(store, name, lesson, part).text}))

    @app.post("/learning/apply")
    def learning_apply(csrf_token: str = Form(""), approach: str = Form(""),
                       suggestion: str = Form("")):
        check_csrf(csrf_token)

        def work(name: str) -> str:
            done = learning.accept_suggestion(store, suggestion, config)
            config_reloaded()   # config.toml or messages.toml just changed
            return _("Applied: %(text)s") % {"text": done.text}
        return learning_act(approach, work)

    @app.post("/settings/learning")
    def settings_learning(request: Request, csrf_token: str = Form(""),
                          learning_distill: str = Form("hermit"),
                          learning_exemplars: str | None = Form(None),
                          learning_lessons: str | None = Form(None)):
        """The learning settings. Each one is changed only when the form sent it,
        so a form that knows only the first (an older page) leaves the rest."""
        check_csrf(csrf_token)
        value = (learning_distill or "").strip().lower()
        if value not in ("hermit", "handoff"):
            return flashed("/settings", _("Learning runs as hermit or handoff"),
                           anchor="playbook")
        changes: dict = {"learning_distill": value}
        saved = [value]
        if learning_exemplars is not None:
            shown = learning_exemplars.strip().lower()
            if shown not in exemplars.MODES:
                return flashed("/settings",
                               _("Examples are off, corrections, outcomes or both"),
                               anchor="playbook")
            changes["learning_exemplars"] = shown
            saved.append(_("examples %(mode)s") % {"mode": shown})
        if learning_lessons is not None:
            scope = learning_lessons.strip().lower()
            if scope not in learning.SCOPES:
                return flashed("/settings", _("Lessons are per approach, framework or both"),
                               anchor="playbook")
            changes["learning_lessons"] = scope
            saved.append(_("lessons per %(scope)s") % {"scope": scope})
        setup_steps.set_config_values(root / "config.toml", changes)
        config_saved()
        return flashed("/settings",
                       _("Learning saved: %(what)s.") % {"what": ", ".join(saved)},
                       anchor="playbook")

    # ---------------------------------------------------------- make it yours

    HUB_CHANGES = "changes"   # the hub's Recent changes, where an undo lands

    def hub_page(request: Request, status_code: int = 200):
        """/yours: describe a change, start from an idea, what you have built,
        recent changes with Undo."""
        values = starter_values()
        params = request.query_params
        chosen = adjust.starter(params.get("starter", ""), values)
        family = params.get("family", "")
        cards = adjust.gallery(values)
        now = datetime.now()   # commit times are real times, whatever the store's clock
        # An undo's result shows by the table it came from, not out of sight at the top.
        undo_note = request.query_params.get("flash", "") if params.get("undo") else ""
        return render(request, "yours.html", {
            "undo_note": undo_note,
            **({"flash": ""} if undo_note else {}),
            "describe_text": params.get("request", "") or (chosen["text"] if chosen else ""),
            "picked": chosen["id"] if chosen else "",
            "families": [(f, sum(1 for c in cards if c["family"] == f))
                         for f in adjust.FAMILIES],
            "family": family if family in adjust.FAMILIES else "",
            "cards": cards,
            "suggested": adjust.suggestions(store, app.state.custom_fields, config, values,
                                            store.today(), message_window, outcomes),
            "built": adjust.all_built(root),
            "changes": [(c, history.when_text(c.when, now))
                        for c in history.recent_changes(root)],
            "problems": adjust.all_problems(root),
            "feature": adjust.starter("feature", values),
            "recipe_topics": {t for t in adjust.RECIPES.values() if helpdocs.read(t)},
        }, status_code=status_code)

    @app.get("/yours", response_class=HTMLResponse)
    def yours(request: Request):
        return hub_page(request)

    def undo_back(back: str) -> str:
        """Where an undo from a dashboard page lands: that page while its file
        is still there (an undone "create" removes it), else "". The answer is
        looked up among the dashboards on disk, so `back` never builds a path."""
        slug = back[3:] if back.startswith("/d/") else ""
        dash = dashboards.get(root, slug) if dashboards.SLUG.fullmatch(slug) else None
        return dash.url if dash is not None else ""

    @app.post("/yours/undo")
    def yours_undo(request: Request, csrf_token: str = Form(""), sha: str = Form(""),
                   back: str = Form("")):
        """Undo one change: a new commit that reverses it (hermitcrm undo).
        `back` (a dashboard page) is where a successful undo lands instead of
        the hub, while that page still exists."""
        check_csrf(csrf_token)
        try:
            new, subject = history.undo(store, sha)
        except history.UndoError as exc:
            if exc.prompt:   # a conflict: hand it to the agent, prefilled
                return goto(f"/yours?request={quote(exc.prompt)}"
                            f"&flash={quote(str(exc), safe='')}#describe")
            return flashed("/yours?undo=1", str(exc), anchor=HUB_CHANGES)
        reload_everything()
        gitops.push_async()
        message = _("Undone in a new commit %(sha)s: %(subject)s. Undo that one to bring "
                    "the change back.") % {"sha": new, "subject": subject}
        landing = undo_back(back)
        if landing:
            return flashed(landing, message)
        return flashed("/yours?undo=1", message, anchor=HUB_CHANGES)

    # ------------------------------------------------------------------- help

    def help_page(request: Request, topic: str, **extra):
        text = helpdocs.read(topic)
        if text is None:
            raise HTTPException(status_code=404,
                                detail=_("unknown help topic %(topic)s") % {"topic": repr(topic)})
        ctx = {
            "topic": topic,
            "title": helpdocs.title_of(text) or topic,
            "body": helpdocs.render(text),
            "topics": helpdocs.titles(),
            "help_untranslated": not helpdocs.translated(topic),
        }
        # Feedback is the one topic that is also a form, so it renders a template that
        # extends help.html: same sidebar, same prose, a form above it.
        if topic == "feedback":
            ctx.update(feedback_context(**extra))
            return render(request, "feedback.html", ctx,
                          status_code=422 if ctx.get("errors") else 200)
        return render(request, "help.html", ctx)

    def feedback_facts() -> list[str]:
        """Numbers and flags only; see hermitcrm/feedback.py for why."""
        companies = store.all()
        try:
            data_format = migrations.current_format(root)
        except Exception:
            data_format = None
        state = current_setup_state()
        return feedback.diagnostics(
            version=__version__,
            python=platform_info.python_version(),
            platform=f"{platform_info.system()} {platform_info.release()} "
                     f"({platform_info.machine()})",
            counts={"companies": len(companies),
                    "contacts": sum(len(c.contacts) for c in companies),
                    "interactions": sum(len(c.interactions) for c in companies)},
            data_format=data_format,
            features={
                "BCC import": "on" if state.get("bcc") else "off",
                "Calendar import": "on" if state.get("calendar") else "off",
                "Local backup": "yes" if state.get("backup") else "no",
                "Git remote": "yes" if state.get("remote") else "no",
                "Enrichment": (app.state.enricher.provider_name
                               if app.state.enricher.available else "unavailable"),
                "Daily schedule": ("installed" if schedule_status().get("installed")
                                   else "not installed"),
            })

    def feedback_context(saved=None, errors=None, form=None) -> dict:
        return {
            "kinds": feedback.KINDS,
            "facts": feedback_facts(),
            "errors": errors or {},
            "saved": saved,
            "form": form or {"kind": feedback.KIND_VALUES[0], "detail": "",
                             "reporter": " ".join(x for x in
                                                  (str(config.get("owner_name") or ""),
                                                   f"<{config.get('owner_email')}>"
                                                   if config.get("owner_email") else "")
                                                  if x)},
        }

    @app.get("/help", response_class=HTMLResponse)
    def help_index(request: Request):
        return help_page(request, "index")

    @app.get("/help/{topic}", response_class=HTMLResponse)
    def help_topic(request: Request, topic: str):
        return help_page(request, topic)

    @app.post("/help/feedback", response_class=HTMLResponse)
    def help_feedback(request: Request, csrf_token: str = Form(""), kind: str = Form(""),
                      detail: str = Form(""), reporter: str = Form("")):
        check_csrf(csrf_token)
        kind = kind if kind in feedback.KIND_VALUES else feedback.KIND_VALUES[0]
        form = {"kind": kind, "detail": detail, "reporter": reporter}
        if not detail.strip():
            return help_page(request, "feedback", form=form, errors={
                "detail": _("Write a line or two first; an empty report cannot be acted on.")})

        # The one-line summary is the first line of what was written: it names the
        # file, the commit and the mail subject.
        summary = feedback.summary_from(detail)
        facts = feedback_facts()
        text = feedback.report(kind, summary, detail, reporter, facts=facts,
                               now=store.now(), version=__version__)
        name = feedback.filename(summary, now=store.now())
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        try:
            gitops.commit(f"feedback: {summary}", [name])
            gitops.push_async()
        except Exception:  # a report is still a report if git is unhappy
            logger.exception("could not commit feedback %r", name)
        # Home's question goes quiet for a while: this was the answer.
        feedback.save_state(root, feedback.reported(store.today()))
        address = str(config.get("feedback_email") or "").strip()
        full, _unused = feedback.mail_body(kind, detail, reporter, facts, limit=None)
        body, shortened = feedback.mail_body(kind, detail, reporter, facts)
        return help_page(request, "feedback", saved={
            "path": name, "text": full, "address": address, "shortened": shortened,
            "mailto": feedback.mailto(address, summary, body),
            "gmail": feedback.gmail(address, summary, body)})

    # ------------------------------------------------------------ housekeeping

    @app.post("/reload")
    def reload_index(request: Request):
        """Re-read the data folder: the records, the fields that describe them,
        the draft wording and config.toml (see reload_everything)."""
        reload_everything()
        # Back to the page it was pressed on: the Referer's path, never its host.
        referer = urlparse(request.headers.get("referer", ""))
        back = referer.path + (f"?{referer.query}" if referer.query else "")
        return goto(safe_back(back, "/"))

    # ---------------------------------------------------------------- one-click upgrade
    # The pages below are built from strings on purpose (upgrade.py): they are what
    # you see when the templates and the code disagree, so they cannot use them.

    def upgrade_refused(request: Request, message: str, status: int = 409):
        if "application/json" in request.headers.get("accept", ""):
            return JSONResponse({"error": message}, status_code=status)
        return plain(upgrading.notice_page(_("Not done"), [message], back=True), status)

    def upgrade_started(request: Request, thread):
        status = app.state.upgrader.status()
        if "application/json" in request.headers.get("accept", ""):
            return JSONResponse(status, status_code=202 if thread else 200)
        return goto("/upgrade")

    @app.get("/upgrade/status")
    def upgrade_status():
        """Polled by upgrade.js: which process this is, what it is doing, what is on disk."""
        return JSONResponse({**app.state.upgrader.status(),
                             "stale": app.state.disk_watch.newer(),
                             "available": app.state.update_notice.available},
                            headers={"Cache-Control": "no-store"})

    @app.get("/upgrade")
    def upgrade_page():
        """The no-JavaScript view of an upgrade: what it will do, how far it is."""
        stale = app.state.disk_watch.newer()
        available = app.state.update_notice.available
        plan = upgrading.install_plan(app.state.config, can_restart())
        why = upgrading.blocked(app.state.config, can_restart()) if stale else plan.why_not
        return plain(upgrading.status_page(app.state.upgrader.status(), available,
                                           app.state.csrf_token, why, stale), 200,
                     **{"Cache-Control": "no-store"})

    @app.post("/upgrade")
    def upgrade_start(request: Request, csrf_token: str = Form("")):
        """Install the newest release, check it starts, restart on it."""
        check_csrf(csrf_token)
        up = app.state.upgrader
        if up.busy:
            return upgrade_started(request, None)
        if not app.state.update_notice.available:
            return upgrade_refused(request, _("There is no newer version to install."))
        plan = upgrading.install_plan(app.state.config, can_restart())
        if not plan.ok:
            return upgrade_refused(request, plan.why_not)
        return upgrade_started(request, up.start(plan, app.state.restart_server,
                                                 target=app.state.update_notice.available))

    @app.post("/upgrade/restart")
    def upgrade_restart(request: Request, csrf_token: str = Form("")):
        """Restart on the files that are already on disk (after an upgrade made elsewhere)."""
        check_csrf(csrf_token)
        up = app.state.upgrader
        if up.busy:
            return upgrade_started(request, None)
        why = upgrading.blocked(app.state.config, can_restart())
        if why:
            return upgrade_refused(request, why)
        return upgrade_started(request, up.start(None, app.state.restart_server,
                                                 target=app.state.disk_watch.newer()))

    @app.get("/health")
    def health():
        status = gitops.status()
        return JSONResponse({
            "companies": len(store.companies),
            "contacts": sum(len(c.contacts) for c in store.companies.values()),
            "interactions": sum(len(c.interactions)
                                for c in store.companies.values()),
            "last_commit": status.get("last_commit"),
            "last_push": status.get("last_push"),
            "problems": [{"path": p.path, "message": p.message}
                         for p in store.problems],
        })

    # Routes that live in their own modules (src/hermitcrm/pages/), after these,
    # so none of them can shadow a route defined above.
    pages.register(app)
    return app
