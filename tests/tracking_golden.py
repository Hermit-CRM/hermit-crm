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

"""The inputs of the golden mails and the golden item file (open tracking, phase 7).

The files in tests/fixtures/tracking/ were written by `write_goldens` with the
`build_message` and `write_item` of the branch before open tracking existed (the
sequences loose-ends branch, migration 32), with a fixed boundary and the time zone
UTC. With tracking off, this branch must give the same bytes. Everything here is
fictional (example.com, example.org)."""

from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from pathlib import Path

from hermitcrm import attachments, outreach, send

HERE = Path(__file__).resolve().parent / "fixtures" / "tracking"
BOUNDARY = "===============golden-boundary=="
WHEN = datetime(2026, 12, 14, 9, 31, tzinfo=timezone.utc)
SETTINGS = {"send_from": "sam@mail.example.com", "owner_name": "Sam Example",
            "my_addresses": ["sam@mail.example.com"]}
PDF = b"%PDF-1.4\n% a fictional one-pager\n" + bytes(range(256)) + b"\n%%EOF\n"
ATTACHMENT = attachments.Attachment(file="0123456789ab-One pager.pdf", name="One pager.pdf",
                                    size=len(PDF), type="application/pdf")


def manual_item() -> outreach.Item:
    return outreach.Item(
        id="2026-12-14T0900-email-lindenhof-data-mara-keller", state="queued",
        kind="first-touch", channel="email", company="lindenhof-data", contact="mara-keller",
        subject="Your second office", language="en",
        body="Hi Mara,\n\nThe second office this autumn caught my eye. Where does it hurt "
             "most right now: pipeline, conversion or deal size?\n\nSam\n\n"
             "If this is not for you, tell me and I will not write again.\n")


def sequence_item() -> outreach.Item:
    """A sequence's follow-up: non-ASCII, so quoted-printable, and threaded."""
    return outreach.Item(
        id="2026-12-14T0901-email-lindenhof-data-mara-keller", state="queued",
        kind="follow-up", channel="email", company="lindenhof-data", contact="mara-keller",
        enrolment="2026-12-10T1000-trial-lindenhof-data-mara-keller", step=3,
        subject="Re: Größe der Büros", language="de",
        body="Hallo Mara,\n\nist meine Nachricht zur Größe der Büros angekommen? ✓\n\nSam\n")


def attachment_item() -> outreach.Item:
    item = manual_item()
    item.id = "2026-12-14T0902-email-lindenhof-data-mara-keller"
    item.attachments = [ATTACHMENT]
    return item


def messages() -> dict[str, bytes]:
    """{file name: bytes} of the three golden mails, built with `send.build_message`."""
    s = send.settings_from_config(SETTINGS)
    out = {}
    msg = send.build_message(manual_item(), "mara@example.org", s,
                             message_id="<golden.1@mail.example.com>", when=WHEN)
    out["manual.eml"] = msg
    msg = send.build_message(sequence_item(), "mara@example.org", s,
                             message_id="<golden.2@mail.example.com>",
                             in_reply_to="<golden.0@mail.example.com>",
                             references="<golden.0@mail.example.com>", when=WHEN)
    out["sequence.eml"] = msg
    msg = send.build_message(attachment_item(), "mara@example.org", s,
                             message_id="<golden.3@mail.example.com>", when=WHEN,
                             attachments=[(ATTACHMENT, PDF)])
    msg.set_boundary(BOUNDARY)
    out["attachment.eml"] = msg
    return {name: m.as_bytes() for name, m in out.items()}


def sent_item() -> outreach.Item:
    """A sequence's email as the app leaves it once sent: every send key set."""
    sent = datetime(2026, 12, 14, 10, 31)
    item = sequence_item()
    item.state, item.mailbox = "sent", "cold"
    item.created = item.drafted = datetime(2026, 12, 10, 10, 0)
    item.ready = datetime(2026, 12, 10, 11, 0)
    item.queued, item.send_at, item.sent = datetime(2026, 12, 14, 8, 0), sent, sent
    item.send_hash, item.message_id, item.send_tries = "0123456789abcdef0123", \
        "<golden.2@mail.example.com>", 1
    item.sent_with = "2026-12-14T1031-email-out"
    return item


def item_texts(root) -> dict[str, bytes]:
    """{file name: bytes} of the golden item files, written by `outreach.write_item`."""
    out = {}
    for name, item in (("item-queued.md", sequence_item()), ("item-sent.md", sent_item())):
        outreach.write_item(root, item)
        out[name] = (Path(root) / item.path).read_bytes()
    return out


class utc:
    """The process's local time zone set to UTC for a block (Date headers use it)."""

    def __enter__(self):
        self.old = os.environ.get("TZ")
        os.environ["TZ"] = "UTC"
        time.tzset()

    def __exit__(self, *exc):
        if self.old is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = self.old
        time.tzset()


def write_goldens(scratch) -> None:          # pragma: no cover - run once, by hand
    HERE.mkdir(parents=True, exist_ok=True)
    with utc():
        for name, data in messages().items():
            (HERE / name).write_bytes(data)
    (Path(scratch) / "outreach").mkdir(parents=True, exist_ok=True)
    for name, data in item_texts(scratch).items():
        (HERE / name).write_bytes(data)
