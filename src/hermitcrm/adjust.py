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

"""Make it yours: hand a change to the user's own AI agent, and the page around it.

Hermit does not build the change. It shows what is possible (the starters),
hands the request to the agent the user already has in one click (a deep link,
or a command or prompt to copy), and makes the result visible afterwards (what
you've built, `hermitcrm check`). The agent follows the recipes in
`hermitcrm help adjust`.

The handoff is built twice: `handoff()` here is the reference, and
static/adjust.js builds the same prompt, link and command in the browser while
the user types, from data attributes the server renders. Change one, change
the other; tests/test_adjust.py runs both on the same inputs when node is there.

The dashboards, layout and routines modules each own a file; BUILT_PROVIDERS
and VALIDATORS call their built_items() and validate(), importing them late so
loading this module imports none of them.
"""

from __future__ import annotations

import difflib
import importlib
import logging
import re
import shlex
import subprocess
import tomllib
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from statistics import quantiles
from typing import Callable
from urllib.parse import quote

from . import fields as custom
from . import calling, messaging, stages, task_types, usertheme
from .i18n import gettext as _, ngettext

logger = logging.getLogger("crm.adjust")

# ------------------------------------------------------------------ the agent

# Which agent a request goes to, and how. A link agent gets a deep link that
# opens it with the request typed in; a command agent gets a shell command to
# paste; "copy" gets only the prompt.
AGENTS = {
    "claude": {"label": "Claude Code", "how": "link"},
    "cursor": {"label": "Cursor", "how": "link"},
    "codex": {"label": "Codex", "how": "command"},
    "gemini": {"label": "Gemini CLI", "how": "command"},
    "copy": {"label": "", "how": "copy"},
}
AGENT_KEY = "adjust_agent"


def _agent_button(agent: str) -> str:
    """What the handoff button says for an agent, in the language of the page.

    The names above are the tools' own and stay as they are; the words round
    them are translated here, on the page that shows them (a module-level dict
    is built once, at import, and the language is chosen per request).
    """
    return {
        "claude": _("Open in Claude Code"),
        "cursor": _("Open in Cursor"),
        "codex": _("Copy command"),
        "gemini": _("Copy command"),
    }.get(agent, "")

# On macOS a deep link over about 1,024 bytes fails without a word (Claude Code
# issue 81485), and the link percent-encodes the prompt, so a prompt over this
# many UTF-8 bytes is copied instead of linked.
LINK_LIMIT = 500

# The whitespace JavaScript's \s matches, spelled out so Python and adjust.js
# collapse exactly the same characters.
_SPACE = re.compile("[\t\n\v\f\r \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f"
                    "\u3000\ufeff]+")
# What encodeURIComponent leaves alone; quote() always keeps A-Z a-z 0-9 _ . - ~.
_URI_SAFE = "!'()*"


def agent_for(config: dict) -> str:
    """The agent requests go to: `adjust_agent`, else the AI CLI Enrich uses
    when it is one of ours (`enrich_provider`, then the name `enrich_command`
    starts with, the way enrich.resolve_provider reads it), else "copy"."""
    chosen = str(config.get(AGENT_KEY) or "").strip().lower()
    if chosen in AGENTS:
        return chosen
    provider = str(config.get("enrich_provider") or "").strip().lower()
    if provider in ("claude", "codex", "gemini"):
        return provider
    command = str(config.get("enrich_command") or "").strip()
    if command:
        try:
            base = Path(shlex.split(command)[0]).name.lower()
        except (ValueError, IndexError):
            base = ""
        for name in ("claude", "codex", "gemini"):
            if base.startswith(name):
                return name
    return "copy"


def one_line(text: str) -> str:
    """Runs of whitespace (newlines too) as one space, trimmed."""
    return _SPACE.sub(" ", str(text or "")).strip(" ")


def prompt_for(agent: str, request: str, page_title: str = "", path: str = "") -> str:
    """What the agent receives. With no path (the hub) there is no "Asked on"."""
    request, page_title = one_line(request), one_line(page_title)
    asked = ""
    if path:
        asked = f"Asked on {page_title} ({path}): " if page_title else f"Asked on {path}: "
    if agent == "claude":
        return f"/hermit {asked}{request}"
    return f'Run "hermitcrm help adjust" first and follow it. {asked}{request}'


def filter_help_request(page: str, where: str, problem: str) -> str:
    """The Adjust request behind "Explain and fix with AI" under a filter problem.
    Short on purpose: the whole prompt has to fit LINK_LIMIT bytes to open as a
    link, so the quoted filter and problem are clipped (the agent can rerun them)."""
    def clip(text: str, width: int) -> str:
        text = one_line(text)
        return text if len(text) <= width else text[:width - 1].rstrip() + "…"
    return (f'Filter "{clip(where, 50)}" on {page} failed: {clip(problem, 150)} '
            "Explain what is wrong and the fix. If it needs a field change, ask me first.")


def byte_size(text: str) -> int:
    return len(text.encode("utf-8"))


def uri_component(text: str) -> str:
    """encodeURIComponent, in Python."""
    return quote(text, safe=_URI_SAFE)


