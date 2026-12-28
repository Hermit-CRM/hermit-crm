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

"""Open tracking, phase 7 task 5: opens are shown and change nothing. The enrolment
page says "Opened 3 times, last today 10:12" under an email step; a due call whose
mail was opened says so and comes first on Home and on the sequences due list; the
report has an "opened" column marked unreliable, only once a mail was tracked."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import tracking_golden as golden
from hermitcrm import enrolments, outreach, reports, seqrun, seqtoday, today, tracking
from hermitcrm.store import load_config
from hermitcrm.web import create_app
from send_fakes import MARA, NOW, make_folder
from sequence_fakes import at_step, prepare, write_trial

WHO = "/".join(MARA)
DAAN = "kestrel-metrics/daan-visser"
CIARAN = "saltmarsh-labs/ciaran-doyle"
LATER = NOW + timedelta(days=3)
SENT = NOW + timedelta(hours=1)


@pytest.fixture(autouse=True)
def in_utc():
    with golden.utc():
        yield


@pytest.fixture
def three(tmp_path, monkeypatch):
    """Three enrolled in the trial sequence, step 1 sent, the call (step 2) due."""
    monkeypatch.setattr(seqrun, "STEP_LOCK_WAIT", 0.0)
    root, store, _ = make_folder(tmp_path)
    prepare(root, store)
    for slug in ("kestrel-metrics/daan-visser", "saltmarsh-labs/ciaran-doyle"):
        store.update_contact(*slug.split("/"), phone="+44 20 7946 0000", language="en")
    write_trial(root)
    made = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO, DAAN, CIARAN], now=NOW),
                        now=NOW)
    out = {}
    for e in made:
        seqrun.approve(store, e.id, now=NOW)
        out[e.contact] = at_step(root, e, 2, due=LATER.date(), ready=SENT)
    return root, store, out


def opened(root, e, opens, last, token="0123456789abcdef0123456789abcdef"):
    item = outreach.get_item(root, e.steps[0].item)
    item.track_token, item.opens = token, opens
    item.opened, item.open_last = (last - timedelta(hours=1) if opens > 1 else last), last
    outreach.write_item(root, item)
    return item


def client_for(root, when=LATER):
    app = create_app(root, {**load_config(root), "push_enabled": False})
    app.state.setup_redirected = True
    app.state.store.clock = lambda: when
    return TestClient(app, follow_redirects=False)


def test_the_opens_line():
    def item(opens, last):
        return outreach.Item(id="x", opens=opens, open_last=last)
    day = datetime(2026, 12, 18, 10, 12)
    assert tracking.opens_line([item(0, None)], day.date()) == ""
    assert tracking.opens_line([None], day.date()) == ""
    assert tracking.opens_line([item(3, day)], day.date()) == "Opened 3 times, last today 10:12"
    assert tracking.opens_line([item(1, day)], day.date()) == "Opened once, today 10:12"
    assert tracking.opens_line([item(1, day)], day.date() + timedelta(days=1)) == \
        "Opened once, yesterday 10:12"
    # Over several mails: the total, and the latest open.
    assert tracking.opens_line([item(1, day), item(2, day - timedelta(days=4))],
                               day.date()) == "Opened 3 times, last today 10:12"


def test_the_enrolment_page_shows_opens_under_the_email_step(three):
    root, store, es = three
    e = es["mara-keller"]
    page = client_for(root).get(f"/sequences/{e.id}").text
    assert "Opened" not in page and "sequence-opens" not in page
    opened(root, e, 3, LATER.replace(hour=10, minute=12))
    page = client_for(root).get(f"/sequences/{e.id}").text
    assert "Opened 3 times, last today 10:12" in page
    assert 'href="/help/sending#open-tracking">(unreliable)</a>' in page


def test_a_due_call_whose_mail_was_opened_says_so_and_comes_first(three):
    root, store, es = three
    config = load_config(root)
    rows = [i for i in today.build(store, config, LATER.date()).items
            if i.kind == seqtoday.SEQ_STEP]
    assert len(rows) == 3 and all("Opened" not in r.reason for r in rows)
    before = [r.contact for r in rows]
    late = before[-1]                                 # the last one alphabetically
    opened(root, next(e for e in es.values() if e.contact == late.slug), 1,
           LATER.replace(hour=9, minute=5))
    rows = [i for i in today.build(store, config, LATER.date()).items
            if i.kind == seqtoday.SEQ_STEP]
    assert rows[0].contact.slug == late.slug
    assert rows[0].reason.endswith("; Opened once, today 09:05 (unreliable)")
    assert [r.contact.slug for r in rows[1:]] == [c.slug for c in before[:-1]]
    home = client_for(root).get("/").text
    assert "Opened once, today 09:05 (unreliable)" in home
    due = client_for(root).get("/sequences?tab=due").text
    names = [c.name for c in before]
    at = {n: due.index(n) for n in names}
    assert at[late.name] < min(at[n] for n in names[:-1])


def test_an_open_changes_no_enrolment_state(three):
    root, store, es = three
    e = es["mara-keller"]
    before = (root / "sequences" / "enrolments").glob("*")
    snapshot = {p.name: p.read_bytes() for p in before}
    opened(root, e, 5, LATER.replace(hour=8))
    seqrun.run(root, now=LATER, store=store)
    after = {p.name: p.read_bytes() for p in (root / "sequences" / "enrolments").glob("*")}
    assert after == snapshot
    got = enrolments.get(root, e.id)
    assert (got.state, got.step, got.current.state) == ("active", 2, "due")


def test_the_report_has_an_opened_column_only_once_a_mail_was_tracked(three):
    root, store, es = three
    period = reports.Period(NOW.date() - timedelta(days=1), LATER.date())
    plain = reports.build(store, period, LATER.date(), 14)
    assert "opens" not in plain["sequences"]
    assert all("opened" not in r for r in plain["sequences"]["sequences"])
    page = client_for(root).get("/reports?period=30d").text
    assert "opened" not in page.split('<section id="sequences">', 1)[1].split("</section>")[0]
    assert "opened" not in reports.render_text(plain)
    # A tracked mail, not opened: the column is there with 0.
    opened(root, es["daan-visser"], 0, LATER)
    report = reports.build(store, period, LATER.date(), 14)
    assert report["sequences"]["opens"] is True
    assert [r["opened"] for r in report["sequences"]["sequences"]] == [0]
    opened(root, es["mara-keller"], 2, LATER.replace(hour=8), token="f" * 32)
    report = reports.build(store, period, LATER.date(), 14)
    row = report["sequences"]["sequences"][0]
    assert row["opened"] == 1
    assert [r.label for r in report["rows"].get(row["keys"]["opened"])] == [
        "Mara Keller: Trial: email, call, email, task"]
    page = client_for(root).get("/reports?period=30d").text
    section = page.split('<section id="sequences">', 1)[1].split("</section>")[0]
    assert 'opened <a href="/help/sending#open-tracking">(unreliable)</a>' in section
    assert "opened (unreliable)" in reports.render_text(report, md=True)


def test_open_tracking_speaks_german(three):
    """The interface has a German catalog: the settings block (with the consent
    warning) and the opens under a step are in it. The HTTP header picks the language."""
    root, store, made = three
    opened(root, made["mara-keller"], 3, LATER - timedelta(minutes=5))
    client = client_for(root)
    german = {"Accept-Language": "de"}
    page = client.get(f"/sequences/{made["mara-keller"].id}", headers=german).text
    assert "3-mal geöffnet, zuletzt heute" in page and "(unzuverlässig)" in page
    page = client.get("/settings", headers=german).text
    block = page[page.index('id="tracking"'):page.index('id="calendar"')]
    assert "Öffnungsmessung: aus" in block and "CNIL, April 2026" in block
    assert "keine Rechtsberatung" in block
    assert "Open tracking" not in block and "consent" not in block
