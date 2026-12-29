#!/usr/bin/env python3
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

"""Hermit CRM: command-line entry point.

Thin wrapper around app/store.py (and, lazily, app/pipeline.py and
app/web.py) for scripting and for pasting output into an AI session. See
BRIEF.md section 6 for the exact output formats.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
import tomllib
from datetime import date, datetime, timedelta
from pathlib import Path

from hermitcrm import __version__, attachments as attachments_mod, clientfiles, layout, migrations, stages, task_types
from hermitcrm.datafolder import InitError, NotDataFolder, init_folder, resolve_data_dir
from hermitcrm.enrich import EnrichError, Enricher
from hermitcrm.gitops import GitOps
from hermitcrm.models import Channel, Direction, ValidationError
from hermitcrm.store import Store, load_config

COMPANY_FIELD_ORDER = [
    "name", "slug", "website", "linkedin", "country", "source", "stage",
    "stage_changed", "lost_reason", "requalify_on", "value_eur_month",
    "product_oneliner", "next_step", "next_step_due",
    "next_step_status", "next_step_type", "tags", "created", "updated",
]


def _writer(store: Store, root: Path, config: dict):
    """The same write path the web app uses: PIPELINE.md, commit, push."""
    from hermitcrm import pipeline

    gitops = GitOps(root, push_enabled=config["push_enabled"],
                    remote=config.get("remote", "origin"))

    def on_write(message: str) -> None:
        paths = store.take_touched()
        pipeline.write(store)
        gitops.commit(message, [*paths, "PIPELINE.md"])
        gitops.push_async()

    return on_write


def build_store(root: Path) -> Store:
    config = load_config(root)
    store = Store(root, silent_days=config["silent_days"], outcomes=config["outcomes"],
                  task_types=task_types.names(task_types.from_config(config.get("task_types"))),
                  stages=stages.from_config(config.get("stages")),
                  stage_rules=stages.rules_mode(config.get("stage_rules")),
                  call_outcomes=config.get("call_outcomes"),
                  call_types=config.get("call_types"))
    store.load()
    return store


LOOPBACK = ("127.0.0.1", "localhost", "::1")


def reachable_address(host: str) -> str:
    """The address to print for a bound host.

    Binding to 0.0.0.0 means "every interface", which is not something you can
    type into a phone. Printing this machine's LAN address instead is the whole
    point of the flag, so the URL on screen is one you can actually open.
    """
    if host not in ("0.0.0.0", "::"):
        return host
    import socket

    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("192.0.2.1", 9))  # TEST-NET-1: routed nowhere, sends nothing
        return probe.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        probe.close()


def cmd_serve(root: Path, port: int | None = None, host: str | None = None) -> None:
    from hermitcrm import accesslog, upgrade
    from hermitcrm.web import create_app
    import uvicorn

    config = load_config(root)
    if port:
        config["port"] = port
    if host:
        config["host"] = host
    host = str(config.get("host") or "127.0.0.1")
    config["start_update_check"] = True  # background thread, never blocks
    app = create_app(root, config)
    shown = reachable_address(host)
    print(f"Hermit CRM {__version__}: {root} on http://{shown}:{config['port']}")
    if host not in LOOPBACK:
        print("  Reachable from the network. Hermit CRM has no password: anyone who "
              "can\n  reach this port can read and write your CRM. Use it on a "
              "network you trust,\n  or put it on a private one (Tailscale, "
              "WireGuard) rather than a public Wi-Fi.", file=sys.stderr)
    server = uvicorn.Server(uvicorn.Config(app, host=host, port=int(config["port"]),
                                           log_config=accesslog.log_config()))
    restart = {"wanted": False}

    def stop_for_restart() -> bool:
        """Ask the server to finish what it is answering and stop; we re-execute below."""
        restart["wanted"] = True
        server.config.timeout_graceful_shutdown = upgrade.GRACE_SECONDS
        server.should_exit = True
        return True

    app.state.restart_server = stop_for_restart  # the one-click upgrade and restart use it
    server.run()
    if restart["wanted"]:
        # Same command line, same PID: launchd, systemd and a terminal all see one
        # unbroken process, now reading the files as they are on disk.
        print("Hermit CRM: restarting on the files now on disk.", flush=True)
        try:
            upgrade.exec_restart()
        except OSError as exc:
            print(f"Hermit CRM could not restart itself: {exc}", file=sys.stderr)
            sys.exit(1)  # a supervisor (launchd, systemd) starts it again


def cmd_init(target: Path, demo: bool = False) -> tuple[str, int]:
    try:
        path = init_folder(target, demo=demo, demo_sequences=demo)
    except InitError as exc:
        return (str(exc), 2)
    lines = [f"Created a Hermit CRM data folder in {path}" + (" with demo data." if demo else "."),
             f"Start the web app: hermitcrm --data {path} serve"]
    return ("\n".join(lines), 0)


def cmd_sample(store: Store, action: str) -> tuple[str, int]:
    from hermitcrm import sample

    if action == "add":
        try:
            done = sample.add(store)
        except sample.SampleError as exc:
            return (str(exc), 1)
        company = done.companies[0]
        lines = [f"Added the sample account {company.name} (companies/{company.slug})."]
        if sample.DASHBOARD in done.files:
            lines.append(f"With it: the dashboard {sample.DASHBOARD_TITLE}, pinned in the "
                         f"sidebar ({sample.DASHBOARD}).")
        if sample.ROUTINES in done.files:
            lines.append(f"With it: the routine {sample.ROUTINE_TITLE}, paused "
                         f"({sample.ROUTINES}). It only drafts; nothing is sent.")
        lines += done.kept
        lines.append("It is all made up; `hermitcrm sample remove` deletes it again.")
        return ("\n".join(lines), 0)
    done = sample.remove(store)
    if not done.what:
        return ("\n".join(["No sample account to remove.", *done.kept]), 0)
    return ("\n".join([f"Removed the sample: {sample.and_list(done.what)}. "
                       "It stays in the git history.", *done.kept]), 0)


# -------------------------------------------------------------------- setup


def _yes(answer: str, default: bool) -> bool:
    answer = (answer or "").strip().lower()
    if not answer:
        return default
    return answer[0] in ("y", "j", "o")


def cmd_setup(root: Path, ask=input, ask_secret=None, say=print, runner=subprocess.run,
              platform: str | None = None, open_mailbox=None, push=None,
              fetch=None) -> int:
    """The three setup questions (You, BCC, Backup) plus the optional calendar."""
    import getpass

    from hermitcrm import secrets
    from hermitcrm import setup as st

    ask_secret = ask_secret or getpass.getpass
    platform = platform or sys.platform
    root = Path(root)
    # Each answer is committed as it is saved, as the web app's Settings do; a
    # later push takes them along.
    gitops = GitOps(root, push_enabled=False)

    def saved() -> None:
        st.commit_config(root, gitops.commit)

    def prompt(text: str, default: str = "") -> str:
        suffix = f" [{default}]" if default else ""
        value = ask(f"{text}{suffix}: ").strip()
        return value or default

    try:
        config = load_config(root)
        say("\n1/4 You")
        for _ in range(3):
            name = prompt("Your name", str(config.get("owner_name") or ""))
            current = ", ".join(config.get("my_addresses") or []) or str(
                config.get("owner_email") or "")
            addresses = prompt("Addresses you send mail from (comma-separated)", current)
            result = st.save_you(root, name, addresses)
            saved()
            say(result.text())
            if result.ok:
                break
        config = load_config(root)

        say("\n2/4 BCC capture: mail you BCC or forward is logged automatically.")
        if _yes(ask("Set up BCC capture now? [y/N]: "), False):
            owner = str(config.get("owner_email") or "")
            address = prompt("BCC address", str(config.get("bcc_address") or "")
                             or st.suggest_bcc_address(owner))
            host = prompt("IMAP server", st.imap_host_for(address) or st.imap_host_for(owner))
            say("Create an app password (for Gmail: https://myaccount.google.com/apppasswords).")
            password = ask_secret("App password (input hidden, empty keeps the stored one): ")
            keychain = False
            store = secrets.os_store(platform, runner=runner) if password else None
            if store:
                keychain = _yes(ask(f"Store it in {secrets.STORE_LABELS[store]}? [Y/n]: "),
                                True)
            elif password and not platform.startswith("win"):
                say("No system keyring found (on Linux: install libsecret-tools and run "
                    "GNOME Keyring or KWallet); the password goes to .secrets.toml (mode 600).")
            result = st.save_bcc(root, address, host, password, use_keychain=keychain,
                                 runner=runner, platform=platform)
            saved()
            say(result.text())
            if result.ok and _yes(ask("Test the connection now (dry run)? [Y/n]: "), True):
                say(st.test_bcc(root, open_mailbox=open_mailbox).text())
        else:
            say("Skipped; rerun `hermitcrm setup` or open /setup in the web app.")

        say("\n3/4 Online copy (optional): push the data folder to a private git remote.\n"
            "Local backups start with `hermitcrm schedule install` or Settings > Backup.")
        url = ask("Git remote URL (empty to skip): ").strip()
        if url:
            warning = st.private_warning(url)
            if warning:
                say("WARNING: " + warning)
            result = st.save_backup(root, url, runner=runner, push=push)
            saved()
            say("; ".join(list(result.errors.values()) + result.messages))
        else:
            say("Skipped.")

        say("\n4/4 Your offer (optional): what you sell and to whom, for the drafts and "
            "the outreach bot.\nThe rest of the playbook is in Settings > Playbook.")
        offer = ask("What you sell, in one sentence (empty to skip): ").strip()
        if offer:
            from hermitcrm import playbook
            industries = ask("Industries you sell to (comma-separated, empty to skip): ")
            titles = ask("Job titles of the people who buy (comma-separated, "
                         "empty to skip): ")
            result = ask("One result a customer got (empty to skip): ")
            try:
                saved = playbook.save_basics(root, offer, industries, titles, result,
                                             commit=gitops.commit)
                say("Saved to MESSAGING.md: " + ", ".join(saved) + ".")
            except playbook.PlaybookError as exc:
                say(f"Not saved: {exc}. Fill it in under Settings > Playbook.")
        else:
            say("Skipped.")

        say("\nOptional: calendar import from a secret ICS address.")
        if _yes(ask("Add a calendar feed? [y/N]: "), False):
            ics = ask_secret("Secret ICS address (input hidden): ")
            say(st.save_calendar(root, ics, fetch=fetch).text())
    except (EOFError, KeyboardInterrupt):
        say("\nSetup stopped; rerun it any time with `hermitcrm setup`.")
        return 1

    state = st.setup_state(root, runner=runner, platform=platform)
    say("\nSetup: " + ", ".join(f"{k} {'done' if v else 'pending'}" for k, v in state.items()))
    return 0


def cmd_schedule(root: Path, action: str, at: str = "07:00", serve: bool = False,
                 home: Path | None = None, runner=subprocess.run,
                 platform: str | None = None, env: dict | None = None,
                 backup: bool = True, backup_every: int = 5, send: bool = False) -> int:
    from hermitcrm import schedule

    ctx = schedule.Context(data_dir=root, home=home or Path.home(),
                           platform=platform or schedule.sys.platform, runner=runner, env=env)
    try:
        if action == "install":
            lines = schedule.install(ctx, at=at, serve=serve, backup=backup,
                                     backup_every=backup_every, send=send)
        elif action == "remove":
            lines = schedule.remove(ctx, only_send=send)
        else:
            lines = schedule.status(ctx)["lines"]
    except schedule.ScheduleError as exc:
        print(exc, file=sys.stderr)
        return 2
    print("\n".join(lines))
    return 0


def cmd_backup(root: Path, args, home: Path | None = None) -> int:
    """run / status / list / restore; see hermitcrm/backup.py."""
    from hermitcrm import backup

    config = load_config(root)
    action = args.action or "run"
    if action == "guard":
        from hermitcrm import guard

        try:
            added = guard.write(root)
        except guard.GuardError as exc:
            print(exc, file=sys.stderr)
            return 2
        print(f"added {len(added)} rule(s) to {guard.SETTINGS}" if added
              else f"{guard.SETTINGS} already blocks all {len(guard.DENY)} commands "
                   f"and asks before {len(guard.ASK)}")
        return 0
    if action == "status":
        state = backup.status(root, config, home=home)
        print("\n".join(state["lines"]))
        if state["summary"]:
            print(f"{state['level']}: {state['summary']}")
        return 0 if state["level"] == "ok" else 1
    if action == "list":
        try:
            text, code = backup.list_versions(root, config, path=args.path, limit=args.limit,
                                              home=home)
        except backup.BackupError as exc:
            text, code = str(exc), 2
        print(text, file=sys.stderr if code == 2 else sys.stdout)
        return code
    if action == "restore":
        outcome, commit = backup.restore(root, args.ref, args.paths, config=config,
                                         apply=args.apply, home=home)
        print("\n".join(outcome.lines),
              file=sys.stderr if outcome.code == 2 else sys.stdout)
        if commit:
            try:
                migrations.ensure_current(root)  # an older version may be an older format
                store = build_store(root)
                gitops = GitOps(root, push_enabled=config["push_enabled"],
                                remote=config.get("remote", "origin"))
                print(cmd_rebuild(store, gitops))
                _reload_server(config)
                after = backup.run(root, config, home=home, push_remote=False)
                if after.code != 2:  # so the restore itself is in the backup at once
                    print("backed up the restored state")
            except migrations.FormatTooNew as exc:
                print(exc, file=sys.stderr)
        return outcome.code
    outcome = backup.run(root, config, home=home)
    if outcome.changed or outcome.warnings or outcome.code or not args.quiet:
        stamp = f"{datetime.now():%Y-%m-%d %H:%M}"
        for line in outcome.lines:
            print(f"{stamp} {line}", file=sys.stderr if outcome.code == 2 else sys.stdout)
        for line in outcome.warnings:
            print(f"{stamp} WARNING: {line}", file=sys.stderr)
    return outcome.code


# ---------------------------------------------------------------------- mcp


def cmd_mcp(root: Path, store: Store, stdin=None, stdout=None) -> int:
    """Speak MCP on stdin/stdout until the client hangs up.

    Nothing may be printed to stdout but protocol messages, so this returns
    rather than prints, and anything worth saying goes to stderr.
    """
    from hermitcrm import mcp

    return mcp.serve(root, store, stdin=stdin, stdout=stdout)


# -------------------------------------------------------------------- brief


def cmd_brief(root: Path, store: Store, days: int = 7) -> str:
    """Briefs for the meetings the last calendar import found."""
    from hermitcrm import bcc, brief

    inbox = bcc.Inbox(root)
    return brief.render(brief.briefs(store, inbox, days=days), store.today(), days)


# ---------------------------------------------------------------- followups


def cmd_followups(store: Store, config: dict, reply_after: int | None = None,
                  nudge_after: int | None = None) -> str:
    """The follow-up radar as text; the same rows the home page shows."""
    from hermitcrm import followups

    rows = followups.radar(
        store,
        reply_after=(config["followup_reply_days"] if reply_after is None else reply_after),
        nudge_after=(config["followup_nudge_days"] if nudge_after is None else nudge_after),
    )
    return followups.render(rows)


def cmd_keep_in_touch(store: Store, config: dict, after: int | None = None) -> str:
    """People outside an open deal you have not spoken to in a while; the
    same rows as Keep in touch on the home page, all of them."""
    from hermitcrm import followups

    after = int(config["keep_in_touch_days"]) if after is None else after
    return followups.render_keep_in_touch(followups.keep_in_touch(store, after=after), after)


# ------------------------------------------------------------------- digest


def cmd_digest(store: Store, days: int, now: datetime | None = None) -> str:
    now = now or store.now()
    cutoff = now - timedelta(days=days)

    pairs = []
    for company in store.companies.values():
        for it in company.interactions:
            if it.date and it.date >= cutoff:
                pairs.append((company, it))
    pairs.sort(key=lambda pair: pair[1].date)

    counts = {"email": {"out": 0, "in": 0},
              "linkedin": {"out": 0, "in": 0},
              "call": {"out": 0, "in": 0},
              "whatsapp": {"out": 0, "in": 0},
              "meeting": {"out": 0, "in": 0}}
    companies_touched: set[str] = set()
    blocks = []

    for company, it in pairs:
        header = (
            f"{it.date:%Y-%m-%d %H:%M} | {it.label} | "
            f"{company.slug} / {it.contact_label} | {it.subject or '-'} | "
            f"outcome: {it.outcome or '-'}{_call_part(it)}"
        )
        preview = " ".join(it.body.split())[:150]
        blocks.append(f"{header}\n{preview}")
        if it.channel in counts and it.direction in ("out", "in"):
            counts[it.channel][it.direction] += 1
        if it.is_touch:  # a note is listed, but it is not contact made
            companies_touched.add(company.slug)

    notes = sum(1 for _, it in pairs if it.is_note)
    n = len(pairs) - notes
    if n == 0:
        summary = "Summary: 0 interactions | companies touched: 0"
    else:
        chan_parts = []
        for ch in ("email", "linkedin", "call", "whatsapp", "meeting"):
            o, i = counts[ch]["out"], counts[ch]["in"]
            if o or i:
                chan_parts.append(f"{ch}: {o} out / {i} in")
        summary = f"Summary: {n} interactions"
        if chan_parts:
            summary += " | " + " | ".join(chan_parts)
        summary += f" | companies touched: {len(companies_touched)}"
    if notes:
        summary += f" | notes: {notes}"

    if blocks:
        return "\n\n".join(blocks) + "\n\n" + summary
    return summary


# ---------------------------------------------------------------------- show


def _company_field_text(company, key: str) -> str:
    if key == "tags":
        return ", ".join(company.tags)
    value = getattr(company, key)
    if value is None:
        return ""
    if key in ("stage_changed", "next_step_due", "requalify_on"):
        return f"{value:%Y-%m-%d}"
    if key in ("created", "updated"):
        return f"{value:%Y-%m-%dT%H:%M}"
    return str(value)


def _call_part(it) -> str:
    """` | call: no answer · prospecting` for an outbound call that has them, else ""."""
    shown = " · ".join(v for v in (it.call_outcome, it.call_type) if v)
    return f" | call: {shown}" if shown else ""


def _interaction_header(it, contact_label: str) -> str:
    return (
        f"{it.date:%Y-%m-%d %H:%M} | {it.label} | "
        f"{contact_label} | {it.subject or '-'} | {it.outcome or '-'}{_call_part(it)}"
    )


def cmd_show(store: Store, slug: str, bodies: int = 3, all_bodies: bool = False) -> str:
    company = store.get(slug)
    if company is None:
        return f"unknown company: {slug}"

    lines: list[str] = []
    for key in COMPANY_FIELD_ORDER:
        text = _company_field_text(company, key)
        if key == "next_step_type" and not text:
            continue  # as in the file: only there once a type is set
        lines.append(f"{key}: {text}" if text else f"{key}:")

    lines.append("")
    if company.notes.strip():   # a legacy body: empty after format 19, but a hand-edit shows
        lines.append(company.notes.rstrip("\n"))
    lines.append("")

    lines.append("Contacts:")
    for contact in sorted(company.contacts.values(), key=lambda c: c.name.lower()):
        lines.append(
            f"{contact.slug} | {contact.title or '-'} | {contact.email or '-'} | "
            f"{contact.role or '-'}"
        )

    lines.append("")
    lines.append("Interactions:")
    interactions = sorted(
        company.interactions, key=lambda i: (i.date or datetime.min), reverse=True
    )
    for it in interactions:
        lines.append(_interaction_header(it, it.contact_label))

    base = clientfiles.root(load_config(store.root))
    if base is not None:
        found = clientfiles.find_folder(base, company)
        lines.append("")
        lines.append(f"folder: {found}" if found is not None
                     else f"folder: (none yet) {clientfiles.expected_folder(base, company)}")

    n_bodies = len(interactions) if all_bodies else min(bodies, len(interactions))
    if n_bodies > 0:
        for it in interactions[:n_bodies]:
            lines.append("")
            lines.append(f"--- {_interaction_header(it, it.contact_label)}")
            lines.append(it.body.rstrip("\n"))

    return "\n".join(lines)


# ------------------------------------------------------------------ rebuild


def cmd_rebuild(store: Store, gitops: GitOps) -> str:
    from hermitcrm import pipeline

    store.load()
    changed = pipeline.write(store)
    if changed:
        gitops.commit("pipeline: rebuild", ["PIPELINE.md"])
    n = len(store.companies)
    problems = len(store.problems)
    status = "rebuilt and committed" if changed else "already up to date"
    return f"PIPELINE.md {status} ({n} companies, {problems} problems)"


# -------------------------------------------------------------------- check


def cmd_check(store: Store) -> tuple[str, int]:
    from hermitcrm import adjust

    store.load()
    # The files an agent may write (fields.toml, layout.toml, dashboards/,
    # routines.toml, theme.css, messages.toml and config.toml's keys): one
    # "<file>: <where>: <what>" line each.
    extension = adjust.all_problems(store.root)
    # Since format 7 a contact has no notes body, and since format 19 neither has
    # a company: what you know is a note interaction. A body written by hand is
    # said, not lost.
    stray = [f"companies/{c.slug}/contacts/{cs}.md: has a notes body; the app no longer "
             f"shows it (log it as a note on the contact instead)"
             for c in store.companies.values() for cs, ct in c.contacts.items()
             if ct.notes.strip()]
    stray += [f"companies/{c.slug}/company.md: has a notes body; the app no longer "
              f"shows it (log it as a note on the company instead)"
              for c in store.companies.values() if c.notes.strip()]
    # A company in a stage config.toml does not list loads fine; it is said, not failed.
    off_board = store.stage_warnings()
    stray += off_board
    # A recorded move today's stage rules forbid: said, never rewritten.
    rule_warns = store.stage_rule_warnings()
    stray += rule_warns
    # MESSAGING.md's front matter (the outreach bot's playbook). A file from
    # before it is a hint; a front matter that is wrong is a problem.
    from hermitcrm import playbook
    pb_problems, pb_hints = playbook.check_lines(store.root)
    stray += pb_hints
    extension += pb_problems
    # frameworks.toml (the outreach frameworks library): a key it does not know
    # is a hint; a wrong value is a problem (adjust.VALIDATORS reports it).
    from hermitcrm import frameworks
    fw_hints = frameworks.hints(store.root)
    stray += fw_hints
    # The outreach bot's items (outreach/<id>.md): one that cannot be read is
    # left out of every list, so it is said here.
    from hermitcrm import outreach
    extension += outreach.problems(store.root)
    # Sequences: sequences.toml (the definitions) must parse; a sequence with a
    # problem cannot be used for a new enrolment.
    from hermitcrm import sequences
    extension += sequences.validate(store.root)
    # ... and an enrolment file (sequences/<id>.md) that cannot be read.
    from hermitcrm import enrolments
    extension += enrolments.problems(store.root)
    # ... and an outreach item whose sequence is gone or over, or an open
    # enrolment that names an item that does not exist.
    from hermitcrm import seqrun
    extension += seqrun.problems(store.root)
    # Files kept with notes: a reference to a file that is gone is an error, the
    # rest (an unused file, a changed one, one over the limit) is said.
    file_errors, file_warnings = attachments_mod.audit(store)
    extension += file_errors
    stray += file_warnings
    if not store.problems and not extension:
        n_companies = len(store.companies)
        n_contacts = sum(len(c.contacts) for c in store.companies.values())
        n_interactions = sum(len(c.interactions) for c in store.companies.values())
        return (
            "\n".join(stray + [
                f"OK: {n_companies} companies, {n_contacts} contacts, "
                f"{n_interactions} interactions, no problems"]),
            0,
        )
    lines = [f"{p.path}: {p.message}" for p in store.problems] + extension + off_board \
        + rule_warns + pb_hints + fw_hints + file_warnings
    return ("\n".join(lines), 1)


# ------------------------------------------------------------------ attachments


def cmd_attach(store: Store, slug: str, files: list[str], contact: str = "", to: str = "",
               note: str = "") -> tuple[str, int]:
    """Keep files from disk on an existing interaction (`to`) or on a new note.
    The person types the paths, which is why this command may read them."""
    company = store.get(slug, refresh=True)
    if company is None:
        return f"unknown company: {slug}", 1
    if not files:
        return "no files given (hermitcrm attach <company> <file>...)", 1
    limit = store.attachment_limit()
    incoming = []
    for raw in files:
        path = Path(raw).expanduser()
        if not path.is_file():
            return f"{raw} is not a file", 1
        if path.stat().st_size > limit:
            return (f"{path.name} is larger than {limit >> 20} MB "
                    "(attachment_max_mb in config.toml)"), 1
        incoming.append(attachments_mod.Incoming(path.name, path.read_bytes()))
    try:
        if to:
            if not any(i.id == to for i in company.interactions):
                return f"unknown interaction {to!r} for {slug}", 1
            saved = store.update_interaction(slug, to, add_files=incoming)
        else:
            names = ", ".join(attachments_mod.safe_name(f.name) for f in incoming)
            saved = store.create_interaction(
                slug, "note", "", contact=contact, body=note,
                subject="" if note.strip() else ("Files: " + names)[:120],
                attachments=incoming)
    except ValidationError as exc:
        return "; ".join(exc.errors.values()), 1
    kept = {attachments_mod.stored_name(f.data, f.name) for f in incoming}
    lines = [f"Kept {len(kept)} file{'s' if len(kept) != 1 else ''} on {slug} ({saved.id}):"]
    lines += [f"  {a.file}  {attachments_mod.human_size(a.size)}"
              for a in saved.attachments if a.file in kept]
    return "\n".join(lines), 0


def cmd_attachments(store: Store, slug: str = "") -> tuple[str, int]:
    """Every stored file, one line: company | stored name | size | the note it came with."""
    if slug and store.get(slug) is None:
        return f"unknown company: {slug}", 1
    lines = []
    for company in sorted(store.companies.values(), key=lambda c: c.slug):
        if slug and company.slug != slug:
            continue
        for att, it in attachments_mod.files_of(company.interactions):
            lines.append(f"{company.slug} | {att.file} | "
                         f"{attachments_mod.human_size(att.size)} | {it.id}")
    return ("\n".join(lines) or
            "No attachments yet. Add one with: hermitcrm attach <company> <file>"), 0


# ------------------------------------------------------------ client folders


def cmd_folders(store: Store, config: dict, create: bool = False,
                stage_names: list[str] | None = None, every: bool = False) -> tuple[str, int]:
    """Each company's client folder: found or missing, and where. A dry run unless
    `create`, which makes the missing ones. By default only companies in a won
    stage (your customers); `stage_names` picks stages, `every` takes them all."""
    base = clientfiles.root(config)
    if base is None:
        return ("Client folders are off. Set client_files_root in config.toml (or "
                "Settings > Your CRM > Client folders) to a folder on this computer."), 1
    problem = clientfiles.root_problem(base, store.root)
    if problem:
        return problem, 1
    if not base.is_dir():
        return (f"{base} does not exist. Make it first (mkdir -p \"{base}\"), then run "
                "this again."), 1
    if every:
        wanted, scope = None, "every company"
    else:
        wanted = []
        for name in stage_names or []:
            known = store.stages.resolve(name)
            if known not in store.stages:
                return f"unknown stage: {name} (hermitcrm stages lists them)", 1
            wanted.append(known)
        if not wanted:
            wanted = store.stages.with_role("won")
        scope = "stage " + ", ".join(wanted) if wanted else "no won stage"
    lines, made, missing = [], 0, 0
    for company in sorted(store.companies.values(), key=lambda c: c.name.lower()):
        if wanted is not None and company.stage not in wanted:
            continue
        found = clientfiles.find_folder(base, company)
        if found is not None:
            lines.append(f"found    {company.slug} | {found}")
            continue
        target = clientfiles.expected_folder(base, company)
        if create:
            try:
                clientfiles.create(base, company)
            except (OSError, ValueError) as exc:
                lines.append(f"failed   {company.slug} | {target}: {exc}")
                continue
            made += 1
            lines.append(f"created  {company.slug} | {target}")
        else:
            missing += 1
            lines.append(f"missing  {company.slug} | {target}")
    if not lines:
        return f"No companies in {scope}.", 0
    if create:
        lines.append(f"\n{made} folder(s) created in {base} ({scope}).")
    elif missing:
        lines.append(f"\n{missing} missing ({scope}). Nothing was made: add --create "
                     "to make them.")
    else:
        lines.append(f"\nEvery folder is there ({scope}).")
    return "\n".join(lines), 0


# --------------------------------------------------------------------- undo


def cmd_undo(store: Store, sha: str) -> tuple[str, int]:
    """`git revert` of one commit, as a new commit (the hub's Undo button)."""
    from hermitcrm import history

    try:
        new, subject = history.undo(store, sha)
    except history.UndoError as exc:
        return (str(exc), 1)
    return (f"Undone in a new commit {new}: {subject}\n"
            f"To bring the change back: hermitcrm undo {new}", 0)


# ------------------------------------------------------------------- import


def parse_map_args(pairs: list[str] | None) -> dict[str, str]:
    """["Header=field", ...] -> {"Header": "field"}; the last "=" splits."""
    mapping = {}
    for pair in pairs or []:
        header, sep, target = pair.rpartition("=")
        if not sep or not header.strip():
            raise ValueError(f"--map expects \"Header=field\", got {pair!r}")
        mapping[header.strip()] = target.strip()
    return mapping


# ---------------------------------------------------------------------- add

# The optional `hermitcrm add` flags, as one set: each subcommand defines only
# its own, so filtering argparse's namespace by this leaves out what was not
# asked for (every one of them defaults to None).
NAMED_FIELDS = {
    "website", "linkedin", "country", "source", "stage", "lost_reason",
    "requalify_on", "value_eur_month", "product_oneliner", "next_step",
    "next_step_due", "next_step_type", "tags", "notes",
    "title", "email", "phone", "role",
    "contact", "subject", "date", "outcome", "call_outcome", "call_type",
}


def create_fields(method) -> set[str]:
    """The field names one of the store's create_* methods accepts.

    Read from the signature rather than listed here, so `--set` keeps working
    when the store gains a field and the CLI is not touched.
    """
    import inspect

    return {name for name in inspect.signature(method).parameters
            if name not in ("self", "company_slug")}


def _custom_defs(root: Path) -> list:
    """The folder's own field definitions; none when the file is unreadable."""
    from hermitcrm import fields as custom_fields
    try:
        return custom_fields.load(root)
    except custom_fields.FieldError:
        return []


def parse_set_args(pairs: list[str], allowed: set[str], defs: list | None = None) -> dict:
    """`--set field=value` pairs, checked against the fields the store takes.

    A key the store does not have may still be one the folder defined itself;
    those are coerced by their own definition and handed over as `custom`.
    """
    allowed = set(allowed) - {"custom"}  # transport, not something to type
    by_key = {d.key: d for d in (defs or [])}
    values: dict[str, str] = {}
    custom: dict = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        key = key.strip().replace("-", "_")
        if not sep or not key:
            raise ValueError(f"--set wants field=value, got {pair!r}")
        if key in by_key:
            try:
                custom[key] = by_key[key].coerce(value)
            except ValueError as exc:
                raise ValueError(str(exc)) from None
        elif key in allowed:
            values[key] = value
        else:
            known = sorted(set(allowed) | set(by_key))
            raise ValueError(f"unknown field {key!r}; fields: " + ", ".join(known))
    if custom:
        values["custom"] = custom
    return values


def read_body(text: str, stdin=None) -> str:
    """`--body -` reads the body from stdin, for text with newlines in it."""
    if text == "-":
        return (stdin or sys.stdin).read()
    return text


def cmd_tasks(store: Store, args, head=lambda: "") -> tuple[str, int]:
    """`hermitcrm tasks list|add|done`: the to-do list, as the MCP task tools give it.

    The rows and their ids come from the same helpers as `list_tasks`, so an id
    printed here works in `complete_task` and the other way round. A company's
    next step is a task too (its id ends in `/next/...`), as on the Tasks page.
    """
    from hermitcrm.mcp import ToolError
    from hermitcrm.mcp_records import find_task, picks, task_id, task_line, task_row

    def committed(what: str, before: str) -> str:
        sha = head()
        if sha and sha != before:
            return f"{what} Committed as {sha[:7]}. Undo: hermitcrm undo {sha[:7]}"
        return what

    action = args.action or "list"
    today = store.today()
    if action == "list":
        when = getattr(args, "when", "") or "open"
        slug = getattr(args, "company", "") or ""
        companies = list(store.companies.values())
        if slug:
            company = store.get(slug)
            if company is None:
                return f"unknown company: {slug}", 2
            companies = [company]
        keep = picks(when, today)
        rows = [task_row(c, t, today) for c in companies for t in c.todos()
                if keep(t.due, t.done)]
        if when == "done":
            rows.sort(key=lambda r: (r["done_on"], r["company_name"].lower()), reverse=True)
        else:
            rows.sort(key=lambda r: (r["due"] == "", r["due"], r["company_name"].lower()))
        if not rows:
            return f"No {when} tasks" + (f" for {slug}." if slug else "."), 0
        return "\n".join(task_line(r) for r in rows), 0

    if action == "add":
        company = store.get(args.company)
        if company is None:
            return f"unknown company: {args.company}", 2
        contact = args.contact or ""
        if contact and contact not in company.contacts:
            return (f"unknown contact {contact!r} at {args.company} (contacts: "
                    f"{', '.join(sorted(company.contacts)) or 'none'})"), 2
        before = head()
        try:
            task = store.add_task(args.company, args.text, due=args.due or None,
                                  contact=contact, type=args.type or "")
        except ValidationError as exc:
            return f"could not add: {exc}", 2
        owner = store.get(args.company)
        todo = next(t for t in reversed(owner.todos())
                    if t.index is not None and t.text == task.text
                    and (t.contact.slug if t.contact else "") == contact)
        due = f", due {task.due}" if task.due else ""
        where = args.company + (f"/{contact}" if contact else "")
        return committed(f"Added {task.text!r} to {where}{due} as {task_id(owner, todo)}.",
                         before), 0

    # done
    try:
        company, todo = find_task(store, args.id)
    except ToolError as exc:
        return str(exc).replace("call list_tasks", "run hermitcrm tasks list"), 2
    if todo.done:
        return "That task is already done. Nothing changed.", 0
    before = head()
    if todo.index is None:
        store.update_company(company.slug, next_step_status="done")
    else:
        store.set_task_done(company.slug, todo.index, True,
                            contact=todo.contact.slug if todo.contact else "",
                            text=todo.text)
    return committed(f"Done: {todo.text!r} ({company.slug}).", before), 0


def cmd_add(store: Store, args, stdin=None) -> tuple[str, int]:
    """Create one company, contact or interaction: the write the web app does.

    Every value arrives as a string and the store coerces and validates it,
    exactly as it does for a submitted form, so the CLI stays a thin binding
    and the two front doors cannot drift apart.
    """
    from hermitcrm.models import ValidationError, split_name

    def defs(scope: str) -> list:
        return [d for d in _custom_defs(store.root) if d.applies_to == scope]

    named = {k: v for k, v in vars(args).items() if k in NAMED_FIELDS and v is not None}
    try:
        if args.what == "company":
            fields = create_fields(store.create_company)
            values = {**named, **parse_set_args(args.set, fields, defs("company")),
                      "name": args.name}
            company = store.create_company(**values)
            return (f"company {company.slug} created: "
                    f"companies/{company.slug}/company.md", 0)

        if args.what == "contact":
            fields = create_fields(store.create_contact)
            first, last = split_name(args.name)
            values = {"first_name": first, "last_name": last, **named,
                      **parse_set_args(args.set, fields, defs("contact"))}
            contact = store.create_contact(args.company, **values)
            return (f"contact {contact.slug} created: "
                    f"companies/{args.company}/contacts/{contact.slug}.md", 0)

        fields = create_fields(store.create_interaction)
        values = {**named, **parse_set_args(args.set, fields, defs("interaction")),
                  "channel": args.channel, "direction": args.direction,
                  "body": read_body(args.body, stdin)}
        it = store.create_interaction(args.company, **values)
        return (f"interaction {it.id} created: "
                f"companies/{args.company}/interactions/{it.id}.md", 0)
    except ValidationError as exc:
        return ("could not create: " +
                "; ".join(f"{k}: {v}" for k, v in exc.errors.items()), 2)
    except ValueError as exc:  # a bad --set pair
        return (str(exc), 2)


def _arrow() -> str:
    """The arrow of a before -> after line, unless the terminal cannot print it."""
    try:
        "\u2192".encode(sys.stdout.encoding or "ascii")
        return "\u2192"
    except (UnicodeEncodeError, LookupError):
        return "->"


def cmd_set(store: Store, args) -> tuple[str, int]:
    """`hermitcrm set`: bulk changes with a dry run (hermitcrm/bulk.py).

    Exit 0 for a dry run or a finished change (and for "nothing matches"), 2 for a
    request that was refused before anything was written, 1 for a write that was
    tried and rolled back.
    """
    from hermitcrm import bulk

    try:
        ops = bulk.Ops(set=bulk.parse_pairs(args.set), unset=list(args.unset),
                       add_tags=list(args.add_tag), remove_tags=list(args.remove_tag),
                       stage=args.stage, force=bool(getattr(args, "force", False)),
                       keep_drafts=bool(getattr(args, "keep_drafts", False)))
        plan = bulk.plan(store, args.scope, args.where, ops, everything=args.all)
        if plan.matched == 0:
            return (f"No {plan.nouns} match {plan.describe_where()}. Nothing to change.", 0)
        if plan.changed == 0:
            which = "it already looks" if plan.matched == 1 else "every one already looks"
            return (f"{plan.count(plan.matched).capitalize()} "
                    f"{'matches' if plan.matched == 1 else 'match'} {plan.describe_where()}, "
                    f"and {which} like this. Nothing to change.", 0)
        if not args.apply:
            return (plan.render(arrow=_arrow()), 0)
        sha = bulk.apply(store, plan, message=args.message)
        return (plan.result(sha) + "".join(f"\nWarning: {w}" for w in plan.warnings), 0)
    except bulk.BulkError as exc:
        text = str(exc)
        if "is not allowed (" in text and "stage:" in text:
            text = text.replace(
                "\nFix the command", "\nTo move them anyway, add --force (the commit will "
                "say the stage rules were overridden).\nFix the command", 1)
        return (text, exc.code)


def cmd_stages(store: Store, root: Path, config: dict, args) -> tuple[str, int]:
    """`hermitcrm stages`: list the deal stages, or change them (stage_ops.py).

    A dry run unless --apply. Exit 0 for a listing, a dry run or a finished
    change, 2 for a request that was refused before anything was written."""
    from hermitcrm import stage_ops
    from hermitcrm.models import ValidationError

    action = args.stages_action
    if action in (None, "list"):
        return (stage_ops.listing(store), 0)
    if action == "rules":
        mode = getattr(args, "mode", None)
        try:
            if mode is None:
                return (stage_ops.rules_listing(store), 0)
            if mode == store.stage_rules:
                return (f"Nothing to change: stage rules are already {mode}.", 0)
            if not args.apply:
                return (f"Stage rules would change from {store.stage_rules} to {mode}.\n"
                        "Dry run; add --apply to write (one commit, undoable).", 0)
            store.on_write = _writer(store, root, config)
            stage_ops.set_rules(store, root, mode)
            sha = GitOps(root, push_enabled=False).last_commit_sha() or ""
            return (f"Stage rules are now {mode}.\nUndo: hermitcrm undo "
                    f"{sha[:7] if sha else '<commit>'}", 0)
        except stage_ops.StageOpError as exc:
            return (str(exc), 2)
    given = lambda key, default=None: getattr(args, key, default)   # noqa: E731
    valued = {"yes": True, "no": False}.get(given("valued"))
    if given("valued_flag"):
        valued = True
    try:
        change = stage_ops.plan(
            store, action, name=args.name, new_name=given("new", ""),
            role=given("role") or "", valued=valued, after=given("after") or "",
            first=bool(given("first")), move_to=given("move_to") or "",
            reason=given("reason") or "",
            to=([t for t in given("to").split(",") if t.strip()]
                if given("to") is not None else None),
            any_stage=bool(given("any_stage")))
        if not change.changes_anything:
            return ("Nothing to change: the stages are already like this.", 0)
        why, ask = stage_ops.blockers(store, change)
        if ask:
            n = ask["count"]
            hint = (f"{n} {'company is' if n == 1 else 'companies are'} still in "
                    f"{', '.join(ask['names'])}. Say where they go with --move-to STAGE "
                    f"(one of: {', '.join(ask['targets'])})")
            hint += (" and --reason TEXT (a lost stage needs one)." if ask["needs_reason"]
                     else ".")
            return ((why + " " if ask["move_to"] else "") + hint, 2)
        if why:
            return (why, 2)
        text = stage_ops.render(store, change, root)
        if not args.apply:
            return (text + "\nDry run; add --apply to write (one commit, undoable).", 0)
        store.on_write = _writer(store, root, config)
        parts = stage_ops.apply(store, root, change,
                                lambda: store.set_stages(change.after), label="ai: adjust",
                                deactivate=lambda: store.set_stages(change.before))
        sha = GitOps(root, push_enabled=False).last_commit_sha() or ""
        undo = f"Undo: hermitcrm undo {sha[:7]}" if sha else "Undo: hermitcrm undo <commit>"
        return (text + "\nDone" + ("; " + "; ".join(parts) if parts else "")
                + f".\n{undo}", 0)
    except stage_ops.StageOpError as exc:
        return (str(exc), 2)
    except ValidationError as exc:
        return ("; ".join(f"{k}: {v}" for k, v in exc.errors.items()), 2)


def cmd_import(store: Store, path: Path, apply: bool = False, mode: str | None = None,
               mapping: dict | None = None) -> str:
    from hermitcrm.importer import apply_import, decode_upload, plan_import

    plan = plan_import(store, decode_upload(path.read_bytes()), mode=mode,
                       mapping=mapping, defs=_custom_defs(store.root))
    lines = [f"Mode: {plan.mode} | columns: " +
             ", ".join(f"{h} -> {t}" for h, t in plan.mapping.items()),
             plan.summary]
    for r in plan.rows:
        detail = r.reason if r.action != "create" else ", ".join(
            f"{k}={v}" for k, v in r.fields.items())
        contact = ""
        if r.contact:
            contact = f" | contact {r.contact['first_name']} {r.contact['last_name']}".rstrip() + \
                f" ({r.contact_action})"
            if r.contact_fields:
                contact += " fills " + ", ".join(sorted(r.contact_fields))
        lines.append(f"{r.row}: {r.name or '(empty)'} | {r.action} | {detail}{contact}")
        lines += [f"    warning: {w}" for w in r.warnings]
    if apply:
        counts = apply_import(store, plan)
        line = (f"Imported: {counts['created']} created, {counts['updated']} updated, "
                f"{counts['contacts']} contacts")
        if "contacts_updated" in counts:
            line += f", {counts['contacts_updated']} contacts updated"
        lines.append(f"{line}, {counts['skipped']} skipped, {counts['failed']} failed")
    else:
        lines.append("Dry run; add --apply to write.")
    return "\n".join(lines)


# ------------------------------------------------------------------- export


def cmd_export(root: Path, fmt: str = "csv", profile: str = "generic",
               excel: bool = False, output: str | None = None,
               stdout=None) -> tuple[str, int]:
    """Write the export zip (or JSON) outside the data folder. Reads only.

    No migration runs first: an export of a folder in an older format reads it
    as it is, and writes nothing into it.
    """
    from hermitcrm import export

    if migrations.current_format(root) > migrations.LATEST:
        return ("This data folder was written by a newer Hermit CRM; update it "
                "(uv tool install hermitcrm@latest) and export again.", 2)
    if fmt == "json" and (profile != "generic" or excel):
        return ("--profile and --excel are for the CSV zip; JSON is always generic.", 2)
    store = build_store(root)
    defs = _custom_defs(root)
    if output == "-":
        out = stdout or sys.stdout.buffer
        if fmt == "json":
            out.write(export.json_text(store, defs).encode("utf-8"))
        else:
            for chunk in export.zip_chunks(store, defs, profile, excel):
                out.write(chunk)
        out.flush()
        return ("", 0)
    path = Path(output).expanduser() if output else Path.cwd() / export.default_name(store, fmt)
    if path.is_dir():
        path = path / export.default_name(store, fmt)
    path = path.resolve()
    if path == root.resolve() or root.resolve() in path.parents:
        return (f"Not writing {path} inside the data folder, where it would end up "
                "in git. Pass --output with a place outside it, such as ~/Downloads.", 2)
    if fmt == "json":
        path.write_text(export.json_text(store, defs), encoding="utf-8")
    else:
        with path.open("wb") as fh:
            for chunk in export.zip_chunks(store, defs, profile, excel):
                fh.write(chunk)
    people = sum(len(c.contacts) for c in store.companies.values())
    return (f"Exported {len(store.companies)} companies and {people} contacts "
            f"to {path}", 0)


# ------------------------------------------------------------------- enrich


def cmd_enrich(store: Store, enricher: Enricher, slug: str, contact: str = "",
               apply: bool = False) -> tuple[str, int]:
    company = store.get(slug)
    if company is None:
        return (f"unknown company {slug!r}", 1)
    target = None
    if contact:
        target = company.contacts.get(contact)
        if target is None:
            return (f"unknown contact {contact!r} for {slug!r}", 1)
    try:
        defs = _custom_defs(store.root)
        proposal = (enricher.propose_contact(company, target,
                                             [d for d in defs if d.applies_to == "contact"])
                    if target else
                    enricher.propose_company(company,
                                             [d for d in defs if d.applies_to == "company"]))
    except EnrichError as exc:
        return (str(exc), 1)
    if not proposal.missing:
        return ("nothing to enrich: every field is set", 0)
    lines = [f"{k}: {v}" for k, v in proposal.fields.items()]
    unfound = [k for k in proposal.missing if k not in proposal.fields]
    if unfound:
        lines.append("not found: " + ", ".join(unfound))
    if proposal.notes:
        lines.append(f"notes: {proposal.notes}")
    for s in proposal.sources:
        lines.append(f"source: {s}")
    if apply and proposal.fields:
        if target:
            store.update_contact(slug, contact,
                                 message=f"ai: contact {slug}/{contact} enriched",
                                 **proposal.fields)
        else:
            store.update_company(slug, message=f"ai: company {slug} enriched",
                                 **proposal.fields)
        lines.append("applied: " + ", ".join(proposal.fields))
    elif proposal.fields:
        lines.append("Dry run; add --apply to write.")
    return ("\n".join(lines), 0)


def cmd_fetch(store: Store, slug: str, url: str = "", apply: bool = False,
              fetcher=None) -> tuple[str, int]:
    """Free enrichment from the website or LinkedIn page (no AI)."""
    from hermitcrm import scrape

    company = store.get(slug)
    if company is None:
        return (f"unknown company {slug!r}", 1)
    url = url or company.website or company.linkedin
    if not url:
        return ("no URL: pass --url or set website/linkedin first", 1)
    try:
        proposal = scrape.propose_from_url(company, url, fetcher=fetcher or scrape.fetch)
    except scrape.ScrapeError as exc:
        return (str(exc), 1)
    if not proposal.missing:
        return ("nothing to enrich: every field is set", 0)
    lines = [f"{k}: {v}" for k, v in proposal.fields.items()]
    unfound = [k for k in proposal.missing if k not in proposal.fields]
    if unfound:
        lines.append("not found: " + ", ".join(unfound))
    if proposal.notes:
        lines.append(f"notes: {proposal.notes}")
    if apply and proposal.fields:
        store.update_company(slug, message=f"company: {slug} fetched from {url}",
                             **proposal.fields)
        lines.append("applied: " + ", ".join(proposal.fields))
    elif proposal.fields:
        lines.append("Dry run; add --apply to write.")
    return ("\n".join(lines), 0)


# The daily sync runs at a fixed time, and a Mac that was asleep then runs it the moment
# it wakes, before Wi-Fi and DNS are back ("nodename nor servname provided"; a read
# timeout is the other kind). Seconds to wait before each further try; a network that
# is still down after the last wait is reported like any other failure.
# Only the daily job waits: Import now and `hermitcrm bcc` answer at once.
SYNC_RETRY_WAITS = (10, 30, 60, 120)


def _retry_network(attempt, errors: tuple, waits: tuple, sleep):
    """attempt() -> its result; an error of the `errors` kinds waits for the next of
    `waits` and tries again, and is raised once the waits run out."""
    for wait in waits:
        try:
            return attempt()
        except errors:
            sleep(wait)
    return attempt()


def cmd_bcc(store: Store, root: Path, config: dict, apply: bool = False,
            eml: list[Path] | tuple = (), open_mailbox=None,
            retry_waits: tuple = (), sleep=time.sleep, enricher=None) -> tuple[str, int]:
    """Import mails BCC'd or forwarded to the tracking address (no AI, unless
    after-contact suggestions are switched on: assist.py)."""
    from hermitcrm import assist, bcc

    settings = bcc.settings_from_config(config)
    inbox = bcc.Inbox(root)
    watch = assist.Watch(store, config, active=apply)
    try:
        if eml:
            result = bcc.import_mails(store, inbox, [Path(p).read_bytes() for p in eml],
                                      settings, apply=apply)
        else:
            result = _retry_network(
                lambda: bcc.run_bcc(store, inbox, settings, apply,
                                    open_mailbox or (lambda: bcc.open_gmail(settings, root))),
                (bcc.NetworkTrouble,), retry_waits, sleep)
    except bcc.BccError as exc:
        return (f"BCC import failed: {exc}", 1)
    lines = result.lines + [result.summary()]
    after = watch.queue(enricher=enricher)
    if after:
        lines.append(after[0].upper() + after[1:])
    if not apply:
        lines.append("Dry run; add --apply to write and mark the mails read.")
    return ("\n".join(lines), 0)


# ------------------------------------------------------------ backfill-history


_LOG_HEADER = re.compile(r"^([0-9a-f]{40}) (\d{4}-\d{2}-\d{2})$")


def _git_runner(root: Path):
    def run(args: list[str]) -> str:
        result = subprocess.run(["git"] + args, cwd=root, capture_output=True, text=True)
        return result.stdout if result.returncode == 0 else ""
    return run


def _front_matter_value(text: str, key: str) -> str:
    """`key: value` from a file's front matter only (never the notes body)."""
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return ""
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if line.startswith(f"{key}:"):
            return line[len(key) + 1:].strip().strip("'\"")
    return ""


def history_from_git(company, git_log, git_show):
    """Reconstruct a company's stage history from the commits of its company.md.

    `git_log(args)` and `git_show(args)` run git and return stdout (the seams
    tests replace). Commits come from `git log --follow --name-only`, so a
    renamed file is read under its old path. Each version's `stage:` line
    becomes a transition dated by its commit; the first version's stage is the
    entry from "" dated `created` (or the first commit, when that is earlier). A working copy whose
    stage differs from the last commit adds one entry dated `stage_changed`.
    """
    from hermitcrm.models import StageChange

    path = f"companies/{company.slug}/company.md"
    out = git_log(["log", "--follow", "--name-only", "--format=%H %cs", "--", path])
    commits, current = [], None
    for line in out.splitlines():
        match = _LOG_HEADER.match(line.strip())
        if match:
            current = [match.group(1), date.fromisoformat(match.group(2)), path]
            commits.append(current)
        elif line.strip() and current is not None:
            current[2] = line.strip()
    if not commits:  # never committed: nothing to reconstruct
        return []
    commits.reverse()  # oldest first

    stage_set = company.stages
    history: list = []
    stage = ""
    for sha, when, file_path in commits:
        text = git_show(["show", f"{sha}:{file_path}"])
        new_stage = stage_set.resolve(_front_matter_value(text, "stage"))
        if not new_stage or new_stage == stage:
            continue
        reason = _front_matter_value(text, "lost_reason") if stage_set.keeps_reason(new_stage) else ""
        if not history and company.created:
            when = min(company.created.date(), when)
        history.append(StageChange(when, stage, new_stage, reason))
        stage = new_stage
    if company.stage != stage:
        when = company.stage_changed or (company.created.date() if company.created else None)
        if when is not None:
            reason = company.lost_reason if stage_set.keeps_reason(company.stage) else ""
            history.append(StageChange(when, stage, company.stage, reason))
    return history


def cmd_backfill_history(store: Store, apply: bool = False, git_log=None,
                         git_show=None) -> str:
    """Fill stage_history from git for every company that has none; one commit."""
    git_log = git_log or _git_runner(store.root)
    git_show = git_show or git_log
    plans = []
    for company in sorted(store.companies.values(), key=lambda c: c.slug):
        if company.stage_history:
            continue
        history = history_from_git(company, git_log, git_show)
        if history:
            plans.append((company.slug, history))

    lines = []
    for slug, history in plans:
        steps = " -> ".join([history[0].from_stage or "start"] + [e.to_stage for e in history])
        lines.append(f"{slug} | {len(history)} entries | {steps} | "
                     f"{history[0].date:%Y-%m-%d} to {history[-1].date:%Y-%m-%d}")
    skipped = sum(1 for c in store.companies.values() if c.stage_history)
    summary = (f"{len(plans)} companies to backfill, {skipped} already have a history, "
               f"{len(store.companies) - len(plans) - skipped} without git history")
    if apply and plans:
        with store.batch(f"ai: backfill stage history for {len(plans)} companies"):
            for slug, history in plans:
                store.backfill_stage_history(slug, history)
        summary += " | applied in one commit"
    elif plans:
        summary += " | dry run, add --apply to write"
    return "\n".join(lines + [summary])


# --------------------------------------------------------------------- report


def cmd_report(store: Store, days: int | None = None, start: date | None = None,
               end: date | None = None, md: bool = False, window_days: int = 14,
               today: date | None = None) -> str:
    """The Reports page as text: `--days N` ends today, `--from/--to` is custom,
    neither means the last 30 days."""
    from hermitcrm import reports

    today = today or store.today()
    if start or end:
        period = reports.period_for("custom", today, start, end)
    else:
        period = reports.period_for("custom", today, today - timedelta(days=(days or 30) - 1),
                                    today)
    return reports.render_text(reports.build(store, period, today, window_days), md=md)


# ------------------------------------------------------------ calendar


def cmd_calendar(store: Store, root: Path, config: dict, apply: bool = False,
                 ics: list[Path] | tuple = (), fetch=None, resolve=None,
                 quiet_if_unconfigured: bool = False, retry_waits: tuple = (),
                 sleep=time.sleep, enricher=None) -> tuple[str, int]:
    """Import past meetings from the secret ICS feed, or from .ics files (no AI,
    unless after-contact suggestions are switched on: assist.py)."""
    from hermitcrm import assist, bcc, calendar_sync

    settings = calendar_sync.settings_from_config(config)
    inbox = bcc.Inbox(root)
    watch = assist.Watch(store, config, active=apply)
    try:
        if ics:
            events = []
            for path in ics:
                events += calendar_sync.parse_ics(
                    Path(path).read_text(encoding="utf-8", errors="replace"))
            result = calendar_sync.import_events(store, inbox, events, settings,
                                                 store.now(), apply)
        else:
            if fetch is None:
                url = (resolve or (lambda: calendar_sync.resolve_url(settings, root)))()
                if not url:
                    if quiet_if_unconfigured:
                        return ("Calendar import skipped: no calendar URL configured", 0)
                    return (f"Calendar import failed: {calendar_sync.setup_hint(settings)}", 1)
                fetch = lambda: calendar_sync.fetch_ics(url)  # noqa: E731
            result = _retry_network(
                lambda: calendar_sync.run_calendar(store, inbox, settings, apply, fetch),
                (calendar_sync.CalendarNetworkError,), retry_waits, sleep)
    except (calendar_sync.CalendarError, OSError) as exc:
        return (f"Calendar import failed: {exc}", 1)
    lines = result.lines + [result.summary()]
    after = watch.queue(enricher=enricher)
    if after:
        lines.append(after[0].upper() + after[1:])
    if not apply:
        lines.append("Dry run; add --apply to write.")
    return ("\n".join(lines), 0)


def cmd_sync(store: Store, root: Path, config: dict, apply: bool = False,
             open_mailbox=None, fetch=None, resolve=None, enricher=None,
             retry_waits: tuple = SYNC_RETRY_WAITS, sleep=time.sleep) -> tuple[str, int]:
    """BCC import, then calendar import (skipped quietly when not set up), then
    every routine that is on. A routine that fails is one line, never the exit code.
    Each import waits out a network that is not back yet (see SYNC_RETRY_WAITS)."""
    try:
        bcc_text, bcc_code = cmd_bcc(store, root, config, apply=apply, open_mailbox=open_mailbox,
                                     retry_waits=retry_waits, sleep=sleep, enricher=enricher)
    except Exception as exc:  # the calendar and the routines do not depend on it
        bcc_text, bcc_code = f"BCC import failed: {type(exc).__name__}: {exc}", 1
    cal_text, cal_code = cmd_calendar(store, root, config, apply=apply, fetch=fetch,
                                      resolve=resolve, quiet_if_unconfigured=True,
                                      retry_waits=retry_waits, sleep=sleep, enricher=enricher)
    text = f"== BCC ==\n{bcc_text}\n\n== Calendar ==\n{cal_text}"
    routine_lines = _sync_routines(store, config, apply, enricher)
    if routine_lines:
        text += "\n\n== Routines ==\n" + "\n".join(routine_lines)
    return (text, max(bcc_code, cal_code))


def _sync_routines(store: Store, config: dict, apply: bool, enricher=None) -> list[str]:
    from hermitcrm import routines

    try:
        return routines.run_all(store, config, apply=apply, enricher=enricher)
    except Exception as exc:  # the imports above already ran; keep their result
        return [f"Routines failed: {type(exc).__name__}: {exc}"]


# ----------------------------------------------------------------- routines


def cmd_routines(store: Store, root: Path, config: dict, action: str = "list",
                 name: str = "", apply: bool = False, try_ai: bool = False,
                 enricher=None) -> tuple[str, int]:
    """routines.toml by hand: list, preview (--try), run (--apply), on, off."""
    from hermitcrm import routines

    loaded = routines.load(root, config)
    if not loaded.present:
        return ("No routines.toml in this folder, so no routines. "
                "See: hermitcrm help adjust-routines", 0 if action == "list" else 1)
    if action == "list":
        state = routines.read_state(root)
        valid = {r.name: r for r in loaded.routines}
        lines = []
        for n in loaded.names:
            r = valid.get(n)
            if r is None:
                lines.append(f"{n} | has a problem (see below)")
                continue
            what = r.action if r.action == "brief" else f"{r.select} -> draft"
            lines.append(f"{n} | {r.state} | {r.title} | {what} | "
                         f"{routines.last_run_text(state.get(n))}")
        blocked = routines.ai_problem(enricher if enricher is not None
                                      else routines.default_enricher(config)) \
            if any(r.action == "draft" for r in loaded.routines) else ""
        if blocked:
            lines.append(f"Drafting is refused: {blocked}")
        waiting = len(routines.drafts(root))
        lines.append(f"Drafts waiting on Home: {waiting}")
        lines += loaded.errors
        return ("\n".join(lines), 1 if loaded.errors else 0)
    if name and name not in loaded.names:
        return (f"no routine named {name!r} in routines.toml"
                + routines.did_you_mean(name, loaded.names), 1)
    if action in ("on", "off"):
        try:
            changed = routines.set_paused(store, name, action == "off", config)
        except routines.RoutineError as exc:
            return (str(exc), 1)
        state = "off (paused)" if action == "off" else "on"
        return (f"{name} is {state}" + ("" if changed else " already") + ".", 0)
    routine = loaded.get(name) if name else None
    if name and routine is None:
        return ("\n".join([f"{name} has problems; fix them first:"]
                          + routines.problems_for(loaded, name)), 1)
    if action == "preview":
        lines = [f"{routine.title} ({routine.name}), {routine.state}",
                 routines.describe(routine, config)]
        if routine.action == "brief":
            brief = routines.make_brief(store, config, store.now())
            lines += ["", routines.render_brief(brief), "",
                      "Preview only: nothing was written."]
            return ("\n".join(lines), 0)
        picks = routines.select(store, routine, config)
        fresh = [p for p in picks if not p.status]
        lines.append("")
        lines.append(f"Would draft for {len(fresh)}:" if fresh else "Would draft for nobody now.")
        lines += [f"- {p.who} | {p.reason} | {p.channel}" for p in fresh]
        rest = [p for p in picks if p.status]
        if rest:
            lines.append("Not this time:")
            lines += [f"- {p.who} | {p.status}" for p in rest]
        if try_ai:
            try:
                pick, answer = routines.try_first(store, routine, enricher, config)
            except (routines.RoutineError, routines.Rejected, EnrichError) as exc:
                lines += ["", f"Try failed: {exc}"]
                return ("\n".join(lines), 1)
            if pick is None:
                lines += ["", "Nothing to try: nobody would get a draft now."]
            elif answer.skip:
                lines += ["", f"The AI would skip {pick.who}: {answer.skip}"]
            else:
                lines += ["", f"Draft for {pick.who} ({answer.channel}), not saved:"]
                if answer.subject:
                    lines.append(f"Subject: {answer.subject}")
                lines.append(answer.body.rstrip("\n"))
        else:
            blocked = routines.ai_problem(enricher if enricher is not None
                                          else routines.default_enricher(config))
            lines += ["", f"The AI step is refused: {blocked}" if blocked else
                      "No AI was run and nothing was written. To see one draft: "
                      f"hermitcrm routines preview {routine.name} --try"]
        return ("\n".join(lines), 0)
    # run: one routine by name (even a paused one: you asked for it), else all that are on
    lines = routines.run_all(store, config, apply=apply, enricher=enricher,
                             names=[name] if name else None)
    if routine is not None and routine.paused:
        lines.insert(0, f"{name} is paused; running it once because you asked.")
    if not apply:
        lines.append("Dry run: no AI, nothing written. Add --apply to draft and save.")
    failed = any(": failed: " in line for line in lines)
    return ("\n".join(lines), 1 if failed else 0)


def _reload_server(config: dict) -> None:
    """Best effort: tell a running web app to re-read the files."""
    import urllib.request

    url = f"http://127.0.0.1:{config.get('port', 8765)}/reload"
    try:
        urllib.request.urlopen(urllib.request.Request(url, data=b"", method="POST"),
                               timeout=3)
    except Exception:
        pass


# ---------------------------------------------------------------------- cli


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hermitcrm", description="Hermit CRM: a CRM that is a folder of Markdown files in git")
    parser.add_argument("--version", action="version", version=f"hermitcrm {__version__}")
    parser.add_argument("--data", metavar="DIR", default=None,
                        help="the data folder (default: $HERMITCRM_DATA, then the current "
                             "directory)")
    sub = parser.add_subparsers(dest="command", required=True)

    p_serve = sub.add_parser("serve", help="start the web app on 127.0.0.1")
    p_serve.add_argument("--port", type=int, default=None)
    p_serve.add_argument("--host", default=None,
                         help="address to bind (default 127.0.0.1); 0.0.0.0 reaches "
                              "your phone over the network, with no password on it")

    p_init = sub.add_parser("init", help="create a new data folder (a git repo)")
    p_init.add_argument("dir", type=Path)
    p_init.add_argument("--demo", action="store_true", help="add fictional companies and a demo sequence")
    p_init.add_argument("--no-setup", action="store_true",
                        help="skip the setup questions (also skipped without a terminal)")

    sub.add_parser("setup", help="ask the setup questions again (you, BCC, backup)")

    p_doctor = sub.add_parser("doctor", help="check the installation (ok/warn/fail per line)")
    p_doctor.add_argument("--online", action="store_true", help="also try the IMAP login")

    p_sched = sub.add_parser("schedule", help="run sync daily (launchd, systemd or schtasks)")
    p_sched.add_argument("action", choices=["install", "remove", "status"])
    p_sched.add_argument("--at", default="07:00", metavar="HH:MM",
                         help="time of the daily sync --apply (default 07:00)")
    p_sched.add_argument("--send", action="store_true",
                         help="install: also the worker that sends scheduled email every few "
                              "minutes (hermitcrm send due); remove: only that worker")
    p_sched.add_argument("--serve", action="store_true",
                         help="also keep the web app running (install only)")
    p_sched.add_argument("--backup-every", type=int, default=5, metavar="MIN",
                         help="minutes between backups (default 5; install only)")
    p_sched.add_argument("--no-backup", action="store_true",
                         help="do not schedule the backup job (install only)")

    p_backup = sub.add_parser("backup", help="back up to a repository that only grows; "
                              "list and restore versions")
    b_sub = p_backup.add_subparsers(dest="action")
    b_run = b_sub.add_parser("run", help="one backup now (the default; what the job runs)")
    b_run.add_argument("--quiet", action="store_true",
                       help="print nothing when there was nothing new (for the job's log)")
    b_sub.add_parser("status", help="where the backup is, its size and the last run")
    b_list = b_sub.add_parser("list", help="versions in the backup, newest first")
    b_list.add_argument("path", nargs="?", default="",
                        help="only versions that touch this file or folder")
    b_list.add_argument("-n", type=int, default=20, dest="limit", help="how many (default 20)")
    b_restore = b_sub.add_parser("restore", help="put files back as they were in a version")
    b_restore.add_argument("ref", help="a version id from hermitcrm backup list")
    b_restore.add_argument("paths", nargs="*",
                           help="files or folders to restore (default: everything)")
    b_restore.add_argument("--apply", action="store_true")
    b_sub.add_parser("guard", help="block history-rewriting git commands for Claude Code "
                     "(.claude/settings.json; new folders have it)")
    p_backup.set_defaults(action="run", quiet=False)

    p_migrate = sub.add_parser("migrate", help="upgrade the data format (runs automatically)")
    p_migrate.add_argument("--dry-run", action="store_true",
                           help="list the files that would change")

    sub.add_parser("mcp", help="serve this folder to AI clients over MCP (stdio)")

    p_brief = sub.add_parser("brief", help="what you need before each upcoming meeting")
    p_brief.add_argument("--days", type=int, default=7,
                         help="how far ahead to look (default 7)")

    p_followups = sub.add_parser("followups",
                                 help="threads you owe a reply, and ones you are waiting on")
    p_followups.add_argument("--reply-after", type=int, default=None,
                             help="days before an unanswered inbound message counts")
    p_followups.add_argument("--nudge-after", type=int, default=None,
                             help="days before an unanswered outbound message counts")

    p_keep = sub.add_parser("keep-in-touch",
                            help="people outside an open deal you have not spoken to in a while")
    p_keep.add_argument("--after", type=int, default=None,
                        help="days without an interaction (default: keep_in_touch_days, 180)")

    p_digest = sub.add_parser("digest", help="recent interactions, oldest first")
    p_digest.add_argument("--days", type=int, default=7)

    p_show = sub.add_parser("show", help="one company in full")
    p_show.add_argument("slug")
    p_show.add_argument("--bodies", type=int, default=3)
    p_show.add_argument("--all", action="store_true", dest="all_bodies")

    p_attach = sub.add_parser("attach", help="keep files on a new note or on an interaction")
    p_attach.add_argument("company")
    p_attach.add_argument("files", nargs="+", help="paths of the files to keep")
    p_attach.add_argument("--contact", default="", help="the person the note is about")
    p_attach.add_argument("--to", default="", help="add to this interaction id instead")
    p_attach.add_argument("--note", default="", help="the text of the new note")
    p_files = sub.add_parser("attachments", help="every stored file, one line each")
    p_files.add_argument("company", nargs="?", default="")

    p_folders = sub.add_parser("folders", help="each customer's client folder (found or "
                               "missing); a dry run unless --create")
    p_folders.add_argument("--create", action="store_true", help="make the missing folders")
    p_folders.add_argument("--stage", action="append", default=[], metavar="STAGE",
                           help="these stages instead of the won ones (repeatable)")
    p_folders.add_argument("--all", action="store_true", dest="every",
                           help="every company, whatever its stage")

    sub.add_parser("rebuild", help="rebuild the index and PIPELINE.md")
    sub.add_parser("check", help="validate every file")
    p_undo = sub.add_parser("undo", help="reverse one commit with a new commit (git revert)")
    p_undo.add_argument("sha", help="the commit to undo, as git log or the Make it yours "
                                    "page shows it")

    p_sample = sub.add_parser("sample", help="add or remove the made-up sample account")
    p_sample.add_argument("action", choices=["add", "remove"])

    p_tasks = sub.add_parser("tasks", help="the to-do list: list, add or tick off a task "
                                           "(ids as the MCP task tools give them)")
    t_sub = p_tasks.add_subparsers(dest="action")
    t_list = t_sub.add_parser("list", help="open tasks, soonest first (the default)")
    t_list.add_argument("--when", default="open",
                        choices=["overdue", "today", "week", "open", "done"],
                        help="overdue, today, week (the next 7 days), open (default) or done")
    t_list.add_argument("--company", default="", help="only this company's tasks (its slug)")
    t_add = t_sub.add_parser("add", help="add a task to a company or one of its contacts; "
                                         "one commit")
    t_add.add_argument("company", help="the company slug")
    t_add.add_argument("text", help="what to do, one line")
    t_add.add_argument("--due", default="", help="YYYY-MM-DD")
    t_add.add_argument("--contact", default="", help="the contact's slug")
    t_add.add_argument("--type", default="", help="a task type from Settings")
    t_done = t_sub.add_parser("done", help="tick a task off; one commit")
    t_done.add_argument("id", help="the task's id, as tasks list prints it")

    p_add = sub.add_parser("add", help="create one company, contact or interaction")
    add_sub = p_add.add_subparsers(dest="what", required=True)

    p_add_co = add_sub.add_parser("company", help="create a company (prints its slug)")
    p_add_co.add_argument("name", help='the company name, e.g. "Acme BV"')
    for flag in ("--website", "--linkedin", "--country", "--source", "--stage",
                 "--lost-reason", "--requalify-on", "--value-eur-month",
                 "--product-oneliner", "--next-step", "--next-step-due",
                 "--next-step-type", "--tags", "--notes"):
        p_add_co.add_argument(flag, default=None)

    p_add_ct = add_sub.add_parser("contact", help="create a contact under a company")
    p_add_ct.add_argument("company", help="the company slug")
    p_add_ct.add_argument("name", help='the full name, e.g. "Jane van Doe"')
    for flag in ("--title", "--email", "--phone", "--linkedin", "--role"):
        p_add_ct.add_argument(flag, default=None)
    p_add_ct.add_argument("--notes", default=None,
                          help="logged as a note interaction on the new contact")

    p_add_in = add_sub.add_parser("interaction", help="log an interaction (advances a "
                                                     "prospect to engaged)")
    p_add_in.add_argument("company", help="the company slug")
    p_add_in.add_argument("--channel", required=True,
                          choices=[c.value for c in Channel])
    p_add_in.add_argument("--direction", default="",
                          choices=["", *[d.value for d in Direction]],
                          help="required, except for --channel note")
    p_add_in.add_argument("--body", default="",
                          help="the message itself; - reads it from stdin")
    for flag in ("--contact", "--subject", "--date", "--outcome"):
        p_add_in.add_argument(flag, default=None)
    # No argparse choices: the lists come from config.toml and the store checks them.
    p_add_in.add_argument("--call-outcome", dest="call_outcome", default=None,
                          help="outbound calls only; one of call_outcomes in config.toml")
    p_add_in.add_argument("--call-type", dest="call_type", default=None,
                          help="outbound calls only; one of call_types in config.toml")

    for parser_ in (p_add_co, p_add_ct, p_add_in):
        parser_.add_argument("--set", action="append", default=[], metavar="FIELD=VALUE",
                             help="any other front-matter field (repeatable)")

    p_set = sub.add_parser("set", help="change many records at once; a dry run unless "
                                       "--apply (one commit, undoable)")
    p_set.add_argument("scope", choices=["companies", "contacts", "interactions"],
                       help="which records; interactions are the rows of the Messages page")
    p_set.add_argument("--where", action="append", default=[], metavar="KEY=VALUE",
                       help="pick records with the list filters' syntax, e.g. 'country=DE' or "
                            "'fit_score=>70' (repeatable, every one has to match)")
    p_set.add_argument("--all", action="store_true",
                       help="every record (needed when there is no --where)")
    p_set.add_argument("--set", action="append", default=[], metavar="FIELD=VALUE",
                       help="set a field; an empty value clears it (repeatable)")
    p_set.add_argument("--unset", action="append", default=[], metavar="FIELD",
                       help="clear a field (repeatable)")
    p_set.add_argument("--add-tag", action="append", default=[], metavar="TAG",
                       help="add a tag to companies (repeatable)")
    p_set.add_argument("--remove-tag", action="append", default=[], metavar="TAG",
                       help="remove a tag from companies (repeatable)")
    p_set.add_argument("--stage", default=None, metavar="STAGE",
                       help="move companies to a stage (recorded in their stage history)")
    p_set.add_argument("--force", action="store_true",
                       help="with --stage: move even where the stage rules (config.toml "
                            "stage_rules) forbid it; the commit says so")
    p_set.add_argument("--keep-drafts", action="store_true",
                       help="with --stage: do not skip the open outreach drafts of "
                            "companies that leave an open stage (the default skips them)")
    p_set.add_argument("--apply", action="store_true",
                       help="make the change: one commit. Without it, only a dry run")
    p_set.add_argument("--message", default=None, metavar="TEXT",
                       help="the commit summary (after 'bulk: '); default is made from "
                            "the operations")

    p_stages = sub.add_parser(
        "stages", help="list the deal stages, or rename, add, move, change or remove one; "
                       "a dry run unless --apply (help: adjust-stages)")
    st_sub = p_stages.add_subparsers(dest="stages_action")
    st_sub.add_parser("list", help="the stages, their roles and companies (the default)")
    roles = list(stages.ROLES)
    s_rename = st_sub.add_parser("rename", help="rename a stage on every company and history")
    s_rename.add_argument("name", metavar="OLD")
    s_rename.add_argument("new", metavar="NEW")
    s_add = st_sub.add_parser("add", help="add a stage (after the last open one by default)")
    s_add.add_argument("name")
    s_add.add_argument("--role", choices=roles, default="open")
    s_add.add_argument("--valued", dest="valued_flag", action="store_true",
                       help="show the monthly value in PIPELINE.md (open stages)")
    s_add.add_argument("--after", metavar="STAGE", help="put it after this stage")
    s_move = st_sub.add_parser("move", help="move a stage in the order")
    s_move.add_argument("name")
    s_move_to = s_move.add_mutually_exclusive_group(required=True)
    s_move_to.add_argument("--after", metavar="STAGE")
    s_move_to.add_argument("--first", action="store_true")
    s_set = st_sub.add_parser("set", help="change a stage's role, whether it is valued, or "
                                          "where a company in it may move next")
    s_set.add_argument("name")
    s_set.add_argument("--role", choices=roles)
    s_set.add_argument("--valued", choices=["yes", "no"])
    s_set.add_argument("--to", metavar="A,B",
                       help="the only stages a company in this one may move to "
                            "(empty: nowhere); applies once stage rules are warn or enforce")
    s_set.add_argument("--any", dest="any_stage", action="store_true",
                       help="lift the --to limit: a company may move to any stage")
    s_rules = st_sub.add_parser("rules", help="show, or set, whether the --to limits are "
                                              "obeyed: off (the default), warn or enforce")
    s_rules.add_argument("mode", nargs="?", choices=list(stages.RULE_MODES))
    s_remove = st_sub.add_parser("remove", help="remove a stage; its companies move to "
                                                "--move-to")
    s_remove.add_argument("name")
    s_remove.add_argument("--move-to", metavar="STAGE", help="where its companies go")
    s_remove.add_argument("--reason", metavar="TEXT",
                          help="the reason, when they move into a lost stage")
    for sp in (s_rename, s_add, s_move, s_set, s_remove, s_rules):
        sp.add_argument("--apply", action="store_true",
                        help="make the change. Without it, only a dry run")

    p_import = sub.add_parser("import", help="import companies/contacts from a TSV, CSV "
                                             "or .xlsx file")
    p_import.add_argument("file", type=Path)
    p_import.add_argument("--mode", choices=["companies", "contacts"], default=None,
                          help="default: detected from the header row")
    p_import.add_argument("--map", action="append", default=[], metavar="HEADER=FIELD",
                          help="map a column to a field, 'notes' or 'ignore' (repeatable)")
    p_import.add_argument("--apply", action="store_true")

    p_export = sub.add_parser("export", help="everything as a zip of CSVs or one JSON "
                                             "file (reads only)")
    p_export.add_argument("--format", choices=["csv", "json"], default="csv",
                          help="csv: a zip of five CSV files (default); json: one file")
    p_export.add_argument("--profile", choices=["generic", "hubspot", "pipedrive"],
                          default="generic",
                          help="column names for companies and contacts")
    p_export.add_argument("--excel", action="store_true",
                          help="start each CSV with a UTF-8 byte-order mark, for Excel")
    p_export.add_argument("-o", "--output", default=None, metavar="PATH",
                          help="file or folder to write to (default: hermitcrm-export-"
                               "DATE.zip here); - for stdout")

    p_enrich = sub.add_parser("enrich", help="look up missing fields with an AI CLI "
                                          "(claude, codex, gemini, grok or custom)")
    p_enrich.add_argument("slug")
    p_enrich.add_argument("--contact", default="")
    p_enrich.add_argument("--apply", action="store_true")

    p_fetch = sub.add_parser("fetch", help="propose fields from the website or LinkedIn "
                                           "page itself (no AI, no credits)")
    p_fetch.add_argument("slug")
    p_fetch.add_argument("--url", default="")
    p_fetch.add_argument("--apply", action="store_true")

    p_bcc = sub.add_parser("bcc", help="import mails BCC'd or forwarded to the "
                                       "tracking address (Gmail over IMAP)")
    p_bcc.add_argument("--apply", action="store_true")
    p_bcc.add_argument("--eml", nargs="+", type=Path, default=[],
                       help="read these .eml files instead of Gmail")

    p_backfill = sub.add_parser("backfill-history",
                                help="rebuild stage_history from git for companies without one")
    p_backfill.add_argument("--apply", action="store_true")

    p_report = sub.add_parser("report", help="activity, funnel, outcomes, messages, "
                                             "sources and hygiene for a period")
    p_report.add_argument("--days", type=int, default=None)
    p_report.add_argument("--from", dest="start", type=date.fromisoformat, default=None)
    p_report.add_argument("--to", dest="end", type=date.fromisoformat, default=None)
    p_report.add_argument("--md", action="store_true", help="Markdown tables")
    p_cal = sub.add_parser("calendar", help="log past meetings from the secret ICS "
                                            "calendar feed (no OAuth)")
    p_cal.add_argument("--apply", action="store_true")
    p_cal.add_argument("--ics", nargs="+", type=Path, default=[],
                       help="read these .ics files instead of the feed")

    p_sync = sub.add_parser("sync", help="bcc, then calendar, then routines that are on "
                                         "(the daily launchd run)")
    p_sync.add_argument("--apply", action="store_true")

    p_routines = sub.add_parser("routines", help="routines.toml: list, preview, run, "
                                                 "turn on or off (drafts only, never sent)")
    r_sub = p_routines.add_subparsers(dest="action")
    r_sub.add_parser("list", help="every routine, on or paused, and its last run")
    r_preview = r_sub.add_parser("preview", help="who it would pick now; no AI, no writes")
    r_preview.add_argument("name")
    r_preview.add_argument("--try", dest="try_ai", action="store_true",
                           help="also show one AI draft for the first record, not saved")
    r_run = r_sub.add_parser("run", help="run one routine (even a paused one), or all "
                                         "that are on")
    r_run.add_argument("name", nargs="?", default="")
    r_run.add_argument("--apply", action="store_true")
    for verb, text in (("on", "turn a routine on (it runs after each daily sync)"),
                       ("off", "pause a routine")):
        r_sub.add_parser(verb, help=text).add_argument("name")
    p_routines.set_defaults(action="list", name="", apply=False, try_ai=False)

    p_playbook = sub.add_parser("playbook", help="MESSAGING.md, the playbook: status "
                                "(what the outreach bot still needs) or upgrade")
    pb_sub = p_playbook.add_subparsers(dest="action")
    pb_sub.add_parser("status", help="what is filled in and what the bot still needs "
                      "(the default)")
    pb_up = pb_sub.add_parser("upgrade", help="add the front matter and the missing "
                              "headings, keeping every line; one commit")
    pb_up.add_argument("--dry-run", action="store_true", help="print the result, write nothing")
    p_playbook.set_defaults(action="status", dry_run=False)

    p_out = sub.add_parser("outreach", help="the outreach bot: pick a batch, research, "
                           "draft and check; you review, send and log (never sent)")
    o_sub = p_out.add_subparsers(dest="action")
    for verb, text in (("preview", "who a batch would go to and why not the rest; no AI, "
                                   "no writes"),
                       ("build", "research and draft the batch: one checked item per "
                                 "contact in outreach/, one commit per step")):
        o = o_sub.add_parser(verb, help=text)
        o.add_argument("--where", action="append", default=[],
                       help="a list filter, e.g. 'stage=prospect' or 'fit_score=>60' "
                            "(company keys, or contact.title=...; repeatable)")
        o.add_argument("--contact", action="append", default=[],
                       help="company/contact instead of a filter (repeatable)")
        o.add_argument("--channel", choices=["email", "linkedin"], default="email")
        o.add_argument("--kind", default="first-touch",
                       help="draft type: first-touch, reply-to-interest (answers a reply "
                            "logged with the outcome interested or confirmed on Outreach), "
                            "or follow-up (a message of yours with no answer after "
                            "followup_nudge_days)")
        o.add_argument("--limit", type=int, default=None, help="batch size (default 10)")
        o.add_argument("--approach", default="", help="the playbook approach to use")
        o.add_argument("--override", action="store_true",
                       help="draft for the one --contact although a judgement rule kept them "
                            "out: the picked --approach's ideal customer (with no pick, the "
                            "closest approach), with a warning on the draft. Needs exactly "
                            "one --contact. Do-not-contact, the suppression list and the "
                            "playbook's disqualifiers are never lifted")
        o.add_argument("--include-closed", action="append", default=[], metavar="COMPANY/CONTACT",
                       help="draft for this person although their company is closed, parked, "
                            "won or lost (repeatable). A batch leaves such companies out and "
                            "lists them; one --contact is drafted anyway, with a warning. "
                            "Do-not-contact, the suppression list and the playbook's "
                            "disqualifiers are never lifted")
        if verb == "build":
            o.add_argument("--research", default="",
                           help="research level: scrape (default), ai-web (also "
                                "searches the web; Claude Code only), or none (read "
                                "no page: draft from the notes already there)")
            o.add_argument("--strong", action="store_true",
                           help="draft on the strong model tier (default: medium)")
            o.add_argument("--framework", default="",
                           help="the framework for first touches (default: the approach's, "
                                "else house)")
    o_list = o_sub.add_parser("list", help="every item, newest first")
    o_list.add_argument("--state", default="", help="only items in this state")
    o_sub.add_parser("show", help="one item in full: the card").add_argument("id")
    o_edits = o_sub.add_parser("edits", help="the tracked edits: the AI's original, what "
                               "you changed and why, and how it was answered (Markdown)")
    o_edits.add_argument("--positive", action="store_true",
                         help="only messages that got a positive answer")
    o_edits.add_argument("--noted", action="store_true",
                         help="only items where an edit has an explainer")
    o_ready = o_sub.add_parser("ready", help="approve a drafted item (checks run again on "
                               "the text as it is now; a failing one is a warning); "
                               "nothing is sent")
    o_ready.add_argument("id")
    from hermitcrm.outreach import EDIT_TAGS as _edit_tags
    o_ready.add_argument("--tag", action="append", default=[], choices=list(_edit_tags),
                         help="why you changed the draft (repeatable)")
    o_sub.add_parser("unready", help="take a ready item back to a draft, to edit, "
                     "regenerate or skip it (a queued item: unschedule it first); "
                     "nothing is sent").add_argument("id")
    o_sub.add_parser("sent", help="you sent it yourself (logging it does this too); "
                     "logs nothing").add_argument("id")
    o_fdone = o_sub.add_parser("followup-done", help="mark a follow-up done (you did it "
                               "elsewhere, or let it go): it leaves the Follow-ups tab, the "
                               "batch and the radar until a newer message of yours goes "
                               "unanswered; logs nothing")
    o_fdone.add_argument("contact", help="company/contact, as in `hermitcrm followups`")
    o_fdone.add_argument("--undo", action="store_true", help="take the mark away again")
    o_skip = o_sub.add_parser("skip", help="do not send this one, and say why")
    o_skip.add_argument("id")
    o_skip.add_argument("--reason", required=True,
                        choices=["bad-fit", "wrong-person", "bad-timing", "bad-draft",
                                 "already-in-contact", "other"])   # not company-closed
    o_skip.add_argument("--note", default="", help="anything else, in your words")
    o_skip.add_argument("--disqualify", action="store_true",
                        help="with --reason bad-fit: also move the company to the disqualified "
                             "stage (its other open drafts are skipped too)")
    o_sched = o_sub.add_parser("schedule", help="queue approved email to go out over the "
                               "working day (spaced, capped); needs sending on in Settings")
    o_sched.add_argument("ids", nargs="*", metavar="id")
    o_sched.add_argument("--all-ready", action="store_true",
                         help="every ready email item, oldest approval first")
    o_sched.add_argument("--dry-run", action="store_true",
                         help="show the proposed times, write nothing")
    o_sub.add_parser("unschedule", help="take a queued item out of the queue (back to ready)"
                     ).add_argument("id")
    o_sub.add_parser("send-now", help="send one approved email now: no window or gap, but "
                     "the same guards, and it counts toward today's cap").add_argument("id")
    o_sub.add_parser("retry", help="a failed item back to ready").add_argument("id")
    o_sub.add_parser("opt-out", help="they asked not to be written to: the address goes on "
                     "the suppression list and their open items are skipped (company/contact)"
                     ).add_argument("record", metavar="company/contact")
    o_sub.add_parser("front", help="make a queued item the next to go out"
                     ).add_argument("id")
    p_out.set_defaults(action="list", state="")

    p_send = sub.add_parser("send", help="sending approved email from the app: test the "
                            "mailbox, see the queue, run the worker, pause")
    s_sub = p_send.add_subparsers(dest="action", required=True)
    s_test = s_sub.add_parser("test", help="log in over SMTP and IMAP and mail a test to yourself")
    s_test.add_argument("--to", default="", help="another address (default: owner_email)")
    s_test.add_argument("--mailbox", default="", metavar="ID",
                        help="the mailbox of the mailboxes list to test (default: the heir)")
    s_sub.add_parser("status", help="on/off, today's count against the cap, the queue, why paused")
    s_due = s_sub.add_parser("due", help="one tick of the worker: send the next queued email "
                             "when it is time (what the launchd job runs every 3 minutes)")
    s_due.add_argument("--dry-run", action="store_true",
                       help="say what would happen; send and write nothing")
    s_sub.add_parser("pause", help="the kill switch: nothing goes out from the next tick")
    s_resume = s_sub.add_parser("resume", help="lift the pause (the button and any automatic "
                                "one, every mailbox's included)")
    s_resume.add_argument("--mailbox", default="", metavar="ID",
                          help="only this mailbox's own pause (a refused login, its quota)")

    p_seq = sub.add_parser("sequence", help="sequences: several steps (email, call, task) to "
                           "one person over days: list, enrol, review, approve, run, status, "
                           "pause, stop")
    q_sub = p_seq.add_subparsers(dest="action", required=True)
    q_sub.add_parser("list", help="the sequences you can use (shipped and sequences.toml)")
    q_sub.add_parser("validate", help="check sequences.toml; exit 1 with problems")
    q = q_sub.add_parser("enrol", help="enrol contacts in a sequence (they wait in review "
                         "until you approve)")
    q.add_argument("sequence")
    q.add_argument("--contact", action="append", default=[], metavar="company/contact",
                   help="a contact to enrol (repeat for more)")
    q.add_argument("--anyway", action="append", default=[], metavar="company/contact",
                   help="enrol although a judgement rule left them out (never a fact such "
                        "as do-not-contact)")
    q.add_argument("--dry-run", action="store_true", help="show who would be enrolled; "
                   "write nothing")
    q = q_sub.add_parser("review", help="the enrolments waiting for you, or one with its texts")
    q.add_argument("enrolment", nargs="?", default="")
    q = q_sub.add_parser("approve", help="approve an enrolment: its emails then go out on "
                         "their days")
    q.add_argument("enrolment", nargs="+")
    q = q_sub.add_parser("reapprove", help="approve again texts changed outside the app "
                         "(shows them first; --yes approves)")
    q.add_argument("enrolment")
    q.add_argument("--yes", metavar="CODE", default=None,
                   help="you read them: approve, with the code printed under them")
    q = q_sub.add_parser("decline", help="not this contact after all")
    q.add_argument("enrolment")
    q.add_argument("--reason", required=True)
    q.add_argument("--note", default="")
    for verb, text in (("pause", "hold an enrolment (or --all)"),
                       ("resume", "carry on with a paused enrolment (or --all)")):
        q = q_sub.add_parser(verb, help=text)
        q.add_argument("enrolment", nargs="?", default="")
        q.add_argument("--all", action="store_true")
        q.add_argument("--note", default="")
    for verb, text in (("stop", "end an enrolment for good; its open items are skipped"),
                       ("done", "tick off the current call, task or manual email step"),
                       ("skip", "skip the current step")):
        q = q_sub.add_parser(verb, help=text)
        q.add_argument("enrolment")
        q.add_argument("--note", default="")
    q = q_sub.add_parser("move", help="move an enrolment to another mailbox of its pool "
                         "(a new thread; approve its texts again)")
    q.add_argument("enrolment")
    q.add_argument("--mailbox", required=True, metavar="ID", help="the mailbox id")
    q.add_argument("--checked", nargs="?", const="", default=None, metavar="CODE",
                   help="you looked in Sent of the old mailbox yourself and a try that may "
                        "have gone out is not there: shows those tries first; with the code "
                        "printed under them it puts them back")
    q_sub.add_parser("status", help="every open enrolment: its state and step")
    q_sub.add_parser("show", help="one enrolment in full").add_argument("enrolment")
    q = q_sub.add_parser("run", help="advance the sequences now (the send job does this "
                         "every few minutes)")
    q.add_argument("--dry-run", action="store_true", help="say what would happen; write nothing")

    p_learn = sub.add_parser("learn", help="learn from your edits and outcomes: report, "
                             "status, run, import, accept, reject, retire, move, suggest, "
                             "apply (nothing changes until you accept)")
    l_sub = p_learn.add_subparsers(dest="action", required=True)
    for verb, text in (("report", "phase, efficiency trend, patterns, outcome rates and "
                                  "the style feature table; no AI"),
                       ("status", "what a run would do now: phase, counts, cards, prompt "
                                  "size, pending proposals; no AI"),
                       ("run", "distill your edits into lesson proposals (one strong-tier "
                               "AI call, or an evidence pack in handoff mode)"),
                       ("import", "read learning/proposals.json (your agent's answer to "
                                  "the evidence pack)")):
        l = l_sub.add_parser(verb, help=text)
        l.add_argument("--approach", default="", help="the playbook approach "
                       "(default: the first)")
    l = l_sub.add_parser("accept", help="apply a pending proposal to the Lessons")
    l.add_argument("id")
    l.add_argument("--text", default=None, help="your own wording for the lesson")
    l_sub.add_parser("reject", help="reject a pending proposal for good").add_argument("id")
    for verb, text in (("retire", "remove a lesson"),
                       ("move", "move a lesson to worked, failed or open")):
        l = l_sub.add_parser(verb, help=text)
        l.add_argument("lesson")
        if verb == "move":
            l.add_argument("part", choices=["worked", "failed", "open"])
        l.add_argument("--approach", default="", help="the playbook approach "
                       "(default: the first)")
    l = l_sub.add_parser("exemplars", help="the examples a draft can be shown (your "
                         "corrections, messages that worked); no AI. --item previews one "
                         "item's prompt block")
    l.add_argument("--approach", default="", help="the playbook approach (default: the first)")
    l.add_argument("--item", default="", help="an outreach item id: what its draft would be shown")
    for verb, text in (("pin", "show this exemplar first when it is close enough"),
                       ("exclude", "never show this exemplar (how you delete one)"),
                       ("unmark", "remove a pin or an exclusion")):
        l_sub.add_parser(verb, help=text).add_argument("id")
    l_sub.add_parser("suggest", help="list the suggestions (word limit, never-write phrases)")
    l_sub.add_parser("apply", help="apply one suggestion").add_argument("id")

    p_help = sub.add_parser("help", help="how a feature works (the web app's /help pages)")
    p_help.add_argument("topic", nargs="?", default="",
                        help="a topic; none prints the index and lists the topics")

    return parser


def cmd_playbook(root: Path, action: str = "status", dry_run: bool = False,
                 commit=None) -> tuple[str, int]:
    """`hermitcrm playbook status|upgrade`."""
    from hermitcrm import playbook

    if action == "upgrade":
        if dry_run:
            path = root / playbook.FILENAME
            old = path.read_text(encoding="utf-8") if path.exists() else ""
            new = playbook.upgrade_text(old)
            return (new if new != old else
                    f"{playbook.FILENAME} is already set up; nothing would change.\n", 0)
        return (playbook.upgrade(root, commit=commit), 0)
    pb = playbook.load(root)
    if not pb.exists:
        return (f"No {playbook.FILENAME} in this folder.", 1)
    found = playbook.gaps(pb)
    if "" in found:
        return ("The outreach bot will not run yet: " + "; ".join(found[""]) + ".", 1)
    lines = []
    for approach in pb.approaches:
        filled = playbook.completeness(approach)
        missing = found.get(approach.name) or []
        lines.append(f"{approach.name}: {sum(ok for _, ok in filled)} of {len(filled)} parts "
                     f"filled; " + ("ready." if not missing else
                                    "not ready, missing " + "; ".join(missing) + "."))
    ready = playbook.ready_approaches(pb)
    if not ready:
        lines.append("The outreach bot will not run yet: no approach is ready.")
        return ("\n".join(lines), 1)
    lines.append("Ready for the outreach bot: " + ", ".join(o.name for o in ready) + ".")
    return ("\n".join(lines), 0)


def cmd_outreach(store: Store, root: Path, config: dict, args, researcher=None,
                 drafter=None, critic=None) -> tuple[str, int]:
    """`hermitcrm outreach preview|build|list|show|edits|ready|unready|skip`."""
    from hermitcrm import frameworks, outreach, routines

    action = args.action or "list"
    try:
        if action == "list":
            lines = outreach.list_lines(root, getattr(args, "state", ""))
            return ("\n".join(lines) or "No outreach items yet. See: hermitcrm outreach "
                    "preview --where 'stage=prospect'", 0)
        if action == "show":
            item = outreach.get_item(root, args.id)
            if item is None:
                return (f"no outreach item {args.id!r} (hermitcrm outreach list)", 1)
            return (outreach.render_item(store, item), 0)
        if action == "edits":
            lines = outreach.edits_report(store, positive_only=args.positive,
                                          with_notes_only=args.noted)
            return ("\n".join(lines).rstrip("\n") or "No tracked edits yet: they appear when "
                    "you change a draft on the Outreach page.", 0)
        if action == "ready":
            item, found = outreach.mark_ready(store, args.id,
                                         tags=getattr(args, "tag", None) or ())
            text = (f"{item.id} is ready: send it yourself, then log it as usual (that "
                    "marks it sent). Not sent.")
            if found:
                text += ("\nWarning: it still breaks these rules (kept on the item):\n"
                         + "\n".join(f"- {p}" for p in found))
            return (text, 0)
        if action == "unready":
            item = outreach.unready(store, args.id)
            return (f"{item.id} is back to a draft: edit it on the Outreach page, then mark "
                    "it ready again. Not sent.", 0)
        if action == "followup-done":
            if args.undo:
                outreach.reopen_followup(store, args.contact, config=config)
                return (f"{args.contact}: reopened. It is on the Follow-ups tab again "
                        "if it is still due.", 0)
            row = outreach.mark_followup_done(store, args.contact, config=config)
            return (f"{row.company.slug}/{row.contact.slug}: marked done. It comes back "
                    "only after a newer message of yours goes unanswered. Nothing was "
                    "logged.", 0)
        if action == "sent":
            item = outreach.mark_sent(store, args.id)
            return (f"{item.id} is sent. Nothing was logged: log the message as usual.", 0)
        if action == "skip":
            if getattr(args, "disqualify", False) and args.reason != "bad-fit":
                return ("--disqualify goes with --reason bad-fit: that is the one skip that "
                        "says the company is wrong for you.", 2)
            store.take_notices()
            if getattr(args, "disqualify", False):
                item, moved = outreach.skip_and_disqualify(store, args.id,
                                                           getattr(args, "note", ""))
            else:
                item, moved = outreach.skip(store, args.id, args.reason,
                                            getattr(args, "note", "")), ""
            return (f"{item.id} skipped: {item.skip_reason}"
                    + (f" ({item.skip_note})" if item.skip_note else "")
                    + (f"\n{item.company} moved to {moved}." if moved else "")
                    + "".join(f"\n{n}" for n in store.take_notices()), 0)
        framework = getattr(args, "framework", "")
        if framework:   # before anyone is selected: an empty batch must not hide the refusal
            outreach.check_framework_choice(frameworks.load(root), args.kind, framework)
        override = bool(getattr(args, "override", False))
        if override and len(args.contact or []) != 1:
            return ("--override needs exactly one --contact company/contact: it lifts a "
                    "refusal for that one person, never for a batch.", 2)
        selection = outreach.select(store, where=args.where, channel=args.channel,
                                    kind=args.kind, limit=args.limit, approach=args.approach,
                                    contacts=args.contact, config=config,
                                    include_closed=getattr(args, "include_closed", None),
                                    override=override)
        if action == "preview":
            return (selection.render() + "\n\nPreview only: no AI was run and nothing "
                    "was written.", 0)
        if selection.gate:
            return (selection.gate, 1)
        level = outreach.research_level(config, getattr(args, "research", ""))
        if not selection.picked:
            return (selection.render() + "\n\nNothing to build.", 0)
        if researcher is None or drafter is None:
            enricher = outreach.default_enricher(
                config, "strong" if getattr(args, "strong", False) else "medium")
            if not enricher.available:
                return (f"The AI CLI is not available: {enricher.unavailable_reason()}", 1)
            blocked = routines.ai_problem(enricher)
            if blocked:
                return (f"Refused: {blocked}", 1)
            if level == "ai-web" and researcher is None and enricher.web_only_problem():
                return (f"Refused: {enricher.web_only_problem()}", 1)
            researcher = researcher or outreach.researcher_for(
                level, enricher, today=store.today(),
                timeout=float(config.get("fetch_timeout", 10)), escalate=True)
            drafter = drafter or outreach.AIDrafter(store, enricher, config)
            critic = critic or outreach.AICritic(store, enricher)
        result = outreach.build(store, selection, researcher, drafter, config, critic=critic,
                                framework=framework)
    except outreach.OutreachError as exc:
        return (str(exc), 1)
    lines = result.lines + ([""] + selection.render_left_out()
                            if selection.stage_left_out else [])
    lines += ["", f"{len(result.items)} item(s) in outreach/. Review them "
                            "(hermitcrm outreach show <id>), then ready or skip. Nothing "
                            "was sent."]
    return ("\n".join(lines), 0)


def cmd_send(store: Store | None, root: Path, config: dict, args) -> tuple[str, int]:
    """`hermitcrm send test|status|due|pause|resume`."""
    from hermitcrm import send, sendqueue

    action = args.action
    if action == "due":
        from datetime import datetime

        from hermitcrm import seqrun
        # The sequences first, and whatever sending's state: a call or task step
        # comes due with sending off, and a stop must not wait for a send.
        now = datetime.now().replace(second=0, microsecond=0)
        lines = seqrun.run(root, dry_run=args.dry_run) if seqrun.due_now(root, now) else []
        lines += sendqueue.due(root, dry_run=args.dry_run)
        if not args.dry_run and seqrun.due_now(root, now):
            lines += seqrun.run(root)            # a reply the tick just read stops it now
        stamp = f"{datetime.now():%Y-%m-%d %H:%M}"       # launchd appends every tick to one log
        return ("\n".join(f"{stamp} {line}" for line in lines), 0)
    if action == "test":
        result = send.send_test(root, config, to=args.to, box_id=args.mailbox)
        return (result.text(), 0 if result.ok else 1)
    settings = send.settings_from_config(config)
    if action == "pause":
        sendqueue.pause(store)
        return ("Sending is paused: nothing goes out from the next tick. "
                "hermitcrm send resume lifts it.", 0)
    if action == "resume":
        from hermitcrm import outreach
        try:
            lifted = sendqueue.resume(store, args.mailbox)
        except outreach.OutreachError as exc:
            return (f"error: {exc}", 1)
        if lifted:
            return ("Resumed: " + "; ".join(lifted) + ".", 0)
        return (f"Mailbox {args.mailbox} was not paused." if args.mailbox
                else "Sending was not paused.", 0)
    info = sendqueue.status(store, settings)
    lines = [sendqueue.strip_line(info)]
    if info["missing"] and info["enabled"]:
        lines.append("Not ready: " + info["missing"])
    if info["overdue"]:
        lines.append(f"{info['overdue']} queued item(s) are overdue; the next tick plans them again.")
    if info["last_sent"]:
        lines.append(f"Last sent: {info['last_sent']:%Y-%m-%d %H:%M}")
    for box in info.get("boxes") or []:
        lines.append(f"Mailbox {box['id']} ({box['from']}): {box['count']}/{box['cap']} today"
                     + (f", paused: {box['paused']}" if box["paused"] else ""))
    lines += [f"Config: {p}" for p in info["problems"]]
    from hermitcrm import schedule
    try:
        ctx = schedule.Context(data_dir=root, home=Path.home(), platform=schedule.sys.platform)
        job = schedule.status(ctx)
        lines.append("Worker job: " + ("installed" if job["send_installed"] else
                                       "not installed (hermitcrm schedule install --send)"))
    except Exception:
        pass
    return ("\n".join(lines), 0)


def _day(d) -> str:
    return f"{d:%a} {d.day} {d:%b}" if d else "?"


def _enrolment_status(e) -> str:
    """`<id> | <state> | step <n> of <m> (<type>) | <when or note>`."""
    current = e.current
    if not e.is_open:
        why = e.stop_reason + (f": {e.stop_note}" if e.stop_note else "")
        return " | ".join(p for p in (e.id, e.state, f"at step {e.step} of {len(e.steps)}",
                                      why) if p)
    if current is None:
        where, when = f"all {len(e.steps)} steps behind", ""
    else:
        where = f"step {current.n} of {len(e.steps)} ({current.type})"
        when = (f"due since {current.due:%Y-%m-%d}" if current.state == "due" and current.due
                else "waiting for its day" if e.state == "active" else "")
    when = e.stop_note or when
    return " | ".join(p for p in (e.id, e.state, where, when) if p)


def _enrolment_texts(root: Path, e) -> list[str]:
    from hermitcrm import outreach

    lines = [f"{e.id} | {e.state} | {e.record} | {e.name or e.sequence} ({e.language})"]
    for s in e.steps:
        head = f"step {s.n} {s.type}" + (f" ({s.mode})" if s.mode else "")
        head += f": {s.state}" + (f", {s.note}" if s.note else "")
        if s.title:
            head += f": {s.title}"
        lines.append("")
        lines.append(head)
        item = outreach.get_item(root, s.item) if s.item else None
        if item is not None:
            lines.append(f"  {item.id} ({item.state})")
            if item.channel == "email":
                lines.append(f"  Subject: {item.subject}")
            lines += ["  " + line if line else "" for line in item.body.rstrip("\n").split("\n")]
            if item.pitch:
                lines.append("  After they accept:")
                lines += ["  " + line if line else ""
                          for line in item.pitch.rstrip("\n").split("\n")]
    return lines


def cmd_sequence(store: Store, root: Path, config: dict, args) -> tuple[str, int]:
    """`hermitcrm sequence ...`. A refusal is one line, `error: <why>`, exit 1."""
    from hermitcrm import outreach, sequences, suppress

    try:
        return _cmd_sequence(store, root, config, args)
    except (sequences.SequenceError, outreach.OutreachError, suppress.SuppressError) as exc:
        return (f"error: {exc}", 1)


def _cmd_sequence(store: Store, root: Path, config: dict, args) -> tuple[str, int]:
    from hermitcrm import enrolments, outreach, seqrun, sequences

    action = args.action
    if action == "list":
        library = sequences.load(root, config)
        lines = [f"{s.id} | {s.name} | {len(s.steps)} step{'s' if len(s.steps) != 1 else ''}: "
                 f"{', '.join(st.type for st in s.steps)}"
                 for s in sorted(library.sequences.values(), key=lambda s: s.id)]
        lines += [f"problem: {p}" for p in library.problems]
        return ("\n".join(lines) or "no sequences", 0)
    if action == "validate":
        problems = sequences.validate(root)
        return ("\n".join(problems), 1) if problems else (f"{sequences.FILENAME} is fine", 0)
    if action == "enrol":
        asked = list(args.contact) + [r for r in args.anyway if r not in args.contact]
        if not asked:
            return ("error: name a contact with --contact company/contact", 1)
        plan = seqrun.preview(store, args.sequence, asked, anyway=args.anyway, config=config)
        lines = []
        for row in plan.rows:
            dates = ", ".join(f"step {n} {_day(d)}" for n, d in sorted(row.dates.items()))
            lines.append(f"in: {row.record} ({row.language}; earliest: {dates})")
            lines += [f"  skips step {n}: {why}" for n, why in sorted(row.skipped.items())]
            lines += [f"  note: {w}" for w in row.warnings]
        for row in plan.left_out:
            lines.append(f"out: {row.record}: {row.reason}"
                         + (" (--anyway lifts this)" if row.overridable else ""))
        outlook = seqrun.connect_outlook(store, plan, config, store.now())
        if outlook:
            lines.append(f"note: {outlook}")
        if args.dry_run or not plan.rows:
            if not plan.rows:
                lines.append("nobody to enrol")
            return ("\n".join(lines), 0 if plan.rows or args.dry_run else 1)
        made = seqrun.enrol(store, plan)
        lines += [f"enrolled: {e.id}" for e in made]
        if any(e.state == "review" for e in made):
            lines.append("They wait in review: read the texts (hermitcrm sequence review "
                         "<id>), then hermitcrm sequence approve <id>.")
        if any(e.state == "preparing" for e in made):
            lines.append("Their AI steps are drafted in the app: Sequences > Review > "
                         "Prepare again.")
        return ("\n".join(lines), 0)
    if action == "review":
        if not args.enrolment:
            waiting = [e for e in enrolments.every(root) if e.state == "review"]
            return ("\n".join(f"{e.id} | {e.record} | {e.name or e.sequence}" for e in waiting)
                    or "nothing to review", 0)
        e = enrolments.get(root, args.enrolment)
        if e is None:
            return (f"error: no enrolment {args.enrolment!r}", 1)
        return ("\n".join(_enrolment_texts(root, e)), 0)
    if action == "approve":
        lines, code = [], 0
        for eid in args.enrolment:
            try:
                e = seqrun.approve(store, eid)
            except sequences.SequenceError as exc:
                lines.append(f"error: {eid}: {exc}")
                code = 1
                continue
            lines.append(f"approved: {e.id}")
            lines += seqrun.run(root, store=store, only=e.id)
        return ("\n".join(lines), code)
    if action == "reapprove":
        from hermitcrm.send import _address
        changed = seqrun.changed_items(store, args.enrolment)
        if args.yes is None and changed:
            from hermitcrm.mailboxes import from_line
            from hermitcrm.store import load_config
            config = load_config(root)
            lines = []
            for item in changed:
                sender = from_line(config, item)        # "" without a mailboxes list
                lines += [f"{item.id}", f"To: {_address(store, item)}",
                          *([sender] if sender else []),
                          f"Subject: {item.subject}", item.body.rstrip("\n"), ""]
            n = len(changed)
            code = seqrun.shown_code(store, changed)
            lines.append(f"{n} text{'s' if n != 1 else ''} changed outside the app. Read "
                         f"{'them' if n != 1 else 'it'}, then approve with: hermitcrm "
                         f"sequence reapprove {args.enrolment} --yes {code}")
            return ("\n".join(lines), 1)
        if not changed:
            e = seqrun.reapprove(store, args.enrolment)       # checks the id and the state
            hint = (f"; resume it with hermitcrm sequence resume {e.id}"
                    if e.state == "paused" else "")
            return (f"nothing changed outside the app; {e.id} is {e.state}{hint}", 0)
        e = seqrun.reapprove(store, args.enrolment, shown=args.yes)
        n = len(changed)
        lines = [f"approved again: {e.id} ({n} text{'s' if n != 1 else ''})"]
        if e.state == "paused":
            blocked = seqrun._crm_refusal(store, e)
            lines.append(f"still paused: {e.stop_note}" + ("" if blocked else
                         f"; resume it with hermitcrm sequence resume {e.id}"))
        else:
            lines += seqrun.run(root, store=store, only=e.id)
        return ("\n".join(lines), 0)
    if action == "decline":
        e = seqrun.decline(store, args.enrolment, args.reason, args.note)
        return (f"declined: {e.id}", 0)
    if action in ("pause", "resume"):
        if args.all:
            done = (seqrun.pause_all(store, args.note) if action == "pause"
                    else seqrun.resume_all(store, args.note))
            word = "paused" if action == "pause" else "resumed"
            return (f"{word} {len(done)} enrolment{'s' if len(done) != 1 else ''}", 0)
        if not args.enrolment:
            return ("error: name the enrolment, or --all", 1)
        if action == "pause":
            e = seqrun.pause(store, args.enrolment, args.note)
            return (f"paused: {e.id}", 0)
        e = seqrun.resume(store, args.enrolment)
        return ("\n".join([f"resumed: {e.id}", *seqrun.run(root, store=store, only=e.id)]), 0)
    if action == "stop":
        e = seqrun.stop(store, args.enrolment, "manual", args.note)
        return (f"stopped: {e.id}", 0)
    if action == "move":
        tries = seqrun.open_tries(store, args.enrolment) if args.checked is not None else []
        code = seqrun.tries_code(tries)
        if tries and args.checked != code:
            lines = [f"step {i.step}: {i.id}, Message-ID {i.message_id}, tried from mailbox "
                     f"{i.mailbox or 'default (send_from, before the list)'}" for i in tries]
            n = len(tries)
            lines.append(f"{n} tr{'ies' if n != 1 else 'y'} to send may have gone out. Look in "
                         "Sent of that mailbox yourself; only if it is not there, put "
                         f"{'them' if n != 1 else 'it'} back and move with: hermitcrm sequence "
                         f"move {args.enrolment} --mailbox {args.mailbox} --checked {code}")
            return ("\n".join(lines), 1)
        moved: list[str] = []
        e = seqrun.move_mailbox(store, args.enrolment, args.mailbox, checked=bool(tries),
                                report=moved, shown=code if tries else None)
        lines = [f"moved: {e.id} to " + moved[0].removeprefix("moved to "), *moved[1:]]
        if seqrun.changed_items(store, e.id):
            lines.append(f"then: hermitcrm sequence reapprove {e.id}")
        lines += seqrun.run(root, store=store, only=e.id)
        return ("\n".join(lines), 0)
    if action in ("done", "skip"):
        before = enrolments.get(root, args.enrolment)
        e = seqrun.step_done(store, args.enrolment, skipped=action == "skip", note=args.note)
        n = before.step if before is not None else e.step - 1
        lines = [f"step {n} {'skipped' if action == 'skip' else 'done'}"]
        lines += seqrun.run(root, store=store, only=e.id)
        return ("\n".join(lines), 0)
    if action == "status":
        every = [e for e in enrolments.every(root) if e.is_open]
        return ("\n".join(_enrolment_status(e) for e in every) or "no open enrolments", 0)
    if action == "show":
        e = enrolments.get(root, args.enrolment)
        if e is None:
            return (f"error: no enrolment {args.enrolment!r}", 1)
        lines = [_enrolment_status(e)]
        for s in e.steps:
            parts = [f"step {s.n}", s.type + (f" ({s.mode})" if s.mode else ""), s.state]
            if s.due:
                parts.append(f"due {s.due:%Y-%m-%d}")
            if s.done:
                parts.append(f"{'skipped' if s.state == 'skipped' else 'done'} {s.done:%Y-%m-%d}")
            if s.item:
                item = outreach.get_item(root, s.item)
                parts.append(f"{s.item} ({item.state if item else 'missing'})")
            if s.note:
                parts.append(s.note)
            lines.append("  " + " | ".join(parts))
        if e.stop_reason:
            lines.append(f"stopped: {e.stop_reason}" + (f" ({e.stop_note})" if e.stop_note else ""))
        return ("\n".join(lines), 0)
    if action == "run":
        lines = seqrun.run(root, store=store, dry_run=args.dry_run)
        failed = any(": error: " in line or line.startswith("error:") for line in lines)
        return ("\n".join(lines) or "nothing to do", 1 if failed else 0)
    return (f"error: unknown action {action}", 1)


def cmd_outreach_send(store: Store, root: Path, config: dict, args) -> tuple[str, int]:
    """`hermitcrm outreach schedule|unschedule|send-now|retry|front`."""
    from hermitcrm import outreach, send, sendqueue, suppress

    action = args.action
    try:
        if action == "schedule":
            if not args.ids and not args.all_ready:
                return ("name the items to schedule, or use --all-ready (hermitcrm outreach "
                        "list --state ready)", 1)
            result = (sendqueue.schedule_all_ready(store, dry_run=args.dry_run)
                      if args.all_ready else
                      sendqueue.schedule(store, args.ids, dry_run=args.dry_run))
            head = ("Proposed times (nothing was written):" if args.dry_run else
                    f"Scheduled {len(result.scheduled)}:")
            lines = [head, *result.lines(store)] if (result.scheduled or result.refused) else [
                "Nothing to schedule."]
            return ("\n".join(lines), 0 if result.scheduled or args.dry_run else 1)
        if action == "unschedule":
            item = sendqueue.unschedule(store, args.id)
            return (f"{item.id} is back to ready.", 0)
        if action == "retry":
            item = sendqueue.retry(store, args.id)
            return (f"{item.id} is ready again; schedule it or send it now.", 0)
        if action == "front":
            item = sendqueue.move_to_front(store, args.id)
            return (f"{item.id} goes out next: {item.send_at:%a %d %b %H:%M}.", 0)
        if action == "opt-out":
            company, _, contact = args.record.partition("/")
            return (sendqueue.opt_out(store, company, contact), 0)
        out = send.send_now(store, args.id)
    except (outreach.OutreachError, send.SendError, suppress.SuppressError) as exc:
        return (str(exc), 1)
    text = f"{out.kind}: {out.item.id}" + (f" ({out.detail})" if out.detail else "")
    text += "".join(f"\nWarning: {w}" for w in out.warnings)
    return (text, 0 if out.done else 1)


def cmd_learn(store: Store, root: Path, config: dict, args, enricher=None) -> tuple[str, int]:
    """`hermitcrm learn report|status|run|import|accept|reject|retire|move|suggest|apply`."""
    from hermitcrm import learning, outreach
    from hermitcrm.enrich import EnrichError

    action = args.action
    approach = getattr(args, "approach", "") or ""
    try:
        if action in ("report", "status", "run", "import", "retire", "move", "exemplars"):
            approach = approach or learning.default_approach(root)
            if not approach:
                return ("No approach in MESSAGING.md yet (hermitcrm playbook).", 1)
        if action == "report":
            return (_learn_report(store, config, approach), 0)
        if action == "status":
            st = learning.status(store, approach, config)
            lines = [f"Approach: {approach}", st.banner,
                     f"Lessons: {st.lessons}",
                     f"Distill mode: {st.mode}",
                     "Last run covers up to: " + (st.watermark or "never run")]
            lines.append(f"Cards a run would send: {len(st.cards)}"
                         + (f" (prompt {st.prompt_chars} characters, about {st.tokens} tokens)"
                            if st.cards else " (nothing new to learn from)"))
            lines.append(f"Pending proposals: {len(st.pending)}")
            lines += [f"- {p.id} [{p.op} / {p.part}] {p.text or '(retire)'}"
                      for p in st.pending]
            return ("\n".join(lines), 0)
        if action == "run":
            if learning.mode(config) != "handoff" and enricher is None:
                enricher = outreach.default_enricher(config, "strong")
            result = learning.run(store, approach, enricher, config)
            if result.status == "skipped":
                return (f"Skipped: {result.message}.", 0)
            if result.status == "handoff":
                return (f"{result.message}\nEvidence pack: {result.path}\nNext: have your "
                        f"agent answer it into learning/proposals.json, then run "
                        f"`hermitcrm learn import --approach \"{approach}\"`.", 0)
            return ("\n".join(_learn_result(result)), 0)
        if action == "import":
            return ("\n".join(_learn_result(learning.import_proposals(store, approach))), 0)
        if action == "accept":
            p = learning.accept(store, args.id, text=args.text)
            return (f"Accepted {p.id}: {p.op} in {p.part}: {p.text or '(retired)'}", 0)
        if action == "reject":
            p = learning.reject(store, args.id)
            return (f"Rejected {p.id}; it will not be proposed again.", 0)
        if action == "retire":
            x = learning.retire(store, approach, args.lesson)
            return (f"Retired {x.id}: {x.text}", 0)
        if action == "move":
            x = learning.move(store, approach, args.lesson, args.part)
            return (f"Moved {x.id} to {x.part}: {x.text}", 0)
        if action == "exemplars":
            return (_learn_exemplars(store, config, approach, args.item), 0)
        if action in ("pin", "exclude", "unmark"):
            from hermitcrm import exemplars
            e = exemplars.set_mark(store, args.id, "clear" if action == "unmark" else action,
                                   config)
            return (f"{e.id}: {e.mark or 'no mark'} ({e.label}).", 0)
        sigs = learning.signals(store, "", config)
        if action == "suggest":
            found = learning.suggestions(store, sigs, config)
            if not found:
                return ("No suggestions yet: they appear when the same edit keeps coming "
                        "back.", 0)
            return ("\n".join(f"{s.id}: {s.text}" for s in found), 0)
        s = learning.accept_suggestion(store, args.id, config, sigs)
        return (f"Applied {s.id}: {s.kind} = {s.proposed}", 0)
    except (learning.LearningError, EnrichError, outreach.OutreachError) as exc:
        return (str(exc), 1)


def _learn_result(result) -> list[str]:
    lines = [result.message + "."]
    lines += [f"- {p.id} [{p.op} / {p.part}] {p.text or '(retire)'}" for p in result.proposals]
    lines += [f"Dropped: {x}" for x in result.problems]
    if result.proposals:
        lines.append("Next: hermitcrm learn accept ID  (or reject ID). Nothing has changed yet.")
    return lines


def _learn_exemplars(store: Store, config: dict, approach: str, item_id: str) -> str:
    """The exemplar index of an approach, and with an item id the examples its
    prompt would show and why. No AI, no writes."""
    from hermitcrm import exemplars, learning, outreach

    sigs = learning.signals(store, approach, config)
    found = exemplars.index(store, approach, config, sigs)
    setting = exemplars.mode(config)
    lines = [f"Approach: {approach}",
             f"Setting learning_exemplars = {setting}"
             + ("" if setting != "off" else " (examples are not added to prompts; set it to "
                "corrections, outcomes or both in config.toml)"),
             f"Exemplars: {sum(1 for e in found if e.kind == 'outcome')} outcome, "
             f"{sum(1 for e in found if e.kind == 'correction')} correction; "
             f"{sum(1 for e in found if e.mark == 'pin')} pinned, "
             f"{sum(1 for e in found if e.mark == 'exclude')} excluded"]
    lines += [f"  {e.id}  {e.label}  score {e.score:.2f}  {e.contact}"
              + (f"  [{e.mark}]" if e.mark else "") for e in found]
    if not found:
        lines.append("  none yet: they come from edited drafts and from messages that got a "
                     "positive reply, a deal or a win")
    if item_id:
        item = outreach.get_item(store.root, item_id)
        if item is None:
            return f"No outreach item {item_id!r} (hermitcrm outreach list)."
        kinds = exemplars.MODE_KINDS[setting] or exemplars.KINDS
        picked = exemplars.pick(store, exemplars.query_of_item(store, item, config), config,
                                kinds, sigs=sigs)
        lines += ["", f"Prompt block for {item.id}"
                  + ("" if setting != "off" else " (if the setting were both)")
                  + f" - phase {picked.phase}, {picked.pool} to choose from:"]
        if not picked.choices:
            lines.append(f"  none: {picked.why_none}")
        for c in picked.choices:
            lines.append(f"  {c.exemplar.id}: relevance {c.relevance}, rank {c.rank}"
                         + (f" ({c.reason})" if c.reason else ""))
        if picked.choices:
            lines += ["", picked.block, "", f"About {picked.tokens} tokens added to the prompt."]
    return "\n".join(lines)


def _learn_report(store: Store, config: dict, approach: str) -> str:
    from hermitcrm import learning

    sigs = learning.signals(store, approach, config)
    ph = learning.phase(learning.counts(sigs), config, approach)
    lines = [f"Approach: {approach}", learning.banner(ph), ""]
    stats = learning.trend(sigs)
    lines.append("Efficiency")
    if stats:
        lines += [f"  {b.batch}: {b.drafts} drafts, median edit "
                  f"{learning._num(b.median_edit_words)} words, {b.ready_without_edit} "
                  f"approved unchanged ({round(b.rate * 100)}%)" for b in stats]
        lines.append("  " + (learning.since_line(stats) or "too few batches for a trend"))
    else:
        lines.append("  no reviewed drafts yet")
    lines += ["", "Feature patterns (last 10 reviewed drafts)"]
    found = learning.patterns(sigs)
    lines += [f"  {p.text}" for p in found] or ["  none yet"]
    lines += ["", "Outcome rates (sent items; smoothed)"]
    for dim in learning.DIMENSIONS:
        rows = learning.rates(sigs, dim)
        lines.append(f"  by {dim}:")
        for r in rows:
            lines.append(f"    {r.value}: n={r.n}"
                         + (" (too few)" if r.too_few else "")
                         + f", score {r.score}")
        if not rows:
            lines.append("    nothing sent yet")
    lines += ["", "Style features (one row per edited draft)"]
    table = learning.feature_table(sigs)
    for r in table:
        flags = [n for n, v in (("opening", r.opening_changed), ("subject", r.subject_changed),
                                ("finding removed", r.finding_removed),
                                ("sign-off", r.signoff_changed),
                                ("greeting", r.greeting_changed),
                                ("situational", r.situational)) if v]
        lines.append(f"  {r.item_id} {r.contact}: words {r.words_delta:+d}, sentences "
                     f"{r.sentences_delta:+d}, questions {r.questions_delta:+d}, gaps "
                     f"filled {r.gaps_filled}, edit {r.edit_words} words"
                     + (f"; {', '.join(flags)}" if flags else "")
                     + (f"; tags {', '.join(r.tags)}" if r.tags else ""))
    if not table:
        lines.append("  no edited drafts yet")
    return "\n".join(lines)


def cmd_help(topic: str = "") -> tuple[str, int]:
    """The help page as Markdown; the index plus the topic list without a topic."""
    from hermitcrm import help as helpdocs

    names = ", ".join(helpdocs.topics())
    if not topic:
        text = helpdocs.read("index") or ""
        return (text.rstrip("\n") + f"\n\nTopics: {names}\nUse: hermitcrm help <topic>\n", 0)
    text = helpdocs.read(topic)
    if text is None:
        return (f"unknown help topic {topic!r}. Topics: {names}\n", 2)
    return (text, 0)


def main(argv: list[str] | None = None, root: Path | None = None, stdin=None) -> int:
    for key, value in list(os.environ.items()):  # OWNCRM_* from before the rename
        if key.startswith("OWNCRM_"):
            os.environ.setdefault("HERMITCRM_" + key[len("OWNCRM_"):], value)
    parser = _build_parser()
    args = parser.parse_args(argv)
    stdin = stdin or sys.stdin

    if args.command == "init":
        text, code = cmd_init(args.dir, demo=args.demo)
        print(text, file=sys.stderr if code else sys.stdout)
        if code == 0 and not args.no_setup and stdin.isatty():
            cmd_setup(Path(args.dir).expanduser().resolve())
        return code

    if args.command == "help":  # needs no data folder
        text, code = cmd_help(args.topic)
        print(text, end="", file=sys.stderr if code else sys.stdout)
        return code

    if root is None:
        try:
            root = resolve_data_dir(args.data)
        except NotDataFolder as exc:
            if args.command != "doctor":
                print(exc, file=sys.stderr)
                return 2
            root = Path(args.data or os.environ.get("HERMITCRM_DATA") or Path.cwd())
    root = Path(root)

    if args.command == "backup":  # before migrations: a backup never changes the data
        return cmd_backup(root, args)

    if args.command != "doctor":
        # An agent may write keys into config.toml (task types, outcomes). A typo
        # there stopped every command, `check` included, with a traceback.
        try:
            load_config(root)
        except tomllib.TOMLDecodeError as exc:
            from hermitcrm import adjust
            print(adjust._toml_problem("config.toml", exc), file=sys.stderr)
            print("Fix that line (or ask your agent to), then run the command again.",
                  file=sys.stderr)
            return 1 if args.command == "check" else 2

    if args.command == "export":  # before migrations: an export only reads
        text, code = cmd_export(root, args.format, args.profile, args.excel, args.output)
        if text:
            print(text, file=sys.stderr if code or args.output == "-" else sys.stdout)
        return code

    if args.command == "doctor":  # before migrations: report, never change the folder
        from hermitcrm import doctor
        text, code = doctor.report(doctor.run_checks(root, online=args.online))
        print(text)
        return code

    try:
        if args.command == "migrate" and args.dry_run:
            print(migrations.dry_run(root))
            return 0
        note = migrations.ensure_current(root)
        # Only when asked: a /hermit skill deleted on purpose stays deleted otherwise.
        fixed = migrations.repair(root) if args.command == "migrate" else ""
    except migrations.FormatTooNew as exc:
        print(exc, file=sys.stderr)
        return 2
    if args.command == "migrate":
        print("\n".join(line for line in (note, fixed) if line)
              or f"Data format {migrations.current_format(root)} is current.")
        return 0
    if note:
        print(note, file=sys.stderr)

    if args.command == "serve":
        cmd_serve(root, port=args.port, host=args.host)
        return 0

    if args.command == "setup":
        return cmd_setup(root)

    if args.command == "schedule":
        return cmd_schedule(root, args.action, at=args.at, serve=args.serve,
                            backup=not args.no_backup, backup_every=args.backup_every,
                            send=args.send)

    if args.command == "send" and args.action in ("due", "test"):
        text, code = cmd_send(None, root, load_config(root), args)   # no store: a tick is cheap
        print(text, file=sys.stderr if code else sys.stdout)
        return code

    if args.command == "check":
        # config.toml first: a value of the wrong kind (`outcomes = 5`) or a
        # file that does not parse stops the store being built, and a line
        # that names the problem is worth more than a traceback.
        try:
            store = build_store(root)
        except Exception as exc:
            from hermitcrm import adjust
            lines = adjust.validate_config(root) or [
                f"config.toml: file: cannot be used ({type(exc).__name__}: {exc})"]
            print("\n".join(lines))
            return 1
    else:
        store = build_store(root)

    if args.command == "mcp":
        return cmd_mcp(root, store, stdin=stdin)

    if args.command == "brief":
        print(cmd_brief(root, store, args.days))
        return 0

    if args.command == "followups":
        print(cmd_followups(store, load_config(root), args.reply_after, args.nudge_after))
        return 0

    if args.command == "keep-in-touch":
        print(cmd_keep_in_touch(store, load_config(root), args.after))
        return 0

    if args.command == "digest":
        text = cmd_digest(store, args.days)
        print(text)
        return 0

    if args.command == "attach":
        store.on_write = _writer(store, root, load_config(root))
        text, code = cmd_attach(store, args.company, args.files, contact=args.contact,
                                to=args.to, note=args.note)
        print(text, file=sys.stderr if code else sys.stdout)
        return code

    if args.command == "attachments":
        text, code = cmd_attachments(store, args.company)
        print(text)
        return code

    if args.command == "folders":
        text, code = cmd_folders(store, load_config(root), create=args.create,
                                 stage_names=args.stage, every=args.every)
        print(text, file=sys.stderr if code else sys.stdout)
        return code

    if args.command == "show":
        text = cmd_show(store, args.slug, bodies=args.bodies, all_bodies=args.all_bodies)
        print(text)
        return 1 if store.get(args.slug) is None else 0

    if args.command == "rebuild":
        config = load_config(root)
        gitops = GitOps(root, push_enabled=config["push_enabled"],
                        remote=config.get("remote", "origin"))
        text = cmd_rebuild(store, gitops)
        print(text)
        return 0

    if args.command == "check":
        text, code = cmd_check(store)
        print(text)
        return code

    if args.command == "playbook":
        gitops = GitOps(root, push_enabled=False)
        text, code = cmd_playbook(root, args.action, dry_run=args.dry_run,
                                  commit=gitops.commit)
        print(text, end="" if text.endswith("\n") else "\n")
        return code

    if args.command == "undo":
        text, code = cmd_undo(store, args.sha)
        print(text, file=sys.stderr if code else sys.stdout)
        if code == 0:
            config = load_config(root)
            GitOps(root, push_enabled=config["push_enabled"],
                   remote=config.get("remote", "origin")).push_async()
        return code

    if args.command == "report":
        config = load_config(root)
        try:
            text = cmd_report(store, days=args.days, start=args.start, end=args.end,
                              md=args.md, window_days=int(config["message_window_days"]))
        except ValueError as exc:
            print(exc)
            return 2
        print(text, end="")
        return 0

    if args.command == "backfill-history":
        if args.apply:
            store.on_write = _writer(store, root, load_config(root))
        print(cmd_backfill_history(store, apply=args.apply))
        return 0

    if args.command == "bcc":
        config = load_config(root)
        if args.apply:
            store.on_write = _writer(store, root, config)
        print(f"{datetime.now():%Y-%m-%d %H:%M} hermitcrm bcc{' --apply' if args.apply else ''}")
        text, code = cmd_bcc(store, root, config, apply=args.apply, eml=args.eml)
        print(text)
        if code == 0 and args.apply:
            _reload_server(config)
        return code

    if args.command in ("calendar", "sync"):
        config = load_config(root)
        if args.apply:
            store.on_write = _writer(store, root, config)
        print(f"{datetime.now():%Y-%m-%d %H:%M} hermitcrm {args.command}"
              f"{' --apply' if args.apply else ''}")
        if args.command == "calendar":
            text, code = cmd_calendar(store, root, config, apply=args.apply, ics=args.ics)
        else:
            text, code = cmd_sync(store, root, config, apply=args.apply)
        print(text)
        if code == 0 and args.apply:
            _reload_server(config)
        return code

    if args.command == "routines":
        config = load_config(root)
        writes = args.action in ("on", "off") or (args.action == "run" and args.apply)
        if writes:
            store.on_write = _writer(store, root, config)
        text, code = cmd_routines(store, root, config, action=args.action or "list",
                                  name=args.name, apply=args.apply, try_ai=args.try_ai)
        print(text)
        if writes:
            _reload_server(config)
        return code

    if args.command == "send":
        config = load_config(root)
        store.on_write = _writer(store, root, config)
        text, code = cmd_send(store, root, config, args)
        print(text, file=sys.stderr if code else sys.stdout)
        return code

    if args.command == "sequence":
        config = load_config(root)
        if args.action not in ("list", "validate", "review", "status", "show"):
            store.on_write = _writer(store, root, config)
        text, code = cmd_sequence(store, root, config, args)
        print(text, file=sys.stderr if code else sys.stdout)
        return code

    if args.command == "outreach":
        config = load_config(root)
        if args.action in ("build", "ready", "unready", "sent", "skip", "schedule",
                           "unschedule", "send-now", "retry", "front", "opt-out",
                           "followup-done"):
            store.on_write = _writer(store, root, config)
        if args.action in ("schedule", "unschedule", "send-now", "retry", "front", "opt-out"):
            text, code = cmd_outreach_send(store, root, config, args)
            print(text, file=sys.stderr if code else sys.stdout)
            return code
        text, code = cmd_outreach(store, root, config, args)
        print(text, file=sys.stderr if code else sys.stdout)
        return code

    if args.command == "learn":
        config = load_config(root)
        if args.action not in ("report", "status", "suggest"):
            store.on_write = _writer(store, root, config)
        text, code = cmd_learn(store, root, config, args)
        print(text, file=sys.stderr if code else sys.stdout)
        return code

    if args.command == "sample":
        store.on_write = _writer(store, root, load_config(root))
        text, code = cmd_sample(store, args.action)
        print(text, file=sys.stderr if code else sys.stdout)
        return code

    if args.command == "tasks":
        if args.action in ("add", "done"):
            store.on_write = _writer(store, root, load_config(root))
        text, code = cmd_tasks(store, args, head=lambda: GitOps(root).last_commit_sha() or "")
        print(text, file=sys.stderr if code else sys.stdout)
        return code

    if args.command == "add":
        store.on_write = _writer(store, root, load_config(root))
        text, code = cmd_add(store, args, stdin=stdin)
        print(text, file=sys.stderr if code else sys.stdout)
        return code

    if args.command == "set":
        text, code = cmd_set(store, args)
        print(text, file=sys.stderr if code else sys.stdout)
        if code == 0 and args.apply:
            _reload_server(load_config(root))
        return code

    if args.command == "stages":
        config = load_config(root)
        text, code = cmd_stages(store, root, config, args)
        print(text, file=sys.stderr if code else sys.stdout)
        if code == 0 and getattr(args, "apply", False):
            _reload_server(load_config(root))
        return code

    if args.command in ("import", "enrich", "fetch"):
        config = load_config(root)
        if args.apply:
            store.on_write = _writer(store, root, config)
        if args.command == "import":
            from hermitcrm.models import ValidationError
            try:
                mapping = parse_map_args(args.map)
            except ValueError as exc:
                parser.error(str(exc))
            try:
                print(cmd_import(store, args.file, apply=args.apply, mode=args.mode,
                                 mapping=mapping))
            except ValidationError as exc:
                print("import failed: " + "; ".join(f"{k}: {v}" for k, v in exc.errors.items()))
                return 1
            return 0
        if args.command == "fetch":
            text, code = cmd_fetch(store, args.slug, url=args.url, apply=args.apply)
            print(text)
            return code
        enricher = Enricher(provider=config.get("enrich_provider", "auto"),
                            command=config.get("enrich_command", ""),
                            model=config.get("enrich_model", ""),
                            timeout=config.get("enrich_timeout", 180))
        if not enricher.available:
            print(f"enrichment unavailable: {enricher.unavailable_reason()}")
            return 1
        text, code = cmd_enrich(store, enricher, args.slug, contact=args.contact,
                                apply=args.apply)
        print(text)
        return code

    parser.error(f"unknown command {args.command!r}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
