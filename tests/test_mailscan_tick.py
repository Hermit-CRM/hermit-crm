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



"""The mailbox scan in the send tick: it runs with sending off or paused, shares
one login with the bounce scan, waits its interval after a failure, and the BCC
import and the scan never log one mail twice (sequences phase 2, task 5)."""
import smtplib
from datetime import date, datetime, timedelta
from email.utils import format_datetime

from hermitcrm import bcc, cli, enrolments, mailscan, mailtls, send, sendqueue
from hermitcrm.setup import set_config_values
from send_fakes import GOOD_PASSWORD, MARA, FakeImap, FakeSmtp, imap_error, make_folder, ready_item
from test_mailscan_scan import ALL, LATER, MARA_ADDRESS, mail, replies, sent  # noqa: F401
from test_suppress import MON, sent_item

JONAS = "Jonas Weber <jonas@lindenhof-data.example.com>"


class Counting(FakeImap):
    """A FakeImap that counts connections, also the ones that fail."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.connects = 0

    def factory(self, host, port=993, timeout=None):
        self.connects += 1
        return super().factory(host, port, timeout)


def tick(root, store, now, imap, smtp=None, password=GOOD_PASSWORD):
    return sendqueue.due(root, now=now, store=store, smtp_factory=(smtp or FakeSmtp()).factory,
                         imap_factory=imap.factory, password=password)


def configure(root, **values):
    set_config_values(root / "config.toml", values)


def test_with_sending_paused_a_reply_is_still_read_and_stops_the_sequence(sent, monkeypatch,
                                                                          capsys):
    root, store, settings, e, first = sent
    sendqueue.pause(store)
    imap, smtp = FakeImap(), FakeSmtp()
    stamp = format_datetime(datetime.now().astimezone())
    imap.deliver(ALL, mail(f"Mara Keller <{MARA_ADDRESS}>", when=stamp), date.today())
    monkeypatch.setattr(mailtls, "imap_ssl", imap.factory)
    monkeypatch.setattr(smtplib, "SMTP", smtp.factory)
    monkeypatch.setenv("HERMITCRM_SEND_PASSWORD", GOOD_PASSWORD)
    assert cli.main(["--data", str(root), "send", "due"]) == 0       # the wall clock
    out = capsys.readouterr().out
    assert "reply from Mara Keller" in out and "the Pause button is on" in out
    e = enrolments.get(root, e.id)
    assert (e.state, e.stop_reason) == ("stopped", "replied")        # the runner ran again
    assert smtp.sent == []


def test_with_sending_off_a_reply_is_still_read(sent):
    root, store, settings, e, first = sent
    configure(root, send_enabled=False)
    imap = FakeImap()
    imap.deliver(ALL, mail(MARA_ADDRESS), LATER.date())
    lines = tick(root, store, LATER, imap)
    assert lines == ["reply from Mara Keller (lindenhof-data/mara-keller)",
                     "sending is off (Settings > Sending)"]
    assert len(replies(store)) == 1


def test_one_imap_login_for_both_scans(sent):
    root, store, settings, e, first = sent
    now = first.sent + timedelta(hours=2)          # the bounce scan is due: sent this week
    imap = FakeImap()
    assert tick(root, store, now, imap) == ["nothing queued"]
    assert len(imap.logins) == 1
    assert mailscan.cursor(root, settings)["tried"] == f"{now:%Y-%m-%dT%H:%M}"
    assert send.SendState.load(root).bounce_scan == f"{now:%Y-%m-%dT%H:%M}"


def test_a_refused_login_pauses_sending_and_is_not_retried_every_tick(sent):
    root, store, settings, e, first = sent
    bad = Counting(login_error=imap_error(b"[AUTHENTICATIONFAILED] Invalid credentials"))
    lines = tick(root, store, LATER, bad)
    assert lines[0].startswith("paused: ") and "Invalid credentials" in lines[0]
    assert send.SendState.load(root).kind == send.AUTH
    lines = tick(root, store, LATER + timedelta(minutes=30), bad)
    assert bad.connects == 1 and lines[0].startswith("paused (auth)")


def test_a_failed_scan_waits_for_the_interval(sent):
    root, store, settings, e, first = sent
    offline = Counting(connect_error=OSError("Network is unreachable"))
    line, *rest = tick(root, store, LATER, offline)
    assert line.startswith("could not read the sending mailbox") and "next time" in line
    assert rest == ["nothing queued"]
    assert not send.SendState.load(root).paused
    assert tick(root, store, LATER + timedelta(minutes=3), offline) == ["nothing queued"]
    assert offline.connects == 1
    tick(root, store, LATER + timedelta(minutes=10), offline)
    assert offline.connects == 2


def test_no_password_is_one_line_and_no_pause(sent, monkeypatch):
    root, store, settings, e, first = sent
    configure(root, send_enabled=False)

    def no_password(settings, root, **kw):
        raise send.SendError(send.AUTH, f"no app password found for {settings.smtp_user}")

    monkeypatch.setattr(send, "get_password", no_password)
    imap = Counting()
    lines = tick(root, store, LATER, imap, password=None)
    assert lines == ["replies are not read: no app password found for sam@mail.example.com",
                     "sending is off (Settings > Sending)"]
    assert imap.connects == 0 and not send.SendState.load(root).paused


def test_without_an_imap_host_the_scan_does_nothing(sent):
    root, store, settings, e, first = sent
    configure(root, send_imap_host="")
    imap = Counting()
    assert tick(root, store, LATER, imap) == ["nothing queued"]
    assert imap.connects == 0


def test_the_tick_still_sends_after_a_scan(tmp_path):
    root, store, settings = make_folder(tmp_path)
    sent_item(root, store, settings, item_id="old")
    ready_item(root, store, item_id="q3")
    sendqueue.schedule(store, ["q3"], settings, MON)
    when = outreach_send_at(root, "q3")
    smtp, imap = FakeSmtp(), FakeImap()
    lines = tick(root, store, when, imap, smtp)
    assert lines[-1].startswith("sent: q3") and len(smtp.sent) == 1
    assert mailscan.cursor(root, settings)["tried"] == f"{when:%Y-%m-%dT%H:%M}"


def outreach_send_at(root, item_id):
    from hermitcrm import outreach
    return outreach.get_item(root, item_id).send_at


def _thread_reply(first):
    return mail(JONAS, extra=f"In-Reply-To: {first.message_id}\r\n")


def test_the_bcc_import_does_not_log_a_reply_the_scan_logged(sent):
    root, store, settings, e, first = sent
    imap = FakeImap()
    imap.deliver(ALL, _thread_reply(first), LATER.date())
    tick(root, store, LATER, imap)
    assert [r.contact for r in replies(store)] == [MARA[1]]
    settings_bcc = bcc.Settings(address="sam+bcc@mail.example.com",
                                my_addresses=("sam@example.com", "sam@mail.example.com"))
    result = bcc.import_mails(store, bcc.Inbox(root), [_thread_reply(first)], settings_bcc,
                              apply=True)
    assert (result.logged, result.contacts, result.duplicates) == (0, 0, 1)
    assert "jonas-weber" not in store.get(MARA[0], refresh=True).contacts


def test_the_scan_does_not_log_a_mail_the_bcc_import_logged(sent):
    root, store, settings, e, first = sent
    store.create_interaction(MARA[0], "email", "in", subject="Re: A question", contact=MARA[1],
                             date=LATER, body="Yes, Tuesday works.\n", source="bcc-import",
                             message_id="<reply1@lindenhof-data.example.com>")
    imap = FakeImap()
    imap.deliver(ALL, mail(MARA_ADDRESS), LATER.date())
    tick(root, store, LATER, imap)
    found = [i for i in store.get(MARA[0], refresh=True).interactions
             if i.message_id == "<reply1@lindenhof-data.example.com>"]
    assert len(found) == 1 and found[0].source == "bcc-import"


def test_zero_minutes_switches_the_scan_off(sent):
    root, store, settings, e, first = sent
    configure(root, send_reply_scan_minutes=0)
    imap = Counting()
    imap.deliver(ALL, mail(MARA_ADDRESS), LATER.date())
    assert tick(root, store, LATER, imap) == ["nothing queued"]
    assert imap.connects == 0 and replies(store) == []
