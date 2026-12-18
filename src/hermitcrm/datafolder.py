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

"""Where the data lives, and `hermitcrm init`: a fresh data folder (optionally with demo data)."""

from __future__ import annotations

import json
import os
import subprocess
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from pathlib import Path

from . import fields, guard, migrations
from .store import DEFAULT_CONFIG, Store

ENV_DATA = "HERMITCRM_DATA"
GIT_AUTHOR = ["-c", "user.name=hermitcrm", "-c", "user.email=hermitcrm@localhost"]
INIT_COMMIT = "init: Hermit CRM data folder"


class NotDataFolder(Exception):
    pass


class InitError(Exception):
    pass


# ------------------------------------------------------------ resolution


def is_data_folder(path: Path) -> bool:
    return (path / "config.toml").is_file() or (path / "companies").is_dir()


def resolve_data_dir(option: str | Path | None = None, env: dict | None = None,
                     cwd: Path | None = None) -> Path:
    """--data, then $HERMITCRM_DATA, then the current directory."""
    env = os.environ if env is None else env
    raw = option or env.get(ENV_DATA) or (cwd or Path.cwd())
    path = Path(raw).expanduser().resolve()
    if not is_data_folder(path):
        raise NotDataFolder(f"Not a Hermit CRM data folder: {path}. Run `hermitcrm init {path}`.")
    return path


# --------------------------------------------------------------- config.toml

# One line of documentation per key; render_config fails if a key has none,
# so defaults (store.DEFAULT_CONFIG) and docs cannot drift apart.
CONFIG_DOCS = {
    "owner_name": "Your name; its first word signs outreach drafts ({owner_first_name}).",
    "owner_email": "Your main email address (informational).",
    "port": "Port of the web app on 127.0.0.1 (`hermitcrm serve --port` overrides it).",
    "host": "Address the web app binds to (`hermitcrm serve --host` overrides it). 0.0.0.0 reaches your phone over the network; Hermit CRM has no password, so use a network you trust.",
    "allowed_hosts": "Host names the web app answers to besides localhost and IP addresses, e.g. [\"mymac.tail1234.ts.net\"]. Other names are refused, which stops DNS-rebinding attacks from web pages. Restart after changing it.",
    "silent_days": "A company with no interaction for this many days counts as silent.",
    "followup_reply_days": "Days before a message they sent and you have not answered shows on the follow-up radar.",
    "followup_nudge_days": "Days before a message you sent and nobody answered shows on the follow-up radar.",
    "keep_in_touch_days": "Days without any interaction before someone outside an open deal shows under Keep in touch on Home.",
    "push_enabled": "Push to the git remote after each commit (when a remote exists).",
    "remote": "Name of the git remote to push to.",
    "backup_dir": "Where `hermitcrm backup` keeps its repository that only grows; empty means ~/.hermitcrm/backups/<folder>-<hash>.git. Must be outside this folder.",
    "welcome_done": "Walkthrough steps you ticked yourself, the ones Hermit CRM cannot see happen.",
    "welcome_dismissed": "Stop showing the walkthrough as the home page; it stays under Help.",
    "disclaimer_accepted": "When you ticked the one-time disclaimer, as local time. Empty means the web app still shows it. Never sent anywhere.",
    "outreach_research": "How the outreach bot researches a contact: scrape (free: the website and LinkedIn pages, then one small AI call) or ai-web (scrape first, then an AI run that may search and read the web, Claude Code only).",
    "outreach_cooldown_days": "The outreach bot leaves out anyone you messaged within this many days.",
    "outreach_fit_field": "Which of your company fields holds a fit score (0 to 100); outreach batches go highest first. Empty or missing: no fit order, the card says so.",
    "outreach_high_fit": "The fit score from which the outreach preview counts a company as high fit (and says how many were never contacted).",
    "outreach_batch_size": "How many contacts an outreach batch takes when you do not say (--limit).",
    "outreach_critic_threshold": "The outreach bot asks the AI to score each draft from 1 to 5 (relevance, personal, tone, honesty). A draft whose lowest score is below this is written once more. 0 turns the critic off. Starts low (2): only a draft that scores 1 somewhere is redone.",
    "messaging_size_field": "Which of your fields holds a headcount, for the drafts that mention team size; empty means the size line always uses its 'unknown' wording.",
    "messaging_team_field": "Which of your fields holds a count of sales people, for the drafts that mention the team; empty means the team line always uses its 'unknown' wording.",
    "enrich_provider": "AI CLI for Enrich: auto, claude, codex, gemini, grok or custom.",
    "enrich_account": "How the AI CLI is signed in: subscription (a ChatGPT, Claude or Gemini plan) or api (an API key). A subscription is not entitled to the same model ids, so Hermit CRM asks for no particular model where that is known to matter.",
    "enrich_command": "Custom enrich command; empty means the provider's own binary.",
    "enrich_model": "Medium-tier model for Enrich and outreach drafts (Ask the Hermit uses Sonnet on Claude unless you set this); empty means the provider default (Claude: claude-sonnet-5-5).",
    "enrich_model_strong": "Strong-tier model for Retry; empty means the provider default (Claude: claude-fable-5-1).",
    "enrich_model_light": "Light-tier model for the outreach bot's scrape research and critic, which read and score rather than write; empty means the provider's cheaper model (Claude: claude-haiku-5-5), or your enrich_model if you set one, or the medium model where no cheaper one is known.",
    "enrich_timeout": "Seconds before an enrich call is abandoned.",
    "ai_tier": "Which model tier Enrich and Ask the Hermit use by default: medium or strong.",
    "ask_timeout": "Seconds before one Ask the Hermit call is abandoned.",
    "theme": "Look of the web app: light, dark or system.",
    "date_format": "How the web app shows and takes dates: iso (2026-12-31), dmy-dash (31-12-2026), dmy (31/12/2026) or mdy (12/31/2026). Files and exports stay YYYY-MM-DD.",
    "sidebar": "The left navigation when a page opens: expanded (icons and labels) or collapsed (icons only). The browser remembers the Collapse button; --sidebar-start in theme.css beats this.",
    "message_window_days": "A message without reply or outcome counts as the last outcome after this many days.",
    "fetch_timeout": "Seconds to wait when Fetch from URL reads a page.",
    "attachment_max_mb": "Largest file you can attach, in MB (1 to 90). History is never rewritten, so a big file stays in the folder.",
    "client_files_root": "A folder on this computer (outside the data folder) holding one folder per company, named after it; the company and contact pages list and open those files. Empty means off.",
    "outcomes": "Outcome choices for an interaction; first = what a reply counts as, last = what silence counts as.",
    "call_outcomes": "Call outcome choices for an outbound call: what happened on the line.",
    "call_types": "Call type choices for an outbound call: what the call was for.",
    "my_numbers": "Your own phone numbers, each with its country code and, if you like, a label after it (\"+49 30 23125 111 mobile\"). Shown as Call from on a contact's Call menu; the first is the default.",
    "call_from": "Which of my_numbers you are calling from now, as + and digits; empty means the first.",
    "call_device": "How the Call menu dials: device (a tel: link this device's phone app opens), qr (a code to scan with your phone) or link (call_link).",
    "call_link": "For call_device = \"link\": the link another calling app opens, with {number} (+ and digits) or {digits} where the number goes, e.g. sip:{number}.",
    "bcc_address": "Address you BCC or forward mail to, e.g. you+crm@gmail.com; empty disables BCC import.",
    "bcc_imap_host": "IMAP server of that mailbox.",
    "bcc_keychain_service": "Keychain (macOS) or Secret Service (Linux) service holding the app password (account = IMAP user).",
    "bcc_lookback_days": "How far back the BCC import searches.",
    "bcc_attachments": "Which attachments of mail you BCC are kept with the logged interaction: documents (real attachments, not a logo in a signature), all (also pictures shown inside the mail) or off.",
    "bcc_create_companies": "Create the company when mail you send or forward reaches a domain no company has (named after the domain); false sends it to To file on Home instead.",
    "my_addresses": "Mail from these addresses is yours (outbound).",
    "bcc_ignore_domains": "Recipients at these domains (colleagues) are never logged.",
    "calendar_keychain_service": "Keychain (macOS) or Secret Service (Linux) service holding the secret ICS URL.",
    "calendar_keychain_account": "Keychain (macOS) or Secret Service (Linux) account for the ICS URL.",
    "calendar_lookback_days": "How far back the calendar import looks.",
    "calendar_ignore_titles": "Events whose title contains one of these are skipped.",
    "calendar_min_attendees": "Events with fewer participants (you included) are skipped.",
    "update_check": "Check for a newer Hermit CRM at most once a day (no identifiers sent).",
    "update_url": "Where that check asks; empty means PyPI. Any URL answering {\"version\": \"1.2.3\"} works.",
    "feedback_email": "Where the Feedback form's mail links send a report (you press Send in your own mail; the app sends nothing). The default is the maker's address; \"\" means no links, only the text to copy.",
    "feedback_prompt": "Now and then, Home asks one question about what would make Hermit CRM better (Ask me later quiets it for a month). false hides that card; the Feedback link at the foot of every page stays.",
    "send_enabled": "Master switch for sending approved outreach email from the app (Settings > Sending). Send now and Schedule are hidden while off.",
    "send_paused": "The kill switch (the Pause button on Outreach): nothing goes out while true.",
    "send_from": "The sending address, one of my_addresses; empty means owner_email. A separate mailbox on its own domain protects your main domain.",
    "send_smtp_host": "SMTP server of the sending mailbox.",
    "send_smtp_port": "587 (STARTTLS) or 465 (SSL).",
    "send_smtp_user": "SMTP user; empty means send_from.",
    "send_imap_host": "IMAP server of the sending mailbox (reply guard, bounce scan, the Sent check; same user and app password).",
    "send_keychain_service": "Keychain (macOS) or Secret Service (Linux) service holding the sending mailbox's app password (account = SMTP user).",
    "send_window": "Hours when scheduled mail goes out, HH:MM-HH:MM, in your time zone.",
    "send_days": "Days when scheduled mail goes out: mon, tue, wed, thu, fri, sat, sun.",
    "send_ramp": "Daily cap for weeks 1, 2, 3... counted from the first send of a new mailbox; after the last week send_daily_cap applies.",
    "send_daily_cap": "The most emails per day. 50 is the plan (the ramp starts at 10 and steps up); more than 150 for more than 1-2 days in a row is strongly discouraged, so a third day in a row is held at 150.",
    "send_min_gap_minutes": "The least time between two sends.",
    "send_company_gap_hours": "The least time between two emails to one company (or one email domain).",
    "send_grace_minutes": "How long after Schedule the earliest slot is, so a mistake can still be undone.",
    "send_overdue_minutes": "An item later than this is moved to the next free slot, never sent in a burst.",
    "send_attachment_max_mb": "The most all the files of one email may add up to, in MB (1 to 25). Mail grows by about a third when it is sent, and most mail servers refuse more than 25 MB.",
    "send_email_block_countries": "ISO country codes whose companies are never mailed by email (the card suggests LinkedIn); empty means no country is blocked.",
    "send_reply_scan_minutes": "How often, in minutes, the send job reads the sending mailbox for replies, out-of-office mail and bounces while a sequence is open or something was sent in the last 30 days. 0 switches it off; the check just before each send still looks for mail from that contact.",
    "sequence_ooo_days": "How long a sequence pauses after an out-of-office reply that names no return date.",
    "linkedin_invites_per_day": "The most connection invites in a LinkedIn session day.",
    "linkedin_invites_per_week": "The most connection invites in any rolling 7 days.",
    "linkedin_messages_per_day": "The most messages to existing connections per day.",
    "linkedin_session_size": "Cards in one LinkedIn session.",
    "linkedin_gap_seconds": "The shortest and longest countdown between two LinkedIn cards.",
    "linkedin_session_break_minutes": "The least time between two LinkedIn sessions.",
}


