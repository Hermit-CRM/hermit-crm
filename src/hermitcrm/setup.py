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

"""Setup and settings: the three steps (You, BCC, Backup), the optional
calendar, and the plain config sections (Enrichment, Outcomes).

Pure functions with seams (``runner``, ``platform``, ``open_mailbox``, ``push``,
``fetch``) so the CLI wizard (``hermitcrm init`` / ``hermitcrm setup``) and the web
page (``/settings``) share one implementation. Secrets are stored through
``hermitcrm.secrets`` or the OS secret store (macOS Keychain, Linux Secret
Service) and are never logged or returned.
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

from . import backup as local_backup
from . import bcc, calendar_sync, calling, clientfiles, dateformat, i18n, secrets, stages
from .gitops import GitOps
from .store import DEFAULT_CONFIG, Store, load_config

logger = logging.getLogger("hermitcrm.setup")

CONFIG_FILE = "config.toml"
KEYCHAIN_SERVICE = "hermitcrm-bcc"
PRIVATE_HOSTS = ("github.com", "gitlab.com", "bitbucket.org")
ENRICH_PROVIDERS = ("auto", "claude", "codex", "gemini", "grok", "custom")
ENRICH_ACCOUNTS = ("subscription", "api")
AI_TIERS = ("medium", "strong")
THEMES = ("light", "dark", "system")
DATE_FORMATS = dateformat.STYLES
SIDEBAR_STATES = ("expanded", "collapsed")
IMAP_HOSTS = {
    "gmail.com": "imap.gmail.com",
    "googlemail.com": "imap.gmail.com",
    "outlook.com": "outlook.office365.com",
    "hotmail.com": "outlook.office365.com",
    "live.com": "outlook.office365.com",
    "icloud.com": "imap.mail.me.com",
    "me.com": "imap.mail.me.com",
    "mac.com": "imap.mail.me.com",
}
GMAIL_DOMAINS = ("gmail.com", "googlemail.com")
# The labels of the domain exclude ".", so a dot has one way to match; with the
# dot allowed in every class a long "a.a.a." tail backtracked quadratically.
_EMAIL = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>.]+(?:\.[^@\s,;<>.]+)+$")


# ----------------------------------------------------------- config.toml io


def toml_value(value) -> str:
    """TOML literal for str, int, bool, and lists of those (numbers stay numbers)."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, dict):
        return "{" + ", ".join(f"{_toml_key(k)} = {toml_value(v)}"
                               for k, v in value.items()) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(
            toml_value(v if isinstance(v, dict) or (isinstance(v, int) and not isinstance(v, bool))
                       else str(v)) for v in value) + "]"
    if isinstance(value, str):
        # JSON string escapes (\" \\ \n \uXXXX) are valid TOML basic-string escapes.
        return json.dumps(value, ensure_ascii=False)
    raise TypeError(f"unsupported config value {value!r}")


def _toml_key(key) -> str:
    """A table key as TOML reads it back: bare when it can be (`id`, `from`), else
    quoted (`"example.com"`, whose dot would otherwise start a sub-table)."""
    key = str(key)
    return key if re.fullmatch(r"[A-Za-z0-9_-]+", key) else json.dumps(key, ensure_ascii=False)


def _value_end(lines: list[str], idx: int) -> int:
    """Index of the last line of the value that `key = ...` starts on lines[idx].

    A list or table may run over several lines (a hand-written `stages = [` ...
    `]`), and a string may too (`\"\"\"` or `'''`); replacing only the first line
    would leave the rest dangling. A value that never closes is taken to be that
    one line, so a damaged file loses nothing more."""
    depth, quote = 0, ""
    for j in range(idx, len(lines)):
        text = lines[j].split("=", 1)[1] if j == idx else lines[j]
        k = 0
        while k < len(text):
            ch = text[k]
            if quote:
                if ch == "\\" and quote[0] == '"':
                    k += 2                       # an escaped character
                    continue
                if text.startswith(quote, k):
                    k += len(quote)
                    quote = ""
                    continue
            elif text.startswith(('"""', "'''"), k):
                quote = text[k:k + 3]
                k += 3
                continue
            elif ch in "\"'":
                quote = ch
            elif ch == "#":
                break
            elif ch in "[{":
                depth += 1
            elif ch in "]}":
                depth -= 1
            k += 1
        if quote and len(quote) == 1:
            quote = ""                           # a one-line string ends with its line
        if depth <= 0 and not quote:
            return j
    return idx


