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

"""Open tracking, phase 7 task 4: the send job asks the relays for their events at
most every 15 minutes and counts the likely-human opens on the items. A relay that
is down is one line; unknown tokens are dropped; a replayed event counts once;
Apple's proxy and an open within 3 minutes of the send never count. The relays
here are fakes, and one loopback server on 127.0.0.1."""

from __future__ import annotations

import io
import json
import subprocess
import threading
import urllib.error
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import tracking_golden as golden
from hermitcrm import doctor, outreach, secrets, send, tracking
from hermitcrm.setup import set_config_values
from outreach_fakes import git
from send_fakes import MARA, NOW, FakeImap, FakeSmtp, make_folder
from tracking_fakes import ON, RELAY, first, started, tick

SECRET = "a-fictional-relay-secret"
T1 = "0123456789abcdef0123456789abcdef"
T2 = "fedcba9876543210fedcba9876543210"
SENT = datetime(2026, 12, 14, 10, 31)          # local time; the tests run in UTC
WHEN = datetime(2026, 12, 14, 12, 0)


@pytest.fixture(autouse=True)
def in_utc():
    with golden.utc():
        yield


@pytest.fixture(autouse=True)
def no_keychain(monkeypatch):
    monkeypatch.setattr(secrets, "keychain_lookup", lambda *a, **k: "")
    monkeypatch.setattr(secrets, "secret_service_lookup", lambda *a, **k: "")


class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class Relays:
    """A fake opener: each relay base URL answers with a dict, raises, or is missing."""

    def __init__(self, answers=None):
        self.answers = dict(answers or {})
        self.requests: list = []

    def __call__(self, request, timeout=None):
        self.requests.append((request.full_url, request.get_header("Authorization"), timeout))
        base = request.full_url.split("/events?", 1)[0]
        answer = self.answers.get(base)
        if isinstance(answer, BaseException):
            raise answer
        if callable(answer):
            answer = answer(request)
        if isinstance(answer, bytes):
            return Response(answer)
        return Response(json.dumps(answer).encode())


def answer(*events, cursor="2026-12-14T11:55", now="2026-12-14T12:00"):
    return {"events": [{"token": t, "time": m, "class": c} for t, m, c in events],
            "cursor": cursor, "now": now}