# Keys Hermit reads that are not in DEFAULT_CONFIG, so `render_config` does not write
# them and a new config.toml keeps its bytes: Settings writes them when they are used.
OPTIONAL_CONFIG_DOCS = {
    "tracking_enabled": "Open tracking of sequence email (Settings > Sending > Open tracking); false by default. It counts only with tracking_understood, a relay in tracking_hosts and track_opens = true on the sequence.",
    "tracking_understood": "Ticked in Settings: you understand that a tracking pixel needs the recipient's consent in the EU. Open tracking stays off without it.",
    "tracking_hosts": "Your open-tracking relays: sending domain = relay address, e.g. { \"example.com\" = \"https://t.example.com\" }. https only (http only on localhost). The relay's secret is tracking_secret, never here.",
    "tracking_block_countries": "Country codes whose companies are never tracked; a company with no country is not tracked either. The default is every EU and EEA country plus CH and GB.",
}


def _toml_value(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    return json.dumps(str(value), ensure_ascii=False)


def render_config() -> str:
    lines = ["# Hermit CRM configuration. Every key is optional and shown with its default.",
             "# Uncomment a line to change it. Secrets (app password, calendar URL) never",
             "# go here: use HERMITCRM_* environment variables, .secrets.toml or the OS keyring.",
             ""]
    for key, default in DEFAULT_CONFIG.items():
        lines.append(f"# {CONFIG_DOCS[key]}")
        lines.append(f"# {key} = {_toml_value(default)}")
        lines.append("")
    return "\n".join(lines)


# ------------------------------------------------------------------ files

GITIGNORE = """.secrets.toml
inbox/.last-run.json
inbox/.last-calendar-run.json
inbox/upcoming.json
inbox/.last-routines.json
.DS_Store
"""

AGENT_RULES = """# Hermit CRM data folder: rules for AI agents

This folder is a CRM. Data lives in `companies/<slug>/` as Markdown with YAML
front matter: `company.md`, `contacts/<slug>.md` and `interactions/<id>.md`.
The web app (`hermitcrm serve`, http://127.0.0.1:8765) and these files are two
views of the same data, and every change is a git commit. Run the commands
below from this folder, or add `--data <this folder>`.

Reading rules, in order of cost:
1. Read PIPELINE.md first. For pipeline reviews it is usually enough.
2. For one account, run `hermitcrm show <slug>` rather than opening files.
3. For "what happened recently", run `hermitcrm digest --days 7`.
4. For numbers (activity, funnel, outcomes, messages), run `hermitcrm report --days 30 --md`.
5. Open interaction files directly only when the exact wording matters
   (drafting a reply, judging tone). Never read all interactions.
6. Never edit PIPELINE.md by hand; it is generated.
7. For outreach wording, read MESSAGING.md (the playbook) and messages.toml
   (if present) before drafting anything.
8. For how a feature works: `hermitcrm help <topic>` (topics: `hermitcrm help`).

Creating a record (company, contact, interaction):

    hermitcrm add company "Acme BV" --country NL --website acme.example.com
    hermitcrm add contact acme "Jane Roe" --title CTO --email jane@example.com
    hermitcrm add interaction acme --channel email --direction out \
        --contact jane-roe --subject "Intro" --body -

- `add` writes the file, regenerates PIPELINE.md and commits, in that order.
  It has no --apply and no dry run: it always writes.
- Each command prints the slug it assigned. Use that slug in the next command;
  never guess one, and never invent a file path of your own.
- `--body -` reads the message from stdin, so newlines survive intact.
- Any field the flags do not cover: `--set field=value`, repeatable. The known
  fields are listed in the error when a name is wrong.
- Logging an interaction moves a company from prospect to engaged in the same
  commit. That is intended; do not undo it.

Writing rules:
- Prefer `hermitcrm add` over hand-written YAML, and the web app or a hand edit
  of front matter over ad-hoc scripts.
- Keep front-matter keys you do not recognise; Hermit CRM preserves them.
- After editing files by hand, run `hermitcrm check`, then `hermitcrm rebuild`.
- Commit messages for AI-made changes start with "ai:".
- Never rewrite interaction bodies; they are the record.
- Files kept with notes live in `companies/<slug>/attachments/` and are listed under
  `attachments:` in the interaction that owns them. Never edit, rename or delete one
  by hand; add one with `hermitcrm attach <company> <file>` and list them with
  `hermitcrm attachments`.
- Never put secrets in config.toml and never commit .secrets.toml.
- A company with `sample: true` is the made-up sample account: never draft
  outreach for it and leave it out of reviews and counts.
- To change how the app looks, write overrides to `theme.css` in this folder
  (`hermitcrm help settings`, "Your own look"). Never edit the Hermit CRM package.

"""

AGENT_BACKUP_RULES = """Backups and undo (`hermitcrm help backups`):
- This folder is backed up every few minutes to a repository outside it that
  only grows (`hermitcrm backup status` says where, under ~/.hermitcrm/backups/).
- Never rewrite history here: no `git reset --hard`, `commit --amend`, `rebase`,
  `filter-branch`, `git clean -f` or `push --force`. Undo with a new commit instead.
- For Claude Code these commands are blocked: `.claude/settings.json` denies
  them in every permission mode. A refusal is intended; do not work around it
  (another form of the command, a script, `bash -c`). Ask the user instead.
- Never touch ~/.hermitcrm/backups/, .git/hermitcrm-backup.json or
  .claude/settings.json.
- To undo damage: `hermitcrm backup list <path>` finds the version,
  `hermitcrm backup restore <id> <path>` shows what would change, `--apply`
  does it (as a new commit). Say what you restored and from which version.
"""

# Its own constant so migration 6 can add it to CLAUDE.md files written before it.
AGENT_RULES += AGENT_BACKUP_RULES

# Make it yours (`hermitcrm help adjust`). Its own constant so migration 8 can
# add it to CLAUDE.md and AGENTS.md files written before it.
AGENT_ADJUST_RULES = """Adjusting Hermit (`hermitcrm help adjust`, or `/hermit` in Claude Code):
- Asked to change Hermit itself (a field, a dashboard, a page layout, templates,
  a routine, the look)? Run `hermitcrm help adjust` first and follow it.
- Write without asking only fields.toml, layout.toml, dashboards/*.toml,
  routines.toml, theme.css, messages.toml, MESSAGING.md, and the task_types,
  outcomes and silent_days keys of config.toml.
- Records change only through `hermitcrm add` and `hermitcrm set`. `set` shows a
  dry run first: show it to the user and wait for a yes before `--apply`.
- Run `hermitcrm check` after every change and fix what it reports.
- One commit per change, with only its files: `ai: adjust: <what>`.
- Undo a change with `hermitcrm undo <sha>` (a new commit). Never send anything:
  messages and routines only write drafts.
"""

AGENT_RULES += "\n" + AGENT_ADJUST_RULES

# Sending from the app (`hermitcrm help sending`). Its own constant so migration
# 14 can add it to CLAUDE.md and AGENTS.md files written before it.
AGENT_SEND_RULES = """Sending mail (`hermitcrm help sending`):
- The person approves every outreach message; Hermit then sends approved email on a
  schedule. You never schedule or send mail (`hermitcrm outreach schedule`,
  `outreach send-now`, `send due`) unless the person asks for it in this conversation.
  Drafting and `outreach ready` are not sending.
- Never change the `send_*`, `linkedin_*` and `tracking_*` settings or the `mailboxes`
  list in config.toml, the sending passwords, the relay secret (`tracking_secret`),
  `outreach/suppressed.toml` or `.git/hermitcrm-send.json` without being asked. Open
  tracking is the person's decision: `track_opens` in `sequences.toml` does nothing
  until they switch tracking on in Settings.
- Pause is the kill switch: `hermitcrm send pause`. Only the person lifts it
  (`hermitcrm send resume`).
- LinkedIn is never automated: the person sends every message and invite themselves.
"""

AGENT_RULES += "\n" + AGENT_SEND_RULES

# The send-rules bullet as it read before the mailboxes list (format 30 and
# older). Migration 31 swaps it for the current one in CLAUDE.md and AGENTS.md.
AGENT_SEND_RULES_OLD_LINE = """- Never change the `send_*` and `linkedin_*` settings in config.toml, the sending
  password, `outreach/suppressed.toml` or `.git/hermitcrm-send.json` without being asked.
"""

# The send-rules bullet as migration 31 wrote it (formats 31 and 32), frozen so
# m31's output never changes. Migration 33 swaps it for the current one, which
# names open tracking's settings and secret.
AGENT_SEND_RULES_M31_LINE = """- Never change the `send_*` and `linkedin_*` settings or the `mailboxes` list in
  config.toml, the sending passwords, `outreach/suppressed.toml` or
  `.git/hermitcrm-send.json` without being asked.
"""

# Sequences (`hermitcrm sequence`): approving an enrolment is sending. Its own
# constant so migration 29 can add it to CLAUDE.md and AGENTS.md files written before it.
AGENT_SEQUENCE_RULES = """Sequences (`hermitcrm sequence`):
- A sequence sends several messages to one person over days. Approving an enrolment is
  sending: every email in it then goes out on its day without another question. You
  never approve or reapprove (`hermitcrm sequence approve`, `sequence reapprove`), and
  never `sequence move --checked`: it says the person looked in a mailbox's Sent folder,
  which you cannot know. The person reads the texts and approves them.
- You enrol, pause, resume, stop, run or move a sequence (`sequence enrol`, `pause`,
  `resume`, `stop`, `run`, `move`) only when the person asks for it in this
  conversation.
- You may edit the definitions in `sequences.toml` when asked. Never edit a file in
  `sequences/`, or an outreach file that has an `enrolment:` key: a file changed outside
  the app is held back and its sequence pauses until the person has read it again.
"""

AGENT_RULES += "\n" + AGENT_SEQUENCE_RULES

# The first two sequence bullets as they read before `sequence move` was named in them
# (format 31 and older). Migration 32 swaps them for the current ones in CLAUDE.md and
# AGENTS.md.
AGENT_SEQUENCE_RULES_OLD_BULLETS = """- A sequence sends several messages to one person over days. Approving an enrolment is
  sending: every email in it then goes out on its day without another question. You
  never approve or reapprove (`hermitcrm sequence approve`, `sequence reapprove`). The
  person reads the texts and approves them.
- You enrol, pause, resume, stop or run a sequence (`sequence enrol`, `pause`, `resume`,
  `stop`, `run`) only when the person asks for it in this conversation.
"""

# The Claude Code skill behind `/hermit <request>`, which the Adjust handoff
# types in. Only a pointer: the recipes live in the package's help topics, so
# the skill never goes stale when Hermit is upgraded.
SKILL = ".claude/skills/hermit/SKILL.md"

AGENT_SKILL = """---
name: hermit
description: "Change, adjust, automate or customise this CRM: fields, dashboards, page layout, bulk changes, routines, messages, the look. Use it when the user asks to change how Hermit CRM works or looks, to automate something in it, or to change many records at once."
---

Run `hermitcrm help adjust` in this folder and follow it. It says which files
you may write, which recipe fits the request (`hermitcrm help adjust-<topic>`)
and the rules: a dry run first, `hermitcrm check`, one commit per change, and
never sending anything.

The request may start with `Asked on <title> (<path>)`: the page the user was
on. Look at that page's records first (for `/companies/<slug>`, run
`hermitcrm show <slug>`), so the change fits what they were looking at.
"""

# Every earlier text of the skill that Hermit wrote. A file still holding one
# of them is Hermit's own and may be replaced; any other text is the user's.
AGENT_SKILL_PREVIOUS: tuple[str, ...] = ()


def _write_hermit_text(root: Path, rel: str, text: str, previous: tuple[str, ...],
                       apply: bool) -> bool:
    """Write `text` to `rel` unless the folder has it; True if it was (or would
    be) written. A file that still holds one of Hermit's `previous` texts is
    replaced; a file with any other text is the user's and is kept as it is."""
    path = Path(root) / rel
    if path.is_symlink() or path.exists():
        try:
            current = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return False  # not ours to judge, so not ours to replace
        if current == text or current not in previous:
            return False
    if apply:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return True


def write_skill(root: Path, apply: bool = True) -> bool:
    """Write the /hermit skill unless the folder has it; True if it was (or
    would be) written. A file of that name with text of the user's own is
    kept as it is."""
    return _write_hermit_text(root, SKILL, AGENT_SKILL, AGENT_SKILL_PREVIOUS, apply)


# The skills pack: one Claude Code skill per everyday job (`/hermit-daily` and
# so on), so an agent is useful in a new folder without being taught. Each text
# is a Markdown file in the package, `skills/<name>.md`, and is written to
# `.claude/skills/<name>/SKILL.md` by `init` and by `hermitcrm migrate`.
SKILL_NAMES = ("hermit-daily", "hermit-log", "hermit-research", "hermit-weekly",
               "hermit-import")

# Every earlier text of each skill that Hermit wrote, as AGENT_SKILL_PREVIOUS is
# for /hermit. Changing a skill's file means adding its old text here first, or
# folders that have the old one never get the new one.
SKILLS_PREVIOUS: dict[str, tuple[str, ...]] = {name: () for name in SKILL_NAMES}


def skill_path(name: str) -> str:
    return f".claude/skills/{name}/SKILL.md"


def skill_text(name: str) -> str:
    from importlib import resources

    return (resources.files("hermitcrm").joinpath("skills", f"{name}.md")
            .read_text(encoding="utf-8"))


def _state(root: Path, rel: str, text: str, previous: tuple[str, ...]) -> str:
    path = Path(root) / rel
    if not (path.is_symlink() or path.exists()):
        return "missing"
    try:
        current = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return "yours"
    if current == text:
        return "ok"
    return "old" if current in previous else "yours"


def skill_states(root: Path) -> list[tuple[str, str]]:
    """Each Claude Code skill, /hermit first, with its state in this folder: ok
    (Hermit's current text), yours (a text of the user's own, which Hermit
    keeps), old (an older Hermit text, which `hermitcrm migrate` replaces) or
    missing."""
    return [("hermit", _state(root, SKILL, AGENT_SKILL, AGENT_SKILL_PREVIOUS)),
            *((name, _state(root, skill_path(name), skill_text(name),
                            SKILLS_PREVIOUS.get(name, ()))) for name in SKILL_NAMES)]


def write_skills(root: Path, apply: bool = True) -> list[str]:
    """Write the skills pack, each skill unless the folder has it or a text of
    the user's own in its place. The paths written (or that would be)."""
    return [skill_path(name) for name in SKILL_NAMES
            if _write_hermit_text(root, skill_path(name), skill_text(name),
                                  SKILLS_PREVIOUS.get(name, ()), apply)]


MESSAGING = """# Messaging playbook

Hermit CRM's outreach bot reads this file before it writes a draft for you.
Write here what you want said and how it should sound, in your own words. The
bot follows these notes, so be specific: a sentence it may use is worth more
than a rule it has to guess at.

## General notes

Write the tone and the rules that apply to every approach: how formal you are,
how you address people, what you never say or promise, and anything the bot
must leave for you to check by hand (a price, a client name, a claim).

## Approaches

Each approach is one offer to one audience, with its own `# Approach: <name>`
block below these notes. The sections in a block are Offer, Personas, Proof,
Why you, Voice, Channels, Don'ts, Disqualifiers and Lessons. Fill in what you
know; the hint under each heading says what goes there. Lessons is filled by
you or by accepting a suggestion from the learning page.

## Languages

The draft language follows the company's country: German for DE/AT/CH/LI,
Dutch for NL, French for FR/LU/MC, English for everything else (Belgium
included, since it depends on the region).

## What worked (write your own notes here)

- 
"""


# The demo folder's playbook: a made-up business (fractional sales leadership)
# with two approaches for two audiences, there to show a filled playbook. It is
# example content only; a new folder without --demo gets one empty approach.
_DEMO_SHARED = {
    "why": "Cheaper and quicker than hiring a full-time Head of Sales, and the process "
           "stays when I leave. An agency sells for you; I build the team that sells.",
    "voice": "- Plain, direct, short sentences.\n- First names, informal address.\n"
             "- No jargon, no buzzwords.\n- Sign off with my first name.",
    "channels": "- email: one short paragraph, one question about how they sell today.\n"
                "- LinkedIn: two sentences, no link, a question about the team.",
    "donts": "- No invented familiarity (\"loved your post\" when none was read).\n"
             "- No \"I hope this finds you well\".\n- No claims without proof above.\n"
             "- Never name competitors.",
}
DEMO_APPROACHES = [
    ({"name": "Founder coaching",
      "offer_line": "I coach founders who still do all the selling, so sales stops "
                    "depending on their calendar.",
      "icp": {"industries": ["b2b-saas", "analytics"],
              "countries": ["DE", "NL", "GB", "IE", "SE"],
              "ranges": {"fte_estimate": [5, 40], "ae_count": [0, 0]},
              "funding": ["bootstrapped", "seed"],
              "signals": ["founder-still-sells", "first-sales-hire-planned"]},
      "disqualifiers": [{"tag_present": ["customer", "do-not-contact"]}],
      "personas": {"founder": {"titles": ["CEO", "Founder", "Co-Founder",
                                          "Managing Director"]}}},
     {**_DEMO_SHARED,
      "offer": "Two hours a week for three months: we turn how you sell into a "
               "written process and get you ready for your first sales hire.\n"
               "Fixed monthly fee. I do not sell for you.",
      "personas": "- founder: closes every deal personally and has no time to build "
                  "a team. Cares about getting time back; ignores tooling talk.",
      "proof": "- A made-up example: a 12-person software company closed its first "
               "deal without the founder in the room after eight weeks.",
      "disqualifiers": "- They want someone to sell for them (lead generation, "
                       "cold calling).",
      "lessons": {"worked": "- A question about who closes deals today got the most "
                            "replies (made-up example).",
                  "open": "- Whether German founders prefer email or LinkedIn."}}),
    ({"name": "Scaling the sales team",
      "offer_line": "I work as your fractional Head of Sales: part-time, no minimum term.",
      "first_step_offer": "The first call is free and all about you, without a sales pitch.",
      "icp": {"industries": ["b2b-saas", "robotics", "analytics"],
              "countries": ["DE", "NL", "GB", "IE", "SE"],
              "ranges": {"fte_estimate": [10, 150], "ae_count": [1, 8]},
              "funding": ["seed", "series-a"],
              "signals": ["no-sales-leader", "hiring-sales"]},
      "disqualifiers": [{"tag_present": ["customer", "do-not-contact"]}],
      "personas": {"founder": {"titles": ["CEO", "Founder", "Co-Founder",
                                          "Managing Director"]},
                   "sales-lead": {"titles": ["Sales Lead", "Senior Account Executive",
                                             "Account Executive"]}}},
     {**_DEMO_SHARED,
      "offer": "Two days a week I run sales for you: pipeline reviews, coaching your "
               "salespeople, a repeatable process and the hire of a full-time sales "
               "leader when you are ready.\nMonthly fee, cancel any month. I do not "
               "run lead generation or cold calling for you.",
      "personas": "- founder: still manages the salespeople and has no time for it. "
                  "Cares about growth without a costly senior hire.\n- sales-lead: "
                  "the first salesperson, without a manager to learn from. Cares "
                  "about a clear process and coaching.",
      "proof": "- A made-up example: a 30-person software company doubled its "
               "qualified pipeline in two quarters.\n- Another made-up example: the "
               "first two salespeople reached quota in their fourth month.",
      "disqualifiers": "- They already have a Head of Sales, VP Sales or CRO.\n"
                       "- A sales leader starts in the next three months.",
      "lessons": {"failed": "- Asking for a meeting in the first message (made-up "
                            "example)."}}),
]
# A new folder's playbook: the general notes without the old "What worked"
# list, which every approach now has as its Lessons.
NEW_MESSAGING = MESSAGING.split("## What worked")[0].rstrip("\n") + "\n"


def new_playbook(demo: bool = False) -> str:
    """MESSAGING.md for a new folder: the general notes plus one empty approach;
    in a demo folder the two made-up approaches, filled in."""
    from . import playbook

    text = playbook.upgrade_text(NEW_MESSAGING)
    if not demo:
        return text
    first = playbook.parse(text).approaches[0].name
    for i, (front, sections) in enumerate(DEMO_APPROACHES):
        if i == 0:
            text = playbook.apply_approach(text, first, front, sections)
        else:
            text = playbook.add_approach(text, front["name"])
            text = playbook.apply_approach(text, front["name"], front, sections)
    return text


# ------------------------------------------------------------------- init


GIT_MISSING = (
    "git is not on PATH. A Hermit CRM data folder is a git repository, so there "
    "is nothing sensible to create without it. See step 1 of INSTALL.md: on a Mac "
    "that is Apple's Command Line Tools, or, on a Mac with no screen for their "
    "installer, a git of your own from conda-forge."
)

GIT_STUB = (
    "git on this Mac is Apple's placeholder for git, not git: it only asks for the "
    "Command Line Tools to be installed. Run xcode-select --install and click "
    "Install in the window it opens, or put a real git on PATH. Step 1 of "
    "INSTALL.md covers both, including the case where no one is at the screen."
)


def _git(args: list[str], cwd: Path) -> str:
    try:
        proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    except FileNotFoundError:
        raise InitError(GIT_MISSING) from None
    if proc.returncode != 0:
        stderr = proc.stderr.strip()
        # The stub always exists and always "runs", so a plain "git init failed"
        # sends people looking for a broken repo instead of a missing toolchain.
        if "No developer tools were found" in stderr or "xcode-select" in stderr:
            raise InitError(GIT_STUB)
        raise InitError(f"git {' '.join(args)} failed: {stderr}")
    return proc.stdout


def init_folder(target: str | Path, demo: bool = False, now: datetime | None = None,
                demo_sequences: bool = False) -> Path:
    """A new data folder at `target`. `demo`: with the fictional companies;
    `demo_sequences` (the command line's `init --demo`): also a demo sequence
    with someone in every tab of the Sequences page."""
    path = Path(target).expanduser().resolve()
    if path.exists() and not path.is_dir():
        raise InitError(f"{path} exists and is not a folder.")
    if path.exists() and any(path.iterdir()):
        existing_repo = (path / ".git").exists() and not (path / "config.toml").exists()
        if not existing_repo:
            raise InitError(f"Refusing to init {path}: the folder is not empty "
                            "(an existing git repo without config.toml is allowed).")
    path.mkdir(parents=True, exist_ok=True)
    if not (path / ".git").exists():
        _git(["init", "-q", "-b", "main"], path)

    (path / "config.toml").write_text(render_config(), encoding="utf-8")
    for folder in ("companies", "inbox"):
        (path / folder).mkdir(exist_ok=True)
        (path / folder / ".gitkeep").touch()
    gitignore = path / ".gitignore"
    existing = gitignore.read_text(encoding="utf-8") if gitignore.exists() else ""
    missing = [line for line in GITIGNORE.splitlines() if line not in existing.splitlines()]
    if missing:
        sep = "" if not existing or existing.endswith("\n") else "\n"
        gitignore.write_text(existing + sep + "\n".join(missing) + "\n", encoding="utf-8")
    for name in ("CLAUDE.md", "AGENTS.md"):
        (path / name).write_text(AGENT_RULES, encoding="utf-8")
    guard.write(path)
    write_skill(path)
    write_skills(path)
    if not (path / "MESSAGING.md").exists():
        (path / "MESSAGING.md").write_text(new_playbook(demo), encoding="utf-8")
    migrations.write_format(path, migrations.LATEST)

    from . import pipeline

    store = Store(path)
    store.load()
    if demo:
        store = load_demo(path, now or datetime.now(), sequences=demo_sequences)
    pipeline.write(store)
    _git(["add", "-A"], path)
    _git([*GIT_AUTHOR, "commit", "-q", "-m", INIT_COMMIT], path)
    return path


# ------------------------------------------------------------------- demo

DEMO_COMPANIES = [
    # (name, website, country, source, fte, ae, oneliner, tags, score, fit)
    ("Northwind Robotics", "https://northwind-robotics.example.com", "DE", "referral",
     "~45", 3, "Warehouse picking robots for mid-size retailers", ["robotics", "demo"], 8, 78),
    ("Bluefin Analytics", "https://bluefin-analytics.example.com", "NL", "linkedin-search",
     "~18", 1, "Churn dashboards for subscription apps", ["saas", "demo"], 7, 70),
    ("Copperleaf Studio", "https://copperleaf-studio.example.org", "FR", "event",
     "~9", None, "Brand design studio for food start-ups", ["agency", "demo"], 5, 40),
    ("Tallpine Software", "https://tallpine-software.example.com", "GB", "list",
     "", None, "Scheduling software for clinics", ["saas", "demo"], None, None),
    ("Quartzline Logistics", "https://quartzline-logistics.example.com", "US", "inbound",
     "~120", 6, "Freight tracking for small shippers", ["logistics", "demo"], 9, 85),
    ("Emberoak Foods", "https://emberoak-foods.example.org", "SE", "network",
     "~30", 2, "Plant-based ready meals", ["food", "demo"], 4, 35),
    ("Driftwood Media", "https://driftwood-media.example.com", "NL", "list",
     "~4", None, "Podcast production for B2B brands", ["media", "demo"], 2, 20),
    ("Glasshouse Health", "https://glasshouse-health.example.com", "IE", "event",
     "~25", 1, "Patient intake forms for dental clinics", ["healthtech", "demo"], 6, 66),
    # Prospects for the outreach bot: never contacted, so `hermitcrm outreach
    # preview` has a batch to show (and one likely duplicate, one do-not-contact).
    ("Lindenhof Data", "https://lindenhof-data.example.com", "DE", "list",
     "~22", 1, "Data pipelines for mid-size insurers", ["analytics", "demo"], None, 82),
    ("Kestrel Metrics", "https://kestrel-metrics.example.org", "NL", "linkedin-search",
     "~12", 0, "Usage analytics for B2B apps", ["analytics", "demo"], None, 74),
    ("Saltmarsh Labs", "https://saltmarsh-labs.example.com", "IE", "list",
     "~60", 3, "Inspection robots for food producers", ["robotics", "demo"], None, 68),
    ("Saltmarsh Labs AI", "https://saltmarsh-ai.example.com", "IE", "list",
     "", None, "Inspection robots for food producers", ["robotics", "demo"], None, 66),
    ("Ravenmoor Systems", "https://ravenmoor-systems.example.org", "FR", "event",
     "~15", 1, "Booking software for climbing gyms", ["analytics", "do-not-contact", "demo"],
     None, 71),
]


# The demo folder defines three fields of its own. A plain `hermitcrm init`
# writes no fields.toml at all -- these exist to show what user-defined fields
# look like once they hold something, which an empty Settings form cannot.
DEMO_FIELDS = [
    fields.FieldDef(key="my_score", label="my score", type="number",
                    help="your own 0 to 10", show_in=["detail", "board", "companies"]),
    fields.FieldDef(key="fte_estimate", label="FTE estimate", type="text",
                    help="as written, e.g. ~13", show_in=["detail", "companies"]),
    fields.FieldDef(key="ae_count", label="AE count", type="number",
                    show_in=["detail"]),
    fields.FieldDef(key="fit_score", label="fit", type="number", help="0 to 100",
                    show_in=["detail", "companies"]),
]

SAMPLE_NOTES = """This is a **sample account**. Northwind Robotics, its people and everything
that happened with them are made up, so you can see what a worked account
looks like:

- the timeline: a LinkedIn message and its reply, a meeting, a proposal, and
  an answer from Jonas that you still owe a reply to (Home lists it);
- the stage history, from prospect to offer, with a monthly value;
- the next step, and tasks on the company and on a person.

It is a German company, so a draft written for it comes out in German.

Remove it with **Remove** in the bar at the top of every page. Your own
companies are never touched.
"""


class _Demo:
    """Builds the fictional accounts, each on dates in the past.

    The store's clock is moved to every event's date while it is written, so
    `created`, the stage history and the timeline read like weeks of real work
    and the reports and the radar have something to show from the first minute.
    """

    def __init__(self, store: Store, today):
        self.store = store
        self.today = today
        self.when = datetime.combine(today - timedelta(days=42), time(9, 0))

    @contextmanager
    def backdated(self):
        # A single-user app: a page rendered during these few writes could see
        # the past date, which is harmless.
        old = self.store.clock
        self.store.clock = lambda: self.when
        try:
            yield self
        finally:
            self.store.clock = old

    def at(self, days_ago: int, hour: int = 9, minute: int = 0) -> str:
        self.when = datetime.combine(self.today - timedelta(days=days_ago), time(hour, minute))
        return self.when.strftime("%Y-%m-%dT%H:%M")

    def due(self, days: int) -> str:
        return (self.today + timedelta(days=days)).isoformat()

    def company(self, index: int, days_ago: int, sample: bool = False) -> str:
        name, site, country, source, fte, ae, oneliner, tags, score, fit = DEMO_COMPANIES[index]
        self.at(days_ago)
        if sample:
            custom, notes, tags = {"sample": True}, SAMPLE_NOTES, ["robotics", "sample"]
        else:
            custom = {"fte_estimate": fte, "ae_count": ae, "my_score": score,
                      "fit_score": fit}
            notes = f"Demo company. {oneliner}.\n"
        return self.store.create_company(name, website=site, country=country, source=source,
                                         product_oneliner=oneliner, tags=tags,
                                         custom=custom, notes=notes).slug

    def person(self, slug: str, days_ago: int, first: str, last: str, title: str,
               role: str = "", phone: str = "") -> str:
        self.at(days_ago)
        domain = self.store.get(slug).website.split("//")[1]
        return self.store.create_contact(slug, first, last, title=title, role=role,
                                         email=f"{first.lower()}@{domain}", phone=phone).slug

    def log(self, slug, days_ago, channel, direction, contact, body, subject="",
            outcome="", hour=10):
        return self.store.create_interaction(slug, channel=channel, direction=direction,
                                             contact=contact, date=self.at(days_ago, hour),
                                             subject=subject, outcome=outcome, body=body)

    # The story's stages, by what they are: an open stage by its place in the
    # list, a closed one by its role. A folder that kept the default names is
    # used as it is.
    _OPEN_PLACE = {"prospect": 0, "engaged": 1, "discovery": 2, "offer": -1}
    _ROLE = {"won": "won", "lost": "lost", "disqualified": "closed",
             "temp-disqualified": "parked"}

    def story_stage(self, name: str) -> str:
        """The stage of this folder that plays `name` in the sample's story."""
        stages = self.store.stages
        if name in self._OPEN_PLACE:
            if stages.is_open(name):
                return name
            open_ = stages.open
            place = self._OPEN_PLACE[name]
            return open_[-1] if place < 0 else open_[min(place, len(open_) - 1)]
        if stages.role_of(name) == self._ROLE[name]:
            return name
        return (stages.with_role(self._ROLE[name]) or [stages.entry])[0]

    def move(self, slug, days_ago, hour=12, **fields):
        self.at(days_ago, hour)
        if "stage" in fields:
            fields["stage"] = self.story_stage(fields["stage"])
        self.store.update_company(slug, **fields)

    # --- the accounts

    def northwind(self, sample: bool = False) -> str:
        """Reached out, got a reply, met, sent a proposal that is still open."""
        s = self.company(0, 42, sample)
        # Phone numbers in the demo come from ranges reserved for fiction (DE 030
        # 23125 xxx, GB 020 7946 0xxx, US 512 555 01xx), so a click dials no one real.
        lena = self.person(s, 41, "Lena", "Vogt", "COO", "decision-maker",
                           phone="+49 30 23125 111 (mobile)")
        jonas = self.person(s, 41, "Jonas", "Brandt", "Head of Operations", "champion")
        self.log(s, 35, "linkedin", "out", lena,
                 "Hi Lena,\nNorthwind Robotics is growing fast.\nWorth a short call?\n\nAlex\n")
        self.log(s, 33, "linkedin", "in", lena, "Hi Alex, sure. Thursday works.\n")
        self.log(s, 28, "meeting", "out", lena, "Intro call. Pain: slow onboarding of pickers.",
                 subject="Intro call: wants a proposal for two sites")
        self.move(s, 28, stage="discovery", value_eur_month=4000)
        self.at(27)
        self.store.add_task(s, "Confirm who signs off the budget")
        self.store.set_task_done(s, 0)
        self.log(s, 6, "email", "out", jonas,
                 "Hi Jonas,\nattached the proposal for both sites.\n\nAlex\n",
                 subject="Proposal sent")
        self.move(s, 6, hour=11, stage="offer", next_step="Follow up on the proposal",
                  next_step_due=self.due(3))
        self.log(s, 2, "email", "in", jonas,
                 "Thanks Alex. Can you send the case study for the second site "
                 "before we decide?\n", subject="Re: Proposal sent")
        self.at(2, 12)
        self.store.add_task(s, "Send Jonas the case study", due=self.due(5), contact=jonas)
        self.store.add_task(s, "Book a site visit in Hamburg", due=self.due(10))
        return s

    def bluefin(self) -> str:
        """A message, a call, discovery with an overdue next step."""
        s = self.company(1, 41)
        joris = self.person(s, 40, "Joris", "Veldkamp", "Founder & CEO", "decision-maker")
        self.log(s, 30, "email", "out", joris,
                 "Hi Joris,\nyou're at ~18 people now.\nInterested in how similar teams "
                 "got past 20?\n\nAlex\n", subject="Getting past 20", outcome="successful")
        self.log(s, 20, "call", "out", joris, "Good call; budget decision next quarter.",
                 subject="Discovery booked")
        self.move(s, 20, stage="discovery", value_eur_month=1500,
                  next_step="Send case study", next_step_due=self.due(-2))
        self.store.add_task(s, "Ask Joris when the Q4 budget is set", due=self.due(8))
        return s

    def copperleaf(self) -> str:
        """One outbound message, no answer yet."""
        s = self.company(2, 40)
        camille = self.person(s, 40, "Camille", "Martin", "Managing Partner")
        self.log(s, 5, "linkedin", "out", camille,
                 "Bonjour Camille,\nCopperleaf Studio se développe vite.\nUn court échange ?\n\nAlex\n")
        self.move(s, 5, hour=11, next_step="Follow up if no reply", next_step_due=self.due(5))
        return s

    def tallpine(self) -> str:
        """Still a prospect: research first."""
        s = self.company(3, 39)
        self.person(s, 39, "Oliver", "Hart", "CTO", phone="+44 20 7946 0123")
        self.move(s, 10, hour=9, next_step="Check LinkedIn insights for growth",
                  next_step_due=self.due(0))
        return s

    def quartzline(self) -> str:
        """Inbound, quick win."""
        s = self.company(4, 38)
        maya = self.person(s, 38, "Maya", "Chen", "VP Operations", "decision-maker",
                           phone="mobile: +1 512 555 0142; office: +1 512 555 0100")
        self.log(s, 25, "email", "in", maya, "Hi, we saw your talk. Can we talk next week?\n",
                 subject="Inbound request")
        self.move(s, 25, hour=11, stage="discovery", value_eur_month=6000)
        self.log(s, 18, "meeting", "out", maya, "Scoping session with the ops team.",
                 subject="Scoping: agreed on scope")
        self.move(s, 18, stage="offer")
        self.log(s, 8, "email", "in", maya, "Signed contract attached. Looking forward!\n",
                 subject="Contract")
        self.move(s, 8, hour=11, stage="won")
        return s

    def emberoak(self) -> str:
        """Reached out, then lost."""
        s = self.company(5, 37)
        erik = self.person(s, 37, "Erik", "Lund", "CEO", "decision-maker")
        self.log(s, 32, "email", "out", erik,
                 "Hi Erik,\nEmberoak Foods has come a long way.\nWorth a short call?\n\nAlex\n",
                 subject="Quick question", outcome="unsuccessful")
        self.move(s, 12, hour=9, stage="lost", lost_reason="No budget this year")
        return s

    def driftwood(self) -> str:
        """Too small to help: disqualified after a look."""
        s = self.company(6, 36)
        self.person(s, 36, "Sanne", "de Wit", "Founder")
        self.move(s, 16, hour=9, stage="disqualified",
                  lost_reason="Two people, no sales team to help")
        return s

    def glasshouse(self) -> str:
        """Interested, but parked until their funding round closes."""
        s = self.company(7, 35)
        aoife = self.person(s, 35, "Aoife", "Byrne", "COO", "decision-maker")
        self.log(s, 22, "call", "out", aoife, "Liked it, but nothing before the round closes.",
                 subject="Call: revisit after the round")
        self.move(s, 22, stage="temp-disqualified", requalify_on=self.due(30),
                  lost_reason="Raising a round; revisit after it closes",
                  next_step="Check in after their funding round", next_step_due=self.due(30))
        return s

    def prospects(self) -> list[str]:
        """Never contacted: what an outreach batch is for."""
        made = []
        for index, days_ago, people in (
                (8, 20, [("Mara", "Keller", "CEO & Co-Founder")]),
                (9, 19, [("Daan", "Visser", "Founder")]),
                (10, 18, [("Niamh", "Walsh", "Head of Sales"), ("Ciaran", "Doyle", "CEO")]),
                (11, 17, [("Sean", "Brady", "Co-Founder")]),
                (12, 16, [("Ines", "Moreau", "Founder")])):
            s = self.company(index, days_ago)
            for first, last, title in people:
                self.person(s, days_ago, first, last, title)
            made.append(s)
        return made

    # --- the sequences (only `hermitcrm init --demo`; never `sample add`)

    def _last_workday(self, days: tuple[int, ...]) -> date:
        """The last working day before today: a demo made on a Saturday or a
        Monday still has a call that came due on Friday."""
        work = set(days) or set(range(7))
        day = self.today - timedelta(days=1)
        while day.weekday() not in work:
            day -= timedelta(days=1)
        return day

    def sequences(self) -> list[str]:
        """Five demo-only companies run through `demo-call-first` by the real
        engine, on the last working day before today: one waits in Review, one
        has its call due, one called and waits for its email, one is paused and
        one stopped when they replied. Refused in a folder that could send: a
        demo approval must never put mail on its way."""
        from . import enrolments, safewrite, send, seqrun, sequences
        from .store import load_config

        root = Path(self.store.root)
        config = load_config(root)
        if config.get("send_enabled") or "mailboxes" in config:
            raise InitError("Demo sequences are only for a folder that cannot send: "
                            "send_enabled is on or a mailboxes list is set.")
        if (root / sequences.FILENAME).exists():
            return []           # the folder has its own sequences: leave them alone
        safewrite.write_text(root / sequences.FILENAME, DEMO_SEQUENCES)
        day = self._last_workday(send.settings_from_config(config).days)
        ago = (self.today - day).days
        made = []
        for name, site, country, oneliner, (first, last, title, phone) in \
                DEMO_SEQUENCE_COMPANIES:
            self.at(ago + 6, 9)
            slug = self.store.create_company(name, website=site, country=country,
                                             source="list", product_oneliner=oneliner,
                                             tags=["demo"],
                                             notes=f"Demo company. {oneliner}.\n").slug
            self.person(slug, ago + 6, first, last, title, phone=phone)
            made.append(slug)
        refs = [f"{slug}/{next(iter(self.store.get(slug).contacts))}" for slug in made]

        def moment(hour: int, minute: int = 0) -> datetime:
            self.at(ago, hour, minute)
            return self.when

        plan = seqrun.preview(self.store, DEMO_SEQUENCE, refs, config=config,
                              now=moment(9))
        if plan.left_out:
            raise InitError("Demo sequences: " + "; ".join(
                f"{r.record}: {r.reason}" for r in plan.left_out))
        enrolled = {e.company: e.id for e in seqrun.enrol(self.store, plan, now=moment(9))}
        review, due, called, paused, replied = (enrolled[slug] for slug in made)
        for eid in (due, called, paused, replied):
            seqrun.approve(self.store, eid, now=moment(9, 30))
            seqrun.run(root, now=moment(9, 45), store=self.store, only=eid)
        # The call is done the way the person does it: they log the call, and
        # the next run ticks the step off and starts the wait for the email.
        e = enrolments.get(root, called)
        self.log(e.company, ago, "call", "out", e.contact,
                 "Reached her; she wants the follow-up by email.",
                 subject="Call: send the follow-up", hour=11)
        seqrun.run(root, now=moment(11, 15), store=self.store, only=called)
        moment(12)
        seqrun.pause(self.store, paused, "On holiday: call him when he is back")
        e = enrolments.get(root, replied)
        self.log(e.company, ago, "email", "in", e.contact,
                 "Hi Alex,\nsaw your missed call. Not this quarter, sorry; try us "
                 "again in the spring.\n", subject="Your call", hour=14)
        seqrun.run(root, now=moment(14, 30), store=self.store, only=replied)
        # Parked, as they asked: so the outreach bot does not offer them as new.
        self.move(e.company, ago, hour=15, stage="temp-disqualified",
                  requalify_on=self.due(90), lost_reason="Not this quarter; try again in "
                                                         "the spring")
        return made


# The demo's own sequence: a call, then two emails. Every email is manual (the
# person sends it), so approving it in the demo can never send mail by itself,
# even after sending is switched on.
DEMO_SEQUENCE = "demo-call-first"
DEMO_SEQUENCES = '''# A demo sequence (hermitcrm init --demo). Edit or remove it in the
# Library tab of Sequences; `hermitcrm help sequences` explains the format.

[[sequence]]
id = "demo-call-first"
name = "Demo: call, then two emails"
pool = "main"
call_stops = ["conversation"]

  [[sequence.step]]
  type = "call"
  wait_days = 0
  brief = "Ask how they plan the week for their team, and whether a short demo helps."

  [[sequence.step]]
  type = "email"
  wait_days = 2
  mode = "manual"
  text = "template"
  subject = "Planning the week at {company}"
  body = "Hi {first},\\n\\nHow does {company} plan the week for its team today? If it takes more of your time than it should, a short demo may help.\\n\\nAlex\\n"

  [[sequence.step]]
  type = "email"
  wait_days = 3
  mode = "manual"
  text = "template"
  thread = "reply"
  body = "Hi {first},\\n\\nIs planning the team's week on your list this quarter? If it is, I can show you in 20 minutes how teams like yours do it.\\n\\nAlex\\n"
'''

# Five companies only the demo's sequences use: (name, website, country,
# oneliner, (first, last, title, phone)). US phone numbers from the 555-01xx
# range reserved for fiction.
DEMO_SEQUENCE_COMPANIES = [
    ("Mossgate Software", "https://mossgate-software.example.com", "US",
     "Shift planning for veterinary clinics",
     ("Hannah", "Price", "Head of Operations", "+1 512 555 0151")),
    ("Pebblecrest Labs", "https://pebblecrest-labs.example.org", "GB",
     "Lab booking software for universities",
     ("Marcus", "Webb", "COO", "+1 512 555 0152")),
    ("Larkspur Freight", "https://larkspur-freight.example.com", "US",
     "Route planning for regional hauliers",
     ("Olivia", "Grant", "VP Operations", "+1 512 555 0153")),
    ("Fernhollow Analytics", "https://fernhollow-analytics.example.com", "IE",
     "Footfall reports for shopping centres",
     ("Tom", "Ellis", "Founder", "+1 512 555 0154")),
    ("Juniper Row Studio", "https://juniper-row.example.org", "GB",
     "Video production for training teams",
     ("Grace", "Hollis", "Managing Director", "+1 512 555 0155")),
]


def load_demo(path: Path, now: datetime, sequences: bool = False) -> Store:
    """Thirteen fictional companies spread over the last six weeks, every stage,
    and the sample account's dashboard and paused routine. `sequences`: also
    five companies in a demo sequence, one in every tab of the Sequences page
    (`hermitcrm init --demo` only)."""
    from . import sample

    fields.write(path, DEMO_FIELDS)
    sample.write_extras(path)
    store = Store(path)
    store.load()
    demo = _Demo(store, now.date())
    with demo.backdated():
        for build in (demo.northwind, demo.bluefin, demo.copperleaf, demo.tallpine,
                      demo.quartzline, demo.emberoak, demo.driftwood, demo.glasshouse,
                      demo.prospects):
            build()
        if sequences:
            demo.sequences()
    store.load()
    return store