def set_config_values(path: Path | str, values: dict) -> Path:
    """Set keys in config.toml, keeping every comment and unrelated line.

    An existing ``key = ...`` line is replaced (an uncommented one first, else
    the first ``# key = ...``); a missing key is appended at the end."""
    path = Path(path)
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    lines = text.splitlines()
    for key, value in values.items():
        new = f"{key} = {toml_value(value)}"
        live = re.compile(rf"^\s*{re.escape(key)}\s*=")
        commented = re.compile(rf"^\s*#\s*{re.escape(key)}\s*=")
        idx = next((i for i, l in enumerate(lines) if live.match(l)), None)
        if idx is not None:
            lines[idx:_value_end(lines, idx) + 1] = [new]   # a multi-line value goes whole
            continue
        idx = next((i for i, l in enumerate(lines) if commented.match(l)), None)
        if idx is None:
            lines.append(new)
        else:
            lines[idx] = new
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def committed_config_text(data_dir: Path | str) -> str | None:
    """config.toml as the last commit has it; None when there is none."""
    try:
        proc = subprocess.run(["git", "show", f"HEAD:{CONFIG_FILE}"], cwd=data_dir,
                              capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return proc.stdout if proc.returncode == 0 else None


def _shown(value) -> str | None:
    """A value short and plain enough to put in a commit message, else None.

    Long strings and anything with spaces (a custom enrich_command, say) are
    named but not quoted: the message is a label, not a copy of the file."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        if not value:
            return '""'
        return value if len(value) <= 40 and not re.search(r"\s", value) else None
    if isinstance(value, list):
        items = [_shown(v) for v in value]
        if all(i is not None for i in items):
            text = "[" + ", ".join(items) + "]"
            return text if len(text) <= 40 else None
    return None


def describe_config_change(old: dict, new: dict, limit: int = 100) -> str:
    """A commit message for config.toml going from `old` to `new`, e.g.
    "settings: theme light -> dark"; '' when no value changed."""
    keys = [k for k in new if old.get(k) != new[k]] + [k for k in old if k not in new]
    if not keys:
        return ""
    parts = []
    for key in keys:
        before, after = _shown(old.get(key)), _shown(new.get(key))
        if key not in new:
            parts.append(f"{key} removed")
        elif key not in old and after is not None:
            parts.append(f"{key} unset -> {after}")
        elif before is not None and after is not None:
            parts.append(f"{key} {before} -> {after}")
        else:
            parts.append(f"{key} changed")
    for message in ("settings: " + "; ".join(parts), "settings: " + ", ".join(keys)):
        if len(message) <= limit:
            return message
    return f"settings: {', '.join(keys[:3])} and {len(keys) - 3} more"


def config_holds_secret(data_dir: Path | str) -> bool:
    """Whether config.toml names a secret (see secrets.is_name), so it must not
    ride along in a commit; commit_config leaves such a file uncommitted."""
    try:
        new = tomllib.loads((Path(data_dir) / CONFIG_FILE).read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return True
    return any(secrets.is_name(key) for key in new)


def commit_config(data_dir: Path | str,
                  commit: Callable[[str, list[str]], object]) -> str:
    """Commit config.toml when it differs from the last commit; the message.

    Every settings save calls this after writing, through the web app's
    config_saved() or the CLI wizard. `commit(message, paths)` is
    Store.notify or GitOps.commit: commits are scoped to the paths named, so
    only config.toml goes in (never .secrets.toml). A config.toml holding a
    secret is left uncommitted, with a warning, rather than sent to a remote.
    """
    path = Path(data_dir) / CONFIG_FILE
    try:
        text = path.read_text(encoding="utf-8")
        new = tomllib.loads(text)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        logger.warning("config.toml not committed: %s", exc)
        return ""
    leaked = [key for key in new if secrets.is_name(key)]
    if leaked:
        logger.warning("config.toml not committed: it holds %s, which belongs in "
                       ".secrets.toml or the OS secret store", ", ".join(leaked))
        return ""
    head = committed_config_text(data_dir)
    if head == text:
        return ""
    try:
        old = tomllib.loads(head or "")
    except tomllib.TOMLDecodeError:
        old = {}
    # Only comments or layout changed (a hand edit): still commit, plainly named.
    message = describe_config_change(old, new) or "settings: config.toml"
    commit(message, [CONFIG_FILE])
    return message


# ---------------------------------------------------------------- results


@dataclass
class StepResult:
    ok: bool = True
    messages: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)
    values: dict = field(default_factory=dict)

    def text(self) -> str:
        parts = list(self.errors.values()) + self.messages + self.warnings
        return " ".join(p for p in parts if p)


def _domain(address: str) -> str:
    return address.rpartition("@")[2].lower()


def valid_email(address: str) -> bool:
    return bool(_EMAIL.match(address or ""))


def parse_addresses(raw: str | list[str]) -> list[str]:
    items = raw if isinstance(raw, (list, tuple)) else re.split(r"[\s,;]+", raw or "")
    out: list[str] = []
    for item in items:
        item = item.strip().lower()
        if item and item not in out:
            out.append(item)
    return out


# ------------------------------------------------------------- step 1: You


def plan_you(name: str, addresses: str | list[str]) -> StepResult:
    name = (name or "").strip()
    emails = parse_addresses(addresses)
    result = StepResult()
    if not name:
        result.errors["name"] = "Give your name."
    if not emails:
        result.errors["addresses"] = "Give at least one address you send mail from."
    bad = [e for e in emails if not valid_email(e)]
    if bad:
        result.errors["addresses"] = "Not an email address: " + ", ".join(bad)
    if result.errors:
        result.ok = False
        return result
    domains = sorted({_domain(e) for e in emails} - bcc.FREEMAIL)
    result.values = {"owner_name": name, "owner_email": emails[0],
                     "my_addresses": emails, "bcc_ignore_domains": domains}
    return result


def save_you(data_dir: Path, name: str, addresses: str | list[str]) -> StepResult:
    result = plan_you(name, addresses)
    if result.ok:
        set_config_values(Path(data_dir) / "config.toml", result.values)
        result.messages.append(f"Saved: {result.values['owner_name']} "
                               f"<{result.values['owner_email']}>.")
    return result


# ------------------------------------------------------------- step 2: BCC


def suggest_bcc_address(email: str) -> str:
    """you+crm@gmail.com for Gmail; '' (ask) for anything else."""
    email = (email or "").strip().lower()
    local, _, domain = email.partition("@")
    if domain in GMAIL_DOMAINS and local:
        return f"{local.split('+')[0]}+crm@{domain}"
    return ""


def imap_host_for(email: str) -> str:
    """The IMAP host for well-known providers; '' (ask) otherwise."""
    return IMAP_HOSTS.get(_domain(email or ""), "")


def imap_user_for(address: str) -> str:
    return bcc.Settings(address=address).imap_user


def gmail_filter_text(bcc_address: str) -> str:
    return (f"Matches: to:({bcc_address}) → Skip the Inbox, Mark as read, "
            "Apply label Hermit CRM")


def save_bcc(data_dir: Path, address: str, imap_host: str, password: str = "",
             use_keychain: bool = False, runner=subprocess.run,
             platform: str | None = None, env: dict | None = None) -> StepResult:
    """Save bcc_address / bcc_imap_host and the app password (never logged).

    use_keychain asks for the OS secret store (the macOS Keychain, or the Secret
    Service on Linux). When there is none, the password goes to .secrets.toml
    and the result says so. After a save to the OS store, a bcc_password left in
    .secrets.toml is removed, because the file is read first and would win."""
    address = (address or "").strip().lower()
    imap_host = (imap_host or "").strip().lower() or imap_host_for(address)
    result = StepResult()
    if not valid_email(address):
        result.errors["address"] = "Give the BCC address, e.g. you+crm@gmail.com."
    if not imap_host:
        result.errors["imap_host"] = "Give the IMAP server of that mailbox."
    if result.errors:
        result.ok = False
        return result
    data_dir = Path(data_dir)
    values: dict = {"bcc_address": address, "bcc_imap_host": imap_host}
    user = imap_user_for(address)
    if password:
        store = (secrets.os_store(platform, runner=runner, env=env)
                 if use_keychain else None)
        if store:
            label = secrets.STORE_LABELS[store]
            if not secrets.os_store_save(store, KEYCHAIN_SERVICE, user, password,
                                         label="Hermit CRM app password", runner=runner):
                result.ok = False
                result.errors["password"] = (f"Could not save the password in {label}; "
                                             "try again without that option.")
                return result
            values["bcc_keychain_service"] = KEYCHAIN_SERVICE
            result.messages.append(f"App password saved in {label} "
                                   f"(service {KEYCHAIN_SERVICE}, account {user}).")
            if secrets.unset("bcc_password", data_dir):
                result.messages.append("The old copy in .secrets.toml is removed.")
        else:
            secrets.set("bcc_password", password, data_dir)
            if use_keychain:
                result.messages.append("No system keyring was found, so the app password "
                                       "is saved in .secrets.toml (mode 600).")
            else:
                result.messages.append("App password saved in .secrets.toml.")
    set_config_values(data_dir / "config.toml", values)
    result.values = values
    result.messages.insert(0, f"BCC address saved: {address}.")
    if _domain(address) in GMAIL_DOMAINS:
        result.messages.append("Gmail filter: " + gmail_filter_text(address))
    return result


def login_hint(message: str, imap_host: str = "") -> str:
    low = message.lower()
    if "refused the login" in low or "authenticationfailed" in low or "invalid credentials" in low:
        if "gmail" in imap_host or "gmail" in low:
            return ("Gmail rejected the login: use an app password, not your normal "
                    "password (https://myaccount.google.com/apppasswords).")
        return "The server rejected the login: check the user and the (app) password."
    if "no gmail app password" in low or "no app password" in low:
        return "No app password stored yet: save one in the BCC step."
    if "could not reach" in low or "connection" in low:
        return f"Could not connect to {imap_host or 'the IMAP server'}: check the host name."
    if "not set up" in low:
        return "Save a BCC address first."
    return ""


def test_bcc(data_dir: Path, config: dict | None = None, open_mailbox=None,
             store: Store | None = None) -> StepResult:
    """Connect and run a dry-run import; the summary, or the error with a hint."""
    data_dir = Path(data_dir)
    config = config if config is not None else load_config(data_dir)
    settings = bcc.settings_from_config(config)
    if store is None:
        store = Store(data_dir, stages=stages.load(data_dir))
        store.load()
    opener = open_mailbox or (lambda: bcc.open_gmail(settings, data_dir))
    try:
        run = bcc.run_bcc(store, bcc.Inbox(data_dir), settings, False, opener)
    except Exception as exc:
        message = str(exc) if isinstance(exc, bcc.BccError) else f"{type(exc).__name__}: {exc}"
        hint = login_hint(message, settings.imap_host)
        return StepResult(ok=False, errors={"test": f"BCC test failed: {message}"
                                            + (f" Hint: {hint}" if hint else "")})
    return StepResult(messages=[f"BCC test OK (dry run): {run.summary()}"])


# ---------------------------------------------------------- step 3: Backup


def remote_host(url: str) -> str:
    url = (url or "").strip()
    m = re.match(r"^[\w.-]+@([\w.-]+):", url)  # scp-like git@github.com:me/crm.git
    if m:
        return m.group(1).lower()
    return (urlparse(url).hostname or "").lower()


def private_warning(url: str) -> str:
    host = remote_host(url)
    if any(host == h or host.endswith("." + h) for h in PRIVATE_HOSTS):
        return (f"{host} hosts public repositories too: make sure this repository is "
                "PRIVATE, it holds your contacts and mail.")
    return ""


def _git(data_dir: Path, args: list[str], runner=subprocess.run):
    return runner(["git", *args], cwd=data_dir, capture_output=True, text=True, timeout=30)


def remote_url(data_dir: Path, remote: str = "origin", runner=subprocess.run) -> str:
    try:
        proc = _git(Path(data_dir), ["remote", "get-url", remote], runner)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return (proc.stdout or "").strip() if proc.returncode == 0 else ""


def save_backup(data_dir: Path, url: str, config: dict | None = None,
                runner=subprocess.run, push: Callable[[], tuple[bool, str]] | None = None
                ) -> StepResult:
    """Add or update the git remote, test push, set push_enabled."""
    data_dir = Path(data_dir)
    url = (url or "").strip()
    result = StepResult()
    if not url or " " in url:
        result.ok = False
        result.errors["url"] = "Give a git remote URL, e.g. git@github.com:you/crm.git."
        return result
    config = config if config is not None else load_config(data_dir)
    name = str(config.get("remote") or "origin")
    warning = private_warning(url)
    if warning:
        result.warnings.append(warning)
    verb = "set-url" if remote_url(data_dir, name, runner) else "add"
    proc = _git(data_dir, ["remote", verb, name, url], runner)
    if proc.returncode != 0:
        result.ok = False
        result.errors["url"] = f"git remote {verb} failed: {(proc.stderr or '').strip()}"
        return result
    if push is None:
        def push() -> tuple[bool, str]:
            ops = GitOps(data_dir, remote=name)
            ok = ops.push_sync()
            return ok, (ops.last_push or {}).get("error", "")
    ok, error = push()
    set_config_values(data_dir / "config.toml", {"push_enabled": bool(ok)})
    result.values = {"push_enabled": bool(ok), "remote": name}
    if ok:
        result.messages.append(f"Remote {name} saved and the test push worked; "
                               "every change is pushed from now on.")
    else:
        result.ok = False
        result.errors["push"] = (f"Remote {name} saved, but the test push failed: {error}. "
                                 "Pushing stays off until a push works.")
    return result


# --------------------------------------------------------- step 4: Calendar


def save_calendar(data_dir: Path, url: str, config: dict | None = None,
                  fetch: Callable[[str], str] | None = None,
                  store: Store | None = None) -> StepResult:
    """Store the secret ICS URL and dry-run an import; the URL is never echoed."""
    data_dir = Path(data_dir)
    url = (url or "").strip()
    if url.startswith("webcal://"):
        url = "https://" + url[len("webcal://"):]
    if not re.match(r"^https?://\S+$", url):
        return StepResult(ok=False, errors={"url": "Give the secret ICS address "
                                            "(https://... or webcal://...)."})
    secrets.set("calendar_ics_url", url, data_dir)
    result = StepResult(messages=["Calendar URL saved in .secrets.toml."])
    config = config if config is not None else load_config(data_dir)
    settings = calendar_sync.settings_from_config(config)
    if store is None:
        store = Store(data_dir, stages=stages.load(data_dir))
        store.load()
    fetcher = fetch or calendar_sync.fetch_ics
    try:
        run = calendar_sync.run_calendar(store, bcc.Inbox(data_dir), settings, False,
                                         lambda: fetcher(url))
    except Exception as exc:
        text = str(exc).replace(url, "<calendar URL>")
        result.ok = False
        result.errors["test"] = f"Saved, but the test fetch failed: {text}"
        return result
    result.messages.append(f"Calendar test OK (dry run): {run.summary()}")
    return result


# ------------------------------------------------------------- Enrichment


SEND_KEYCHAIN_SERVICE = "hermitcrm-send"


def send_form_values(config: dict) -> dict:
    """What the Settings > Sending form shows for the current config."""
    from . import send, sendplan

    c = load_config_defaults(config)
    settings = send.settings_from_config(c)
    window = f"{settings.window[0] // 60:02d}:{settings.window[0] % 60:02d}-" \
             f"{settings.window[1] // 60:02d}:{settings.window[1] % 60:02d}"
    return {"enabled": settings.enabled, "from_addr": settings.from_addr,
            "smtp_host": settings.smtp_host, "smtp_port": str(settings.smtp_port),
            "smtp_user": str(c.get("send_smtp_user") or ""),
            "imap_host": settings.imap_host, "window": window,
            "days": [sendplan.WEEKDAYS[d] for d in settings.days],
            "daily_cap": str(settings.daily_cap),
            "ramp": ", ".join(str(n) for n in settings.ramp),
            "min_gap": str(settings.min_gap),
            "company_gap_hours": str(settings.company_gap_hours),
            "countries": ", ".join(settings.block_countries),
            "per_mailbox": "mailboxes" in (config or {})}


def load_config_defaults(config: dict) -> dict:
    return {**DEFAULT_CONFIG, **(config or {})}


def plan_send(form: dict, per_mailbox: bool = False) -> tuple[dict, dict, list]:
    """(config values, errors, warnings) for the Settings > Sending form. Nothing is
    written. The values are in the shape config.toml holds them. `per_mailbox` (a
    mailboxes list): the address, login and servers are each mailbox's, so the form's
    are neither read nor written."""
    from . import send, sendplan

    errors: dict[str, str] = {}
    warnings: list[str] = []
    enabled = bool(form.get("enabled"))
    from_addr = "" if per_mailbox else (form.get("from_addr") or "").strip().lower()
    if from_addr and not valid_email(from_addr):
        errors["from_addr"] = "Give the sending address, e.g. cold@mail.example.com."
    elif enabled and not from_addr and not per_mailbox:
        errors["from_addr"] = "Give the sending address before turning sending on."
    host = (form.get("smtp_host") or "").strip().lower()
    if not host and not per_mailbox:
        errors["smtp_host"] = "Give the SMTP server, e.g. smtp.gmail.com."
    imap_host = (form.get("imap_host") or "").strip().lower()
    port = (None if per_mailbox else
            _positive_int(form.get("smtp_port") or "587", "smtp_port", "The SMTP port", errors))
    if port is not None and port > 65535:
        errors["smtp_port"] = "The SMTP port is 587 (STARTTLS) or 465 (SSL)."
    try:
        window = sendplan.parse_window(form.get("window") or "")
    except ValueError as exc:
        window = None
        errors["window"] = str(exc)
    try:
        days = sendplan.parse_days(form.get("days") or [])
    except ValueError as exc:
        days = None
        errors["days"] = str(exc)
    cap = _positive_int(form.get("daily_cap") or "", "daily_cap", "The daily cap", errors)
    if cap is not None and cap > 500:
        errors["daily_cap"] = "The daily cap is at most 500 (Gmail allows 2,000, a mailbox's reputation far less)."
    ramp: list[int] = []
    for part in re.split(r"[,\s]+", (form.get("ramp") or "").strip()):
        if not part:
            continue
        if not part.isdigit() or not 1 <= int(part) <= 500:
            errors["ramp"] = "The ramp is the cap for week 1, 2, 3...: numbers separated by commas."
            break
        ramp.append(int(part))
    min_gap = _positive_int(form.get("min_gap") or "", "min_gap", "The least gap", errors)
    if min_gap is not None and min_gap > 120:
        errors["min_gap"] = "The least gap is at most 120 minutes."
    company_gap = form.get("company_gap_hours")
    if str(company_gap or "").strip().isdigit() and 0 <= int(company_gap) <= 24 * 14:
        company_gap = int(company_gap)
    else:
        errors["company_gap_hours"] = "Hours between two mails to one company, 0 to 336."
    countries = []
    for part in re.split(r"[,\s]+", (form.get("countries") or "").strip()):
        if not part:
            continue
        if not re.fullmatch(r"[A-Za-z]{2}", part):
            errors["countries"] = "Country codes of two letters, e.g. DE, AT (or none)."
            break
        countries.append(part.upper())
    if errors:
        return {}, errors, warnings
    if cap and send.cap_warning(cap):
        warnings.append(send.cap_warning(cap))
    if ramp and cap and max(ramp) > cap:
        warnings.append(f"A ramp week above the daily cap of {cap} is held at {cap}.")
    if not per_mailbox and host not in {p["smtp_host"] for p in send.PROVIDERS.values()}:
        warnings.append("Only Gmail and Google Workspace are tested; another server should "
                        "work but is not verified.")
    values = {
        "send_enabled": enabled, "send_from": from_addr, "send_smtp_host": host,
        "send_smtp_port": port, "send_smtp_user": (form.get("smtp_user") or "").strip(),
        "send_imap_host": imap_host,
        "send_window": f"{window[0] // 60:02d}:{window[0] % 60:02d}-"
                       f"{window[1] // 60:02d}:{window[1] % 60:02d}",
        "send_days": [sendplan.WEEKDAYS[d] for d in days], "send_daily_cap": cap,
        "send_ramp": ramp, "send_min_gap_minutes": min_gap,
        "send_company_gap_hours": company_gap, "send_email_block_countries": countries}
    if per_mailbox:
        for key in ("send_from", "send_smtp_host", "send_smtp_port", "send_smtp_user",
                    "send_imap_host"):
            del values[key]
    return values, errors, warnings


def save_send(data_dir: Path, form: dict, password: str = "", use_keychain: bool = False,
              runner=subprocess.run, platform: str | None = None,
              env: dict | None = None) -> StepResult:
    """Save Settings > Sending: the config keys, the sending address among
    `my_addresses` (so mail you send from it counts as yours), and the app password
    through secrets.py (the Keychain or Secret Service when asked, else
    .secrets.toml; never config.toml, never logged). With a mailboxes list the
    address, login, servers and password are each mailbox's (Settings > Sending >
    Mailboxes): only the global keys are saved here."""
    data_dir = Path(data_dir)
    config = load_config(data_dir)
    per_mailbox = "mailboxes" in config
    values, errors, warnings = plan_send(form, per_mailbox=per_mailbox)
    result = StepResult(ok=not errors, errors=errors, warnings=warnings)
    if errors:
        return result
    if per_mailbox:
        set_config_values(data_dir / "config.toml", values)
        result.values = values
        result.messages.insert(0, "Sending settings saved" + (
            "; sending is on." if values["send_enabled"] else "; sending is off.")
            + " The address, login and app password are each mailbox's (Mailboxes).")
        return result
    user = values["send_smtp_user"] or values["send_from"]
    if password:
        store = (secrets.os_store(platform, runner=runner, env=env) if use_keychain else None)
        if store:
            label = secrets.STORE_LABELS[store]
            if not secrets.os_store_save(store, SEND_KEYCHAIN_SERVICE, user, password,
                                         label="Hermit CRM sending app password",
                                         runner=runner):
                result.ok = False
                result.errors["password"] = (f"Could not save the password in {label}; "
                                             "try again without that option.")
                return result
            values["send_keychain_service"] = SEND_KEYCHAIN_SERVICE
            result.messages.append(f"App password saved in {label} (service "
                                   f"{SEND_KEYCHAIN_SERVICE}, account {user}).")
            if secrets.unset("send_password", data_dir):
                result.messages.append("The old copy in .secrets.toml is removed.")
        else:
            secrets.set("send_password", password, data_dir)
            result.messages.append("No system keyring was found, so the app password is "
                                   "saved in .secrets.toml (mode 600)." if use_keychain
                                   else "App password saved in .secrets.toml.")
    mine = [str(a) for a in config.get("my_addresses") or []]
    if values["send_from"] and values["send_from"] not in [m.lower() for m in mine]:
        values["my_addresses"] = [*mine, values["send_from"]]
        result.messages.append(f"{values['send_from']} added to your addresses.")
    set_config_values(data_dir / "config.toml", values)
    result.values = values
    result.messages.insert(0, "Sending settings saved" + (
        "; sending is on." if values["send_enabled"] else "; sending is off."))
    return result


# ------------------------------------------------------------ Open tracking
#
# Settings > Sending > Open tracking (spec 6.14) writes the tracking_* keys, and only
# when it is saved: a folder that never opens it has none of them. Switching it on
# needs the "I understand" tick. The relay's secret goes where the app password goes
# (the OS store or .secrets.toml), never to config.toml.


def tracking_form_values(config: dict) -> dict:
    """What the Open tracking form shows. Reads config only (no secret lookup)."""
    from . import tracking

    t = tracking.from_config(config)
    return {"enabled": t.enabled, "understood": t.understood, "on": t.on,
            "hosts": "\n".join(f"{d} = {u}" for d, u in sorted(t.hosts.items())),
            "countries": _countries_shown(config, t), "problems": list(t.problems),
            "default_countries": ", ".join(sorted(tracking.DEFAULT_BLOCK))}


def _countries_shown(config: dict, t) -> str:
    """The block list for the form. Valid, it is the codes, sorted. With an entry
    that is not a code it is every entry as written: showing only the valid ones
    would let one Save drop `Germany` and start tracking German companies, so the
    form refuses it until the person corrects it."""
    from . import tracking

    raw = (config or {}).get(tracking.BLOCK)
    if t.block_ok or not isinstance(raw, (list, tuple)):
        return ", ".join(sorted(t.block))
    return ", ".join(str(v) for v in raw if str(v).strip())


def plan_tracking(form: dict) -> tuple[dict, dict]:
    """(config values, errors) for the Open tracking form. Nothing is written."""
    from . import tracking

    errors: dict[str, str] = {}
    enabled, understood = bool(form.get("enabled")), bool(form.get("understood"))
    if enabled and not understood:
        errors["understood"] = ("Tick that you understand the consent rule before you "
                                "switch open tracking on.")
    hosts: dict[str, str] = {}
    for n, line in enumerate(str(form.get("hosts") or "").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        domain, sep, url = line.partition("=")
        if not sep:
            domain, _, url = line.partition(" ")
        domain, url = tracking.clean_domain(domain), url.strip().rstrip("/")
        why = tracking.relay_problem(url) if domain else "the part before = is not a domain"
        if why:
            errors["hosts"] = (f"Line {n}: {why}. One relay per line: sending domain = "
                               "relay address, e.g. example.com = https://t.example.com.")
            break
        hosts[domain] = url
    if enabled and not hosts and "hosts" not in errors:
        errors["hosts"] = "Add the relay of at least one sending domain to switch it on."
    countries: list[str] = []
    bad: list[str] = []
    for part in re.split(r"[,\s]+", str(form.get("countries") or "").strip()):
        if not part:
            continue
        code = tracking.country_code(part)
        if not code:
            bad.append(part)
            continue
        if code not in countries:
            countries.append(code)
    if bad:
        names = ", ".join(repr(b) for b in bad)
        verb = "is not a country code" if len(bad) == 1 else "are not country codes"
        errors["countries"] = (f"{names} {verb}. Give ISO country codes of two letters, "
                               "e.g. DE, AT (or none); "
                               "EU and EEA are not codes, so list the countries or keep the "
                               "default.")
    if errors:
        return {}, errors
    return {tracking.ENABLED: enabled, tracking.UNDERSTOOD: understood,
            tracking.HOSTS: hosts, tracking.BLOCK: countries}, errors


def save_tracking(data_dir: Path, form: dict, secret: str = "", use_keychain: bool = False,
                  runner=subprocess.run, platform: str | None = None,
                  env: dict | None = None) -> StepResult:
    """Save Settings > Sending > Open tracking: the tracking_* keys, and the relay's
    secret through secrets.py (the OS store when asked, else .secrets.toml)."""
    from . import tracking

    data_dir = Path(data_dir)
    values, errors = plan_tracking(form)
    result = StepResult(ok=not errors, errors=errors)
    if errors:
        return result
    secret = (secret or "").strip()
    if secret:
        store = secrets.os_store(platform, runner=runner, env=env) if use_keychain else None
        if store:
            label = secrets.STORE_LABELS[store]
            if not secrets.os_store_save(store, tracking.KEYCHAIN_SERVICE,
                                         tracking.KEYCHAIN_ACCOUNT, secret,
                                         label="Hermit CRM open-tracking relay secret",
                                         runner=runner):
                result.ok = False
                result.errors["secret"] = (f"Could not save the secret in {label}; try "
                                           "again without that option.")
                return result
            result.messages.append(f"Relay secret saved in {label}.")
            if secrets.unset(tracking.SECRET, data_dir):
                result.messages.append("The old copy in .secrets.toml is removed.")
        else:
            secrets.set(tracking.SECRET, secret, data_dir)
            result.messages.append("Relay secret saved in .secrets.toml.")
    set_config_values(data_dir / CONFIG_FILE, values)
    result.values = values
    on = tracking.from_config(values).on
    result.messages.insert(0, "Open tracking saved; it is " + (
        "on for sequences with track_opens = true." if on else "off."))
    return result


# ---------------------------------------------------------- Mailboxes
#
# Settings > Sending > Mailboxes writes the `mailboxes` list (mailboxes.py) on one line,
# every entry with its identity fields (from, smtp_user, smtp_host, imap_host), so a
# later change of send_* never changes which account a box is; the other keys only
# when they are not the default. A box's app password goes to the OS store (account =
# its smtp_user) or .secrets.toml as send_password_<id>, never to config.toml.

MAILBOX_KEYS = ("id", "from", "name", "smtp_user", "smtp_host", "smtp_port", "imap_host",
                "pool", "daily_cap", "ramp", "paused", "heir")
MAILBOX_IDENTITY = ("from", "smtp_user", "smtp_host", "imap_host")


def _ordered_entry(raw: dict, box=None) -> dict:
    """An entry of the list as written: the fixed key order, the identity fields of the
    loaded box filled in, `paused` and `heir` only when true. A key Hermit does not
    know is kept at the end (the list then says what is wrong with it)."""
    entry = dict(raw)
    if box is not None:
        entry.update({"from": box.from_addr, "smtp_user": box.smtp_user,
                      "smtp_host": box.smtp_host, "imap_host": box.imap_host})
    for flag in ("paused", "heir"):
        if entry.get(flag) is False:
            del entry[flag]
    out = {k: entry[k] for k in MAILBOX_KEYS if k in entry}
    out.update({k: v for k, v in entry.items() if k not in out})
    return out


def _raw_mailboxes(config: dict) -> list[dict] | None:
    """The list as config.toml has it; [] without the key; None when it is not a list
    of tables (Settings then leaves it to be fixed by hand)."""
    raw = config.get("mailboxes", [])
    if not isinstance(raw, list) or not all(isinstance(e, dict) for e in raw):
        return None
    return [dict(e) for e in raw]


def _load_store(data_dir: Path, store):
    if store is not None:
        return store
    found = Store(data_dir, stages=stages.load(data_dir))
    found.load()
    return found


def mailbox_form_values(config: dict, box_id: str = "") -> dict:
    """What the add or edit form on Settings > Sending > Mailboxes shows. A new box of
    a folder without a list starts from the send_* settings (the first box becomes
    the heir); an empty number means the default (shown as a placeholder)."""
    from . import mailboxes, send
    c = load_config_defaults(config)
    base = send.settings_from_config(c)
    raw = _raw_mailboxes(config) or []
    entry = next((e for e in raw if str(e.get("id")) == box_id), None) if box_id else None
    if entry is not None:
        box = mailboxes.load(config, base).get(box_id)
        frm = box.from_addr if box else str(entry.get("from") or "")
        user = box.smtp_user if box else str(entry.get("smtp_user") or "")
        ramp = entry.get("ramp")
        return {"id": box_id, "from_addr": frm, "name": str(entry.get("name") or ""),
                "smtp_user": "" if user == frm else user,
                "smtp_host": box.smtp_host if box else str(entry.get("smtp_host") or ""),
                "smtp_port": str(entry.get("smtp_port") or ""),
                "imap_host": box.imap_host if box else str(entry.get("imap_host") or ""),
                "pool": str(entry.get("pool") or ""),
                "daily_cap": "" if entry.get("daily_cap") is None else str(entry["daily_cap"]),
                "ramp": ", ".join(str(n) for n in ramp) if isinstance(ramp, list) else "",
                "heir": entry.get("heir") is True, "paused": entry.get("paused") is True}
    first = "mailboxes" not in config
    frm = base.from_addr if first else ""
    taken = {str(e.get("id")) for e in raw}
    return {"id": suggest_mailbox_id(frm, taken), "from_addr": frm, "name": "",
            "smtp_user": str(c.get("send_smtp_user") or "") if first else "",
            "smtp_host": base.smtp_host, "smtp_port": "", "imap_host": base.imap_host,
            "pool": "", "daily_cap": "", "ramp": "", "heir": first, "paused": False}


def suggest_mailbox_id(address: str, taken=()) -> str:
    """An id for a new box from its address (kim@example.com: "kim"), not one taken."""
    from . import mailboxes
    local = re.sub(r"[^a-z0-9_]", "", (address or "").partition("@")[0].lower())
    stem = (local if local[:1].isalpha() else "box" + local)[:20] if local else ""
    if not stem:
        return ""
    found, n = stem, 2
    while found in taken or found == mailboxes.DEFAULT_ID:
        found, n = f"{stem}{n}", n + 1
    return found


def _box_number(raw, key: str, label: str, errors: dict, low: int, high: int) -> int | None:
    text = str(raw or "").strip()
    if not text:
        return None
    if not text.isdigit() or not low <= int(text) <= high:
        errors[key] = f"{label} is a whole number from {low} to {high} (empty: the default)."
        return None
    return int(text)


def save_mailbox(data_dir: Path, form: dict, password: str = "", use_keychain: bool = False,
                 *, editing: str = "", runner=subprocess.run, platform: str | None = None,
                 env: dict | None = None, store=None) -> StepResult:
    """Add a mailbox to the list, or change the one `editing` names (its id stays).

    The first box of a folder is the heir. Refused: an id, from or smtp_user another
    box has; an identity change (from, smtp_user, smtp_host, imap_host) while the box
    has open work (`mailboxes.open_work`: add a new box and Move instead); moving the
    heir while mail names no mailbox (`mailboxes.heir_bound`). The from address joins
    my_addresses. The app password goes to the OS store or .secrets.toml, never to
    config.toml; an identity change drops the old one from .secrets.toml (the
    Keychain is keyed by account and left alone). `store`: for the open work."""
    from . import enrolments, mailboxes, outreach, send
    data_dir = Path(data_dir)
    config = load_config(data_dir)
    base = send.settings_from_config(config)
    result = StepResult()
    raw = _raw_mailboxes(config)
    if raw is None:
        result.ok = False
        result.errors["mailboxes"] = ("The mailboxes list in config.toml is not a list of "
                                      "tables; fix it there first.")
        return result
    roster = mailboxes.load(config, base)
    errors = result.errors
    box_id = (editing or str(form.get("id") or "")).strip()
    current = next((e for e in raw if str(e.get("id")) == box_id), None) if editing else None
    if editing and current is None:
        errors["id"] = f"There is no mailbox {editing}."
    elif not editing:
        if not mailboxes.ID_PATTERN.match(box_id) or box_id == mailboxes.DEFAULT_ID:
            errors["id"] = ("The id is lowercase letters, digits or _, starting with a "
                            "letter, at most 24 long, and not 'default'.")
        elif any(str(e.get("id")) == box_id for e in raw):
            errors["id"] = f"There is a mailbox {box_id} already."
    from_addr = (form.get("from_addr") or "").strip().lower()
    if not valid_email(from_addr):
        errors["from_addr"] = "Give the address this mailbox sends from."
    user = (form.get("smtp_user") or "").strip().lower() or from_addr
    if user != from_addr and not valid_email(user):
        errors["smtp_user"] = "The login is an email address (empty: the same as From)."
    host = (form.get("smtp_host") or "").strip().lower() or base.smtp_host
    imap_host = (form.get("imap_host") or "").strip().lower() or base.imap_host
    port = _box_number(form.get("smtp_port"), "smtp_port", "The SMTP port", errors, 1, 65535)
    cap = _box_number(form.get("daily_cap"), "daily_cap", "The daily cap", errors, 1, 500)
    ramp: list[int] = []
    for part in re.split(r"[,\s]+", str(form.get("ramp") or "").strip()):
        if not part:
            continue
        if not part.isdigit() or not 1 <= int(part) <= 500:
            errors["ramp"] = ("The ramp is the cap for week 1, 2, 3...: numbers separated by "
                              "commas (empty: the default).")
            break
        ramp.append(int(part))
    name = " ".join(str(form.get("name") or "").split())
    pool = str(form.get("pool") or "").strip()
    if pool and not re.fullmatch(r"[A-Za-z0-9_-]{1,24}", pool):
        errors["pool"] = "A pool is one word: letters, digits, _ or - (empty: main)."
    others = [e for e in raw if str(e.get("id")) != box_id]
    for e in others:
        other = roster.get(str(e.get("id")))
        o_from = other.from_addr if other else str(e.get("from") or "").strip().lower()
        o_user = other.smtp_user if other else (
            str(e.get("smtp_user") or "").strip().lower() or o_from)
        if from_addr and from_addr == o_from and "from_addr" not in errors:
            errors["from_addr"] = f"Mailbox {e.get('id')} sends from {from_addr} already."
        if user and user == o_user and "smtp_user" not in errors:
            errors["smtp_user"] = f"Mailbox {e.get('id')} logs in as {user} already."
    if errors:
        result.ok = False
        return result

    old = roster.get(box_id) if current is not None else None
    old_identity = ((old.from_addr, old.smtp_user, old.smtp_host, old.imap_host) if old else
                    tuple(str(current.get(k) or "").strip().lower() for k in MAILBOX_IDENTITY)
                    if current is not None else None)
    identity_changed = (current is not None
                        and old_identity != (from_addr, user, host, imap_host))
    smap = None
    if identity_changed and old is not None:
        store = _load_store(data_dir, store)
        smap = mailboxes.sent_map(store)
        work = mailboxes.open_work(store, roster, box_id, smap)
        if work:
            result.ok = False
            more = f" and {len(work) - 3} more" if len(work) > 3 else ""
            errors["from_addr"] = (
                f"Mailbox {box_id} still has work, so its address, login and servers stay "
                "as they are: " + "; ".join(work[:3]) + more + ". Add a new mailbox for the "
                "other account and Move the enrolments to it instead.")
            return result
    first = "mailboxes" not in config or not raw
    was_heir = current is not None and current.get("heir") is True
    heir = first or was_heir or bool(form.get("heir"))
    moving = heir and not first and not was_heir
    if moving:
        store = _load_store(data_dir, store)
        smap = smap if smap is not None else mailboxes.sent_map(store)
        bound = mailboxes.heir_bound(store, roster, smap)
        if bound:
            result.ok = False
            more = f" and {len(bound) - 3} more" if len(bound) > 3 else ""
            tried = [b for b in bound if b.endswith("has a try to send it open")]
            advice = []
            if len(tried) < len(bound):
                advice.append(f"The send job pins {'the rest' if tried else 'such mail'} to "
                              "its mailbox on its next run; try again after that.")
            if tried:
                advice.append("Mail with a try open is not pinned: it waits on its try, which "
                              "is checked in the Sent folder or held. To end that wait, Move "
                              "its enrolment to a mailbox.")
            errors["heir"] = (
                "The heir stays where it is while mail names no mailbox: it would go from "
                "the new heir. " + "; ".join(bound[:3]) + more + ". " + " ".join(advice))
            return result

    entry: dict = {"id": box_id, "from": from_addr}
    if name and name != base.owner_name:
        entry["name"] = name
    entry.update({"smtp_user": user, "smtp_host": host})
    if port is not None and port != base.smtp_port:
        entry["smtp_port"] = port
    entry["imap_host"] = imap_host
    if pool and pool != mailboxes.DEFAULT_POOL:
        entry["pool"] = pool
    if cap is not None and cap != base.daily_cap:
        entry["daily_cap"] = cap
    if ramp and tuple(ramp) != tuple(base.ramp):
        entry["ramp"] = ramp
    if current is not None and current.get("paused") is True:
        entry["paused"] = True
    if heir:
        entry["heir"] = True
    entries = []
    for e in raw:
        if str(e.get("id")) == box_id:
            entries.append(_ordered_entry(entry))
            continue
        if moving:
            e = {k: v for k, v in e.items() if k != "heir"}
        entries.append(_ordered_entry(e, roster.get(str(e.get("id")))))
    if current is None:
        entries.append(_ordered_entry(entry))
    mine = [str(a) for a in config.get("my_addresses") or []]
    values: dict = {"mailboxes": entries}
    if from_addr not in [m.lower() for m in mine]:
        values["my_addresses"] = [*mine, from_addr]
    after = mailboxes.load({**config, **values})
    new_problems = [p for p in after.problems if p not in roster.problems]
    if new_problems:
        result.ok = False
        errors["mailboxes"] = "; ".join(new_problems)
        return result

    secret = mailboxes.secret_name(box_id)
    if identity_changed and secrets.unset(secret, data_dir) and not password:
        result.warnings.append(f"The app password kept for the old account is removed from "
                               f".secrets.toml: save the app password of {user}.")
    if password:
        found = secrets.os_store(platform, runner=runner, env=env) if use_keychain else None
        if found:
            label = secrets.STORE_LABELS[found]
            if not secrets.os_store_save(found, base.keychain_service, user, password,
                                         label=f"Hermit CRM sending app password ({box_id})",
                                         runner=runner):
                result.ok = False
                errors["password"] = (f"Could not save the password in {label}; try again "
                                      "without that option.")
                return result
            result.messages.append(f"App password saved in {label} (service "
                                   f"{base.keychain_service}, account {user}).")
            if secrets.unset(secret, data_dir):
                result.messages.append("The old copy in .secrets.toml is removed.")
        else:
            secrets.set(secret, password, data_dir)
            result.messages.append("No system keyring was found, so the app password is "
                                   "saved in .secrets.toml (mode 600)." if use_keychain
                                   else "App password saved in .secrets.toml.")
    set_config_values(data_dir / CONFIG_FILE, values)
    result.values = values
    result.messages.insert(0, f"Mailbox {box_id} saved ({from_addr})"
                           + ("; it is the heir." if heir and (first or moving) else "."))
    if "my_addresses" in values:
        result.messages.append(f"{from_addr} added to your addresses.")
    if first and base.from_addr and base.from_addr != from_addr:
        result.warnings.append(
            f"Mail approved for {base.from_addr} that names no mailbox goes from "
            f"{from_addr}, the heir, from now on.")
    if current is None and not first:
        named = (sum(1 for i in outreach.items(data_dir) if i.mailbox == box_id)
                 + sum(1 for e in enrolments.every(data_dir) if e.mailbox == box_id))
        if named:
            result.warnings.append(
                f"{named} earlier mail{'s' if named != 1 else ''} or enrolment"
                f"{'s' if named != 1 else ''} name mailbox {box_id} already (from a mailbox "
                "removed before): they go from this one now.")
    return result


def _write_mailboxes(data_dir: Path, entries: list[dict]) -> None:
    path = Path(data_dir) / CONFIG_FILE
    if entries:
        set_config_values(path, {"mailboxes": entries})
    else:
        unset_config_value(path, "mailboxes")


def unset_config_value(path: Path | str, key: str) -> bool:
    """Remove `key = ...` (all its lines) from config.toml; True when it was there."""
    path = Path(path)
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    live = re.compile(rf"^\s*{re.escape(key)}\s*=")
    idx = next((i for i, l in enumerate(lines) if live.match(l)), None)
    if idx is None:
        return False
    del lines[idx:_value_end(lines, idx) + 1]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return True


def set_mailbox_paused(data_dir: Path, box_id: str, paused: bool) -> StepResult:
    """Pause a mailbox of the list in config.toml (its mail waits; it is still read
    for replies), or let it send again."""
    from . import mailboxes
    config = load_config(Path(data_dir))
    raw = _raw_mailboxes(config) or []
    if not any(str(e.get("id")) == box_id for e in raw):
        return StepResult(ok=False, errors={"id": f"There is no mailbox {box_id}."})
    roster = mailboxes.load(config)
    entries = []
    for e in raw:
        if str(e.get("id")) == box_id:
            e = {**e, "paused": bool(paused)}
        entries.append(_ordered_entry(e, roster.get(str(e.get("id")))))
    _write_mailboxes(data_dir, entries)
    return StepResult(messages=[
        f"Mailbox {box_id} is paused: its mail waits, and it is still read for replies."
        if paused else f"Mailbox {box_id} can send again."])


def remove_mailbox(data_dir: Path, box_id: str, *, store=None, now=None) -> StepResult:
    """Take a mailbox off the list and drop its app password from .secrets.toml.
    Refused for the heir while other boxes exist, a box with an open enrolment or
    unsent mail, and a box that sent in the last 30 days (its replies are still read:
    pause it instead), but for the last one on the Sending settings' own account.
    The last box takes the key with it: sending is on the Sending settings again."""
    from datetime import datetime

    from . import mailboxes, send
    data_dir = Path(data_dir)
    config = load_config(data_dir)
    raw = _raw_mailboxes(config) or []
    if not any(str(e.get("id")) == box_id for e in raw):
        return StepResult(ok=False, errors={"id": f"There is no mailbox {box_id}."})
    roster = mailboxes.load(config)
    if roster.get(box_id) is not None:
        store = _load_store(data_dir, store)
        problem = mailboxes.removal_problem(store, roster, box_id, mailboxes.sent_map(store),
                                            now or datetime.now(),
                                            base=send.settings_from_config(config))
        if problem:
            return StepResult(ok=False, errors={"remove": f"Mailbox {box_id} stays: {problem}."})
    entries = [_ordered_entry(e, roster.get(str(e.get("id")))) for e in raw
               if str(e.get("id")) != box_id]
    _write_mailboxes(data_dir, entries)
    result = StepResult(messages=[f"Mailbox {box_id} removed."])
    if secrets.unset(mailboxes.secret_name(box_id), data_dir):
        result.messages.append("Its app password is removed from .secrets.toml.")
    if not entries:
        result.messages.append("That was the last one: mail goes from the Sending settings "
                               "again.")
    return result


def _positive_int(raw: str, key: str, label: str, errors: dict) -> int | None:
    try:
        value = int(str(raw or "").strip())
    except ValueError:
        value = 0
    if value < 1:
        errors[key] = f"{label} must be a whole number of at least 1."
        return None
    return value


def save_fields(data_dir: Path, text: str) -> StepResult:
    """Replace fields.toml with `text`, refusing anything it cannot honour.

    The textarea holds the file itself, so what you are about to save is what
    you are looking at; there is no separate preview to drift from it.
    """
    from . import fields as custom
    result = StepResult()
    text = (text or "").strip()
    try:
        defs = custom.parse(tomllib.loads(text)) if text else []
    except tomllib.TOMLDecodeError as exc:
        result.ok = False
        result.errors["fields"] = f"That is not valid TOML: {exc}"
        return result
    except custom.FieldError as exc:
        result.ok = False
        result.errors["fields"] = "; ".join(f"{k}: {v}" for k, v in exc.errors.items())
        return result
    custom.write(Path(data_dir), defs)
    result.messages.append(f"Fields saved: {len(defs)}." if defs
                           else "Fields saved: none; fields.toml removed.")
    return result


def add_field(data_dir: Path, key: str, label: str = "", type: str = "text",
              applies_to: str = "company", options: str = "",
              show_in: list[str] | None = None, help: str = "",
              messaging: bool = True) -> StepResult:
    """Append one field to the folder's definitions."""
    from . import fields as custom
    result = StepResult()
    data_dir = Path(data_dir)
    try:
        existing = custom.load(data_dir)
    except custom.FieldError as exc:
        result.ok = False
        result.errors["fields"] = ("The existing fields.toml has a problem; fix it below "
                                   "first: " + "; ".join(exc.errors.values()))
        return result
    entry = {
        "key": key, "label": label, "type": type, "applies_to": applies_to,
        "help": help,
        "options": [o.strip() for o in (options or "").split(",") if o.strip()],
        "show_in": list(show_in or ["detail"]),
        "messaging": bool(messaging),
    }
    try:
        added = custom.parse({"field": [{**e.__dict__} for e in existing] + [entry]})
    except custom.FieldError as exc:
        result.ok = False
        result.errors["field"] = "; ".join(f"{k}: {v}" for k, v in exc.errors.items())
        return result
    custom.write(data_dir, added)
    result.messages.append(f"Field {added[-1].key} added.")
    return result


