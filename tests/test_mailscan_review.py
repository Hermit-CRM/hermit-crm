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



"""What the review of PR 310 found in the mailbox scan, each pinned by a test:
a reply forwarded to the BCC address, a colleague's internal answer, a message
the server will not give, read receipts, newsletters, "has left" against a
return date, and the out-of-office routing."""
import json
from datetime import date, timedelta

import pytest

from hermitcrm import bcc, doctor, enrolments, mailscan, outreach, send, seqrun
from hermitcrm.store import load_config
from send_fakes import MARA, FakeImap, ready_item
import send_fakes
from test_mailscan_scan import (ALL, LATER, MARA_ADDRESS, cursor, full_fetches, mail, replies,  # noqa: F401
                                scan, sent)

FORWARD = ("From: Sam Rivers <sam@mail.example.com>\r\nTo: sam+bcc@mail.example.com\r\n"
           "Subject: Fwd: Re: A question\r\nMessage-ID: <fwd1@mail.example.com>\r\n"
           "Date: Mon, 19 Oct 2026 12:00:00 +0200\r\n\r\n"
           "---------- Forwarded message ---------\n"
           f"From: Mara Keller <{MARA_ADDRESS}>\n"
           "Date: Mon, Oct 19, 2026 at 10:00 AM\nSubject: Re: A question\n"
           "To: Sam Rivers <sam@mail.example.com>\n\nYes, Tuesday works for the call.\n").encode()
BCC = bcc.Settings(address="sam+bcc@mail.example.com",
                   my_addresses=("sam@mail.example.com", "sam@example.com"))
REPLY_TEXT = "Yes, Tuesday works for the call.\n"


def mails_in(store):
    return [i for i in store.get(MARA[0], refresh=True).interactions
            if i.direction == "in" and i.channel == "email"]


def test_a_reply_forwarded_to_the_bcc_address_after_the_scan_is_logged_once(sent):
    root, store, settings, e, first = sent
    imap = FakeImap()
    imap.deliver(ALL, mail(f"Mara Keller <{MARA_ADDRESS}>", body=REPLY_TEXT), LATER.date())
    scan(root, store, settings, imap)
    result = bcc.import_mails(store, bcc.Inbox(root), [FORWARD], BCC, apply=True)
    assert len(mails_in(store)) == 1 and result.duplicates == 1


def test_a_reply_forwarded_to_the_bcc_address_before_the_scan_is_logged_once(sent):
    root, store, settings, e, first = sent
    bcc.import_mails(store, bcc.Inbox(root), [FORWARD], BCC, apply=True)
    imap = FakeImap()
    imap.deliver(ALL, mail(f"Mara Keller <{MARA_ADDRESS}>", body=REPLY_TEXT), LATER.date())
    assert scan(root, store, settings, imap) == []
    assert [i.source for i in mails_in(store)] == ["bcc-import"]


def test_two_short_replies_from_two_people_on_one_day_are_both_kept(sent):
    root, store, settings, e, first = sent
    store.create_interaction(MARA[0], "email", "in", subject="Re: Lunch", contact="",
                             date=LATER, body="Thanks!\n", source="manual")
    imap = FakeImap()
    imap.deliver(ALL, mail(MARA_ADDRESS, body="Thanks!\n"), LATER.date())
    scan(root, store, settings, imap)
    assert len(replies(store)) == 1


def test_a_colleagues_answer_to_a_forward_is_not_the_prospects_reply(sent):
    root, store, settings, e, first = sent
    imap = FakeImap()
    imap.deliver(ALL, mail("Kim Colleague <kim@mail.example.com>", "Re: Fwd: A question",
                           extra=f"References: {first.message_id} <fwd1@mail.example.com>\r\n",
                           body="Internal: their budget is tiny.\n"), LATER.date())
    assert scan(root, store, settings, imap) == [] and replies(store) == []
    assert full_fetches(imap) == []
    follow = outreach.get_item(root, enrolments.get(root, e.id).steps[2].item)
    with send.Mailbox(settings, send_fakes.GOOD_PASSWORD, imap.factory) as b:
        assert send.mailbox_hold(follow, MARA_ADDRESS, b, root) == ""