def handoff(agent: str, folder: str, request: str, page_title: str = "",
            path: str = "") -> dict:
    """Everything the buttons need for one request.

    `link` is the deep link (empty when the agent has none or the prompt is
    over LINK_LIMIT bytes, `too_long` says which), `command` the shell line a
    command agent pastes, `prompt` what Copy prompt copies.
    """
    agent = agent if agent in AGENTS else "copy"
    prompt = prompt_for(agent, request, page_title, path)
    size = byte_size(prompt)
    out = {"agent": agent, "prompt": prompt, "bytes": size, "link": "", "command": "",
           "too_long": False}
    if AGENTS[agent]["how"] == "link":
        if size > LINK_LIMIT:
            out["too_long"] = True
        elif agent == "claude":
            out["link"] = (f"claude-cli://open?cwd={uri_component(folder)}"
                           f"&q={uri_component(prompt)}")
        else:
            out["link"] = ("cursor://anysphere.cursor-deeplink/prompt?text="
                           + uri_component(prompt))
    elif agent == "codex":
        out["command"] = f"cd {shlex.quote(folder)} && codex {shlex.quote(prompt)}"
    elif agent == "gemini":
        out["command"] = f"cd {shlex.quote(folder)} && gemini -i {shlex.quote(prompt)}"
    return out


def agent_info(config: dict, root: Path, home: Path | None = None) -> dict:
    """What the pages say about the agent: which, its button, the folder."""
    agent = agent_for(config)
    folder = str(Path(root).resolve())
    home = str((home or Path.home()).resolve())
    shown = "~" + folder[len(home):] if folder == home or folder.startswith(home + "/") \
        else folder
    return {"agent": agent, "label": AGENTS[agent]["label"], "how": AGENTS[agent]["how"],
            "button": _agent_button(agent), "folder": folder, "folder_shown": shown,
            "chosen": str(config.get(AGENT_KEY) or "").strip().lower(),
            "limit": LINK_LIMIT}


# ------------------------------------------------------------------ page kinds

PAGE_KINDS = ("company", "contact", "companies", "contacts", "pipeline", "home", "tasks",
              "messages", "reports", "calendar", "settings", "dashboard", "other")


def page_kind(path: str) -> str:
    """Which kind of page a path is, for the starters that fit it."""
    path = (path or "/").split("?", 1)[0].rstrip("/") or "/"
    parts = path.strip("/").split("/")
    if path in ("/", "/welcome"):
        return "home"
    head = parts[0]
    if head == "companies":
        if len(parts) >= 4 and parts[2] == "contacts" and parts[3] != "new":
            return "contact"
        if len(parts) >= 2 and parts[1] != "new":
            return "company"
        return "companies"
    if head in ("contacts", "pipeline", "tasks", "messages", "reports", "calendar",
                "settings"):
        return head
    if head == "d" and len(parts) == 2:
        return "dashboard"
    return "other"


def page_path(path: str, query: str = "") -> str:
    """The page as the agent should hear of it: path and query, minus the
    one-time bits (a flash message, the tour), the page's csrf token (a GET form puts
    it in the address; it must not end up in a prompt) and empty parameters."""
    pairs = [p for p in (query or "").split("&")
             if p and p.split("=", 1)[0] not in ("flash", "tour", "csrf_token")
             and p.partition("=")[2]]
    return path + ("?" + "&".join(pairs) if pairs else "")


# ---------------------------------------------------------------- the starters

FAMILIES = ("Dashboards", "Fields", "Pages", "Bulk changes", "Routines", "Messages", "Look",
            "Connect")
RECIPES = {"Dashboards": "adjust-dashboards", "Fields": "adjust-fields",
           "Pages": "adjust-layout", "Bulk changes": "adjust-bulk",
           "Routines": "adjust-routines", "Messages": "adjust-messages",
           "Look": "adjust-look", "Connect": "adjust-connect", "Feature": "adjust-feature"}
# What a card says about how safe a change is. Written in English here;
# render_starter() puts the words in the language of the page.
UNDO = _("undo in one click")
DRY_RUN = _("dry run first")
PAUSED = _("starts paused")
PREVIEW = _("preview first")


@dataclass(frozen=True)
class Starter:
    """One idea: `text` is the request, with [placeholders] the user edits and
    {slots} filled from their own data (see prefill)."""

    id: str
    family: str
    title: str
    text: str
    changes: str
    safety: str
    kinds: tuple[str, ...]