def save_messaging_fields(data_dir: Path, size_field: str = "",
                          team_field: str = "") -> StepResult:
    """Which of your fields play the two roles the shipped playbook has wording for."""
    from . import fields as custom
    result = StepResult()
    data_dir = Path(data_dir)
    try:
        keys = {d.key for d in custom.load(data_dir) if d.applies_to == "company"}
    except custom.FieldError:
        keys = set()
    values = {}
    for name, value in (("messaging_size_field", size_field),
                        ("messaging_team_field", team_field)):
        value = (value or "").strip()
        if value and value not in keys:
            result.errors[name] = (f"No company field called {value!r}; add it under "
                                   "Fields first, or leave this empty.")
        values[name] = value
    if result.errors:
        result.ok = False
        return result
    result.values = values
    set_config_values(data_dir / "config.toml", values)
    result.messages.append("Drafts saved.")
    return result


def save_enrichment(data_dir: Path, provider: str, command: str = "", model: str = "",
                    timeout: str = "180", model_strong: str = "",
                    tier: str = "medium", account: str = "subscription") -> StepResult:
    """Write enrich_provider / _account / _command / _model / _model_strong / _timeout
    and ai_tier."""
    provider = (provider or "auto").strip().lower()
    account = (account or "subscription").strip().lower()
    result = StepResult()
    if account not in ENRICH_ACCOUNTS:
        result.errors["account"] = ("Account must be one of "
                                    + ", ".join(ENRICH_ACCOUNTS) + ".")
    if provider not in ENRICH_PROVIDERS:
        result.errors["provider"] = ("Unknown provider; use one of "
                                     + ", ".join(ENRICH_PROVIDERS) + ".")
    if provider == "custom" and not (command or "").strip():
        result.errors["command"] = "A custom provider needs a command line."
    tier = (tier or "medium").strip().lower()
    if tier not in AI_TIERS:
        result.errors["tier"] = "Model tier must be medium or strong."
    seconds = _positive_int(timeout, "timeout", "Timeout (seconds)", result.errors)
    if result.errors:
        result.ok = False
        return result
    result.values = {"enrich_provider": provider, "enrich_account": account,
                     "enrich_command": (command or "").strip(),
                     "enrich_model": (model or "").strip(),
                     "enrich_model_strong": (model_strong or "").strip(),
                     "ai_tier": tier, "enrich_timeout": seconds}
    set_config_values(Path(data_dir) / "config.toml", result.values)
    result.messages.append(f"Enrichment saved: provider {provider}.")
    return result


