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

"""`hermitcrm doctor`: one line per check (ok / warn / fail); exit 1 on any fail.

Every outside dependency is a seam (``which``, ``runner``, ``env``, ``platform``,
``home``, ``open_mailbox``, ``update_fetcher``, ``enricher``) so tests stay
offline. Secrets are only checked for presence, never printed.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from . import (__version__, backup, bcc, clientfiles, dnscheck, guard, mailboxes, migrations,
               schedule, secrets, send, sendqueue, updates, usertheme)
from . import setup as setup_steps
from .attachments import human_size
from .datafolder import SKILL, SKILL_NAMES, is_data_folder, skill_states
from .enrich import Enricher
from .store import DEFAULT_CONFIG

OK, WARN, FAIL = "ok", "warn", "fail"

# Past this much in attachments/ the folder (and every clone and backup of it) is
# heavy for good: git keeps every version and history is never rewritten here.
ATTACHMENT_WARN_BYTES = 500 * 1024 * 1024


@dataclass
class Check:
    name: str
    status: str
    detail: str

    def line(self) -> str:
        return f"{self.status:<4}  {self.name}: {self.detail}"


def _git(root: Path, args: list[str], runner) -> tuple[int, str]:
    try:
        proc = runner(["git", *args], cwd=root, capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return -1, str(exc)
    return proc.returncode, (proc.stdout or "").strip()


def run_checks(root: Path, *, online: bool = False, env: dict | None = None,
               which=shutil.which, runner=subprocess.run, platform: str | None = None,
               home: Path | None = None, python: tuple = tuple(sys.version_info[:3]),
               open_mailbox=None, update_fetcher=None, update_cache: Path | None = None,
               enricher: Enricher | None = None, send_smtp=None, send_imap=None,
               now=None) -> list[Check]:
    import os

    root = Path(root)
    env = dict(os.environ) if env is None else env
    platform = platform or sys.platform
    checks: list[Check] = []
    add = lambda name, status, detail: checks.append(Check(name, status, detail))  # noqa: E731

    version = ".".join(str(p) for p in python[:3])
    add("python", OK if tuple(python[:2]) >= (3, 11) else FAIL,
        version if tuple(python[:2]) >= (3, 11) else f"{version}; Hermit CRM needs 3.11 or newer")
    git = which("git")
    add("git", OK if git else FAIL, git or "git is not on PATH")

    if not is_data_folder(root):
        add("data folder", FAIL, f"{root} is not a Hermit CRM data folder (hermitcrm init DIR)")
        return checks
    add("data folder", OK, str(root))

    try:
        current = migrations.current_format(root)
        if current > migrations.LATEST:
            add("data format", FAIL, f"format {current} is newer than this Hermit CRM "
                f"({migrations.LATEST}); upgrade Hermit CRM")
        else:
            todo = migrations.pending(root)
            add("data format", WARN if todo else OK,
                f"{len(todo)} migration(s) pending; run hermitcrm migrate" if todo
                else f"format {current} is current")
    except Exception as exc:
        add("data format", FAIL, f"{type(exc).__name__}: {exc}")

    config = dict(DEFAULT_CONFIG)
    path = root / "config.toml"
    try:
        with open(path, "rb") as fh:
            config.update(tomllib.load(fh))
        add("config", OK, "config.toml parses")
    except (OSError, tomllib.TOMLDecodeError) as exc:
        add("config", FAIL, f"config.toml: {exc}")

    owner = str(config.get("owner_email") or "")
    add("owner_email", OK if owner else WARN, owner or "not set; run hermitcrm setup")

    if not (platform == "darwin" or platform.startswith("win")):
        # Informational only: a headless server without a keyring is normal, and
        # the secrets then live in .secrets.toml.
        usable, detail = secrets.secret_service_status(runner, env, which)
        add("keyring", OK, detail if usable else
            f"not available ({detail}); secrets stay in .secrets.toml")

    settings = bcc.settings_from_config(config)
    if not settings.address:
        add("bcc password", WARN, "BCC capture not set up (optional); run hermitcrm setup")
    else:
        found = secrets.get("bcc_password", root, config, account=settings.imap_user,
                            env=env, runner=runner, platform=platform)
        add("bcc password", OK if found else FAIL,
            "found (not shown)" if found else
            f"no app password for {settings.imap_user}; run hermitcrm setup")

    if not online:
        add("imap login", OK, "not checked; add --online")
    elif not settings.address:
        add("imap login", WARN, "skipped: BCC capture not set up")
    else:
        try:
            opener = open_mailbox or (lambda: bcc.open_gmail(settings, root, runner))
            with opener():
                pass
            add("imap login", OK, f"{settings.imap_user} on {settings.imap_host}")
        except Exception as exc:
            message = str(exc) if isinstance(exc, bcc.BccError) else f"{type(exc).__name__}: {exc}"
            hint = setup_steps.login_hint(message, settings.imap_host)
            add("imap login", FAIL, message + (f" Hint: {hint}" if hint else ""))

    calendar = secrets.get("calendar_ics_url", root, config, env=env, runner=runner,
                           platform=platform)
    add("calendar url", OK if calendar else WARN,
        "found (not shown)" if calendar else "not set up (optional)")

    state: dict = {}
    try:
        ctx = schedule.Context(data_dir=root, home=home or Path.home(), platform=platform,
                               runner=runner, env=env)
        state = schedule.status(ctx)
        if state["installed"] and state.get("linger") is False:
            add("schedule", WARN,
                "the daily sync is installed, but systemd lingering is off: it stops when "
                "you log out and does not start at boot; run sudo loginctl enable-linger $USER")
        elif state["installed"]:
            add("schedule", OK, "; ".join(state["lines"][:1]))
        elif state.get("elsewhere"):
            add("schedule", WARN,
                f"the daily sync is scheduled for {state['elsewhere']}, not this folder; "
                "a machine has one schedule, and hermitcrm schedule install takes it over")
        else:
            add("schedule", WARN, "daily sync not scheduled; run hermitcrm schedule install")
    except Exception as exc:
        add("schedule", WARN, f"could not check: {exc}")

    try:
        found = backup.status(root, config, home=home)
        job = bool(state.get("backup_installed"))
        if found["level"] != "ok":
            add("backup", WARN, found["summary"] + "; see hermitcrm help backups")
        elif not job:
            add("backup", WARN, f"{found['summary']}, but no job runs it; "
                "run hermitcrm schedule install")
        else:
            add("backup", OK, found["summary"])
    except Exception as exc:
        add("backup", WARN, f"could not check: {exc}")

    sending_checks(add, root, config, state, online=online, env=env, runner=runner,
                   platform=platform, send_smtp=send_smtp, send_imap=send_imap, now=now)
    try:
        tracking_check(add, root, config, env=env, runner=runner, platform=platform)
    except Exception as exc:
        add("open tracking", WARN, f"could not check: {exc}")
    try:
        sequence_checks(add, root, config, state)
    except Exception as exc:
        add("sequences", WARN, f"could not check: {exc}")

    try:
        kept = [p for p in root.glob("companies/*/attachments/*")
                if p.is_file() and not p.name.startswith(".")]
        total = sum(p.stat().st_size for p in kept)
        size = human_size(total)
        if not kept:
            add("attachments", OK, "no attachments")
        elif total > ATTACHMENT_WARN_BYTES:
            add("attachments", WARN, f"{len(kept)} file{'s' if len(kept) != 1 else ''}, {size}: "
                "git keeps every version and history is never rewritten here, so this only "
                "grows; keep large files elsewhere and link to them in a note")
        else:
            add("attachments", OK, f"{len(kept)} file{'s' if len(kept) != 1 else ''}, {size}")
    except OSError as exc:
        add("attachments", WARN, f"could not check: {exc}")

    try:
        gone = guard.missing(root)
        if gone:
            add("agent guard", WARN, f"{len(gone)} of {len(guard.DENY) + len(guard.ASK)} rules missing "
                f"from {guard.SETTINGS}; run hermitcrm backup guard")
        else:
            add("agent guard", OK, f"history-rewriting git commands blocked for Claude Code, "
                "sending commands ask first "
                f"({guard.SETTINGS})")
    except guard.GuardError as exc:
        add("agent guard", WARN, str(exc))

    try:  # before format 8 the pending migration writes it; "data format" says so
        if SKILL in migrations.missing_agent_files(root):
            add("agent skill", WARN, f"{SKILL} is missing, so /hermit (Make it yours) "
                "does not work in Claude Code; run hermitcrm migrate")
        elif (root / SKILL).exists():
            add("agent skill", OK, f"/hermit works in Claude Code ({SKILL})")
        if migrations.current_format(root) >= 8:
            states = dict(skill_states(root))
            todo = [f"/{n}" for n in SKILL_NAMES if states[n] in ("missing", "old")]
            own = sum(states[n] == "yours" for n in SKILL_NAMES)
            if todo:
                add("agent skills", WARN, f"{len(todo)} of the {len(SKILL_NAMES)} everyday "
                    f"Claude Code skills missing or out of date ({', '.join(todo)}); run "
                    "hermitcrm migrate (a skill you edited is kept)")
            else:
                add("agent skills", OK, f"{len(SKILL_NAMES)} everyday skills work in Claude "
                    "Code (.claude/skills/: /hermit-daily, /hermit-log, ...)"
                    + (f"; {own} of them your own" if own else ""))
    except migrations.FormatTooNew:
        pass  # "data format" already failed on it

    remote = str(config.get("remote") or "origin")
    url = setup_steps.remote_url(root, remote, runner)
    if not url:
        add("git remote", WARN, f"no remote {remote!r}: no copy off this machine; run hermitcrm setup")
    else:
        code, when = _git(root, ["log", "-1", "-g", "--format=%cd", "--date=iso",
                                 f"refs/remotes/{remote}/main"], runner)
        if code != 0 or not when:
            add("git remote", WARN, f"{remote} exists but was never pushed")
        else:
            _, ahead = _git(root, ["rev-list", "--count", f"{remote}/main..HEAD"], runner)
            behind = f", {ahead} commit(s) not pushed" if ahead not in ("", "0") else ""
            off = "" if config.get("push_enabled") else " (push_enabled is off)"
            add("git remote", WARN if behind or off else OK,
                f"{remote} last pushed {when}{behind}{off}")

    try:
        enr = enricher or Enricher(provider=str(config.get("enrich_provider", "auto")),
                                   command=str(config.get("enrich_command", "")),
                                   model=str(config.get("enrich_model", "")))
        if enr.available:
            add("enrich cli", OK, enr.provider_name)
        else:
            add("enrich cli", WARN, f"unavailable (optional): {enr.unavailable_reason()}")
    except Exception as exc:
        add("enrich cli", WARN, f"could not check: {exc}")

    client_root = clientfiles.root(config)
    if client_root is not None:
        problem = clientfiles.root_problem(client_root, root)
        if problem:
            add("client folders", WARN, problem)
        elif not client_root.is_dir():
            add("client folders", WARN, f"{client_root} does not exist (client_files_root)")
        else:
            add("client folders", OK, f"{client_root}: "
                f"{client_folder_count(root, client_root)} company folder(s) linked")

    theme = usertheme.status(root)
    if theme["active"]:
        problems = theme["problems"]
        add("theme.css", WARN if problems else OK,
            "; ".join(f"line {n}: {msg}" for n, msg in problems) if problems
            else "your own look is in use")

    # Only a genuinely newer version is a warning. A 404 or an unreachable index is
    # reported as what it is; what doctor must never do is answer "is the latest"
    # for a check that never got an answer.
    result = updates.look(config, fetcher=update_fetcher, cache=update_cache, env=env)
    add("update", WARN if result.state == updates.NEWER else OK, result.sentence())
    return checks


def client_folder_count(root: Path, client_root: Path) -> int:
    """How many companies have a folder under the client folders root."""
    from .store import Store

    try:
        store = Store(root)
        store.load()
    except Exception:
        return 0
    return sum(1 for c in store.companies.values()
               if clientfiles.find_folder(client_root, c) is not None)


def mac_sleep_minutes(runner, platform: str) -> int | None:
    """Minutes before the Mac sleeps on power (`pmset -g custom`, the AC block);
    0 = never, None = unknown or not a Mac. Read only: Hermit never changes it."""
    if platform != "darwin":
        return None
    try:
        proc = runner(["pmset", "-g", "custom"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    block = ""
    for line in (proc.stdout or "").splitlines():
        if line.strip().endswith(":") and "Power" in line:
            block = line.strip()
            continue
        parts = line.split()
        if block.startswith("AC") and len(parts) >= 2 and parts[0] == "sleep":
            try:
                return int(parts[1])
            except ValueError:
                return None
    return None


def sequence_checks(add, root: Path, config: dict, sched: dict) -> None:
    """One line, and only once the folder has an enrolment file: how many are
    active, in review and paused, and a warning when an active one waits for an
    email that nothing will send."""
    from . import enrolments

    if not any((root / enrolments.DIR).glob("*.md")):
        return
    every = enrolments.every(root)
    count = {s: sum(e.state == s for e in every) for s in ("active", "review", "paused")}
    detail = f"{count['active']} active, {count['review']} to review, {count['paused']} paused"
    settings = send.settings_from_config(config)
    sends = settings.enabled and not settings.missing and sched.get("send_installed")
    waiting = [e for e in every if e.state == "active" and any(
        s.type == "email" and s.mode == "auto" and s.state in ("pending", "due")
        for s in e.steps if s.n >= e.step)]
    if waiting and not sends:
        n = len(waiting)
        add("sequences", WARN, f"{detail}; {n} enrolment{'s' if n != 1 else ''} wait for an "
            "email that nothing will send: turn sending on or install the job "
            "(hermitcrm schedule install --send)")
    elif count["paused"]:
        add("sequences", WARN, f"{detail}: hermitcrm sequence status says why")
    else:
        add("sequences", OK, detail)
    if enrolments.any_open(root):
        replies_check(add, root, config, sched)


def replies_check(add, root: Path, config: dict, sched: dict, now=None) -> None:
    """Is the sending mailbox read for replies (`mailscan`)? While it is not, a
    reply stops a sequence only once it is logged by hand or the BCC import. With a
    mailboxes list: one line per mailbox (`sequence replies <id>`)."""
    settings = send.settings_from_config(config)
    state = send.SendState.load(root)
    if "mailboxes" not in config:
        _replies_row(add, "sequence replies", root, config, settings, state, sched)
        return
    when = now or datetime.now()
    for box in mailboxes.load(config, settings).boxes:
        _replies_row(add, f"sequence replies {box.id}", root, config,
                     mailboxes.settings_for(settings, box), state, sched,
                     login_paused=mailboxes.login_paused(state, box.id, when))


def _replies_row(add, name: str, root: Path, config: dict, settings: send.SendSettings,
                 state: send.SendState, sched: dict, login_paused: bool = False) -> None:
    from . import mailscan

    known = mailscan.cursor(root, settings)
    if not settings.imap_host:
        why = "send_imap_host is empty" if settings.mailbox == mailboxes.DEFAULT_ID else \
            "it has no IMAP server"
    elif mailscan.interval(config) <= 0:
        why = "the scan is switched off (send_reply_scan_minutes = 0)"
    elif settings.missing:
        why = f"sending is not set up ({settings.missing})"
    elif not sched.get("send_installed"):
        why = "the send job is not installed (hermitcrm schedule install --send)"
    elif state.paused and state.kind in (send.AUTH, send.REFUSED):
        why = "sending is paused because the login was refused"
    elif state.paused and state.kind == "state":
        why = f"the send state is damaged ({state.message})"
    elif login_paused:
        why = "this mailbox is paused because its login was refused"
    else:
        why = ""
    if why:
        add(name, WARN, f"replies are not read from the sending mailbox: {why}; "
            "a reply stops a sequence only once it is logged")
        return
    folder = str(known.get("folder") or "")
    if folder.upper() == "INBOX":
        add(name, WARN, "the mailbox has no All Mail folder, so only the inbox is "
            "read: replies moved out of the inbox before the scan are not seen")
        return
    scanned, tried = mailscan.last_scan(known), mailscan.last_try(known)
    minutes = mailscan.interval(config)
    if tried is not None and tried - (scanned or datetime.min) > timedelta(minutes=3 * minutes):
        last = f"{scanned:%Y-%m-%d %H:%M}" if scanned else "never"
        add(name, WARN, f"the mailbox was last read {last}; the tries since "
            f"failed (the last at {tried:%Y-%m-%d %H:%M}): see the send job's log")
        return
    if scanned is None:
        add(name, OK, "not read yet; the send job reads it every "
            f"{mailscan.interval(config)} minutes")
    else:
        add(name, OK, f"read {scanned:%Y-%m-%d %H:%M}"
            + (f" ({folder})" if folder else ""))


def tracking_check(add, root: Path, config: dict, *, env: dict, runner, platform: str) -> None:
    """Open tracking (spec 6.14) in one line: off, on with its relays, on but not
    understood (so off), or on without the relay's secret. Silent in a folder whose
    config.toml has no tracking_* key (it was never set up), like sending. While it
    is off nothing is looked up: no request, no keychain."""
    from . import tracking

    if not any(str(key).startswith("tracking_") for key in config):
        return
    level, text = tracking.status_line(config)
    t = tracking.from_config(config)
    for problem in t.problems:
        add("open tracking config", WARN, problem)
    if t.on and not tracking.secret(root, env=env, runner=runner, platform=platform):
        level, text = WARN, (f"{text}; but no relay secret is saved (Settings > Sending > "
                             "Open tracking), so no opens are read")
    add("open tracking", OK if level == "ok" else WARN, text)
    skew = send.SendState.load(root).tracking.get("skew", "") if t.on else ""
    if skew:
        add("open tracking clock", WARN, skew + " (seen at the last pull)")


def sending_checks(add, root: Path, config: dict, sched: dict, *, online: bool, env: dict,
                   runner, platform: str, send_smtp=None, send_imap=None, now=None) -> None:
    """The checks for sending email from the app (spec part 08); silent while it is
    off. A login that fails shows the server's own words."""
    settings = send.settings_from_config(config)
    if not settings.enabled:
        return
    listed = "mailboxes" in config
    if settings.missing:            # never with a list: each mailbox has its own address
        add("sending", FAIL, settings.missing)
        return
    for problem in settings.problems:
        add("sending config", WARN, problem)
    if listed:
        mailbox_checks(add, root, config, settings, online=online, env=env, runner=runner,
                       platform=platform, send_smtp=send_smtp, send_imap=send_imap, now=now)
    else:
        found = secrets.get("send_password", root,
                            {"send_keychain_service": settings.keychain_service},
                            account=settings.smtp_user, env=env, runner=runner,
                            platform=platform)
        add("send password", OK if found else FAIL,
            "found (not shown)" if found else
            f"no app password for {settings.smtp_user}; save it in Settings > Sending")
        if found and online:
            rows = send.login_check(root, config, smtp_factory=send_smtp,
                                    imap_factory=send_imap, password=found.replace(" ", ""))
            for name, status, detail in rows:
                add(name, {"ok": OK, "warn": WARN}.get(status, FAIL), detail)
        elif found:
            add("send login", OK, "not checked; add --online (no mail is sent)")
    add("send job", OK if sched.get("send_installed") else WARN,
        "the worker runs every few minutes" if sched.get("send_installed") else
        "nothing sends the queue; run hermitcrm schedule install --send "
        "(or Settings > Sending > Turn on scheduled sending)")
    try:
        state = send.SendState.load(root)
        queued = sendqueue.queued_items(root)
        when = now or datetime.now()
        late = [i for i in queued if i.send_at is not None
                and i.send_at <= when - timedelta(minutes=settings.overdue)]
        if settings.paused:
            add("send queue", WARN, f"paused (the Pause button), {len(queued)} queued")
        elif state.is_paused(when):
            add("send queue", WARN, f"paused ({state.kind}): {state.message}")
        elif late:
            add("send queue", WARN, f"{len(late)} of {len(queued)} queued are overdue; the Mac "
                "may have been asleep (the next tick plans them again, without a burst)")
        else:
            add("send queue", OK, f"{len(queued)} queued, nothing overdue")
    except Exception as exc:
        add("send queue", WARN, f"could not check: {exc}")
    minutes = mac_sleep_minutes(runner, platform)
    if minutes:
        add("mac sleep", WARN, f"the Mac sleeps after {minutes} min on power; scheduled email only "
            "goes out while it is awake. Energy settings, not changed by Hermit CRM")
    elif minutes == 0:
        add("mac sleep", OK, "the Mac does not sleep on power")