# The eight use cases of the design (section 4) first, then a few per page
# kind. The panel shows the first four that fit the page, in this order.
STARTERS = [
    Starter("dashboard-monday", "Dashboards", _("A Monday dashboard"),
            _("Make a dashboard called [Monday review] with: prospects with [{score}] above "
              "[{score_cut}] that I have not contacted yet, my overdue tasks, and the deals "
              "by stage with their value. Pin it to the sidebar."),
            "dashboards/monday-review.toml", UNDO, ("home", "pipeline", "other")),
    Starter("look", "Look", _("Change the look"),
            _("Make Hermit [cooler and more compact]: a [blue] accent and tighter table rows."),
            "theme.css", UNDO, ("home", "settings", "calendar", "reports", "other")),
    Starter("field-new", "Fields", _("Track something new"),
            _("Add a [date] field [contract renewal] to [companies], shown on the company "
              "page and in the companies list."),
            "fields.toml", UNDO, ("company", "settings", "other")),
    Starter("bulk-tag", "Bulk changes", _("Clean up in bulk"),
            _("Tag every prospect in [{country}] with more than [50] FTE as [priority]. Show "
              "me the dry run first."),
            _("company files, one commit"), DRY_RUN, ("companies",)),
    Starter("routine-nudge", "Routines", _("Nudge quiet threads"),
            _("Every [morning], for people I messaged on [{channel}] [{nudge_days}] days ago "
              "without a reply, draft a short follow-up for me to check on Home. Never send "
              "anything."),
            _("routines.toml; drafts wait on Home"), PAUSED,
            ("messages", "contact", "contacts", "home")),
    Starter("layout-company", "Pages", _("Rearrange a page"),
            _("On company pages, show the [timeline] first and hide the [Merge] section. "
              "Hide the [value per month] field everywhere."),
            "layout.toml", UNDO, ("company",)),
    Starter("messages-template", "Messages", _("Templates in my voice"),
            _("Write a [first {channel} message] template for [finance leads at payment "
              "companies], in [English, Dutch and German]. Use my playbook."),
            "messages.toml", UNDO, ("messages", "contact", "settings")),
    Starter("import", "Connect", _("Bring data in"),
            _("Import [~/Downloads/leads.csv] (an export from [my outreach tool]). Match "
              "existing companies by website; show me what would be created first."),
            _("new company and contact files, one commit"), PREVIEW,
            ("companies", "contacts")),
    # ---- more per page kind
    Starter("bulk-lookalike", "Bulk changes", _("Tag lookalikes"),
            _("Tag companies like this one ([{company_tag}], [{company_country}]) as "
              "[lookalike]. Show me the dry run first."),
            _("company files, one commit"), DRY_RUN, ("company",)),
    Starter("pipeline-cards", "Fields", _("Show more on the cards"),
            _("Show [{score}] and [{field2}] on the pipeline cards."),
            "fields.toml", UNDO, ("pipeline", "company")),
    Starter("dashboard-ranking", "Dashboards", _("Rank your prospects"),
            _("Make a dashboard that ranks [prospects] by [{score}], highest first, with their "
              "[country] and [next step]. Pin it to the sidebar."),
            "dashboards/ranking.toml", UNDO, ("companies", "pipeline")),
    Starter("columns-companies", "Pages", _("Choose the columns"),
            _("In the companies list, show only [name, stage, {score}, country, next step]."),
            "layout.toml", UNDO, ("companies",)),
    Starter("field-contact", "Fields", _("A field on people"),
            _("Add a [select] field [seniority] to [contacts] with the options [junior, "
              "senior, executive], shown in the contacts list."),
            "fields.toml", UNDO, ("contact", "contacts")),
    Starter("layout-contact", "Pages", _("Rearrange contact pages"),
            _("On contact pages, show the [timeline] first and hide the [merge box]."),
            "layout.toml", UNDO, ("contact",)),
    Starter("columns-contacts", "Pages", _("Choose the columns"),
            _("In the contacts list, show only [name, company, title, email]."),
            "layout.toml", UNDO, ("contacts",)),
    Starter("bulk-roles", "Bulk changes", _("Set roles in bulk"),
            _("Set the role of every contact whose title contains [CEO] to [decision-maker]. "
              "Show me the dry run first."),
            _("contact files, one commit"), DRY_RUN, ("contacts",)),
    Starter("bulk-quiet", "Bulk changes", _("Close what went quiet"),
            _("Move every [prospect] I have not touched in [90] days to [lost] with the reason "
              "[no response]. Show me the dry run first."),
            _("company files, one commit"), DRY_RUN, ("pipeline",)),
    Starter("routine-brief", "Routines", _("A morning brief"),
            _("Every [morning], show me a short brief on Home: today's meetings, tasks due and "
              "replies I owe."),
            _("routines.toml; the brief shows on Home"), PAUSED,
            ("home", "calendar", "tasks")),
    Starter("dashboard-week", "Dashboards", _("This week at a glance"),
            _("Make a dashboard called [This week] with my [overdue tasks], the tasks due "
              "[this week] by type, and the companies with no next step."),
            "dashboards/this-week.toml", UNDO, ("tasks", "calendar")),
    Starter("bulk-next-step", "Bulk changes", _("Give everyone a next step"),
            _("Give every [engaged] company without a next step the task [follow up] due "
              "[next Monday]. Show me the dry run first."),
            _("company files, one commit"), DRY_RUN, ("tasks",)),
    Starter("task-types", "Fields", _("Your own task types"),
            _("Add the task types [demo] and [proposal], in [blue] and [amber]."),
            "config.toml (task_types)", UNDO, ("tasks", "settings")),
    Starter("dashboard-messages", "Dashboards", _("How your messages land"),
            _("Make a dashboard of my [{channel}] messages by outcome, with the ones still "
              "[unknown] first."),
            "dashboards/messages.toml", UNDO, ("messages",)),
    Starter("outcomes", "Fields", _("Your own outcomes"),
            _("Change my message outcomes to [replied, meeting booked, no reply]."),
            "config.toml (outcomes)", UNDO, ("messages", "settings")),
    Starter("routine-replies", "Routines", _("Reply drafts"),
            _("Every morning, for each reply I owe, draft [a short answer] for me to check on "
              "Home. Use my playbook. Never send anything."),
            _("routines.toml; drafts wait on Home"), PAUSED, ("messages", "reports")),
    Starter("dashboard-report", "Dashboards", _("Your own report"),
            _("Make a dashboard called [Pipeline health] with the [funnel] for the last [30] "
              "days, the deals by [stage] and the [overdue next steps]. Pin it to the sidebar."),
            "dashboards/pipeline-health.toml", UNDO, ("reports",)),
    # ---- the dashboard on screen ({dashboard_file} comes from the page)
    Starter("dashboard-widget", "Dashboards", _("Add a widget"),
            _("Add to this dashboard ({dashboard_file}): [the deals by stage with their value]."),
            "{dashboard_file}", UNDO, ("dashboard",)),
    Starter("dashboard-change", "Dashboards", _("Change what it shows"),
            _("On this dashboard ({dashboard_file}), [only show companies in {country}] and "
              "[sort the prospects by {score}, highest first]."),
            "{dashboard_file}", UNDO, ("dashboard",)),
    Starter("dashboard-pin", "Dashboards", _("Pin or rename it"),
            _("[Pin this dashboard ({dashboard_file}) to the sidebar] and rename it to "
              "[Weekly review]."),
            "{dashboard_file}", UNDO, ("dashboard",)),
    Starter("dashboard-copy", "Dashboards", _("A copy for a variation"),
            _("Make a copy of this dashboard ({dashboard_file}) for [partners instead of "
              "prospects]."),
            _("a new file in dashboards/"), UNDO, ("dashboard",)),
    Starter("hide-field", "Pages", _("Hide what you never use"),
            _("Hide the [{unused_field}] field everywhere; I never use it."),
            "layout.toml", UNDO, ()),
    Starter("field-describe", "Fields", _("Describe a field you already have"),
            _("Describe [{stray_key}] in fields.toml as a field, so I can see, filter and sort "
              "it."),
            "fields.toml", UNDO, ()),
]
# The bucket-c path: not a card, the box at the bottom of the hub.
FEATURE = Starter("feature", "Feature", _("Something Hermit can't do yet"),
                  _("I want [a quote generator]. Check first whether a field, page layout, "
                    "dashboard or routine covers it."),
                  _("nothing in your data folder"), "", ())