# --------------------------------------------------------------- Outcomes


def parse_outcomes(raw: str | list[str]) -> list[str]:
    """One outcome per line (or list item), stripped, empty lines dropped."""
    items = raw if isinstance(raw, (list, tuple)) else str(raw or "").splitlines()
    return [str(item).strip() for item in items if str(item).strip()]


def plan_outcomes(raw: str | list[str], message_window_days: str = "14",
                  silent_days: str = "14") -> StepResult:
    result = StepResult()
    outcomes = parse_outcomes(raw)
    if not outcomes:
        result.errors["outcomes"] = "Give at least one outcome, one per line."
    seen: set[str] = set()
    for item in outcomes:
        if item.lower() in seen:
            result.errors["outcomes"] = f"Duplicate outcome: {item}."
            break
        seen.add(item.lower())
    window = _positive_int(message_window_days, "message_window_days",
                           "Message window (days)", result.errors)
    silent = _positive_int(silent_days, "silent_days", "Silent after (days)", result.errors)
    if result.errors:
        result.ok = False
        return result
    result.values = {"outcomes": outcomes, "message_window_days": window,
                     "silent_days": silent}
    return result


def save_outcomes(data_dir: Path, raw: str | list[str], message_window_days: str = "14",
                  silent_days: str = "14") -> StepResult:
    """Write outcomes, message_window_days and silent_days to config.toml."""
    result = plan_outcomes(raw, message_window_days, silent_days)
    if result.ok:
        set_config_values(Path(data_dir) / "config.toml", result.values)
        result.messages.append("Outcomes saved: " + ", ".join(result.values["outcomes"]) + ".")
    return result


