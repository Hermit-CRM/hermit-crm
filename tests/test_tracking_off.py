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

"""Open tracking off changes nothing at all (phase 7 acceptance).

- build_message gives, byte for byte, the golden mails in tests/fixtures/tracking/,
  which the branch before open tracking wrote (tracking_golden.py says how);
- an item file written before keeps its bytes, read and written again;
- with no tracking keys, `tracking_enabled = false`, switched on but not ticked as
  understood, or on but the sequence's `track_opens = false`: scheduling writes no
  `track_token`, a full tick sends the sequence mail with exactly the bytes of the
  untracked build_message, no item file gains a key, and no connection, urlopen or
  OS-store lookup is tried."""

from __future__ import annotations

import pytest

import tracking_golden as golden
from hermitcrm import outreach, send
from hermitcrm.store import load_config
from send_fakes import NOW, FakeImap, FakeSmtp
from tracking_fakes import ON, TRACKED, TRIAL, Guard, first, started, tick

TRACK_LINES = ("track_token:", "opens:", "opened:", "open_last:")


@pytest.fixture
def guard(monkeypatch):
    return Guard(monkeypatch)


def test_build_message_gives_the_golden_bytes():
    with golden.utc():
        built = golden.messages()
    for name, data in built.items():
        assert data == (golden.HERE / name).read_bytes(), name


def test_an_item_file_written_before_keeps_its_bytes(tmp_path):
    (tmp_path / "outreach").mkdir()
    assert golden.item_texts(tmp_path) == {
        name: (golden.HERE / name).read_bytes() for name in ("item-queued.md", "item-sent.md")}
    for name in ("item-queued.md", "item-sent.md"):
        text = (golden.HERE / name).read_text(encoding="utf-8")
        item = outreach.item_from_text("x", text)
        assert (item.track_token, item.opens, item.opened, item.open_last) == ("", 0, None, None)
        assert outreach.item_text(item) == text


CASES = {
    "no-keys": ({}, TRACKED),
    "switched-off": ({**ON, "tracking_enabled": False,
                      "tracking_block_countries": ["DE"]}, TRACKED),
    "not-understood": ({**ON, "tracking_understood": False}, TRACKED),
    "track-opens-false": (ON, TRIAL),
}


@pytest.mark.parametrize("case", list(CASES))
def test_tracking_off_makes_no_request_and_the_same_bytes(tmp_path, guard, case):
    config, text = CASES[case]
    root, store, e = started(tmp_path, config, text=text)     # the company is in the US
    item = first(root, e)
    assert item.state == "queued" and item.track_token == ""
    path = root / item.path
    assert not [k for k in TRACK_LINES if k in path.read_text(encoding="utf-8")]
    smtp, imap = FakeSmtp(), FakeImap()
    tick(root, store, item.send_at, smtp, imap)
    [msg] = smtp.sent
    sent = first(root, e)
    assert sent.state == "sent"
    settings = send.settings_from_config(load_config(root))
    expected = send.build_message(sent, "mara@lindenhof-data.example.com", settings,
                                  message_id=sent.message_id, when=NOW)
    assert msg.as_bytes() == expected.as_bytes()
    assert not msg.is_multipart() and msg.get_content_type() == "text/plain"
    assert b"<img" not in msg.as_bytes() and b"t.example.com" not in msg.as_bytes()
    assert not [k for k in TRACK_LINES if k in path.read_text(encoding="utf-8")]
    assert guard.calls == []


def test_tracking_off_a_whole_sequence_writes_no_tracking_key_anywhere(tmp_path, guard):
    root, store, e = started(tmp_path, {**ON, "tracking_enabled": False})
    smtp, imap = FakeSmtp(), FakeImap()
    tick(root, store, first(root, e).send_at, smtp, imap)
    for path in (root / "outreach").glob("*.md"):
        assert not [k for k in TRACK_LINES if k in path.read_text(encoding="utf-8")], path
    assert guard.calls == []