BY_ID = {s.id: s for s in [*STARTERS, FEATURE]}

# Settings sections and other pages that open the hub on a matching starter.
SETTINGS_STARTERS = {"fields": "field-new", "messaging": "messages-template",
                     "task-types": "task-types", "outcomes": "outcomes"}
REPORTS_STARTER = "dashboard-report"

# Defaults when the data has nothing better (the design's own examples).
DEFAULTS = {"score": "fit", "score_cut": "70", "field2": "FTE estimate", "country": "Germany",
            "channel": "LinkedIn", "nudge_days": "7", "window": "14",
            "company_tag": "robotics", "company_country": "DE",
            "unused_field": "value per month", "stray_key": "segment",
            "dashboard": "monday-review", "dashboard_file": "dashboards/monday-review.toml"}
CHANNEL_NAMES = {"linkedin": "LinkedIn", "email": "email", "call": "phone"}
# Built-in company fields nobody has to use, with the name the pages give them.
OPTIONAL_FIELDS = {"value_eur_month": "value per month",
                   "product_oneliner": "product oneliner", "linkedin": "LinkedIn"}
# Front-matter keys Hermit writes itself that are not fields to describe.
NOT_FIELDS = {"sample"}


def _number(value):
    try:
        return float(str(value).replace(",", ".").lstrip("~"))
    except (TypeError, ValueError):
        return None


