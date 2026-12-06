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

"""`hermitcrm doctor` with a mailboxes list: one line per mailbox (today's count and
cap, the ramp week, paused or not), its password and login, its reply scan, and the
DNS of each sending domain, only with --online. Without the list nothing changes.
SMTP, IMAP and dig are fakes."""

from __future__ import annotations

import imaplib
import smtplib
import socket
import subprocess
from datetime import timedelta

import pytest
from outreach_fakes import NOW
from send_fakes import FakeImap, FakeSmtp, auth_error, make_folder, seed_password

from hermitcrm import doctor, enrolments, outreach
from hermitcrm.enrolments import Enrolment

ADDRESSES = ["sam@example.com", "sam@mail.example.com", "kim@example.com", "kim@gmail.com"]
DIG = {"example.com": '"v=spf1 include:_spf.google.com ~all"\n',
       "_dmarc.example.com": '"v=DMARC1; p=none"\n',
       "google._domainkey.example.com": '"v=DKIM1; k=rsa; p=MIIB"\n'}


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("a test reached for the network")
    monkeypatch.setattr(socket, "create_connection", refuse)
    for module, name in ((smtplib, "SMTP"), (smtplib, "SMTP_SSL"), (imaplib, "IMAP4"),
                         (imaplib, "IMAP4_SSL")):
        monkeypatch.setattr(module, name, refuse)
    for key in list(__import__("os").environ):
        if key.startswith("HERMITCRM_SEND_PASSWORD"):
            monkeypatch.delenv(key)


class Runner:
    """subprocess.run for doctor: git, pmset and the rest answer nothing; dig answers
    from DIG. Every call is kept."""

    def __init__(self, answers=None):
        self.answers = answers if answers is not None else DIG
        self.calls = []

    def __call__(self, args, **kw):
        args = list(args)
        self.calls.append(args)
        out = self.answers.get(args[-1], "") if args[:1] == ["dig"] else ""
        return subprocess.CompletedProcess(args, 0 if args[:1] != ["git"] else 1, out, "")

    @property
    def digs(self):
        return [c[-1] for c in self.calls if c[:1] == ["dig"]]


BOXES = [{"id": "a", "from": "sam@mail.example.com", "heir": True},
         {"id": "b", "from": "kim@example.com", "ramp": [2, 4], "daily_cap": 5, "paused": True}]


def folder(tmp_path, boxes=BOXES):
    cfg = {"my_addresses": ADDRESSES}
    if boxes is not None:
        cfg["mailboxes"] = boxes
    root, store, _ = make_folder(tmp_path, cfg)
    return root, store


def rows(root, runner, **kw):
    kw.setdefault("env", {})
    found = doctor.run_checks(root, platform="linux", runner=runner, now=NOW,
                              which=lambda n: "/usr/bin/" + n, home=root.parent / "home",
                              update_fetcher=lambda: "0.0.1",
                              update_cache=root.parent / "update.json", **kw)
    return {c.name: c for c in found}


def sent(root, store, when, mailbox, n):
    it = store.create_interaction("lindenhof-data", "email", "out", "Hello", contact="mara-keller",
                                  date=when, source="outreach", body="Hi\n")
    outreach.write_item(root, outreach.Item(
        id=f"s-{n}", state="sent", channel="email", company="lindenhof-data",
        contact="mara-keller", subject="Hello", body="Hi\n", mailbox=mailbox, sent=when,
        sent_with=it.id, created=when))


def test_one_line_per_box_and_no_dns_without_online(tmp_path):
    root, store = folder(tmp_path)
    seed_password(root, "a")
    sent(root, store, NOW - timedelta(days=8), "b", 1)
    sent(root, store, NOW - timedelta(hours=1), "b", 2)
    runner = Runner()
    found = rows(root, runner)
    assert found["mailbox a"].status == "ok"
    assert found["mailbox a"].detail == "sam@mail.example.com, 0 of 10 today, ramp week 1, ok"
    assert found["mailbox b"].status == "warn"
    assert found["mailbox b"].detail == ("kim@example.com, 1 of 4 today, ramp week 2, "
                                         "paused: paused in config.toml")
    assert found["send password a"].status == "ok"
    assert found["send password b"].status == "fail"
    assert "kim@example.com" in found["send password b"].detail
    assert found["send login a"].detail == "not checked; add --online (no mail is sent)"
    assert "send password" not in found and "smtp login" not in found
    assert not [n for n in found if n.startswith("dns")] and not runner.digs