@pytest.mark.parametrize("part, line", [
    ("(BODY.PEEK[])", "mailbox: message 1 skipped (the server did not give it)"),
    ("(BODY.PEEK[HEADER])", "mailbox: message 1 skipped (the server did not give its header)"),
])
def test_a_message_the_server_will_not_give_is_skipped_and_the_scan_goes_on(sent, monkeypatch,
                                                                            part, line):
    root, store, settings, e, first = sent
    imap = FakeImap()
    imap.deliver(ALL, mail(MARA_ADDRESS, "Broken", n=1), LATER.date())
    imap.deliver(ALL, mail(MARA_ADDRESS, "Fine", n=2), LATER.date())
    real = send_fakes._ImapConn.uid

    def uid(self, command, *args):
        if command.upper() == "FETCH" and args[0] in ("1", "1,2") and args[1] == part:
            return ("NO", [b"Some messages could not be FETCHed (Failure)"])
        return real(self, command, *args)

    monkeypatch.setattr(send_fakes._ImapConn, "uid", uid)
    lines = scan(root, store, settings, imap)
    assert line in lines
    assert [r.subject for r in replies(store)] == ["Fine"]
    assert cursor(root)[settings.smtp_user]["last_uid"] == 2


def test_doctor_warns_when_the_scan_keeps_failing(sent):
    root, store, settings, e, first = sent
    (send.runtime_dir(root) / mailscan.CURSOR_FILE).write_text(json.dumps(
        {settings.smtp_user: {"folder": ALL, "scan": "2026-10-19T08:00",
                              "tried": "2026-10-19T11:00"}}))
    rows = []
    doctor.replies_check(lambda *r: rows.append(r), root, load_config(root),
                         {"send_installed": True})
    [(name, status, detail)] = rows
    assert status == "warn" and "last read 2026-10-19 08:00" in detail
    assert "the tries since failed" in detail


def test_a_read_receipt_is_never_fetched_or_logged(sent):
    root, store, settings, e, first = sent
    imap = FakeImap()
    receipt = (f"From: {MARA_ADDRESS}\r\nSubject: Read: A question\r\n"
               "Message-ID: <rr1@lindenhof-data.example.com>\r\n"
               "Date: Mon, 19 Oct 2026 10:00:00 +0200\r\nMIME-Version: 1.0\r\n"
               'Content-Type: multipart/report; report-type=disposition-notification; '
               'boundary="b"\r\n\r\n--b\r\nContent-Type: text/plain\r\n\r\nRead\r\n--b--\r\n')
    imap.deliver(ALL, receipt.encode(), LATER.date())
    imap.deliver(ALL, receipt.replace(MARA_ADDRESS, "someone@shop.example.org")
                 .replace("rr1", "rr2").encode(), LATER.date())
    assert scan(root, store, settings, imap) == []
    assert full_fetches(imap) == [] and replies(store) == []


def test_a_newsletter_from_the_contacts_address_is_not_a_reply(sent):
    root, store, settings, e, first = sent
    imap = FakeImap()
    imap.deliver(ALL, mail(MARA_ADDRESS, "Lindenhof news, October",
                           extra="List-Id: <news.lindenhof-data.example.com>\r\n"
                                 "List-Unsubscribe: <https://lindenhof-data.example.com/u>\r\n"),
                 LATER.date())
    assert scan(root, store, settings, imap) == [] and full_fetches(imap) == []


def test_a_one_to_one_mail_with_only_an_unsubscribe_link_is_a_reply(sent):
    """Sales tools put List-Unsubscribe on one-to-one mail: that alone is no list."""
    root, store, settings, e, first = sent
    imap = FakeImap()
    imap.deliver(ALL, mail(MARA_ADDRESS, "About your mail",
                           extra="List-Unsubscribe: <https://tool.example.org/u/1>\r\n"),
                 LATER.date())
    scan(root, store, settings, imap)
    assert [r.subject for r in replies(store)] == ["About your mail"]