def _shown_number(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else f"{value:g}"


def score_field(defs: list):
    """The user's own score: a number field on companies, preferring one whose
    key says score or fit."""
    numbers = [d for d in defs if d.applies_to == "company" and d.type == "number"]
    for d in numbers:
        if "score" in d.key or "fit" in d.key:
            return d
    return numbers[0] if numbers else None


def prefill(store, defs: list, config: dict, company=None) -> dict:
    """Values for the starters' {slots}, from the user's own data (design 7.1):
    their real field names, most common country, most used channel."""
    out = dict(DEFAULTS)
    companies = [c for c in store.companies.values() if not getattr(c, "is_sample", False)]
    score = score_field(defs)
    if score is not None:
        out["score"] = score.label
        values = sorted(v for v in (_number((c.extra or {}).get(score.key))
                                    for c in companies) if v is not None)
        if len(values) >= 4:
            out["score_cut"] = _shown_number(quantiles(values, n=4)[2])
        elif values:
            out["score_cut"] = _shown_number(values[-1])
    others = [d for d in defs if d.applies_to == "company" and d is not score]
    if others:
        out["field2"] = others[0].label
    countries = Counter(c.country for c in companies if c.country)
    if countries:
        out["country"] = countries.most_common(1)[0][0]
    channels = Counter(i.channel for c in companies for i in c.interactions if i.is_message)
    if channels:
        top = channels.most_common(1)[0][0]
        out["channel"] = CHANNEL_NAMES.get(top, top)
    out["nudge_days"] = str(config.get("followup_nudge_days") or out["nudge_days"])
    out["window"] = str(config.get("message_window_days") or out["window"])
    if company is not None:
        out.update(company_values(company))
    unused = unused_fields(companies)
    if unused:
        out["unused_field"] = OPTIONAL_FIELDS[unused[0]]
    stray = stray_keys(companies, defs)
    if stray:
        out["stray_key"] = stray[0][0]
    return out


def company_values(company) -> dict:
    """The slots that speak of the company page the user is on."""
    out = {}
    if company.tags:
        out["company_tag"] = company.tags[0]
    if company.country:
        out["company_country"] = company.country
    return out


def unused_fields(companies: list) -> list[str]:
    """Optional built-in company fields that no company fills in (needs a few
    companies before it says so)."""
    if len(companies) < 5:
        return []
    return [k for k in OPTIONAL_FIELDS if not any(getattr(c, k, None) for c in companies)]


def stray_keys(companies: list, defs: list) -> list[tuple[str, int]]:
    """(key, companies) for front-matter keys no field describes, most used first."""
    described = {d.key for d in defs if d.applies_to == "company"} | NOT_FIELDS
    counts = Counter(k for c in companies for k in (c.extra or {}) if k not in described)
    return [(k, n) for k, n in counts.most_common() if n >= 3]


# "routines.toml; drafts land in To file" -> the file, then the rest.
_CHANGES_FILE = re.compile(r"^([\w./-]+\.(?:toml|css|md))(.*)$")


def _fill(text: str, values: dict) -> str:
    try:
        return text.format_map(values)
    except (KeyError, ValueError):
        return text.format_map(DEFAULTS)


def render_starter(starter: Starter, values: dict) -> dict:
    """A starter as the templates use it: the text (and the file it changes)
    with its slots filled, in the language of the page.

    The cards themselves are written in English, because a module-level list
    is built once at import and the language is chosen per request
    (hermitcrm/i18n.py); the words are translated here and the {slots} are
    filled afterwards.
    """
    text = _fill(_(starter.text), values)
    changes = _fill(_(starter.changes), values)
    found = _CHANGES_FILE.match(changes)
    return {"id": starter.id, "family": starter.family, "title": _(starter.title),
            "text": text, "changes": changes,
            "safety": _(starter.safety) if starter.safety else "",
            "changes_file": found.group(1) if found else "",
            "changes_note": found.group(2) if found else changes,
            "safety_class": "dry" if starter.safety in (DRY_RUN, PREVIEW) else "",
            "recipe": RECIPES.get(starter.family, "adjust")}


def starters_for(kind: str, values: dict, limit: int = 4) -> list[dict]:
    """The starters the Adjust tab shows on a page of this kind."""
    fitting = [s for s in STARTERS if kind in s.kinds] or \
        [s for s in STARTERS if "other" in s.kinds]
    return [render_starter(s, values) for s in fitting[:limit]]


def gallery(values: dict) -> list[dict]:
    """Every starter for the hub's cards (the two that only suggestions open
    stay out of the grid, and so do the ones about the dashboard on screen,
    which mean nothing on the hub)."""
    return [render_starter(s, values) for s in STARTERS if s.kinds and s.kinds != ("dashboard",)]


def starter(starter_id: str, values: dict) -> dict | None:
    found = BY_ID.get(starter_id)
    return render_starter(found, values) if found else None


# ------------------------------------------------------------ suggested for you


def suggestions(store, defs: list, config: dict, values: dict, today, window: int,
                outcomes: list[str], limit: int = 3) -> list[dict]:
    """At most three plain rules about the data (design 7.3), no AI."""
    out = []
    companies = [c for c in store.companies.values() if not getattr(c, "is_sample", False)]
    root = Path(store.root)
    dashboards = [p.read_text(encoding="utf-8", errors="replace")
                  for p in sorted((root / "dashboards").glob("*.toml"))] \
        if (root / "dashboards").is_dir() else []
    score = score_field(defs)
    if score is not None:
        scored = sum(1 for c in companies if (c.extra or {}).get(score.key) not in (None, ""))
        if scored and not any(score.key in text for text in dashboards):
            out.append({"text": ngettext(
                            "%(count)s company has a **%(score)s** score, but no list ranks them.",
                            "%(count)s companies have a **%(score)s** score, "
                            "but no list ranks them.", scored)
                            % {"count": scored, "score": score.label},
                        "starter": "dashboard-ranking",
                        "action": _("Make a ranking dashboard")})
    unknown = sum(1 for c in companies for i in c.interactions if i.is_message
                  and c.message_status(i, today, window, outcomes) == "unknown")
    if unknown >= 5:
        out.append({"text": _("%(count)s messages from the last %(days)s days still have "
                              "outcome **unknown**.") % {"count": unknown, "days": window},
                    "starter": "dashboard-messages", "action": _("Make a dashboard of them")})
    unused = unused_fields(companies)
    if unused:
        out.append({"text": _("No company uses **%(field)s**.")
                            % {"field": OPTIONAL_FIELDS[unused[0]]},
                    "starter": "hide-field", "action": _("Hide the field")})
    stray = stray_keys(companies, defs)
    if stray:
        key, n = stray[0]
        out.append({"text": _("%(count)s companies have **%(key)s** in their files, "
                              "but no field describes it.") % {"count": n, "key": key},
                    "starter": "field-describe", "action": _("Describe it as a field")})
    if not dashboards and score is None:
        out.append({"text": _("You have no dashboards yet."), "starter": "dashboard-monday",
                    "action": _("Make your first dashboard")})
    return out[:limit]


# ------------------------------------------------------------- what you've built

Provider = Callable[[Path], list]


def built_items(root: Path) -> list[dict]:
    """What the core knows the user made: their fields, their look, their
    draft wording. Layouts, dashboards and routines list themselves."""
    root = Path(root)
    items = []
    try:
        defs = custom.load(root)
    except (custom.FieldError, tomllib.TOMLDecodeError, OSError):
        defs = None
    if defs is None:
        items.append({"kind": "fields", "title": _("Your fields"), "url": "/settings#fields",
                      "detail": _("fields.toml has a problem; hermitcrm check says which"),
                      "adjust": _("Fix fields.toml: hermitcrm check reports a problem.")})
    elif defs:
        per_scope = Counter(d.applies_to for d in defs)
        items.append({"kind": "fields", "title": ", ".join(d.label for d in defs),
                      "url": "/settings#fields",
                      "detail": ", ".join(
                          ngettext("%(count)s %(scope)s field", "%(count)s %(scope)s fields", n)
                          % {"count": n, "scope": _(scope)}
                          for scope, n in per_scope.items()),
                      "adjust": _("Change my fields: [what to change].")})
    theme = usertheme.status(root)
    if theme["active"]:
        problems = len(theme["problems"])
        items.append({"kind": "look", "title": _("Your own look"), "url": "/settings#appearance",
                      "detail": "theme.css" + (
                          ngettext(", %(count)s line the app blocks",
                                   ", %(count)s lines the app blocks", problems)
                          % {"count": problems} if problems else ""),
                      "adjust": _("Change my look in theme.css: [what to change].")})
    if (root / messaging.MESSAGES_FILE).is_file():
        try:
            with open(root / messaging.MESSAGES_FILE, "rb") as fh:
                languages = sorted((tomllib.load(fh).get("languages") or {}).keys())
        except (tomllib.TOMLDecodeError, OSError):
            languages = []
        items.append({"kind": "messages", "title": _("Your own draft wording"),
                      "url": "/help/messages",
                      "detail": "messages.toml" + (f": {', '.join(languages)}"
                                                   if languages else ""),
                      "adjust": _("Change my draft templates in messages.toml: "
                                  "[what to change].")})
    return items


def _late(module: str, name: str) -> Provider:
    """`hermitcrm.<module>.<name>(root)`, imported on the first call."""
    def call(root: Path) -> list:
        return getattr(importlib.import_module(f"{__package__}.{module}"), name)(root)
    call.__qualname__ = f"{module}.{name}"
    return call


# Every module that builds something lists it here.
BUILT_PROVIDERS: list[Provider] = [built_items, _late("dashboards", "built_items"),
                                   _late("layout", "built_items"),
                                   _late("routines", "built_items")]


def all_built(root: Path) -> list[dict]:
    """Every provider's items; a provider that fails costs its own rows only.
    The sample account's dashboard and routine say so while they are unchanged."""
    from . import sample

    items = []
    for provider in BUILT_PROVIDERS:
        try:
            items.extend(provider(Path(root)) or [])
        except Exception:
            logger.exception("built items failed in %r", provider)
    marked = sample.untouched_urls(root)
    for item in items:
        if item.get("url") in marked:
            item["detail"] = (_("%(detail)s · sample")
                              % {"detail": item.get("detail") or ""}).lstrip(" ·")
    return items


# Files whose presence, or an "ai: adjust:" commit, means the user made Hermit
# their own (the welcome step).
ADJUSTED_FILES = ("theme.css", "layout.toml", "routines.toml")


def has_adjusted(root: Path) -> bool:
    return has_adjusted_files(root) or has_adjust_commit(root)


def has_adjusted_files(root: Path) -> bool:
    """A few stats: a theme.css, layout.toml, routines.toml or a dashboard,
    not counting the sample account's while they are as it wrote them."""
    from . import sample

    root = Path(root)
    sample_files = sample.untouched(root)
    if any((root / name).is_file() and name not in sample_files for name in ADJUSTED_FILES):
        return True
    folder = root / "dashboards"
    return folder.is_dir() and any(f"dashboards/{p.name}" not in sample_files
                                   for p in folder.glob("*.toml"))


def has_adjust_commit(root: Path) -> bool:
    """One git log: any commit named "ai: adjust: ..."."""
    root = Path(root)
    try:
        proc = subprocess.run(["git", "log", "-1", "--format=%h", "--grep=^ai: adjust:"],
                              cwd=root, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 0 and bool(proc.stdout.strip())


# ------------------------------------------------------------------ validation


def near(name: str, choices, cutoff: float = 0.6) -> str:
    """" (did you mean X?)" for a near miss, else ""."""
    match = difflib.get_close_matches(str(name), list(choices), n=1, cutoff=cutoff)
    return f" (did you mean {match[0]}?)" if match else ""


def _toml_problem(name: str, exc: tomllib.TOMLDecodeError) -> str:
    """"<file>: line N: <what>". Python 3.14 gives the line as an attribute;
    before that it is only at the end of the message."""
    text = str(exc)
    line = getattr(exc, "lineno", None)
    found = re.search(r"\s*\(at (?:line (\d+), column \d+|end of document)\)$", text)
    if found:
        line = line or (int(found.group(1)) if found.group(1) else None)
        text = text[:found.start()]
    message = getattr(exc, "msg", None) or text
    return f"{name}: line {line}: {message}" if line else f"{name}: end of file: {message}"


def _load_toml(path: Path, problems: list[str]) -> dict | None:
    try:
        with open(path, "rb") as fh:
            return tomllib.load(fh)
    except tomllib.TOMLDecodeError as exc:
        problems.append(_toml_problem(path.name, exc))
    except OSError as exc:
        problems.append(f"{path.name}: file: cannot be read ({exc.strerror or exc})")
    return None


# The config.toml keys an agent may write without asking (design 6.3). The agent
# rules (datafolder.AGENT_ADJUST_RULES), help/adjust.md and the MCP adjust_config
# tool name exactly these three.
AGENT_CONFIG_KEYS = ("task_types", "outcomes", "silent_days")
# What `check` suggests for a key written almost like one of these ("did you
# mean"). Not a list of what an agent may write: message_window_days and the
# choice of agent are the user's, checked here only so a wrong value is named.
# `stages` is not an agent key either: changing a stage can rewrite company files,
# so it goes through `hermitcrm stages` (help: adjust-stages).
# `stage_rules` (off, warn, enforce) is left out of DEFAULT_CONFIG on purpose, so a
# new data folder's config.toml stays byte for byte what it was; it is named here so
# a near miss is hinted, and it is not an agent key either: a rule an agent can
# switch off is a convention, not a rule.
# `mailboxes` (the sending mailboxes, spec 6.8) is the user's too, never an agent's, and
# has no DEFAULT_CONFIG entry: the key is absent until the first mailbox is added.
# The open-tracking keys (tracking.KEYS, spec 6.14) are the same: the user's, absent
# until Settings > Sending > Open tracking is saved, so new folders keep their bytes.
HINT_KEYS = (*AGENT_CONFIG_KEYS, "message_window_days", "stages", "stage_rules", "mailboxes",
             AGENT_KEY, "tracking_enabled", "tracking_understood", "tracking_hosts",
             "tracking_block_countries")


# The one config.toml problem that is only a warning: the app still reads the
# rest of the file (web.py shows it in the banner and loads on).
UNKNOWN_KEY = "not a setting Hermit reads"
# A problem in the mailboxes list is a warning in the same way: the app loads the rest of
# the file, and sending (not reading) stops until it is fixed.
MAILBOX_PROBLEM = "config.toml: mailboxes: "
# So is a tracking value that cannot be used: that relay is left out (tracking.py).
TRACKING_PROBLEM = "config.toml: open tracking: "


def blocking(problems: list[str]) -> list[str]:
    """The problems that keep a config.toml from being used at all."""
    return [p for p in problems if UNKNOWN_KEY not in p
            and not p.startswith((MAILBOX_PROBLEM, TRACKING_PROBLEM))]


def validate_config(root: Path) -> list[str]:
    path = Path(root) / "config.toml"
    if not path.is_file():
        return []
    problems: list[str] = []
    data = _load_toml(path, problems)
    if data is None:
        return problems
    from .store import DEFAULT_CONFIG

    known = set(DEFAULT_CONFIG) | set(HINT_KEYS)
    for key in data:
        if key not in known:
            hint = near(key, HINT_KEYS)
            if hint:
                problems.append(f"config.toml: {key}: {UNKNOWN_KEY}{hint}")
    if "mailboxes" in data:
        from . import mailboxes, send
        try:
            found = list(mailboxes.load(data, send.settings_from_config(data)).problems)
        except Exception as exc:   # a malformed send_* or my_addresses value
            found = [f"cannot be checked ({type(exc).__name__}: {exc})"]
        problems += [f"{MAILBOX_PROBLEM}{p}" for p in found]
    if any(key.startswith("tracking_") for key in data):
        from . import tracking
        problems += [f"{TRACKING_PROBLEM}{p}" for p in tracking.from_config(data).problems]
    if AGENT_KEY in data:
        value = str(data[AGENT_KEY]).strip().lower()
        if value and value not in AGENTS:
            problems.append(f"config.toml: {AGENT_KEY}: {data[AGENT_KEY]!r} is not one of "
                            f"{', '.join(AGENTS)}{near(value, AGENTS)}")
    if "task_types" in data:
        raw = data["task_types"]
        if not isinstance(raw, list):
            problems.append("config.toml: task_types: must be a list of names or "
                            "{ name = ..., colour = ... } tables")
        else:
            seen = set()
            for i, entry in enumerate(raw, 1):
                entry = {"name": entry} if isinstance(entry, str) else entry
                if not isinstance(entry, dict) or not task_types.clean(entry.get("name")):
                    problems.append(f"config.toml: task_types entry {i}: needs a name")
                    continue
                name = task_types.clean(entry.get("name"))
                if name.lower() in seen:
                    problems.append(f"config.toml: task_types entry {i}: {name} is there twice")
                seen.add(name.lower())
                colour = str(entry.get("colour") or "").strip().lower()
                if colour and colour not in task_types.PALETTE:
                    problems.append(f"config.toml: task_types entry {i}: colour {colour!r} "
                                    f"is not one of {', '.join(task_types.PALETTE)}"
                                    f"{near(colour, task_types.PALETTE)}")
    if "stages" in data:
        problems += stages.problems(data["stages"])
    if "stage_rules" in data:
        bad = stages.rules_problem(data["stage_rules"])
        if bad:
            problems.append(bad)
    if "outcomes" in data:
        raw = data["outcomes"]
        items = [str(o).strip() for o in raw] if isinstance(raw, list) else None
        if not items or not all(items):
            problems.append("config.toml: outcomes: must be a list of at least one "
                            "non-empty name")
        elif len({o.lower() for o in items}) != len(items):
            problems.append("config.toml: outcomes: an outcome is there twice")
    for key in ("call_outcomes", "call_types"):
        if key in data:
            raw = data[key]
            items = [" ".join(str(o).split()) for o in raw] if isinstance(raw, list) else None
            if not items or not all(items):
                problems.append(f"config.toml: {key}: must be a list of at least one "
                                "non-empty name")
            elif len({o.lower() for o in items}) != len(items):
                problems.append(f"config.toml: {key}: a name is there twice")
    if "my_numbers" in data:
        raw = data["my_numbers"]
        if not isinstance(raw, list) or not all(isinstance(n, str) for n in raw):
            problems.append("config.toml: my_numbers: must be a list of phone numbers")
        else:
            problem = calling.plan_own_numbers(raw)[1]
            if problem:
                problems.append(f"config.toml: my_numbers: {problem}")
    if "call_device" in data and data["call_device"] not in calling.DEVICES:
        problems.append("config.toml: call_device: must be one of "
                        + ", ".join(calling.DEVICES))
    if data.get("call_device") == "link":
        problem = calling.link_problem(data.get("call_link"))
        if problem:
            problems.append(f"config.toml: call_link: {problem}")
    for key in ("silent_days", "message_window_days", "keep_in_touch_days"):
        if key in data and (not isinstance(data[key], int) or isinstance(data[key], bool)
                            or data[key] < 1):
            problems.append(f"config.toml: {key}: must be a whole number of days, 1 or more")
    # The follow-up thresholds are not for an agent to change, but the app reads
    # them as whole numbers, so a word there is named instead of crashing a page.
    for key in ("followup_reply_days", "followup_nudge_days"):
        if key in data and (not isinstance(data[key], int) or isinstance(data[key], bool)
                            or data[key] < 0):
            problems.append(f"config.toml: {key}: must be a whole number of days, 0 or more")
    return problems


def validate_fields(root: Path) -> list[str]:
    path = Path(root) / custom.FILENAME
    if not path.is_file():
        return []
    problems: list[str] = []
    data = _load_toml(path, problems)
    if data is None:
        return problems
    try:
        custom.parse(data)
    except custom.FieldError as exc:
        problems += [f"{custom.FILENAME}: {where}: {what}" for where, what in exc.errors.items()]
    return problems


_TOKEN_DECL = re.compile(r"(--[A-Za-z0-9_-]+)\s*:")


def shipped_tokens() -> set[str]:
    text = (Path(__file__).resolve().parent / "static" / "tokens.css").read_text(
        encoding="utf-8")
    return set(_TOKEN_DECL.findall(text))


def validate_theme(root: Path) -> list[str]:
    found = usertheme.path(root)
    if found is None:
        return []
    text = found.read_bytes().decode("utf-8", errors="replace")
    problems = [f"{usertheme.FILENAME}: line {line}: {what}"
                for line, what in usertheme.lint(text)]
    # A token that is almost a real one is a typo that changes nothing.
    tokens = shipped_tokens()
    code = re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m.group(0)), text, flags=re.S)
    for m in _TOKEN_DECL.finditer(code):
        name = m.group(1)
        if name not in tokens:
            # Compared without the "--" every token shares, and strictly: a
            # variable of the user's own is fine, a typo of a token is not.
            match = difflib.get_close_matches(name[2:], [t[2:] for t in tokens], n=1,
                                              cutoff=0.8)
            hint = f" (did you mean --{match[0]}?)" if match else ""
            if hint:
                line = code.count("\n", 0, m.start()) + 1
                problems.append(f"{usertheme.FILENAME}: line {line}: {name} is not a token "
                                f"the app uses{hint}")
    return problems