def mailbox_checks(add, root: Path, config: dict, settings: send.SendSettings, *,
                   online: bool, env: dict, runner, platform: str, send_smtp=None,
                   send_imap=None, now=None) -> None:
    """With a mailboxes list (sequences design 6.8): a problem in the list, then per
    mailbox its line (today's count and cap, the ramp week, paused or not), its app
    password and, with --online, its logins; then, with --online only, SPF, DKIM and
    DMARC of each sending domain (dig, through `runner`; Gmail's own is skipped)."""
    from .store import Store

    roster = mailboxes.load(config, settings)
    if roster.problems:
        add("mailboxes", FAIL, mailboxes.problem_line(roster)
            + (f" (and {len(roster.problems) - 1} more)" if len(roster.problems) > 1 else ""))
    when = now or datetime.now()
    health: dict = {}
    try:
        store = Store(root)
        store.load()
        health = {r["id"]: r for r in mailboxes.health(store, roster, settings,
                                                       send.SendState.load(root), when)}
    except Exception as exc:
        add("mailboxes", WARN, f"could not count what each mailbox sent: {exc}")
    for box in roster.boxes:
        row = health.get(box.id)
        if row is not None:
            add(f"mailbox {box.id}", WARN if row["paused"] else OK, mailboxes.health_line(row))
        bs = mailboxes.settings_for(settings, box)
        found = ""
        for name in (bs.secret, bs.fallback_secret):
            if name and not found:
                found = secrets.get(name, root, {"send_keychain_service": bs.keychain_service},
                                    account=bs.smtp_user, env=env, runner=runner,
                                    platform=platform)
        add(f"send password {box.id}", OK if found else FAIL,
            "found (not shown)" if found else
            f"no app password for {bs.smtp_user}; save it in Settings > Sending > Mailboxes")
        if found and online:
            rows = send.login_check(root, config, smtp_factory=send_smtp,
                                    imap_factory=send_imap, box_id=box.id, env=env,
                                    runner=runner, platform=platform)
            for name, status, detail in rows:
                add(f"{name} {box.id}", {"ok": OK, "warn": WARN}.get(status, FAIL), detail)
        elif found:
            add(f"send login {box.id}", OK, "not checked; add --online (no mail is sent)")
    if not online:
        return
    for domain in sorted({b.domain for b in (mailboxes.settings_for(settings, x)
                                             for x in roster.boxes)}):
        if not domain or dnscheck.skipped(domain):
            continue
        status, detail = dnscheck.summary(dnscheck.records(domain, runner))
        add(f"dns {domain}", OK if status == "ok" else WARN, detail)


def report(checks: list[Check]) -> tuple[str, int]:
    code = 1 if any(c.status == FAIL for c in checks) else 0
    return "\n".join(c.line() for c in checks), code