# --------------------------------------------------------------- Calls


def plan_calls(call_outcomes_raw: str | list[str],
               call_types_raw: str | list[str]) -> StepResult:
    """The call outcomes and call types of an outbound call, one per line."""
    result = StepResult()
    values = {}
    for key, label, raw in (("call_outcomes", "call outcome", call_outcomes_raw),
                            ("call_types", "call type", call_types_raw)):
        names = parse_outcomes(raw)
        if not names:
            result.errors[key] = f"Give at least one {label}, one per line."
        seen: set[str] = set()
        for name in names:
            if name.lower() in seen:
                result.errors[key] = f"Duplicate {label}: {name}."
                break
            seen.add(name.lower())
        values[key] = names
    if result.errors:
        result.ok = False
        return result
    result.values = values
    return result


def save_calls(data_dir: Path, call_outcomes_raw: str | list[str],
               call_types_raw: str | list[str]) -> StepResult:
    """Write call_outcomes and call_types to config.toml."""
    result = plan_calls(call_outcomes_raw, call_types_raw)
    if result.ok:
        set_config_values(Path(data_dir) / "config.toml", result.values)
        result.messages.append("Call outcomes and types saved.")
    return result


# --------------------------------------------------------------- Calling


def plan_calling(my_numbers_raw: str | list[str], call_device: str, call_link: str,
                 call_from: str = "") -> StepResult:
    """Your own numbers (one per line, with country code) and how the Call menu
    dials. call_from is kept only while it is still one of the numbers."""
    result = StepResult()
    numbers, problem = calling.plan_own_numbers(my_numbers_raw)
    if problem:
        result.errors["my_numbers"] = problem
    call_device = (call_device or "").strip().lower()
    if call_device not in calling.DEVICES:
        result.errors["call_device"] = "Pick one of the ways to dial listed."
    call_link = (call_link or "").strip()
    if call_device == "link" or call_link:
        problem = calling.link_problem(call_link)
        if problem:
            result.errors["call_link"] = problem
    if result.errors:
        result.ok = False
        return result
    dials = {n.dial for n in calling.own_numbers({"my_numbers": numbers})}
    result.values = {"my_numbers": numbers,
                     "call_from": call_from if call_from in dials else "",
                     "call_device": call_device, "call_link": call_link}
    return result


