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


"""The mailbox scan: replies (also from another address in the thread),
out-of-office mail and bounces read from the sending mailbox; nothing else is
fetched or kept (sequences phase 2, task 4)."""
import json
from datetime import date, datetime, timedelta

import pytest

from hermitcrm import bcc, enrolments, mailscan, outreach, send, sendqueue, seqrun, suppress
from hermitcrm.store import load_config
from outreach_fakes import git
from send_fakes import GOOD_PASSWORD, MARA, NOW, FakeImap, FakeSmtp, make_folder
from sequence_fakes import prepare, write_trial
from test_suppress import GMAIL_DSN

ALL = "[Gmail]/All Mail"
WHO = "/".join(MARA)
MARA_ADDRESS = "mara@lindenhof-data.example.com"
LATER = datetime(2026, 10, 19, 11, 0)          # Monday, after step 1 went out on Friday


def mail(sender, subject="Re: A question", n=1, extra="", body="Yes, Tuesday works.\n",
         when="Mon, 19 Oct 2026 10:00:00 +0200", message_id=True):
    mid = f"Message-ID: <reply{n}@lindenhof-data.example.com>\r\n" if message_id else ""
    return (f"From: {sender}\r\nTo: sam@mail.example.com\r\nSubject: {subject}\r\n{mid}"
            f"{extra}Date: {when}\r\n\r\n{body}").encode()


@pytest.fixture
def sent(tmp_path):
    """An enrolment whose step 1 went out on Friday 16 October."""
    root, store, settings = make_folder(tmp_path)
    prepare(root, store)
    write_trial(root)
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    seqrun.approve(store, e.id, now=NOW)
    seqrun.run(root, now=NOW, store=store)
    first = outreach.get_item(root, e.steps[0].item)
    send.SendState.load(root).mark_scan(first.send_at)
    sendqueue.due(root, now=first.send_at, store=store, smtp_factory=FakeSmtp().factory,
                  imap_factory=FakeImap().factory, password=GOOD_PASSWORD)
    first = outreach.get_item(root, e.steps[0].item)
    assert first.state == "sent"
    return root, store, settings, enrolments.get(root, e.id), first


def scan(root, store, settings, imap, now=LATER):
    return mailscan.scan(store, settings, send.SendState.load(root), now, imap.factory,
                         GOOD_PASSWORD, config=load_config(root))


def replies(store):
    return [i for i in store.get(MARA[0], refresh=True).interactions
            if i.source == "reply-import"]


def cursor(root):
    return json.loads((send.runtime_dir(root) / mailscan.CURSOR_FILE).read_text())


def full_fetches(imap):
    return [c for c in imap.commands if c[0] == "UID FETCH" and c[2] == "(BODY.PEEK[])"]


def test_a_reply_from_another_address_in_the_thread_stops_the_enrolment(sent):
    root, store, settings, e, first = sent
    imap = FakeImap()
    imap.deliver(ALL, mail("Jonas Weber <jonas@lindenhof-data.example.com>",
                           extra=f"In-Reply-To: {first.message_id}\r\n"), LATER.date())
    lines = scan(root, store, settings, imap)
    [r] = replies(store)
    assert (r.contact, r.direction, r.channel, r.message_id) == (
        MARA[1], "in", "email", "<reply1@lindenhof-data.example.com>")
    assert lines == ["reply from Mara Keller (lindenhof-data/mara-keller)"]
    assert git(root, "log", "-1", "--format=%s").strip() == "mailbox: 1 reply read"
    seqrun.run(root, now=LATER + timedelta(minutes=3), store=store)
    e = enrolments.get(root, e.id)
    assert (e.state, e.stop_reason) == ("stopped", "replied")


def test_a_reply_from_the_contact_with_no_thread_headers_is_logged(sent):
    root, store, settings, e, first = sent
    imap = FakeImap()
    imap.deliver(ALL, mail(f"Mara Keller <{MARA_ADDRESS}>", "Your mail"), LATER.date())
    scan(root, store, settings, imap)
    assert len(replies(store)) == 1


def test_the_quoted_thread_is_cut(sent):
    root, store, settings, e, first = sent
    imap = FakeImap()
    body = ("Yes, Tuesday works.\n\nOn Fri, 16 Oct 2026 at 09:12 Sam Rivers wrote:\n"
            "> Hi Mara\n")
    imap.deliver(ALL, mail(MARA_ADDRESS, body=body), LATER.date())
    scan(root, store, settings, imap)
    assert replies(store)[0].body == "Yes, Tuesday works.\n"


def test_a_calendar_acceptance_from_the_contact_counts_as_a_reply(sent):
    root, store, settings, e, first = sent
    imap = FakeImap()
    extra = ("Auto-Submitted: auto-generated\r\nMIME-Version: 1.0\r\n"
             "Content-Type: text/calendar; method=REPLY; charset=utf-8\r\n")
    imap.deliver(ALL, mail(MARA_ADDRESS, "Accepted: Call with Sam", extra=extra,
                           body="BEGIN:VCALENDAR\nMETHOD:REPLY\nEND:VCALENDAR\n"), LATER.date())
    scan(root, store, settings, imap)
    assert len(replies(store)) == 1
    assert enrolments.get(root, e.id).state == "active"          # until the runner sees it


