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

"""Open tracking, phase 7 task 3: the token written when a sequence's email is
queued, and the tracked mail: multipart/alternative, the approved plain text
exactly as it would go untracked, plus an HTML part with the image. Every check is
made again at send time; one that fails sends the mail plain."""

from __future__ import annotations

import re

import pytest

import tracking_golden as golden
from hermitcrm import outreach, send, seqrun, tracking
from hermitcrm.setup import set_config_values
from hermitcrm.store import load_config
from send_fakes import NOW, FakeImap, FakeSmtp, ready_item
from tracking_fakes import ON, RELAY, Guard, first, started, tick

PIXEL = f"{RELAY}/o/0123456789abcdef0123456789abcdef.gif"


@pytest.fixture
def guard(monkeypatch):
    return Guard(monkeypatch)


def _part_bytes(part) -> tuple:
    """What a reader sees of a text part: its type, encoding and encoded payload."""
    return (part.get_content_type(), part.get_content_charset(),
            part["Content-Transfer-Encoding"], part.get_payload(decode=False))


# ------------------------------------------------------------------ the mail


@pytest.mark.parametrize("make", [golden.manual_item, golden.sequence_item],
                         ids=["7bit", "quoted-printable"])
def test_a_tracked_mails_plain_part_is_the_approved_text(make):
    s = send.settings_from_config(golden.SETTINGS)
    item = make()
    plain = send.build_message(item, "mara@example.org", s, message_id="<p.1@mail.example.com>",
                               when=golden.WHEN)
    tracked = send.build_message(item, "mara@example.org", s,
                                 message_id="<p.1@mail.example.com>", when=golden.WHEN,
                                 pixel_url=PIXEL)
    assert tracked.get_content_type() == "multipart/alternative"
    text, html = tracked.get_payload()
    assert _part_bytes(text) == _part_bytes(plain)
    assert text.get_content() == item.body == plain.get_content()
    assert html.get_content_type() == "text/html"
    assert html["Content-Transfer-Encoding"] == "quoted-printable"
    page = html.get_content()
    assert f'<img src="{PIXEL}" width="1" height="1" alt="">' in page
    assert "<a " not in page and "href" not in page
    for header in ("From", "To", "Subject", "Date", "Message-ID", "In-Reply-To", "References"):
        assert tracked[header] == plain[header]


def test_with_files_the_alternative_comes_first_and_the_plain_part_is_unchanged():
    s = send.settings_from_config(golden.SETTINGS)
    item = golden.attachment_item()
    files = [(golden.ATTACHMENT, golden.PDF)]
    plain = send.build_message(item, "mara@example.org", s, message_id="<p.2@mail.example.com>",
                               when=golden.WHEN, attachments=files)
    tracked = send.build_message(item, "mara@example.org", s,
                                 message_id="<p.2@mail.example.com>", when=golden.WHEN,
                                 attachments=files, pixel_url=PIXEL)
    assert tracked.get_content_type() == "multipart/mixed"
    alternative, pdf = tracked.get_payload()
    assert alternative.get_content_type() == "multipart/alternative"
    assert _part_bytes(alternative.get_payload()[0]) == _part_bytes(plain.get_payload()[0])
    assert pdf.get_payload(decode=True) == golden.PDF
    assert pdf.get_filename() == "One pager.pdf"


def test_the_html_part_is_the_text_in_paragraphs_escaped():
    page = tracking.html_part("Hi <Mara> & co,\n\nline one\nline two\n\n\nSam\n", PIXEL)
    assert page == ("<html><body>\n<p>Hi &lt;Mara&gt; &amp; co,</p>\n"
                    "<p>line one<br>\nline two</p>\n<p>Sam</p>\n"
                    f'<img src="{PIXEL}" width="1" height="1" alt="">\n</body></html>\n')


def test_a_pixel_needs_a_relay_and_a_well_formed_token():
    token = "0123456789abcdef0123456789abcdef"
    assert tracking.pixel_url(RELAY + "/", token) == PIXEL
    assert tracking.pixel_url("", token) == ""
    assert tracking.pixel_url(RELAY, token.upper()) == ""
    assert tracking.pixel_url(RELAY, "../x") == ""
    assert re.fullmatch(r"[0-9a-f]{32}", tracking.new_token())


# ------------------------------------------------------------------ queue and send