def save_calling(data_dir: Path, my_numbers_raw: str | list[str], call_device: str,
                 call_link: str, call_from: str = "") -> StepResult:
    """Write my_numbers, call_from, call_device and call_link to config.toml."""
    result = plan_calling(my_numbers_raw, call_device, call_link, call_from)
    if result.ok:
        set_config_values(Path(data_dir) / "config.toml", result.values)
        result.messages.append("Calling saved.")
    return result


def choose_calling(data_dir: Path, config: dict, call_from: str | None = None,
                   call_device: str | None = None) -> StepResult:
    """Switch the number you call from or the way you dial, from the Call menu.
    Only what is given changes, and only to a choice the menu offers."""
    result = StepResult()
    values = {}
    if call_from is not None:
        if call_from not in {n.dial for n in calling.own_numbers(config)}:
            result.errors["call_from"] = "That number is not one of yours."
        values["call_from"] = call_from
    if call_device is not None:
        usable = call_device in calling.DEVICES and (
            call_device != "link" or not calling.link_problem(config.get("call_link")))
        if not usable:
            result.errors["call_device"] = "Pick one of the ways to dial listed."
        values["call_device"] = call_device
    if result.errors:
        result.ok = False
        return result
    if not values:
        return result
    result.values = values
    set_config_values(Path(data_dir) / "config.toml", values)
    result.messages.append("Calling saved.")
    return result