def test_a_dated_leaving_notice_pauses_with_no_end(sent):
    root, store, settings, e, first = sent
    imap = FakeImap()
    imap.deliver(ALL, mail(MARA_ADDRESS, "Automatic reply: A question",
                           extra="Auto-Submitted: auto-replied\r\n",
                           body="As of 30 October I am no longer with Lindenhof Data.\n"),
                 LATER.date())
    scan(root, store, settings, imap)
    e = enrolments.get(root, e.id)
    assert (e.state, e.paused_until) == ("paused", None)


def test_a_busy_server_refusing_every_fetch_moves_nothing(sent, monkeypatch):
    """[UNAVAILABLE] is not a bad message: the scan fails, the cursor stays, and
    the reply is read once the server is back."""
    root, store, settings, e, first = sent
    imap = FakeImap()
    imap.deliver(ALL, mail(MARA_ADDRESS, "Re: A question", n=1,
                           extra=f"In-Reply-To: {first.message_id}\r\n"), LATER.date())
    real = send_fakes._ImapConn.uid

    def busy(self, command, *args):
        if command.upper() == "FETCH":
            return ("NO", [b"[UNAVAILABLE] Service temporarily unavailable"])
        return real(self, command, *args)

    monkeypatch.setattr(send_fakes._ImapConn, "uid", busy)
    with pytest.raises(send.SendError) as err:
        scan(root, store, settings, imap)
    assert err.value.kind == send.TEMPORARY
    monkeypatch.setattr(send_fakes._ImapConn, "uid", real)
    scan(root, store, settings, imap, now=LATER.replace(hour=12))
    assert [r.subject for r in replies(store)] == ["Re: A question"]


@pytest.mark.parametrize("part", ["(BODY.PEEK[HEADER])", "(BODY.PEEK[])"])
def test_a_server_refusing_every_message_moves_nothing(sent, monkeypatch, part):
    """A plain NO on every message is a server problem too, not one bad message."""
    root, store, settings, e, first = sent
    imap = FakeImap()
    imap.deliver(ALL, mail(MARA_ADDRESS, "Re: A question", n=1,
                           extra=f"In-Reply-To: {first.message_id}\r\n"), LATER.date())
    real = send_fakes._ImapConn.uid

    def refuse(self, command, *args):
        if command.upper() == "FETCH" and args[1] == part:
            return ("NO", [b"Some messages could not be FETCHed (Failure)"])
        return real(self, command, *args)

    monkeypatch.setattr(send_fakes._ImapConn, "uid", refuse)
    with pytest.raises(send.SendError):
        scan(root, store, settings, imap)
    assert replies(store) == []
    monkeypatch.setattr(send_fakes._ImapConn, "uid", real)
    scan(root, store, settings, imap, now=LATER.replace(hour=12))
    assert [r.subject for r in replies(store)] == ["Re: A question"]


def test_a_contact_on_a_domain_we_also_use_is_still_read(sent):
    """A test sequence to a colleague, or a mail provider missing from the
    free-mail list: the contact's own domain is never skipped as ours."""
    import dataclasses
    root, store, settings, e, first = sent
    settings = dataclasses.replace(settings, my_addresses=(
        *settings.my_addresses, "boss@lindenhof-data.example.com"))
    imap = FakeImap()
    imap.deliver(ALL, mail(MARA_ADDRESS, "Re: A question", n=1,
                           extra=f"In-Reply-To: {first.message_id}\r\n"), LATER.date())
    imap.deliver(ALL, mail("Jonas Weber <jonas@lindenhof-data.example.com>", "Re: A question",
                           n=2, extra=f"In-Reply-To: {first.message_id}\r\n",
                           body="I will join the call as well.\n"), LATER.date())
    scan(root, store, settings, imap)
    assert len(replies(store)) == 2
    follow = outreach.get_item(root, enrolments.get(root, e.id).steps[2].item)
    with send.Mailbox(settings, send_fakes.GOOD_PASSWORD, imap.factory) as b:
        assert send.mailbox_hold(follow, MARA_ADDRESS, b, root).startswith("they wrote")