def folder(tmp_path, config=None):
    root, store, _ = make_folder(tmp_path, {**ON, **(config or {})})
    secrets.set("tracking_secret", SECRET, root)
    for token, n in ((T1, 1), (T2, 2)):
        outreach.write_item(root, outreach.Item(
            id=f"2026-12-14T103{n}-email-lindenhof-data-mara-keller", state="sent",
            channel="email", company=MARA[0], contact=MARA[1], subject="Hello",
            body="Hi\n", sent=SENT, message_id=f"<t{n}@mail.example.com>",
            track_token=token, enrolment="2026-12-10T1000-trial-lindenhof-data-mara-keller"))
    git(root, "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "items")
    return root, store


def item(root, token=T1):
    return next(i for i in outreach.items(root) if i.track_token == token)


def commits(root) -> int:
    return int(git(root, "rev-list", "--count", "HEAD").strip())


def pull(root, store, relays, now=WHEN, config=None):
    from hermitcrm.store import load_config
    return tracking.pull(store, config or load_config(root), now, opener=relays)


# ------------------------------------------------------------------ counting


def test_an_apple_proxy_open_and_an_open_30_seconds_after_sending_do_not_count(tmp_path):
    root, store = folder(tmp_path)
    # Sent in minute 10:31. Minute 10:34 can be as little as 2 min 1 s later (sent
    # 10:31:59, fetched 10:34:00), so it does not count either: a true 3 minutes.
    relays = Relays({RELAY: answer((T1, "2026-12-14T10:31", "other"),       # 30 s after
                                   (T1, "2026-12-14T10:33", "google-proxy"),  # 2 minutes
                                   (T1, "2026-12-14T10:34", "other"),         # 2 to 3 minutes
                                   (T1, "2026-12-14T11:40", "apple-proxy"))})
    pull(root, store, relays)
    got = item(root)
    assert (got.opens, got.opened, got.open_last) == (0, None, None)
    relays.answers[RELAY] = answer((T1, "2026-12-14T10:35", "google-proxy"),
                                   (T1, "2026-12-14T11:02", "other"))
    pull(root, store, relays, WHEN + timedelta(minutes=15))
    got = item(root)
    assert (got.opens, got.opened, got.open_last) == (
        2, datetime(2026, 12, 14, 10, 35), datetime(2026, 12, 14, 11, 2))
    text = (root / got.path).read_text(encoding="utf-8")
    assert "opens: 2\nopened: 2026-12-14T10:35\nopen_last: 2026-12-14T11:02\n" in text


def test_an_event_dated_before_the_send_counts_as_a_scanner(tmp_path):
    root, store = folder(tmp_path)
    pull(root, store, Relays({RELAY: answer((T1, "2026-12-14T10:20", "other"))}))
    assert item(root).opens == 0


def test_events_for_unknown_tokens_are_dropped(tmp_path):
    root, store = folder(tmp_path)
    before = commits(root)
    lines = pull(root, store, Relays({RELAY: answer(
        ("00000000000000000000000000000000", "2026-12-14T11:00", "other"),
        ("not-a-token", "2026-12-14T11:00", "other"),
        (T1.upper(), "2026-12-14T11:00", "other"),
        (T1, "yesterday", "other"),
        (T1, "2026-12-14T11:00", "a-class-nobody-knows"))}))
    assert lines == []
    assert item(root).opens == 0 and item(root, T2).opens == 0
    assert commits(root) == before


def test_a_replayed_event_counts_once(tmp_path):
    root, store = folder(tmp_path)
    events = answer((T1, "2026-12-14T11:00", "other"), (T1, "2026-12-14T11:00", "google-proxy"),
                    (T2, "2026-12-14T11:10", "other"))
    relays = Relays({RELAY: events})
    pull(root, store, relays)
    assert (item(root).opens, item(root, T2).opens) == (1, 1)
    # The same events again (a lost cursor, a relay that replays): nothing more.
    send.SendState.load(root).set_tracking(pulled="", cursors={})
    before = commits(root)
    pull(root, store, relays, WHEN + timedelta(minutes=15))
    assert (item(root).opens, item(root, T2).opens) == (1, 1)
    assert commits(root) == before


def test_one_commit_per_pull_that_changed_something(tmp_path):
    root, store = folder(tmp_path)
    before = commits(root)
    lines = pull(root, store, Relays({RELAY: answer((T1, "2026-12-14T11:00", "other"),
                                                    (T2, "2026-12-14T11:01", "other"))}))
    assert commits(root) == before + 1
    assert git(root, "log", "-1", "--format=%s").strip() == "tracking: opens on 2 emails"
    assert lines == ["open tracking: new opens on 2 emails"]
    assert git(root, "status", "--porcelain").strip() == ""


# ------------------------------------------------------------------ the requests


def test_each_relay_is_asked_with_the_secret_and_its_own_cursor(tmp_path):
    other = "https://t.example.org"
    root, store = folder(tmp_path, {"tracking_hosts": {"mail.example.com": RELAY,
                                                      "example.org": other,
                                                      "news.example.org": other}})
    relays = Relays({RELAY: answer(cursor="2026-12-14T11:55"),
                     other: answer(cursor="2026-12-14T11:54")})
    pull(root, store, relays)
    assert sorted(relays.requests) == [
        (f"{RELAY}/events?after=", f"Bearer {SECRET}", tracking.TIMEOUT),
        (f"{other}/events?after=", f"Bearer {SECRET}", tracking.TIMEOUT)]
    assert send.SendState.load(root).tracking["cursors"] == {RELAY: "2026-12-14T11:55",
                                                            other: "2026-12-14T11:54"}
    relays.requests.clear()
    pull(root, store, relays, WHEN + timedelta(minutes=15))
    assert sorted(u for u, _, _ in relays.requests) == [
        f"{RELAY}/events?after=2026-12-14T11%3A55", f"{other}/events?after=2026-12-14T11%3A54"]


@pytest.mark.parametrize("failure, words", [
    (urllib.error.URLError("connection refused"), "cannot be reached"),
    (urllib.error.HTTPError(RELAY, 401, "Unauthorized", {}, None), "refused the secret"),
    (urllib.error.HTTPError(RELAY, 503, "Service Unavailable", {}, None), "HTTP 503"),
    (TimeoutError("timed out"), "no answer within 5 seconds"),
    (b"<html>not json</html>", "a broken answer"),
    (b'{"no": "events"}', "not the relay protocol"),
], ids=["down", "401", "503", "timeout", "html", "no-events"])
def test_the_relay_down_is_one_line_and_the_tick_goes_on(tmp_path, failure, words, caplog):
    """One relay fails: one line (in the report, not also in the log); the other
    relay is still read; a due mail goes out in the same tick, before the relays
    are asked, so a slow relay never delays it."""
    other = "https://t.example.org"
    config = {**ON, "tracking_hosts": {"mail.example.com": RELAY, "example.org": other}}
    root, store, e = started(tmp_path, config)
    secrets.set("tracking_secret", SECRET, root)
    when = first(root, e).send_at
    relays = Relays({RELAY: failure, other: answer(now=f"{when:%Y-%m-%dT%H:%M}")})
    smtp, imap = FakeSmtp(), FakeImap()
    lines = tick(root, store, when, smtp, imap, tracking_opener=relays)
    trouble = [line for line in lines if line.startswith("open tracking:")]
    assert len(trouble) == 1 and "t.example.com could not be read" in trouble[0]
    assert lines[-1] == trouble[0]                  # asked after the send
    assert [r for r in caplog.records if r.name == "hermitcrm.tracking"] == []
    assert words in trouble[0] and SECRET not in trouble[0]
    assert len(relays.requests) == 2
    assert len(smtp.sent) == 1 and first(root, e).state == "sent"
    assert send.SendState.load(root).tracking["cursors"] == {other: "2026-12-14T11:55"}


def test_the_pull_runs_at_most_every_15_minutes_and_not_on_a_dry_run(tmp_path):
    root, store = folder(tmp_path)
    relays = Relays({RELAY: answer()})
    run = (lambda when, **kw: send_due(root, store, when, relays, **kw))
    run(NOW, dry_run=True)
    assert relays.requests == []
    run(NOW)
    run(NOW + timedelta(minutes=3))
    run(NOW + timedelta(minutes=14))
    assert len(relays.requests) == 1
    run(NOW + timedelta(minutes=15))
    assert len(relays.requests) == 2


def send_due(root, store, when, relays, **kw):
    from hermitcrm import sendqueue
    return sendqueue.due(root, now=when, store=store, smtp_factory=FakeSmtp().factory,
                         imap_factory=FakeImap().factory, password="x", tracking_opener=relays,
                         **kw)


@pytest.mark.parametrize("config", [{"send_enabled": False}, {"send_paused": True}])
def test_the_pull_runs_with_sending_off_or_paused(tmp_path, config):
    root, store = folder(tmp_path, config)
    relays = Relays({RELAY: answer((T1, "2026-12-14T11:00", "other"))})
    send_due(root, store, WHEN, relays)
    assert len(relays.requests) == 1 and item(root).opens == 1


def test_the_relay_timeout_is_5_seconds():
    assert tracking.TIMEOUT == 5.0


def test_with_no_token_yet_the_scan_is_stamped_and_not_repeated_every_tick(tmp_path, monkeypatch):
    root, store = folder(tmp_path)
    for i in outreach.items(root):
        i.track_token = ""
        outreach.write_item(root, i)
    scans = []
    real = tracking.any_token
    monkeypatch.setattr(tracking, "any_token", lambda r: scans.append(1) or real(r))
    relays = Relays({RELAY: answer()})
    send_due(root, store, WHEN, relays)
    assert scans == [1] and relays.requests == []
    assert send.SendState.load(root).tracking["pulled"] == "2026-12-14T12:00"
    send_due(root, store, WHEN + timedelta(minutes=3), relays)
    send_due(root, store, WHEN + timedelta(minutes=14), relays)
    assert scans == [1]
    send_due(root, store, WHEN + timedelta(minutes=15), relays)
    assert scans == [1, 1] and relays.requests == []


def test_without_a_secret_one_line_and_no_request(tmp_path):
    root, store = folder(tmp_path)
    secrets.unset("tracking_secret", root)
    relays = Relays({RELAY: answer()})
    lines = pull(root, store, relays)
    assert relays.requests == [] and "no relay secret" in lines[0]
    assert not tracking.pull_due(root, ON, WHEN + timedelta(minutes=14))


def test_tracking_off_asks_nobody(tmp_path):
    root, store = folder(tmp_path, {"tracking_enabled": False})
    relays = Relays({RELAY: answer()})
    assert not tracking.pull_due(root, {**ON, "tracking_enabled": False}, WHEN)
    send_due(root, store, WHEN, relays)
    assert tracking.pull(store, {**ON, "tracking_enabled": False}, WHEN, opener=relays) == []
    assert relays.requests == []
    assert send.SendState.load(root).tracking == {}


def test_a_relay_clock_off_by_more_than_2_minutes_is_said_once_and_in_doctor(tmp_path):
    root, store = folder(tmp_path)
    lines = pull(root, store, Relays({RELAY: answer(now="2026-12-14T12:07")}))
    assert lines == ["open tracking: the clock of t.example.com is 7 minutes ahead of this "
                     "computer's; opens are dated by the relay's clock"]
    found = doctor.run_checks(root, platform="linux", now=WHEN, env={},
                              runner=lambda a, **k: subprocess.CompletedProcess(a, 1, "", ""),
                              which=lambda n: None, home=root.parent / "home",
                              update_fetcher=lambda: "0.0.1",
                              update_cache=root.parent / "update.json")
    rows = {c.name: c for c in found}
    assert rows["open tracking clock"].status == doctor.WARN
    assert "7 minutes ahead" in rows["open tracking clock"].detail
    assert pull(root, store, Relays({RELAY: answer(now="2026-12-14T12:16")}),
                WHEN + timedelta(minutes=15)) == []
    assert send.SendState.load(root).tracking["skew"] == ""


# ------------------------------------------------------------------ loopback


class _Relay(BaseHTTPRequestHandler):
    def do_GET(self):                                     # noqa: N802
        if self.path.startswith("/moved"):
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:9/events")
            self.end_headers()
            return
        ok = self.headers.get("Authorization") == f"Bearer {SECRET}"
        body = json.dumps(answer((T1, "2026-12-14T11:00", "other")) if ok else {}).encode()
        self.send_response(200 if ok else 401)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def loopback():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Relay)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def test_the_real_opener_reads_a_loopback_relay_and_refuses_a_redirect(tmp_path, loopback):
    root, store = folder(tmp_path, {"tracking_hosts": {"mail.example.com": loopback}})
    from hermitcrm.store import load_config
    assert tracking.pull(store, load_config(root), WHEN) == [
        "open tracking: new opens on 1 email"]
    assert item(root).opens == 1
    set_config_values(root / "config.toml",
                      {"tracking_hosts": {"mail.example.com": loopback + "/moved"}})
    lines = tracking.pull(store, load_config(root), WHEN + timedelta(minutes=15))
    assert len(lines) == 1 and "redirect" in lines[0]