def save_task_types(data_dir: Path, types) -> None:
    """Write the task types (a list of task_types.TaskType) to config.toml."""
    from hermitcrm import task_types
    set_config_values(Path(data_dir) / "config.toml",
                      {"task_types": task_types.to_config(types)})


def save_stages(data_dir: Path, stage_set) -> None:
    """Write the deal stages (a stages.StageSet) to config.toml."""
    set_config_values(Path(data_dir) / "config.toml",
                      {"stages": stages.to_config(stage_set)})


def save_theme(data_dir: Path, theme: str) -> StepResult:
    """Write theme (light, dark or system) to config.toml."""
    theme = (theme or "").strip().lower()
    result = StepResult()
    if theme not in THEMES:
        result.ok = False
        result.errors["theme"] = "Theme must be light, dark or system."
        return result
    result.values = {"theme": theme}
    set_config_values(Path(data_dir) / "config.toml", result.values)
    result.messages.append(f"Appearance saved: {theme}.")
    return result


def save_date_format(data_dir: Path, style: str) -> StepResult:
    """Write date_format (a key of dateformat.STYLES) to config.toml."""
    style = (style or "").strip().lower()
    result = StepResult()
    if style not in DATE_FORMATS:
        result.ok = False
        result.errors["date_format"] = "Pick one of the date formats listed."
        return result
    result.values = {"date_format": style}
    set_config_values(Path(data_dir) / "config.toml", result.values)
    result.messages.append(f"Date format saved: {DATE_FORMATS[style][2]}.")
    return result