def validate_messages(root: Path) -> list[str]:
    """messages.toml reads, and the reply and follow-up templates name only slots they fill."""
    path = Path(root) / messaging.MESSAGES_FILE
    if not path.is_file():
        return []
    problems: list[str] = []
    if _load_toml(path, problems) is None:
        return problems
    try:
        messages = messaging.load_messages(root)
    except messaging.MessagesShapeError as exc:
        return [f"{messaging.MESSAGES_FILE}: languages: {exc}"]
    except Exception as exc:  # deep_merge on a value of the wrong shape
        return [f"{messaging.MESSAGES_FILE}: file: {exc}"]
    languages = messages.get("languages")
    if not isinstance(languages, dict):
        return [f"{messaging.MESSAGES_FILE}: languages: must be a table of languages"]
    # The slots a reply or follow-up template may name (outreach.reply_template,
    # outreach.followup_template); anything else would reach the draft as it is.
    known = {"reply_to_interest": ["first", "offer_line", "proof", "first_step_offer",
                                   "question"],
             "follow_up": ["first", "company", "topic", "offer_line", "question"]}
    outreach_tables = messages.get("outreach")
    for name, slots in known.items():
        tables = outreach_tables.get(name) if isinstance(outreach_tables, dict) else None
        for code, table in (tables.items() if isinstance(tables, dict) else ()):
            text = table.get("template") if isinstance(table, dict) else None
            for slot in dict.fromkeys(re.findall(r"\{(\w+)\}", str(text or ""))):
                if slot not in slots:
                    problems.append(f"{messaging.MESSAGES_FILE}: outreach.{name}.{code}: "
                                    f"{{{slot}}} is not a slot{near(slot, slots)}")
    return problems