def test_a_return_date_wins_over_a_has_left_phrase(sent):
    root, store, settings, e, first = sent
    imap = FakeImap()
    imap.deliver(ALL, mail(MARA_ADDRESS, "Réponse automatique : A question",
                           extra="Auto-Submitted: auto-replied\r\n",
                           body="Je suis absente jusqu'au 26 octobre. "
                                "Je ne travaille plus le vendredi.\n"), LATER.date())
    scan(root, store, settings, imap)
    e = enrolments.get(root, e.id)
    assert (e.state, e.paused_until) == ("paused", date(2026, 10, 26))


def test_an_out_of_office_answering_a_mail_outside_the_sequence_pauses_it(sent):
    root, store, settings, e, first = sent
    other = ready_item(root, store, item_id="solo")
    other.message_id = "<solo-1@mail.example.com>"
    other.state, other.sent = "sent", first.sent
    outreach.write_item(root, other)
    imap = FakeImap()
    imap.deliver(ALL, mail(MARA_ADDRESS, "Automatic reply: Your second office",
                           extra="Auto-Submitted: auto-replied\r\n"
                                 "In-Reply-To: <solo-1@mail.example.com>\r\n",
                           body="Back on 26 October.\n"), LATER.date())
    scan(root, store, settings, imap)
    assert enrolments.get(root, e.id).paused_until == date(2026, 10, 26)


def test_in_reply_to_decides_which_mail_is_answered(sent):
    root, store, settings, e, first = sent
    other = ready_item(root, store, item_id="aaa-earlier", company="northwind-robotics",
                       contact="jonas-brandt")
    other.message_id = "<aaa@mail.example.com>"
    other.state, other.sent = "sent", first.sent
    outreach.write_item(root, other)
    imap = FakeImap()
    imap.deliver(ALL, mail("Jonas Weber <jonas@lindenhof-data.example.com>",
                           extra=f"In-Reply-To: {first.message_id}\r\n"
                                 f"References: <aaa@mail.example.com> {first.message_id}\r\n"),
                 LATER.date())
    assert scan(root, store, settings, imap) == [
        "reply from Mara Keller (lindenhof-data/mara-keller)"]


def test_a_message_the_server_never_gives_holds_the_scan_three_tries_at_most(sent,
                                                                             monkeypatch):
    """Dovecot answers NO [SERVERBUG] for a corrupt mail, for good: the scan
    waits for it three times, then skips it and goes on."""
    root, store, settings, e, first = sent
    imap = FakeImap()
    imap.deliver(ALL, mail(MARA_ADDRESS, "Corrupt", n=1), LATER.date())
    real = send_fakes._ImapConn.uid

    def corrupt(self, command, *args):
        if command.upper() == "FETCH" and args[0] == "1" and args[1] == "(BODY.PEEK[])":
            return ("NO", [b"[SERVERBUG] Internal error occurred. Refer to server log."])
        return real(self, command, *args)

    monkeypatch.setattr(send_fakes._ImapConn, "uid", corrupt)
    for hour in (11, 12):
        with pytest.raises(send.SendError):
            scan(root, store, settings, imap, now=LATER.replace(hour=hour))
        assert cursor(root)[settings.smtp_user].get("last_uid", 0) == 0
    lines = scan(root, store, settings, imap, now=LATER.replace(hour=13))
    assert "mailbox: message 1 skipped after 3 refused tries" in lines
    assert cursor(root)[settings.smtp_user]["last_uid"] == 1
    monkeypatch.setattr(send_fakes._ImapConn, "uid", real)
    imap.deliver(ALL, mail(MARA_ADDRESS, "Fine", n=2), LATER.date())
    scan(root, store, settings, imap, now=LATER.replace(hour=14))
    assert [r.subject for r in replies(store)] == ["Fine"]
    assert cursor(root)[settings.smtp_user]["stuck"] == {}


