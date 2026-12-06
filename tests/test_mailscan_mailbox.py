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


"""The sending mailbox read by UID for the scan, and the reply guard that
ignores out-of-office mail and looks for replies in a sequence's thread
(sequences phase 2, task 2)."""
import imaplib
import logging
from datetime import date, datetime, timedelta

import pytest

import send_fakes
from hermitcrm import enrolments, outreach, send, sendqueue, seqrun
from send_fakes import GOOD_PASSWORD, MARA, NOW, FakeImap, FakeSmtp, make_folder, ready_item
from sequence_fakes import prepare, write_trial

ALL = "[Gmail]/All Mail"
WHO = "/".join(MARA)
MARA_ADDRESS = "mara@lindenhof-data.example.com"


def raw(sender, subject="Re: Hello", n=1, extra="", body="Hi\n"):
    return (f"From: {sender}\r\nTo: sam@mail.example.com\r\nSubject: {subject}\r\n"
            f"Message-ID: <m{n}@example.org>\r\n{extra}"
            f"Date: Mon, 19 Oct 2026 10:00:00 +0200\r\n\r\n{body}").encode()


def box(tmp_path, imap):
    root, store, settings = make_folder(tmp_path)
    return root, store, settings, send.Mailbox(settings, GOOD_PASSWORD, imap.factory)


def test_new_uids_starts_from_the_date_and_then_from_the_cursor(tmp_path):
    imap = FakeImap()
    for n, day in enumerate((1, 5, 9), 1):
        imap.deliver(ALL, raw("a@example.org", n=n), date(2026, 12, day))
    *_, mailbox = box(tmp_path, imap)
    with mailbox as b:
        assert b.new_uids(ALL, {}, date(2026, 12, 4)) == ("1", [2, 3])
        cursor = {"folder": ALL, "validity": "1", "last_uid": 2}
        assert b.new_uids(ALL, cursor, date(2026, 12, 4)) == ("1", [3])
        assert b.new_uids(ALL, {**cursor, "last_uid": 3}, date(2026, 12, 4)) == ("1", [])
    assert ("UID SEARCH", "UID", "4:*") in imap.commands      # and the highest came back: dropped


def test_a_new_validity_or_folder_starts_again_from_the_date(tmp_path):
    imap = FakeImap()
    for n in (1, 2, 3):
        imap.deliver(ALL, raw("a@example.org", n=n), date(2026, 12, n))
    *_, mailbox = box(tmp_path, imap)
    with mailbox as b:
        assert b.new_uids(ALL, {"folder": ALL, "validity": "0", "last_uid": 3},
                          date(2026, 12, 2)) == ("1", [2, 3])
        assert b.new_uids(ALL, {"folder": "INBOX", "validity": "1", "last_uid": 3},
                          date(2026, 12, 2)) == ("1", [2, 3])
    imap.uidvalidity = None                                   # a server that gives none
    with mailbox as b:
        assert b.new_uids(ALL, {"folder": ALL, "validity": "", "last_uid": 3},
                          date(2026, 12, 3)) == ("", [3])


def test_headers_read_the_uid_either_side_and_never_mark_mail_read(tmp_path):
    imap = FakeImap()
    for n in range(1, 251):
        imap.deliver(ALL, raw(f"p{n}@example.org", n=n), date(2026, 12, 1))
    *_, mailbox = box(tmp_path, imap)
    for after in (False, True):
        imap.uid_after = after
        imap.commands.clear()
        with mailbox as b:
            heads = b.headers(ALL, list(range(1, 251)))
            assert len(heads) == 250 and str(heads[7]["From"]) == "p7@example.org"
            assert b.raw(ALL, 9).startswith(b"From: p9@example.org")
        fetches = [c for c in imap.commands if c[0] == "UID FETCH"]
        assert len(fetches) == 4 and all("PEEK" in c[2] for c in fetches)
        assert all(c[2] for c in imap.commands if c[0] == "SELECT")          # read-only
        assert not [c for c in imap.commands if "STORE" in c[0] or "EXPUNGE" in c[0]]


def test_the_guard_ignores_an_out_of_office_but_not_a_reply(tmp_path):
    imap = FakeImap()
    root, store, settings, mailbox = box(tmp_path, imap)
    item = ready_item(root, store)
    imap.deliver(ALL, raw(MARA_ADDRESS, "Automatic reply: Hello", 1,
                          "Auto-Submitted: auto-replied\r\n"), NOW.date())
    with mailbox as b:
        assert send.mailbox_hold(item, MARA_ADDRESS, b, root) == ""
    imap.deliver(ALL, raw(MARA_ADDRESS, "Re: Hello", 2), NOW.date())
    with mailbox as b:
        assert send.mailbox_hold(item, MARA_ADDRESS, b, root).startswith("they wrote to you")


def test_the_guard_holds_on_auto_generated_without_an_out_of_office_subject(tmp_path):
    imap = FakeImap()
    root, store, settings, mailbox = box(tmp_path, imap)
    item = ready_item(root, store)
    imap.deliver(ALL, raw(MARA_ADDRESS, "Your ticket 4411", 1,
                          "Auto-Submitted: auto-generated\r\n"), NOW.date())
    with mailbox as b:
        assert send.mailbox_hold(item, MARA_ADDRESS, b, root).startswith("they wrote to you")