def validate(root: Path) -> list[str]:
    """Problems in the files an agent may write that the core owns:
    config.toml's keys, fields.toml, theme.css and messages.toml. Each line is
    "<file>: <where>: <what>", for `hermitcrm check` and the hub's banner."""
    out: list[str] = []
    for check in (validate_config, validate_fields, validate_theme, validate_messages):
        try:
            out += check(Path(root))
        except Exception as exc:  # a validator must never stop `check`
            logger.exception("validator %s failed", check.__name__)
            out.append(f"{check.__name__}: internal error: {exc}")
    return out


# Every module with files of its own lists its validate() here; the hub shows
# what they find. `hermitcrm check` calls each module's validate itself.
VALIDATORS: list[Callable[[Path], list]] = [validate, _late("layout", "validate"),
                                            _late("dashboards", "validate"),
                                            _late("routines", "validate"),
                                            _late("frameworks", "validate")]


def all_problems(root: Path) -> list[str]:
    out: list[str] = []
    for check in VALIDATORS:
        try:
            out += check(Path(root)) or []
        except Exception as exc:  # a crashing check must not read as "no problems"
            logger.exception("validator %r failed", check)
            out.append(f"{getattr(check, '__qualname__', check)}: the check itself failed "
                       f"({type(exc).__name__}: {exc})")
    return out