def test_after_three_refused_reads_only_the_stuck_message_is_passed_over(sent, monkeypatch):
    """No header comes back at all for three reads: message 1 is passed over,
    message 2 is read again at the next scan, not skipped with it."""
    root, store, settings, e, first = sent
    imap = FakeImap()
    imap.deliver(ALL, mail(MARA_ADDRESS, "Lost", n=1), LATER.date())
    imap.deliver(ALL, mail(MARA_ADDRESS, "Kept", n=2, body="Another answer.\n"), LATER.date())
    real = send_fakes._ImapConn.uid

    def refuse(self, command, *args):
        if command.upper() == "FETCH":
            return ("NO", [b"Some messages could not be FETCHed (Failure)"])
        return real(self, command, *args)

    monkeypatch.setattr(send_fakes._ImapConn, "uid", refuse)
    for hour in (11, 12):
        with pytest.raises(send.SendError):
            scan(root, store, settings, imap, now=LATER.replace(hour=hour))
    assert scan(root, store, settings, imap, now=LATER.replace(hour=13)) == [
        "mailbox: message 1 skipped after 3 refused tries"]
    assert cursor(root)[settings.smtp_user]["last_uid"] == 1
    monkeypatch.setattr(send_fakes._ImapConn, "uid", real)
    scan(root, store, settings, imap, now=LATER.replace(hour=14))
    assert [r.subject for r in replies(store)] == ["Kept"]


def test_a_set_too_large_falls_back_to_one_message_at_a_time(sent, monkeypatch):
    """[LIMIT] on the chunked header fetch means fewer at once, not later."""
    root, store, settings, e, first = sent
    imap = FakeImap()
    imap.deliver(ALL, mail(MARA_ADDRESS, "One", n=1), LATER.date())
    imap.deliver(ALL, mail(MARA_ADDRESS, "Two", n=2, body="Another answer.\n"), LATER.date())
    real = send_fakes._ImapConn.uid

    def limited(self, command, *args):
        if command.upper() == "FETCH" and "," in str(args[0]):
            return ("NO", [b"[LIMIT] Too many UIDs in set"])
        return real(self, command, *args)

    monkeypatch.setattr(send_fakes._ImapConn, "uid", limited)
    scan(root, store, settings, imap)
    assert sorted(r.subject for r in replies(store)) == ["One", "Two"]


def test_a_colleague_who_is_also_a_test_contact_is_still_a_colleague_on_a_prospects_thread():
    from email import message_from_bytes, policy
    from types import SimpleNamespace
    item = SimpleNamespace(company="lindenhof-data", contact="mara-keller", id="a1",
                           message_id="<a1@mail.example.com>", sent=None)
    watched = {MARA_ADDRESS: ("lindenhof-data", "mara-keller"),
               "kim@mail.example.com": ("our-own", "kim")}
    headers = message_from_bytes(
        b"From: kim@mail.example.com\r\nSubject: Re: Fwd: A question\r\n"
        b"In-Reply-To: <a1@mail.example.com>\r\n\r\n", policy=policy.default)
    ours = {"<a1@mail.example.com>": item}
    assert mailscan._classify(1, headers, ours, set(), {"mail.example.com"}, watched) is None
    # on a thread of a mail to kim herself, her answer is a reply
    kim_item = SimpleNamespace(company="our-own", contact="kim", id="k1",
                               message_id="<k1@mail.example.com>", sent=None)
    headers.replace_header("In-Reply-To", "<k1@mail.example.com>")
    hit = mailscan._classify(1, headers, {"<k1@mail.example.com>": kim_item}, set(),
                             {"mail.example.com"}, watched)
    assert hit is not None and hit.contact == "kim"