def test_a_tracked_sequence_mail_gets_a_token_and_goes_out_with_the_image(tmp_path, guard):
    root, store, e = started(tmp_path, ON)
    item = first(root, e)
    assert item.state == "queued" and re.fullmatch(r"[0-9a-f]{32}", item.track_token)
    smtp, imap = FakeSmtp(), FakeImap()
    tick(root, store, item.send_at, smtp, imap)
    [msg] = smtp.sent
    sent = first(root, e)
    assert sent.state == "sent" and sent.track_token == item.track_token
    assert msg.get_content_type() == "multipart/alternative"
    text, html = msg.get_payload()
    untracked = send.build_message(sent, "mara@lindenhof-data.example.com",
                                   send.settings_from_config(load_config(root)),
                                   message_id=sent.message_id, when=NOW)
    assert _part_bytes(text) == _part_bytes(untracked)
    assert f"{RELAY}/o/{item.track_token}.gif" in html.get_content()
    logged = next(i for i in store.get(e.company).interactions if i.id == sent.sent_with)
    assert logged.body == sent.body
    # The pull runs in this tick (tracking is on and an item has a token); without a
    # saved relay secret it asks the OS store for it and makes no request.
    assert [c for c in guard.calls if c[0] != "os-store"] == []


@pytest.mark.parametrize("change", ["blocked-country", "no-country", "other-domain",
                                    "manual-item"])
def test_what_is_not_to_be_tracked_gets_no_token(tmp_path, guard, change):
    config, country = dict(ON), "US"
    if change == "blocked-country":
        country = "DE"
    elif change == "no-country":
        country = ""
    elif change == "other-domain":
        config["tracking_hosts"] = {"example.org": RELAY}
    if change == "manual-item":
        from hermitcrm import sendqueue
        root, store, _ = started(tmp_path, config, run=False)
        item = ready_item(root, store)
        sendqueue.schedule(store, [item.id], now=NOW)
        assert outreach.get_item(root, item.id).track_token == ""
        return
    root, store, e = started(tmp_path, config, country=country)
    assert first(root, e).state == "queued" and first(root, e).track_token == ""


def test_a_block_list_with_a_bad_entry_tracks_no_mail(tmp_path):
    """Fail closed: `EU` is not a country code, so nothing is tracked, not even a
    company in the US, until the list is fixed."""
    root, store, e = started(tmp_path, {**ON, "tracking_block_countries": ["EU"]})
    assert first(root, e).track_token == ""


def test_a_contact_in_a_blocked_country_gets_plain_text(tmp_path, guard):
    root, store, e = started(tmp_path, ON, country="DE")
    smtp, imap = FakeSmtp(), FakeImap()
    tick(root, store, first(root, e).send_at, smtp, imap)
    [msg] = smtp.sent
    assert msg.get_content_type() == "text/plain" and b"<img" not in msg.as_bytes()


def test_a_country_blocked_after_queueing_sends_the_mail_plain(tmp_path, guard):
    root, store, e = started(tmp_path, ON)
    item = first(root, e)
    assert item.track_token
    set_config_values(root / "config.toml", {"tracking_block_countries": ["US"]})
    smtp, imap = FakeSmtp(), FakeImap()
    tick(root, store, item.send_at, smtp, imap)
    [msg] = smtp.sent
    assert msg.get_content_type() == "text/plain" and b"<img" not in msg.as_bytes()
    assert first(root, e).track_token == item.track_token          # kept, unused


@pytest.mark.parametrize("off", [{"tracking_enabled": False}, {"tracking_understood": False},
                                 {"tracking_hosts": {}}])
def test_tracking_switched_off_after_queueing_sends_the_mail_plain(tmp_path, guard, off):
    root, store, e = started(tmp_path, ON)
    assert first(root, e).track_token
    set_config_values(root / "config.toml", off)
    smtp, imap = FakeSmtp(), FakeImap()
    tick(root, store, first(root, e).send_at, smtp, imap)
    [msg] = smtp.sent
    assert msg.get_content_type() == "text/plain"
    assert guard.calls == []


def test_the_fingerprint_ignores_the_html_part(tmp_path, guard):
    """Approved with tracking off; tracking turned on before the step is queued: it
    still sends, tracked, and nothing asks for a new approval."""
    root, store, e = started(tmp_path, {}, run=False)
    approved = first(root, e).send_hash
    set_config_values(root / "config.toml", ON)
    seqrun.run(root, now=NOW, store=store)
    item = first(root, e)
    assert item.state == "queued" and item.track_token and item.send_hash == approved
    assert send.approval_matches(store, item)
    smtp, imap = FakeSmtp(), FakeImap()
    tick(root, store, item.send_at, smtp, imap)
    [msg] = smtp.sent
    assert msg.get_content_type() == "multipart/alternative"
    sent = first(root, e)
    assert sent.state == "sent" and sent.send_hash == approved


def test_a_broken_enrolment_never_stops_the_mail(tmp_path, guard, monkeypatch):
    root, store, e = started(tmp_path, ON)

    def broken(*args, **kwargs):
        raise ValueError("a file broken by hand")

    monkeypatch.setattr(tracking, "applies", broken)
    smtp, imap = FakeSmtp(), FakeImap()
    tick(root, store, first(root, e).send_at, smtp, imap)
    [msg] = smtp.sent
    assert msg.get_content_type() == "text/plain"