def test_our_own_follow_up_in_all_mail_is_not_a_reply(sent):
    root, store, settings, e, first = sent
    imap = FakeImap()
    head = git(root, "rev-parse", "HEAD")
    imap.deliver(ALL, mail(f"Sam Rivers <{settings.from_addr}>",
                           extra=f"In-Reply-To: {first.message_id}\r\n"), LATER.date())
    # and the copy of a mail we sent, by its Message-ID
    imap.deliver(ALL, mail("someone@lindenhof-data.example.com", n=2,
                           message_id=False,
                           extra=f"Message-ID: {first.message_id}\r\n"), LATER.date())
    assert scan(root, store, settings, imap) == []
    assert replies(store) == [] and git(root, "rev-parse", "HEAD") == head


def test_a_mail_from_an_unknown_sender_is_never_fetched_or_logged(sent):
    root, store, settings, e, first = sent
    imap = FakeImap()
    imap.deliver(ALL, mail("news@shop.example.org", "Big sale"), LATER.date())
    head, status = git(root, "rev-parse", "HEAD"), git(root, "status", "--porcelain")
    assert scan(root, store, settings, imap) == []
    assert full_fetches(imap) == [] and git(root, "rev-parse", "HEAD") == head
    assert git(root, "status", "--porcelain") == status            # the cursor is in .git
    assert cursor(root)[settings.smtp_user]["last_uid"] == 1


OOO_EXTRA = "Auto-Submitted: auto-replied\r\n"


def test_an_out_of_office_pauses_and_the_same_mail_seen_again_does_not(sent):
    root, store, settings, e, first = sent
    imap = FakeImap()
    imap.deliver(ALL, mail(MARA_ADDRESS, "Automatic reply: A question", extra=OOO_EXTRA,
                           body="I am out of the office until 26 October.\n"), LATER.date())
    lines = scan(root, store, settings, imap)
    e = enrolments.get(root, e.id)
    assert (e.state, e.paused_until) == ("paused", date(2026, 10, 26))
    assert lines == [f"out of office: {e.id} paused until 2026-10-26"]
    assert replies(store) == []                                   # never logged
    seqrun.pause(store, e.id, "mine")
    seqrun.resume(store, e.id)
    (send.runtime_dir(root) / mailscan.CURSOR_FILE).unlink()      # the .git state is lost
    head = git(root, "rev-parse", "HEAD")
    assert scan(root, store, settings, imap, LATER + timedelta(minutes=30)) == []
    assert enrolments.get(root, e.id).state == "active"
    assert git(root, "rev-parse", "HEAD") == head


def test_an_out_of_office_without_a_message_id_never_pauses_twice(sent):
    root, store, settings, e, first = sent
    imap = FakeImap()
    imap.deliver(ALL, mail(MARA_ADDRESS, "Out of Office", extra=OOO_EXTRA, message_id=False,
                           body="Back on 26 October.\n"), LATER.date())
    scan(root, store, settings, imap)
    seqrun.pause(store, e.id, "mine")
    seqrun.resume(store, e.id)
    (send.runtime_dir(root) / mailscan.CURSOR_FILE).unlink()
    scan(root, store, settings, imap, LATER + timedelta(minutes=30))
    assert enrolments.get(root, e.id).state == "active"


def test_an_out_of_office_without_a_date_pauses_for_sequence_ooo_days(sent):
    root, store, settings, e, first = sent
    imap = FakeImap()
    imap.deliver(ALL, mail(MARA_ADDRESS, "Automatic reply", extra=OOO_EXTRA,
                           body="I am away.\n"), LATER.date())
    scan(root, store, settings, imap)
    assert enrolments.get(root, e.id).paused_until == LATER.date() + timedelta(days=7)


def test_an_out_of_office_from_before_the_enrolment_is_ignored(sent):
    root, store, settings, e, first = sent
    imap = FakeImap()
    imap.deliver(ALL, mail(MARA_ADDRESS, "Automatic reply", extra=OOO_EXTRA,
                           when="Mon, 12 Oct 2026 10:00:00 +0200"), date(2026, 10, 12))
    scan(root, store, settings, imap)
    assert enrolments.get(root, e.id).state == "active"


def test_they_have_left_pauses_with_no_end(sent):
    root, store, settings, e, first = sent
    imap = FakeImap()
    imap.deliver(ALL, mail(MARA_ADDRESS, "Automatic reply", extra=OOO_EXTRA,
                           body="Mara is no longer with Lindenhof Data.\n"), LATER.date())
    lines = scan(root, store, settings, imap)
    e = enrolments.get(root, e.id)
    assert (e.state, e.paused_until, e.stop_note) == ("paused", None, seqrun.OOO_LEFT_NOTE)
    assert lines == [f"out of office: {e.id} paused: they may have left the company"]