def test_online_logs_in_to_each_box_and_looks_up_each_domain(tmp_path):
    root, store = folder(tmp_path, BOXES + [{"id": "c", "from": "kim@gmail.com"}])
    for box in "abc":
        seed_password(root, box)
    smtp = FakeSmtp(login_errors={"kim@example.com": auth_error()})
    runner = Runner()
    found = rows(root, runner, online=True, send_smtp=smtp.factory,
                 send_imap=FakeImap().factory)
    assert found["smtp login a"].status == "ok" and found["send imap login a"].status == "ok"
    assert found["smtp login b"].status == "fail"
    assert "Username and Password not accepted" in found["smtp login b"].detail
    assert found["smtp login c"].status == "ok"
    assert not smtp.sent
    assert sorted(set(runner.digs)) == sorted(["mail.example.com", "_dmarc.mail.example.com",
                                               "google._domainkey.mail.example.com",
                                               "example.com", "_dmarc.example.com",
                                               "google._domainkey.example.com"])
    assert found["dns example.com"].status == "ok"
    assert found["dns mail.example.com"].status == "warn"
    assert "no SPF record" in found["dns mail.example.com"].detail
    assert "dns gmail.com" not in found


def test_without_a_list_doctor_is_as_before(tmp_path):
    root, store = folder(tmp_path, boxes=None)
    runner = Runner()
    found = rows(root, runner, online=True, send_smtp=FakeSmtp().factory,
                 send_imap=FakeImap().factory,
                 env={"HERMITCRM_SEND_PASSWORD": "abcd efgh ijkl mnop"})
    assert "send password" in found and "smtp login" in found
    assert not [n for n in found if n.startswith(("mailbox", "dns"))]
    assert not runner.digs


def test_a_problem_in_the_list_fails(tmp_path):
    root, store = folder(tmp_path, [{"id": "a", "from": "sam@mail.example.com", "heir": True},
                                    {"id": "b", "from": "kim@example.com",
                                     "smtp_user": "sam@mail.example.com"}])
    found = rows(root, Runner())
    assert found["mailboxes"].status == "fail" and "smtp_user" in found["mailboxes"].detail


def test_with_a_list_send_from_is_not_needed(tmp_path):
    root, store = folder(tmp_path)
    from hermitcrm.setup import set_config_values
    set_config_values(root / "config.toml", {"send_from": "", "owner_email": ""})
    seed_password(root, "a")
    found = rows(root, Runner())
    assert "sending" not in found               # each mailbox has its own from address
    assert found["mailbox a"].status == "ok" and found["send password a"].status == "ok"
    # without the list the same folder fails as before, and checks nothing further
    config = (root / "config.toml").read_text(encoding="utf-8")
    (root / "config.toml").write_text("\n".join(
        line for line in config.splitlines() if not line.startswith("mailboxes =")) + "\n",
        encoding="utf-8")
    found = rows(root, Runner())
    assert found["sending"].status == "fail"
    assert found["sending"].detail == ("no sending address: set send_from (or owner_email) "
                                       "in Settings > Sending")
    assert "mailbox a" not in found and "send password" not in found


def test_the_reply_scan_is_checked_per_box(tmp_path):
    root, store = folder(tmp_path)
    seed_password(root, "a")
    enrolments.write(root, Enrolment(
        id=enrolments.new_id(root, NOW, "trial", "lindenhof-data", "mara-keller"),
        state="active", sequence="trial", company="lindenhof-data", contact="mara-keller",
        mailbox="a", created=NOW, approved=NOW))
    found = rows(root, Runner())
    assert "sequence replies" not in found
    assert found["sequence replies a"].status == "warn"
    assert "send job is not installed" in found["sequence replies a"].detail
    assert "sequence replies b" in found