def save_sidebar(data_dir: Path, state: str) -> StepResult:
    """Write sidebar (expanded or collapsed: how the left navigation starts) to config.toml."""
    state = (state or "").strip().lower()
    result = StepResult()
    if state not in SIDEBAR_STATES:
        result.ok = False
        result.errors["sidebar"] = "The menu starts expanded or collapsed."
        return result
    result.values = {"sidebar": state}
    set_config_values(Path(data_dir) / "config.toml", result.values)
    result.messages.append(f"Menu saved: starts {state}.")
    return result


def save_language(data_dir: Path, value: str) -> StepResult:
    """Write language (auto, or a code with a catalog) to config.toml."""
    choice = (value or "").strip().lower()
    allowed = ("auto", *i18n.available())
    result = StepResult()
    if choice not in allowed:
        result.ok = False
        result.errors["language"] = "Pick one of the languages listed."
        return result
    result.values = {"language": choice}
    set_config_values(Path(data_dir) / "config.toml", result.values)
    label = "the browser's language" if choice == "auto" else i18n.name(choice)
    result.messages.append(f"Language saved: {label}.")
    return result


def save_client_files_root(data_dir: Path, raw: str) -> StepResult:
    """Write client_files_root to config.toml. Empty turns client folders off. A
    folder inside the data folder is refused: its files would end up in git. A
    folder that does not exist yet is saved, with a note to make it."""
    raw = (raw or "").strip()
    result = StepResult()
    found = clientfiles.root({clientfiles.CONFIG_KEY: raw})
    problem = clientfiles.root_problem(found, Path(data_dir))
    if problem:
        result.ok = False
        result.errors["client_files_root"] = problem
        return result
    if "\x00" in raw or "\n" in raw:
        result.ok = False
        result.errors["client_files_root"] = "Give one folder path."
        return result
    result.values = {clientfiles.CONFIG_KEY: raw}
    set_config_values(Path(data_dir) / "config.toml", result.values)
    if found is None:
        result.messages.append("Client folders are off.")
    elif found.is_dir():
        result.messages.append(f"Client folders saved: {found}.")
    else:
        result.messages.append(f"Client folders saved: {found}.")
        result.warnings.append("That folder does not exist yet; make it in Finder, "
                               "then use Create folder on a company page.")
    return result


# ------------------------------------------------------------------ state


def setup_state(data_dir: Path, config: dict | None = None, *, env: dict | None = None,
                runner=subprocess.run, platform: str | None = None,
                home: Path | None = None) -> dict[str, bool]:
    """Which steps are done: you, bcc, backup (the three), calendar and remote
    (both optional).

    backup is the local backup having run at least once; a git remote is an
    extra copy on top of it, not what makes the data safe.
    """
    data_dir = Path(data_dir)
    config = dict(DEFAULT_CONFIG, **(config if config is not None else load_config(data_dir)))
    you = bool(str(config.get("owner_email") or "").strip())
    settings = bcc.settings_from_config(config)
    bcc_done = bool(settings.address) and bool(secrets.get(
        "bcc_password", data_dir, config, account=settings.imap_user, env=env,
        runner=runner, platform=platform))
    remote = bool(remote_url(data_dir, str(config.get("remote") or "origin"), runner)) \
        and bool(config.get("push_enabled"))
    backup = bool(local_backup.load_state(data_dir).get("last_ok")) \
        and local_backup.backup_path(data_dir, config, home).exists()
    calendar = bool(secrets.get("calendar_ics_url", data_dir, config, env=env,
                                runner=runner, platform=platform))
    return {"you": you, "bcc": bcc_done, "backup": backup, "calendar": calendar,
            "remote": remote}


def pending(state: dict[str, bool]) -> bool:
    return not all(state.get(k) for k in ("you", "bcc", "backup"))