def test_the_same_reply_seen_twice_is_logged_once(sent):
    root, store, settings, e, first = sent
    imap = FakeImap()
    imap.deliver(ALL, mail(MARA_ADDRESS), LATER.date())
    scan(root, store, settings, imap)
    (send.runtime_dir(root) / mailscan.CURSOR_FILE).unlink()
    scan(root, store, settings, imap, LATER + timedelta(minutes=30))
    assert len(replies(store)) == 1


def test_a_bounce_in_the_new_mail_suppresses_and_stops(sent):
    root, store, settings, e, first = sent
    imap = FakeImap()
    imap.deliver(ALL, GMAIL_DSN, LATER.date())            # about some other mail: ignored
    assert not any("bounced" in line for line in scan(root, store, settings, imap))
    assert suppress.lookup(root, MARA_ADDRESS) is None
    imap.deliver(ALL, GMAIL_DSN.replace(b"<orig-1@mail.example.com>", first.message_id.encode()),
                 LATER.date())
    lines = scan(root, store, settings, imap)
    assert any("bounced" in line for line in lines)
    assert suppress.lookup(root, MARA_ADDRESS).reason == "bounced"
    seqrun.run(root, now=LATER + timedelta(minutes=3), store=store)
    e = enrolments.get(root, e.id)
    assert (e.state, e.stop_reason) == ("stopped", "bounced")


def test_a_message_that_breaks_is_skipped_and_the_scan_goes_on(sent, monkeypatch):
    root, store, settings, e, first = sent
    imap = FakeImap()
    imap.deliver(ALL, mail(MARA_ADDRESS, "Broken", n=1), LATER.date())
    imap.deliver(ALL, mail(MARA_ADDRESS, "Fine", n=2), LATER.date())
    real = bcc.parse_mail

    def parse(raw, now, *a, **kw):
        if b"Subject: Broken" in raw:
            raise ValueError("a header nobody can read")
        return real(raw, now, *a, **kw)

    monkeypatch.setattr(bcc, "parse_mail", parse)
    lines = scan(root, store, settings, imap)
    assert "mailbox: message 1 skipped (ValueError)" in lines
    assert [r.subject for r in replies(store)] == ["Fine"]
    assert cursor(root)[settings.smtp_user]["last_uid"] == 2


def test_headers_are_capped_and_the_cursor_moves_on(sent, monkeypatch):
    root, store, settings, e, first = sent
    monkeypatch.setattr(mailscan, "MAX_HEADERS", 20)
    imap = FakeImap()
    for n in range(1, 26):
        imap.deliver(ALL, mail(f"p{n}@shop.example.org", n=n), LATER.date())
    scan(root, store, settings, imap)
    assert cursor(root)[settings.smtp_user]["last_uid"] == 20
    scan(root, store, settings, imap, LATER + timedelta(minutes=30))
    assert cursor(root)[settings.smtp_user]["last_uid"] == 25


def test_due_order_and_interval(sent, tmp_path):
    root, store, settings, e, first = sent
    config = load_config(root)
    assert mailscan.due(root, settings, config, LATER)               # an open enrolment
    path = send.runtime_dir(root) / mailscan.CURSOR_FILE
    path.write_text(json.dumps({settings.smtp_user: {"tried": "2026-10-19T10:51"}}))
    assert not mailscan.due(root, settings, config, LATER)           # 9 minutes ago
    path.write_text(json.dumps({settings.smtp_user: {"tried": "2026-10-19T10:50"}}))
    assert mailscan.due(root, settings, config, LATER)               # 10
    no_host = send.settings_from_config({**config, "send_imap_host": ""})
    assert not mailscan.due(root, no_host, config, LATER)
    missing = send.settings_from_config({**config, "send_from": "", "owner_email": ""})
    assert missing.missing and not mailscan.due(root, missing, config, LATER)
    other, other_store, other_settings = make_folder(tmp_path / "quiet")
    assert not mailscan.due(other, other_settings, load_config(other), LATER)   # nothing to watch


@pytest.mark.parametrize("verdict, logged", [("fail", 0), ("pass", 1)])
def test_a_reply_known_only_by_its_sender_needs_that_sender_verified(sent, verdict, logged):
    root, store, settings, e, first = sent
    raw = (f"Authentication-Results: mx.example.com; dmarc={verdict} "
           f"header.from=lindenhof-data.example.com\r\n").encode() + mail(MARA_ADDRESS, "Hello")
    imap = FakeImap()
    imap.deliver(ALL, raw, LATER.date())
    lines = scan(root, store, settings, imap)
    assert len(replies(store)) == logged
    assert any("could not be verified" in line for line in lines) is not bool(logged)
