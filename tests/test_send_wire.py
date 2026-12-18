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

"""`hermitcrm --data <dir> send due` over real sockets, in a fresh process, the way
launchd runs it every 3 minutes: what phase 5's live test was meant to prove, with a
Gmail-shaped SMTP and IMAP server on 127.0.0.1 (tests/wire_servers.py) in place of
Gmail. The tick is the real argv run by tests/wire_launch.py, which only fakes the
clock, points port 993 at the test IMAP server and guards against anything that is
not loopback or that touches the OS secret store (exit 97, asserted never to happen).

Setting up items and enrolments is done in this process with the usual helpers;
only the ticks (and `send status` / `send resume`) go over the wire. Two mailboxes:
`a` (the heir, the account of send_from) and `b`. Every company, person, address and
password is made up, on example.com or example.org. Skipped without the openssl CLI."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path

import pytest
from outreach_fakes import git
from send_fakes import make_folder, ready_item
from sequence_fakes import OPT_OUT, prepare, write_trial
from wire_servers import (ALL, SENT, ImapServer, MailWorld, SmtpServer, make_cert,
                          reply_mail)

from hermitcrm import enrolments, mailboxes, mailscan, outreach, secrets, send, sendqueue, seqrun
from hermitcrm.setup import set_config_values
from hermitcrm.store import load_config

pytestmark = pytest.mark.skipif(shutil.which("openssl") is None, reason="needs the openssl CLI")

LAUNCH = Path(__file__).with_name("wire_launch.py")
GUARD_EXIT = 97
MON = datetime(2026, 10, 19, 9, 0)                 # a Monday
A_USER, B_USER = "sam@mail.example.com", "kim@example.com"
A_PASSWORD, B_PASSWORD = "aaaa bbbb cccc dddd", "bbbb cccc dddd eeee"
ADDRESSES = ["sam@example.com", "sam@mail.example.com", "kim@example.com"]
BODY = ("Hi Pat,\n\nThe second office this autumn caught my eye. Where does it hurt most "
        "right now: pipeline, conversion or deal size?\n\nSam\n\n" + OPT_OUT + "\n")
STAMP = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d ")
GAP = timedelta(minutes=3)                         # the launchd interval, and the min gap

# Two emails: the follow-up answers the first (thread "reply", no subject of its own).
FOLLOW = '''
[[sequence]]
id = "follow"
name = "Follow: email, email"
pool = "bpool"

  [[sequence.step]]
  type = "email"
  wait_days = 0
  text = "template"
  subject = "A question about {company}"
  body = "Hi {first},\\n\\nHow does {company} handle onboarding today?\\n\\n{owner_first_name}\\n"

  [[sequence.step]]
  type = "email"
  wait_days = 1
  text = "template"
  body = "Hi {first},\\n\\nDid my note about {company} reach you?\\n\\n{owner_first_name}\\n"
'''
# Three emails, a day apart, so a stop after step 2 is visible on step 3.
THREE = FOLLOW.replace('id = "follow"', 'id = "three"') + '''
  [[sequence.step]]
  type = "email"
  wait_days = 1
  text = "template"
  body = "Hi {first},\\n\\nIs onboarding at {company} on your list this quarter?\\n\\n{owner_first_name}\\n"
'''


@dataclass
class Tick:
    lines: list[str]          # stdout, without the time stamp each line starts with
    stderr: str


class Wire:
    """A data folder wired to the two loopback servers, and the launcher to run it."""

    def __init__(self, tmp_path: Path, header_mode: str = "find", scan_minutes: int = 3,
                 b: dict | None = None):
        self.tmp = tmp_path
        self.cert, key = make_cert(tmp_path)
        self.world = MailWorld(header_mode)
        self.world.add_user(A_USER, A_PASSWORD.replace(" ", ""))
        self.world.add_user(B_USER, B_PASSWORD.replace(" ", ""))
        self.smtp = SmtpServer(self.world, self.cert, key)
        self.imap = ImapServer(self.world, self.cert, key)
        self.home = tmp_path / "home"
        self.home.mkdir()
        self.marker = tmp_path / "guard-tripped.txt"
        boxes = [{"id": "a", "from": A_USER, "heir": True},
                 {"id": "b", "from": B_USER, **(b or {})}]
        self.root, self.store, _ = make_folder(tmp_path, {
            "send_enabled": True, "send_from": A_USER, "my_addresses": ADDRESSES,
            "send_window": "00:00-23:59",
            "send_days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
            "send_smtp_host": "localhost", "send_smtp_port": self.smtp.port,
            "send_imap_host": "localhost", "send_reply_scan_minutes": scan_minutes,
            "push_enabled": False, "mailboxes": boxes})
        prepare(self.root, self.store)
        # Every secret the run can ask for is in the folder's own file, so the OS store
        # is never asked (and the launcher makes asking it fail the test).
        for name, value in (("send_password", A_PASSWORD), ("send_password_a", A_PASSWORD),
                            ("send_password_b", B_PASSWORD)):
            secrets.set(name, value, self.root)
        self.commit("wire: setup")
        assert git(self.root, "remote").strip() == ""          # nothing can be pushed
        assert ".secrets.toml" not in git(self.root, "ls-files")
        self.settings = send.settings_from_config(load_config(self.root))
        roster = mailboxes.load(load_config(self.root), self.settings)
        self.box_settings = {b.id: mailboxes.settings_for(self.settings, b)
                             for b in roster.boxes}
        self.ticks: list[tuple[datetime, Tick]] = []

    # -- in-process setup

    def commit(self, message: str) -> None:
        git(self.root, "add", "-A")
        git(self.root, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit",
            "-qm", message, "--allow-empty")
        self.store.load()

    def companies(self, n: int, start: int = 1) -> list[tuple[str, str]]:
        """`n` companies, each on its own email domain (co<k>.example.org), with one
        contact; [(company, contact)]."""
        saved, self.store.on_write = self.store.on_write, None
        made = []
        try:
            for k in range(start, start + n):
                company = self.store.create_company(f"Fernhollow Works {k:02d}",
                                                    stage="prospect")
                person = self.store.create_contact(company.slug, "Pat", f"Example{k:02d}",
                                                   language="en", title="Head of Sales",
                                                   email=f"pat@co{k}.example.org")
                made.append((company.slug, person.slug))
        finally:
            self.store.on_write = saved
        self.commit("wire: companies")
        return made

    def queued(self, boxes: list[str], send_at: datetime) -> list[str]:
        """One ready item per box id, each to its own company and domain, scheduled
        and then given `send_at` (as if the planner had)."""
        who = self.companies(len(boxes))
        saved, self.store.on_write = self.store.on_write, None
        ids = []
        try:
            for n, (box, (company, contact)) in enumerate(zip(boxes, who), 1):
                item = ready_item(self.root, self.store, item_id=f"w{n:02d}", company=company,
                                  contact=contact, body=BODY, mailbox=box)
                ids.append(item.id)
        finally:
            self.store.on_write = saved
        self.commit("wire: items")
        result = sendqueue.schedule(self.store, ids, None, send_at - timedelta(hours=1))
        assert not result.refused, result.refused
        for i in ids:
            item = outreach.get_item(self.root, i)
            item.send_at = send_at
            outreach.write_item(self.root, item)
        self.commit("wire: times")
        return ids

    def enrol(self, sequence: str, text: str, who: tuple[str, str], now: datetime):
        write_trial(self.root, text)
        self.commit("wire: sequence")
        self.store.clock = lambda: now
        plan = seqrun.preview(self.store, sequence, ["/".join(who)], now=now)
        [e] = seqrun.enrol(self.store, plan, now=now)
        e = seqrun.approve(self.store, e.id, now=now)
        self.store.load()
        return e

    # -- over the wire

    def env(self, at: datetime) -> dict:
        drop = ("HERMITCRM_", "OWNCRM_", "CRM_", "GIT_", "XDG_", "SSL_CERT_")
        env = {k: v for k, v in os.environ.items() if not k.startswith(drop)}
        env.update(HOME=str(self.home), WIRE_NOW=f"{at:%Y-%m-%dT%H:%M}",
                   WIRE_IMAP_PORT=str(self.imap.port), WIRE_MARKER=str(self.marker),
                   SSL_CERT_FILE=str(self.cert))
        return env

    def launch(self, at: datetime, *argv: str) -> subprocess.CompletedProcess:
        """The launcher in a fresh process, as launchd would start it; nothing asserted."""
        return subprocess.run([sys.executable, str(LAUNCH), "--data", str(self.root), *argv],
                              cwd=self.tmp, env=self.env(at), capture_output=True, text=True,
                              timeout=60)

    def run(self, at: datetime, *argv: str) -> subprocess.CompletedProcess:
        proc = self.launch(at, *argv)
        tripped = self.marker.read_text(encoding="utf-8") if self.marker.exists() else ""
        assert proc.returncode != GUARD_EXIT and not tripped, f"a guard fired:\n{tripped}"
        assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr)
        assert self.world.errors == [] and self.world.unknown == [], (
            self.world.errors, self.world.unknown)
        self.store.load()
        return proc

    def tick(self, at: datetime) -> Tick:
        proc = self.run(at, "send", "due")
        out = Tick([STAMP.sub("", line) for line in proc.stdout.splitlines()], proc.stderr)
        self.ticks.append((at, out))
        return out

    def cli(self, at: datetime, *argv: str) -> str:
        return self.run(at, *argv).stdout

    # -- reading back

    def item(self, item_id: str) -> outreach.Item:
        return outreach.get_item(self.root, item_id)

    def mark_tried(self, box: str, at: datetime) -> None:
        """The box's reply scan has just been tried at `at`: it is not due this tick."""
        mailscan.mark_tried(self.root, self.box_settings[box], at)

    def walk(self, item_id: str, start: datetime, *, before=None, days: int = 4) -> datetime:
        """Tick from `start` until the item has left the queue for good (sent, or
        held and its enrolment no longer open): each day at the start time, and when
        it is queued, at its send time. `before(at)` runs before each tick. Returns
        the time of the tick that decided it."""
        at, end = start, start + timedelta(days=days)
        while at <= end:
            if before is not None:
                before(at)
            self.tick(at)
            item = self.item(item_id)
            if item.state in ("sent", "skipped", "failed"):
                return at
            e = enrolments.get(self.root, item.enrolment) if item.enrolment else None
            if item.state == "planned" and item.send_error and (e is None or not e.is_open):
                return at
            if item.state == "queued" and item.send_at is not None and item.send_at > at:
                at = item.send_at
            elif item.state == "queued":
                at += GAP
            else:                                     # not released yet: the next day
                at = datetime.combine((at + timedelta(days=1)).date(), start.time())
        raise AssertionError(f"{item_id} is still {self.item(item_id).state} after {days} days: "
                             + repr([(f"{t:%a %H:%M}", x.lines) for t, x in self.ticks]))

    def lines(self) -> list[str]:
        return [line for _, t in self.ticks for line in t.lines]

    def close(self) -> None:
        self.smtp.close()
        self.imap.close()