def test_the_guard_holds_when_a_header_cannot_be_read(tmp_path, monkeypatch):
    imap = FakeImap()
    root, store, settings, mailbox = box(tmp_path, imap)
    item = ready_item(root, store)
    imap.deliver(ALL, raw(MARA_ADDRESS, "Automatic reply: Hello", 1,
                          "Auto-Submitted: auto-replied\r\n"), NOW.date())
    monkeypatch.setattr(send, "_parse_headers", lambda raw: None)
    with mailbox as b:
        assert send.mailbox_hold(item, MARA_ADDRESS, b, root).startswith("they wrote to you")


def test_the_guard_finds_a_colleagues_reply_in_the_thread(tmp_path):
    root, store, settings = make_folder(tmp_path)
    prepare(root, store)
    write_trial(root)
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    seqrun.approve(store, e.id, now=NOW)
    seqrun.run(root, now=NOW, store=store)
    first = outreach.get_item(root, e.steps[0].item)
    smtp, imap = FakeSmtp(), FakeImap()
    send.SendState.load(root).mark_scan(first.send_at)
    sendqueue.due(root, now=first.send_at, store=store, smtp_factory=smtp.factory,
                  imap_factory=imap.factory, password=GOOD_PASSWORD)
    sent = outreach.get_item(root, e.steps[0].item)
    assert sent.state == "sent" and sent.message_id
    follow = outreach.get_item(root, enrolments.get(root, e.id).steps[2].item)
    mailbox = send.Mailbox(settings, GOOD_PASSWORD, imap.factory)
    when = sent.sent.date() + timedelta(days=1)
    # our own follow-up in the thread (All Mail holds what we sent) is not a reply
    imap.deliver(ALL, raw(settings.from_addr, "Re: A question", 1,
                          f"In-Reply-To: {sent.message_id}\r\n"), when)
    with mailbox as b:
        assert send.mailbox_hold(follow, MARA_ADDRESS, b, root) == ""
    # a colleague answering in the thread is
    imap.deliver(ALL, raw("Jonas Weber <jonas@lindenhof-data.example.com>", "Re: A question",
                          2, f"References: <x@example.org>\r\n {sent.message_id}\r\n"), when)
    with mailbox as b:
        assert send.mailbox_hold(follow, MARA_ADDRESS, b, root).startswith("they wrote to you")


def _refusing(monkeypatch, answer):
    """The server answers a HEADER search with `answer` (an exception or a reply)."""
    real = send_fakes._ImapConn.search

    def search(self, charset, *criteria):
        if "HEADER" in criteria:
            if isinstance(answer, Exception):
                raise answer
            return answer
        return real(self, charset, *criteria)

    monkeypatch.setattr(send_fakes._ImapConn, "search", search)


def test_a_server_that_refuses_the_thread_search_skips_it_for_that_send(tmp_path, monkeypatch,
                                                                        caplog):
    root, store, settings = make_folder(tmp_path)
    prepare(root, store)
    write_trial(root)
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    seqrun.approve(store, e.id, now=NOW)
    seqrun.run(root, now=NOW, store=store)
    first = outreach.get_item(root, e.steps[0].item)
    imap = FakeImap()
    send.SendState.load(root).mark_scan(first.send_at)
    sendqueue.due(root, now=first.send_at, store=store, smtp_factory=FakeSmtp().factory,
                  imap_factory=imap.factory, password=GOOD_PASSWORD)
    sent = outreach.get_item(root, e.steps[0].item)
    follow = outreach.get_item(root, enrolments.get(root, e.id).steps[2].item)
    when = sent.sent.date() + timedelta(days=1)
    imap.deliver(ALL, raw("Jonas Weber <jonas@lindenhof-data.example.com>", "Re: A question",
                          2, f"In-Reply-To: {sent.message_id}\r\n"), when)
    mailbox = send.Mailbox(settings, GOOD_PASSWORD, imap.factory)
    for answer in (imaplib.IMAP4.error("BAD unknown search key"), ("NO", [b"not supported"])):
        _refusing(monkeypatch, answer)
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger="hermitcrm.send"), mailbox as b:
            assert send.mailbox_hold(follow, MARA_ADDRESS, b, root) == ""   # no sign of a reply
        assert [r for r in caplog.records if "thread check is skipped" in r.getMessage()]
    # mail from the contact herself still holds it
    imap.deliver(ALL, raw(MARA_ADDRESS, "Re: A question", 3), when)
    with mailbox as b:
        assert send.mailbox_hold(follow, MARA_ADDRESS, b, root).startswith("they wrote to you")
    # a lost connection is not a refusal: the send waits and tries again
    quiet = FakeImap()
    _refusing(monkeypatch, imaplib.IMAP4.abort("socket closed"))
    with send.Mailbox(settings, GOOD_PASSWORD, quiet.factory) as b, \
            pytest.raises(send.SendError) as err:
        send.mailbox_hold(follow, MARA_ADDRESS, b, root)
    assert err.value.kind == send.TEMPORARY


@pytest.mark.parametrize("answer", [("NO", [b"[UNAVAILABLE] Service temporarily unavailable"]),
                                    ("NO", [b"[THROTTLED] Too many commands"])])
def test_a_busy_server_is_not_a_refused_thread_search(tmp_path, monkeypatch, answer):
    """A NO that means "not now" holds the send for a retry; it never skips the check."""
    root, store, settings = make_folder(tmp_path)
    imap = FakeImap()
    _refusing(monkeypatch, answer)
    with send.Mailbox(settings, GOOD_PASSWORD, imap.factory) as b, \
            pytest.raises(send.SendError) as err:
        b.thread_replies(["<a1@mail.example.com>"], NOW.date())
    assert err.value.kind == send.TEMPORARY