SECRET_PROGRAMS = {"security", "secret-tool"}


@pytest.fixture(autouse=True)
def no_os_secret_store(monkeypatch):
    """The in-process setup gets the launcher's guards too: asking the OS secret store
    (macOS Keychain, Secret Service), or starting `security` / `secret-tool`, fails
    the test at once. pytest.fail raises an exception outside `Exception`, so no
    `except Exception` in the app can swallow it."""
    def refuse(name):
        def fail(*args, **kwargs):
            pytest.fail(f"secrets.{name} was called in the test process: {args!r}")
        return fail

    for name in ("keychain_lookup", "secret_service_lookup", "os_store_save"):
        monkeypatch.setattr(secrets, name, refuse(name))

    real = subprocess.Popen

    class GuardedPopen(real):
        def __init__(self, args, *rest, **kwargs):
            first = args if isinstance(args, (str, bytes)) else (list(args) or [""])[0]
            name = os.path.basename(os.fsdecode(first).split()[0] if first else "")
            if name in SECRET_PROGRAMS:
                pytest.fail(f"the program {name!r} was started in the test process: {args!r}")
            super().__init__(args, *rest, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", GuardedPopen)


@pytest.fixture
def wire(tmp_path):
    made: list[Wire] = []

    def make(**kw) -> Wire:
        w = Wire(tmp_path, **kw)
        made.append(w)
        return w

    yield make
    for w in made:
        w.close()


def message_ids(world: MailWorld, login: str, folder: str) -> list[str]:
    return [str(m.headers["Message-ID"]) for m in world.folder(login, folder)]


# ------------------------------------------------------------------ the scenarios


def test_mail_goes_out_from_both_boxes_over_the_wire(wire):
    w = wire()
    ids = w.queued(["a", "b"], MON - timedelta(minutes=1))
    out = w.tick(MON)
    assert any(line.startswith("mailbox a: sent: w01") for line in out.lines), out
    assert any(line.startswith("mailbox b: sent: w02") for line in out.lines), out
    # Each box logged in over STARTTLS as its own user, once, with its own password.
    assert w.world.smtp_logins == [(A_USER, True), (B_USER, True)]
    (a_mail,), (b_mail,) = w.world.sent_by(A_USER), w.world.sent_by(B_USER)
    assert a_mail["From"] == f"Sam Example <{A_USER}>"
    assert b_mail["From"] == f"Sam Example <{B_USER}>"
    assert (a_mail["To"], b_mail["To"]) == ("pat@co1.example.org", "pat@co2.example.org")
    # The Date header is the launcher's clock (local time), not the real one.
    assert parsedate_to_datetime(a_mail["Date"]).astimezone().replace(tzinfo=None) == MON
    first, second = w.item(ids[0]), w.item(ids[1])
    assert (first.state, second.state) == ("sent", "sent")
    assert (a_mail["Message-ID"], b_mail["Message-ID"]) == (first.message_id,
                                                            second.message_id)
    # Each copy is in its own box's Sent Mail (and All Mail), not in the other's.
    assert message_ids(w.world, A_USER, SENT) == [first.message_id]
    assert message_ids(w.world, B_USER, SENT) == [second.message_id]
    assert message_ids(w.world, B_USER, ALL) == [second.message_id]
    smap = mailboxes.sent_map(w.store)
    assert (smap[first.sent_with], smap[second.sent_with]) == ("a", "b")
    # The IMAP side stayed read-only: EXAMINE, never SELECT, STORE or EXPUNGE.
    verbs = {cmd.split(" ")[0].upper() for _, cmd in w.world.commands}
    assert "EXAMINE" in verbs and not verbs & {"SELECT", "STORE", "EXPUNGE", "APPEND"}


def test_a_box_cap_holds_its_third_mail_and_not_the_other_boxes(wire):
    w = wire(b={"daily_cap": 2})
    ids = w.queued(["b", "b", "b", "a"], MON - timedelta(minutes=1))
    for k in range(4):                         # ticks 3 minutes apart, within the overdue limit
        w.tick(MON + k * GAP)
    states = {i: w.item(i).state for i in ids}
    b_ids = ids[:3]
    assert sorted(states[i] for i in b_ids) == ["queued", "sent", "sent"]
    assert states[ids[3]] == "sent"
    assert len(w.world.sent_by(B_USER)) == 2 and len(w.world.sent_by(A_USER)) == 1
    assert "mailbox b: today's cap of 2 is reached (2 sent); waiting" in w.lines()
    held = next(i for i in b_ids if states[i] == "queued")
    assert w.item(held).send_error == "" and not w.item(held).message_id
    assert not any("overdue" in line for line in w.lines()), w.lines()


@pytest.mark.parametrize("side", ["imap", "smtp"])
def test_a_refused_login_pauses_that_box_only(wire, side):
    """(imap) Google refuses b's IMAP login: the delivery-report scan, due while the
    queue is not empty, finds it before anything is sent, so b never even tries SMTP.
    (smtp) IMAP takes b's password but SMTP answers 535: b pauses at its send."""
    w = wire()
    a_id, b_id = w.queued(["a", "b"], MON - timedelta(minutes=1))
    table = w.world.imap_users if side == "imap" else w.world.smtp_users
    table[B_USER] = "wrong"
    out = w.tick(MON)
    state = send.SendState.load(w.root)
    assert not state.paused                                  # sending as a whole goes on
    assert state.boxes["b"]["kind"] == send.AUTH
    assert w.item(a_id).state == "sent" and len(w.world.sent_by(A_USER)) == 1
    b_item = w.item(b_id)
    assert b_item.state == "queued" and w.world.sent_by(B_USER) == []
    if side == "imap":
        assert (B_USER, False) in w.world.imap_logins
        assert "Invalid credentials" in state.boxes["b"]["message"]
        assert not any(user == B_USER for user, _ in w.world.smtp_logins)
        assert any(line.startswith("mailbox b: paused: ") for line in out.lines), out
    else:
        assert w.world.smtp_logins.count((B_USER, False)) == 1   # one try, not PLAIN then LOGIN
        assert "535 5.7.8 Username and Password not accepted" in state.boxes["b"]["message"]
        assert any(line.startswith(f"mailbox b: paused: {b_id}") for line in out.lines), out
    status = w.cli(MON + timedelta(minutes=1), "send", "status")
    [line] = [x for x in status.splitlines() if x.startswith("Mailbox b ")]
    assert "paused:" in line, status
    assert not any(x.startswith("Mailbox a ") and "paused" in x for x in status.splitlines())
    # Fixed at Google, resumed here: the next tick (within 20 minutes of its time) sends it.
    table[B_USER] = B_PASSWORD.replace(" ", "")
    resumed = w.cli(MON + timedelta(minutes=2), "send", "resume", "--mailbox", "b")
    assert resumed.startswith("Resumed"), resumed
    w.tick(MON + timedelta(minutes=6))
    assert w.item(b_id).state == "sent"
    [b_mail] = w.world.sent_by(B_USER)
    assert b_mail["From"] == f"Sam Example <{B_USER}>"
    assert w.world.smtp_logins[-1] == (B_USER, True)
    assert "b" not in send.SendState.load(w.root).boxes


def test_the_follow_up_goes_in_the_thread_from_the_box_that_started_it(wire):
    w = wire(b={"pool": "bpool"})
    [who] = w.companies(1, start=2)
    e = w.enrol("follow", FOLLOW, who, MON - timedelta(hours=1))
    assert e.mailbox == "b"
    step1, step2 = e.steps[0].item, e.steps[1].item
    w.walk(step1, MON)
    w.walk(step2, MON + timedelta(days=1))
    first, second = w.world.sent_by(B_USER)
    assert w.world.sent_by(A_USER) == []
    assert [u for u, ok in w.world.smtp_logins if ok] == [B_USER, B_USER]
    assert first["From"] == second["From"] == f"Sam Example <{B_USER}>"
    assert first["Message-ID"] == w.item(step1).message_id
    assert second["In-Reply-To"] == first["Message-ID"]
    assert first["Message-ID"] in str(second["References"])
    assert second["Subject"] == "Re: " + first["Subject"]
    assert first["Subject"] == "A question about Fernhollow Works 02"
    assert message_ids(w.world, B_USER, SENT) == [first["Message-ID"], second["Message-ID"]]


def reply_in_thread(w: Wire, step1: str, when: datetime) -> None:
    """A colleague of the contact (same domain, another address) answers step 1 in its
    thread; the mail lands in b's INBOX (and All Mail), dated `when`."""
    first = w.item(step1)
    w.world.deliver_to(B_USER, reply_mail(
        "Robin Example <robin@co2.example.org>", B_USER, "Re: " + first.subject,
        first.message_id, when))


def started_three(w: Wire) -> tuple[str, str, str, str]:
    """The THREE sequence for Pat at co2.example.org, pinned to b, step 1 sent on
    Monday. Returns (enrolment id, step 1, step 2, step 3 item ids)."""
    [who] = w.companies(1, start=2)
    e = w.enrol("three", THREE, who, MON - timedelta(hours=1))
    assert e.mailbox == "b"
    step1, step2, step3 = (s.item for s in e.steps)
    w.walk(step1, MON)
    assert w.item(step1).state == "sent"
    return e.id, step1, step2, step3


@pytest.mark.parametrize("mode", ["find", "nothing", "refuse"])
def test_a_reply_in_the_thread_stops_the_sequence(wire, mode):
    """A colleague of the contact (robin@ at the contact's domain, so the send-time
    "mail from the contact" search does not see it) answers step 1 in its thread,
    into b's INBOX, before step 2 is due on Tuesday. The reply scan runs every
    `send_reply_scan_minutes` (here the default, 10) and, in a tick, before the send;
    here a scan was tried at the very minute of each Tuesday tick, so on the tick
    where step 2 is due only the send-time thread check (`SEARCH HEADER In-Reply-To`
    / `References` on b's All Mail) can see the reply. What the server answers:

    - find: the thread check finds it and holds step 2 ("they wrote to you since ...
      (found in the sending mailbox)"); the enrolment stops as replied with that
      note, steps 2 and 3 are skipped, and only step 1 ever went out.
    - nothing: the server answers the header search with nothing (it is not
      refused), so step 2 IS sent. That is the documented risk: a reply that lands
      between two scans, from an address other than the contact's, on a tick where
      a step is due and the scan is not, does not stop that step. The next tick on
      which b's scan is due (10 minutes on) reads the reply, logs it, and the run
      that follows stops the enrolment as replied; step 3 is skipped.
    - refuse: the server refuses the criterion (NO [CANNOT]). The app asks
      In-Reply-To only (it returns before References), logs one warning on stderr
      (no handler is set up for `send due`, so logging's last resort prints it) and
      sends step 2; then as `nothing`."""
    w = wire(header_mode=mode, scan_minutes=10, b={"pool": "bpool"})
    eid, step1, step2, step3 = started_three(w)
    tue = MON + timedelta(days=1)
    reply_in_thread(w, step1, tue - timedelta(hours=1))
    decided = w.walk(step2, tue, before=lambda at: w.mark_tried("b", at))
    first_id = w.item(step1).message_id.strip("<>")
    asked = [s for s in w.world.searches if "HEADER In-Reply-To" in s or "HEADER References" in s]
    assert f'SEARCH HEADER In-Reply-To "{first_id}" SINCE 19-Oct-2026' in asked[0]
    assert all(s.startswith(f"{B_USER} {ALL}: ") for s in asked)
    warning = ("the mail server refused a search on In-Reply-To ([Gmail]/All Mail); the "
               "thread check is skipped for this send")
    send_tick = w.ticks[-1][1]
    if mode == "find":
        assert any("HEADER References" in s for s in asked)
        assert send_tick.lines == [
            f"mailbox b: held: {step2} (they wrote to you since 2026-10-19 (found in the "
            "sending mailbox))"]
        e = enrolments.get(w.root, eid)
        assert (e.state, e.stop_reason, e.stop_note) == ("stopped", "replied",
                                                         "found in the sending mailbox")
        assert (w.item(step2).state, w.item(step3).state) == ("skipped", "skipped")
        assert len(w.world.sent_by(B_USER)) == 1
        assert warning not in "".join(t.stderr for _, t in w.ticks)
        return
    # nothing / refuse: step 2 went out on that tick.
    assert w.item(step2).state == "sent"
    assert any(line.startswith(f"mailbox b: sent: {step2}") for line in send_tick.lines)
    assert len(w.world.sent_by(B_USER)) == 2
    if mode == "refuse":
        assert not any("HEADER References" in s for s in asked)
        assert len(asked) == 1
        assert warning in send_tick.stderr
        assert all(warning not in t.stderr for _, t in w.ticks[:-1])
    else:
        assert any("HEADER References" in s for s in asked)
        assert warning not in send_tick.stderr
    assert enrolments.get(w.root, eid).is_open
    # The next tick where b's scan is due reads the reply and the sequence stops.
    later = w.tick(decided + timedelta(minutes=10))
    assert "mailbox b: reply from Pat Example02 (fernhollow-works-02/pat-example02)" in later.lines
    assert later.lines[-1].endswith(": stopped (replied)")
    e = enrolments.get(w.root, eid)
    assert (e.state, e.stop_reason) == ("stopped", "replied")
    assert w.item(step3).state == "skipped"
    assert len(w.world.sent_by(B_USER)) == 2


def test_a_reply_the_scan_reads_first_is_held_by_the_local_guard(wire):
    """The real order inside one tick when b's scan IS due: the reply arrives
    between the tick that queued step 2 (09:00) and the tick where it is due
    (09:10); at 09:10 the scan runs first, logs the reply, and the send's local
    guards (the sequence's own exit rules, read again at the moment of sending)
    hold step 2 before the mailbox is asked: no thread search is made at all."""
    w = wire(b={"pool": "bpool"})                    # the scan every 3 minutes
    eid, step1, step2, step3 = started_three(w)
    tue = MON + timedelta(days=1)
    queued = w.tick(tue)
    assert queued.lines[-1].endswith("step 2 queued for Tue 20 Oct 09:10")
    reply_in_thread(w, step1, tue + timedelta(minutes=5))
    out = w.tick(tue + timedelta(minutes=10))
    assert out.lines == [
        "mailbox b: reply from Pat Example02 (fernhollow-works-02/pat-example02)",
        f"mailbox b: held: {step2} (its sequence stopped (replied))"]
    e = enrolments.get(w.root, eid)
    assert (e.state, e.stop_reason) == ("stopped", "replied")
    assert (w.item(step2).state, w.item(step3).state) == ("skipped", "skipped")
    assert len(w.world.sent_by(B_USER)) == 1
    assert not any("HEADER In-Reply-To" in s for s in w.world.searches)


@pytest.mark.parametrize("what", ["keychain", "smtp-host", "imap-host", "program"])
def test_the_launcher_guards_fail_the_run_loudly(wire, what):
    """The guards every scenario relies on: each one that fires writes the marker and
    ends the process with exit 97 before anything leaves the machine. (keychain) b's
    app password is not in .secrets.toml, so the app would ask the macOS Keychain
    (or Secret Service); (smtp-host, imap-host) a mail server that is not loopback;
    (program) a process named `security` (a made-up path, so even a broken guard
    could not reach the Keychain)."""
    w = wire()
    if what == "program":
        code = ("import sys, subprocess; sys.path.insert(0, sys.argv[1]); import wire_launch; "
                "wire_launch.install_program_guard(); "
                "subprocess.run(['/nonexistent/wire-test/security', 'help'])")
        proc = subprocess.run([sys.executable, "-c", code, str(LAUNCH.parent)], cwd=w.tmp,
                              env=w.env(MON), capture_output=True, text=True, timeout=60)
        reason = "the program 'security' was started"
    else:
        w.queued(["a", "b"], MON - timedelta(minutes=1))
        if what == "keychain":
            secrets.unset("send_password_b", w.root)
            reason = "secrets.keychain_lookup was called" if sys.platform == "darwin" else (
                "secrets.secret_service_lookup was called")
        else:
            key = "send_smtp_host" if what == "smtp-host" else "send_imap_host"
            host = "smtp.example.com" if what == "smtp-host" else "imap.example.com"
            set_config_values(w.root / "config.toml", {key: host})
            w.commit("wire: a host that is not loopback")
            reason = "not loopback" if what == "smtp-host" else "IMAP connection to 'imap.example.com'"
        proc = w.launch(MON, "send", "due")
    assert proc.returncode == GUARD_EXIT, (proc.returncode, proc.stdout, proc.stderr)
    assert reason in w.marker.read_text(encoding="utf-8")
    assert w.world.sent == []                     # nothing went out before it stopped
    assert not any(user == B_USER for user, _ in w.world.smtp_logins)


def test_the_in_process_setup_cannot_reach_the_os_secret_store(tmp_path):
    """The autouse guard is active here: the secret-store functions, `secrets.get`
    falling through to them, and a `security` / `secret-tool` process all fail.
    The program paths are made up, so a broken guard could not reach a store."""
    for name in ("keychain_lookup", "secret_service_lookup", "os_store_save"):
        with pytest.raises(pytest.fail.Exception, match=f"secrets.{name} was called"):
            getattr(secrets, name)("hermitcrm-send", "kim@example.com", "x")
    for platform, name in (("darwin", "keychain_lookup"), ("linux", "secret_service_lookup")):
        with pytest.raises(pytest.fail.Exception, match=f"secrets.{name} was called"):
            secrets.get("send_password_b", tmp_path, {"send_keychain_service": "hermitcrm-send"},
                        account="kim@example.com", env={}, platform=platform)
    for program in ("/nonexistent/wire-test/security", "/nonexistent/wire-test/secret-tool"):
        with pytest.raises(pytest.fail.Exception, match="was started in the test process"):
            subprocess.run([program, "help"], capture_output=True)
    assert subprocess.run(["git", "--version"], capture_output=True).returncode == 0
