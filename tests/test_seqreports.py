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

"""Sequences phase 6, task 1 (spec 6.12): the report per sequence, per step and
per mailbox. The cohort is the enrolments approved in the period; a reply is
credited to the last step done before it; every number links to its rows.
Every person, company and address is fictional (example.com)."""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from urllib.parse import unquote_plus

from fastapi.testclient import TestClient
from send_fakes import make_folder
from sequence_fakes import write_trial

from hermitcrm import enrolments, mailboxes, outreach, reports, send, seqreports
from hermitcrm.enrolments import Enrolment, StepRun
from hermitcrm.store import load_config
from hermitcrm.web import create_app

TODAY = date(2026, 10, 30)
TRIAL = "Trial: email, call, email, task"
DAAN = ("kestrel-metrics", "daan-visser")
INES = ("ravenmoor-systems", "ines-moreau")
OLIVER = ("tallpine-software", "oliver-hart")
CIARAN = ("saltmarsh-labs", "ciaran-doyle")
MARA = ("lindenhof-data", "mara-keller")
SEAN = ("saltmarsh-labs-ai", "sean-brady")
ADDRESSES = ["sam@example.com", "sam@mail.example.com", "kim@example.com", "lee@example.com"]


def at(day, hour=9, minute=0):
    return datetime(2026, 10, day, hour, minute)


def folder(tmp_path, config=None):
    root, store, _ = make_folder(tmp_path, {"my_addresses": ADDRESSES, **(config or {})})
    write_trial(root)
    return root, store


def enrol(root, who, *, eid=None, sequence="trial", name=TRIAL, state="active",
          stop_reason="", created=None, approved=at(16), finished=None, done=None):
    """Write an enrolment of the trial's four steps. `done`: {n: (state, when)}."""
    steps = [StepRun(1, "email", item=f"item-{who[1]}-1"), StepRun(2, "call", wait_days=2),
             StepRun(3, "email", wait_days=3, item=f"item-{who[1]}-3"),
             StepRun(4, "task", wait_days=2, title="Decide: keep or drop")]
    for n, (st, when) in (done or {}).items():
        steps[n - 1].state, steps[n - 1].done = st, when
    e = Enrolment(id=eid or f"2026-10-16T0900-{sequence}-{who[0]}-{who[1]}", state=state,
                  sequence=sequence, name=name, company=who[0], contact=who[1],
                  step=1 + sum(1 for s in steps if s.is_closed), steps=steps,
                  stop_reason=stop_reason, created=created or approved or at(16),
                  approved=approved, finished=finished)
    enrolments.write(root, e)
    return e


def reply(store, who, when, contact=None, outcome="", channel="email"):
    return store.create_interaction(who[0], channel=channel, direction="in",
                                    contact=contact or who[1], date=when, outcome=outcome,
                                    subject="Re: a question", body="Thanks for writing.")


def build(store, start=date(2026, 10, 1), end=TODAY):
    return reports.build(store, reports.Period(start, end), TODAY, 14)


def section(store, **kw):
    return build(store, **kw)["sequences"]


def seq(report_or_section, sid="trial"):
    s = report_or_section.get("sequences", report_or_section)
    if isinstance(s, dict):
        s = s["sequences"]
    return next(r for r in s if r["id"] == sid)


def step(row, n):
    return next(s for s in row["steps"] if s["n"] == n)


def sent_item(root, store, who, when, *, mailbox="", iid=None, log=True):
    """An email the app sent: its interaction and the outreach item that points at it."""
    it = store.create_interaction(who[0], channel="email", direction="out", contact=who[1],
                                  date=when, subject="A question", body="Hi,\n\nA question.\n",
                                  source="outreach") if log else None
    item = outreach.Item(id=iid or f"{when:%Y-%m-%dT%H%M}-email-{who[0]}-{who[1]}",
                         state="sent", kind="first-touch", channel="email", company=who[0],
                         contact=who[1], subject="A question", body="Hi,\n\nA question.\n",
                         language="en", created=when, drafted=when, ready=when, sent=when,
                         sent_with=it.id if it else "missing-interaction", mailbox=mailbox,
                         enrolment="2026-10-16T0900-trial-x")
    outreach.write_item(root, item)
    return item, it


def bounce(root, address, item):
    path = root / "outreach" / "suppressed.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    old = path.read_text(encoding="utf-8") if path.exists() else ""
    path.write_text(old + f'\n[[suppressed]]\naddress = "{address}"\nreason = "bounced"\n'
                    f'date = "2026-10-20"\nitem = "{item.id}"\n', encoding="utf-8")


def client(root):
    config = load_config(root)
    config["push_enabled"] = False
    config["disclaimer_accepted"] = "2026-09-01T09:00:00"
    app = create_app(root, config)
    app.state.store.clock = lambda: datetime.combine(TODAY, datetime.min.time().replace(hour=9))
    app.state.setup_redirected = True
    return TestClient(app, follow_redirects=False)


# ------------------------------------------------------------------ per sequence


def test_a_sequence_row_counts_its_cohort(tmp_path):
    root, store = folder(tmp_path)
    a = enrol(root, DAAN, done={1: ("done", at(16, 10))})
    b = enrol(root, INES, approved=at(18), done={1: ("done", at(18, 10))},
              state="stopped", stop_reason="replied", finished=at(25))
    reply(store, INES, at(25))                   # after the period: it still counts
    enrol(root, OLIVER, approved=datetime(2026, 9, 20, 9), created=datetime(2026, 9, 20, 9))
    enrol(root, MARA, state="review", approved=None, created=at(15))    # never approved
    s = section(store, end=date(2026, 10, 20))
    row = seq(s)
    assert (row["name"], row["enrolled"], row["replied"]) == (TRIAL, 2, 1)
    rows = build(store, end=date(2026, 10, 20))["rows"]
    got = rows.get(row["keys"]["enrolled"])
    assert row["keys"]["enrolled"] == "seq.trial.enrolled"
    assert sorted(r.id for r in got) == sorted([a.id, b.id])
    first = next(r for r in got if r.id == a.id)
    assert (first.kind, first.slug, first.company, first.cslug) == (
        "enrolment", "kestrel-metrics", "Kestrel Metrics", "daan-visser")
    assert first.label == f"Daan Visser: {TRIAL}" and first.url == f"/sequences/{a.id}"
    assert first.date == at(16)
    assert reports.row_columns(got)[:3] == ["company", "contact", "enrolment"]
    # The steps come from the enrolments' snapshots, every one of them shown.
    assert [(x["n"], x["type"]) for x in row["steps"]] == [
        (1, "email"), (2, "call"), (3, "email"), (4, "task")]
    assert step(row, 1)["done"] == 2


def test_a_reply_after_a_call_is_credited_to_the_call(tmp_path):
    root, store = folder(tmp_path)
    enrol(root, MARA, state="stopped", stop_reason="replied", finished=at(21, 10),
          done={1: ("done", at(16, 10)), 2: ("done", at(20, 11))})
    reply(store, MARA, at(21, 9))
    row = seq(section(store))
    assert row["replied"] == 1
    assert [(x["n"], x["done"], x["replied"]) for x in row["steps"]] == [
        (1, 1, 0), (2, 1, 1), (3, 0, 0), (4, 0, 0)]
    rows = build(store)["rows"]
    assert step(row, 2)["keys"]["replied"] == "seq.trial.step.2.replied"
    assert [r.cslug for r in rows.get("seq.trial.step.2.replied")] == ["mara-keller"]
    assert rows.get("seq.trial.step.1.replied") == []


def test_a_skipped_step_is_never_credited(tmp_path):
    root, store = folder(tmp_path)
    enrol(root, MARA, state="stopped", stop_reason="replied", finished=at(21, 10),
          done={1: ("done", at(16, 10)), 2: ("skipped", at(20, 11))})
    reply(store, MARA, at(21, 9))
    row = seq(section(store))
    assert [(x["n"], x["done"], x["replied"]) for x in row["steps"]][:2] == [(1, 1, 1), (2, 0, 0)]


def test_a_reply_during_review_counts_as_replied(tmp_path):
    root, store = folder(tmp_path)
    # Enrolled on the 14th, the reply came on the 15th while it waited in review, approved
    # on the 16th; the engine stopped it at once. Another contact of the company wrote.
    enrol(root, CIARAN, created=at(14), approved=at(16), finished=at(16, 9, 5),
          state="stopped", stop_reason="replied")
    reply(store, CIARAN, at(15, 11), contact="niamh-walsh", outcome="interested")
    row = seq(section(store))
    assert (row["enrolled"], row["replied"], row["positive"]) == (1, 1, 1)
    assert (step(row, 1)["done"], step(row, 1)["replied"], step(row, 1)["positive"]) == (0, 1, 1)
    # An inbound mail before the day of enrolling is not that reply: credited all the same.
    root2, store2 = folder(tmp_path / "two")
    enrol(root2, CIARAN, created=at(14), approved=at(16), finished=at(16, 9, 5),
          state="stopped", stop_reason="replied")
    reply(store2, CIARAN, at(13, 11), outcome="interested")
    row = seq(section(store2))
    assert (row["replied"], row["positive"], step(row, 1)["replied"]) == (1, 0, 1)


def test_positive_follows_the_ladder(tmp_path):
    root, store = folder(tmp_path)
    one = {1: ("done", at(16, 10))}
    kw = dict(state="stopped", stop_reason="replied", finished=at(20), done=one)
    enrol(root, DAAN, **kw)
    reply(store, DAAN, at(19), outcome="interested")                    # the reply itself
    enrol(root, INES, **kw)
    reply(store, INES, at(19))
    reply(store, INES, at(22), outcome="successful")                   # a later inbound
    enrol(root, OLIVER, **kw)
    mine = reply(store, OLIVER, at(19))                                # a verdict you confirmed
    enrol(root, MARA, **kw)
    ai = reply(store, MARA, at(19))                                    # the AI's verdict only
    enrol(root, SEAN, **kw)
    reply(store, SEAN, at(19))
    store.create_interaction(SEAN[0], channel="email", direction="out", contact=SEAN[1],
                             date=at(21), outcome="interested", body="Out, not in.")
    path = outreach.replies_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        f"{OLIVER[0]}/{mine.id}": {"verdict": "interested", "by": "you"},
        f"{MARA[0]}/{ai.id}": {"verdict": "interested", "by": "ai"}}), encoding="utf-8")
    enrol(root, CIARAN, done=one)                                     # no reply: never positive
    reply(store, CIARAN, at(19), outcome="interested")
    row = seq(section(store))
    assert (row["enrolled"], row["replied"], row["positive"]) == (6, 5, 3)
    assert (step(row, 1)["replied"], step(row, 1)["positive"]) == (5, 3)
    rows = build(store)["rows"]
    assert sorted(r.slug for r in rows.get("seq.trial.positive")) == [
        "kestrel-metrics", "ravenmoor-systems", "tallpine-software"]


def test_bounced_and_opted_out_come_from_the_stop_reason(tmp_path):
    root, store = folder(tmp_path)
    one = {1: ("done", at(16, 10))}
    enrol(root, DAAN, state="stopped", stop_reason="bounced", finished=at(17), done=one)
    enrol(root, INES, state="stopped", stop_reason="opted-out", finished=at(18), done=one)
    enrol(root, OLIVER, state="stopped", stop_reason="do-not-contact", finished=at(18), done=one)
    reply(store, OLIVER, at(18))                    # stopped for another reason: no reply
    row = seq(section(store))
    assert (row["bounced"], row["opted_out"], row["replied"], row["finished_no_reply"]) == (
        1, 1, 0, 0)
    rows = build(store)["rows"]
    assert [r.slug for r in rows.get("seq.trial.bounced")] == ["kestrel-metrics"]
    assert [r.slug for r in rows.get("seq.trial.opted_out")] == ["ravenmoor-systems"]
    assert rows.get("seq.trial.bounced")[0].status == "stopped: bounced"


def test_finished_without_a_reply(tmp_path):
    root, store = folder(tmp_path)
    all_done = {n: ("done", at(15 + n)) for n in (1, 2, 3, 4)}
    enrol(root, DAAN, state="finished", finished=at(20), done=all_done)
    enrol(root, INES, done={1: ("done", at(16, 10))})            # still running
    row = seq(section(store))
    assert (row["enrolled"], row["finished_no_reply"], row["replied"]) == (2, 1, 0)
    assert [x["done"] for x in row["steps"]] == [2, 1, 1, 1]
    assert [r.slug for r in build(store)["rows"].get("seq.trial.finished_no_reply")] == [
        "kestrel-metrics"]


def test_a_removed_sequence_shows_its_enrolment_name(tmp_path):
    root, store = folder(tmp_path)
    enrol(root, DAAN, sequence="gone", name="Old: a sequence no longer in the library")
    enrol(root, INES)
    s = section(store)
    assert [(r["id"], r["name"]) for r in s["sequences"]] == [
        ("gone", "Old: a sequence no longer in the library"), ("trial", TRIAL)]
    got = build(store)["rows"].get("seq.gone.enrolled")
    assert got[0].label == "Daan Visser: Old: a sequence no longer in the library"


# ------------------------------------------------------------------ links


LINK = re.compile(r'href="/reports/rows\?key=([^&"]+)&amp;([^"]+)">(\d+)</a>')


def shown(s):
    """Every (number, key) pair of the section."""
    for r in s["sequences"]:
        for what, key in r["keys"].items():
            yield r[what], key
        for x in r["steps"]:
            for what, key in x["keys"].items():
                yield x[what], key
    for m in s["mailboxes"]:
        for what, key in m["keys"].items():
            yield m[what], key


def test_every_number_links_to_its_rows(tmp_path):
    root, store = folder(tmp_path)
    one = {1: ("done", at(16, 10))}
    enrol(root, DAAN, state="stopped", stop_reason="replied", finished=at(19), done=one)
    reply(store, DAAN, at(19), outcome="interested")
    enrol(root, INES, state="stopped", stop_reason="bounced", finished=at(17), done=one)
    enrol(root, OLIVER, state="finished", finished=at(25),
          done={n: ("done", at(15 + n)) for n in (1, 2, 3, 4)})
    item, _ = sent_item(root, store, DAAN, at(16, 10))
    bounce(root, "daan@example.org", item)
    report = build(store)
    s, rows = report["sequences"], report["rows"]
    pairs = list(shown(s))
    assert len(pairs) == 6 + 4 * 3 + 2 and sum(n for n, _ in pairs) > 10
    for count, key in pairs:
        assert key.startswith(("seq.", "seqbox.")) and len(rows.get(key)) == count, key
    assert {k for _, k in pairs} == {k for k in rows.keys()
                                     if k.startswith(("seq.", "seqbox."))}
    # The page links every number that is not zero, with the period's query.
    page = client(root).get("/reports?period=custom&from=2026-10-01&to=2026-10-30").text
    body = page.split('<section id="sequences">', 1)[1].split("</section>", 1)[0]
    linked = {unquote_plus(k): int(n) for k, _, n in LINK.findall(body)}
    assert linked == {k: n for n, k in pairs if n}
    c = client(root)
    for key in linked:
        r = c.get(f"/reports/rows?key={key}&period=custom&from=2026-10-01&to=2026-10-30")
        assert r.status_code == 200, key
        for row in rows.get(key):
            assert f'href="{row.url}"' in r.text
    r = c.get("/reports/rows?key=seq.trial.enrolled&period=custom&from=2026-10-01&to=2026-10-30")
    assert "<th>enrolment</th>" in r.text
    assert f'<a href="/sequences/{enrolments.every(root)[0].id}">' in r.text


# ------------------------------------------------------------------ per mailbox


def boxes(*extra):
    return [{"id": "a", "from": "sam@mail.example.com", "heir": True},
            {"id": "b", "from": "kim@example.com"}, *extra]


def test_mailboxes_sent_bounced_and_cap(tmp_path):
    root, store = folder(tmp_path, {"mailboxes": boxes()})
    enrol(root, DAAN)
    a1, _ = sent_item(root, store, DAAN, at(20), mailbox="a")
    sent_item(root, store, INES, datetime(2026, 10, 30, 8), mailbox="")    # before the list: a
    b1, _ = sent_item(root, store, OLIVER, datetime(2026, 10, 30, 8, 30), mailbox="b")
    sent_item(root, store, MARA, datetime(2026, 9, 20, 9), mailbox="b")    # before the period
    sent_item(root, store, SEAN, at(21), mailbox="b", log=False)           # no interaction
    bounce(root, "oliver@example.org", b1)
    bounce(root, "daan@example.org", outreach.Item(id="not-sent-in-the-period"))
    s = section(store)
    got = {m["id"]: (m["from"], m["sent"], m["bounced"], m["count"]) for m in s["mailboxes"]}
    assert got == {"a": ("sam@mail.example.com", 2, 0, 1), "b": ("kim@example.com", 1, 1, 1)}
    config = load_config(root)
    base = send.settings_from_config(config)
    health = mailboxes.health(store, mailboxes.load(config, base), base,
                              send.SendState.load(root), datetime(2026, 10, 30, 9))
    assert [(m["count"], m["cap"]) for m in s["mailboxes"]] == [
        (h["count"], h["cap"]) for h in health]
    rows = build(store)["rows"]
    assert sorted(r.id for r in rows.get("seqbox.a.sent")) == sorted(
        [a1.sent_with, [i for i in outreach.items(root) if i.company == INES[0]][0].sent_with])
    assert [r.kind for r in rows.get("seqbox.b.bounced")] == ["interaction"]
    assert rows.get("seqbox.b.bounced")[0].id == b1.sent_with


def test_mail_before_the_list_has_a_row(tmp_path):
    root, store = folder(tmp_path, {"mailboxes": [
        {"id": "kim", "from": "kim@example.com", "heir": True},
        {"id": "lee", "from": "lee@example.com"}]})
    enrol(root, DAAN)
    sent_item(root, store, DAAN, at(20), mailbox="")
    sent_item(root, store, INES, at(21), mailbox="kim")
    sent_item(root, store, OLIVER, at(22), mailbox="gone")     # not a box of the list
    s = section(store)
    assert [(m["id"], m["sent"]) for m in s["mailboxes"]] == [
        ("kim", 1), ("lee", 0), ("gone", 1), (seqreports.BEFORE_LIST, 1)]
    assert s["mailboxes"][2]["label"] == "gone (not a working mailbox in config.toml)"
    before = s["mailboxes"][-1]
    assert before["label"] == "before the mailboxes list" and before["cap"] is None
    assert len(build(store)["rows"].get(before["keys"]["sent"])) == 1
    assert "before the mailboxes list" in reports.render_text(build(store))


def test_no_list_gives_one_mailbox_row(tmp_path):
    root, store = folder(tmp_path)
    enrol(root, DAAN)
    s = section(store)
    assert [(m["id"], m["from"], m["sent"]) for m in s["mailboxes"]] == [
        ("default", "sam@mail.example.com", 0)]
    sent_item(root, store, DAAN, at(20), mailbox="")
    sent_item(root, store, INES, at(21), mailbox="b")       # a list that is gone: still default
    assert [(m["id"], m["sent"]) for m in section(store)["mailboxes"]] == [("default", 2)]


def test_a_broken_suppression_file_does_not_break_the_report(tmp_path):
    root, store = folder(tmp_path)
    enrol(root, DAAN)
    item, _ = sent_item(root, store, DAAN, at(20))
    bounce(root, "daan@example.org", item)
    assert section(store)["mailboxes"][0]["bounced"] == 1
    (root / "outreach" / "suppressed.toml").write_text("[[suppressed]\nbroken", encoding="utf-8")
    s = section(store)
    assert (s["mailboxes"][0]["sent"], s["mailboxes"][0]["bounced"]) == (1, 0)
    assert len(s["notes"]) == 1 and "suppressed.toml" in s["notes"][0]
    assert s["notes"][0] in reports.render_text(build(store))
    page = client(root).get("/reports")
    assert page.status_code == 200 and "suppressed.toml" in page.text


# ------------------------------------------------------------------ the page


def test_the_page_and_text_show_the_section(tmp_path):
    root, store = folder(tmp_path)
    enrol(root, DAAN, state="stopped", stop_reason="replied", finished=at(19),
          done={1: ("done", at(16, 10))})
    reply(store, DAAN, at(19))
    enrolments.write(root, Enrolment(id="2026-10-16T0900-bare-ravenmoor-systems-ines-moreau",
                                     state="finished", sequence="bare", name="Bare: no steps",
                                     company=INES[0], contact=INES[1], created=at(16),
                                     approved=at(16), finished=at(16)))
    page = client(root).get("/reports?period=30d")
    assert page.status_code == 200
    assert '<section id="sequences">\n<h2>Sequences</h2>' in page.text
    assert page.text.index('id="messages"') < page.text.index('id="sequences"') \
        < page.text.index('id="sources"')
    body = page.text.split('<section id="sequences">', 1)[1].split("</section>", 1)[0]
    assert TRIAL in body and "sam@mail.example.com" in body and 'class="report"' in body
    bare = body.split("Bare: no steps: step</th>", 1)[1].split("</table>", 1)[0]
    assert '<td colspan="4" class="empty">none</td>' in bare
    md = reports.render_text(build(store), md=True)
    assert "\n## Sequences\n" in md
    assert md.index("## Messages") < md.index("## Sequences") < md.index("## Sources")
    assert f"| {TRIAL} | 1 | 1 | 0 | 0 | 0 | 0 |" in md
    text = reports.render_text(build(store))
    assert "\nSequences\n" in text and "## " not in text


def test_no_enrolments_no_section(tmp_path):
    root, store = folder(tmp_path)
    before = reports.render_text(build(store), md=True), reports.render_text(build(store))
    # An email outreach item that is not a sequence's changes nothing.
    outreach.write_item(root, outreach.Item(
        id="2026-10-20T0900-email-kestrel-metrics-daan-visser", state="sent", channel="email",
        company=DAAN[0], contact=DAAN[1], body="Hi", created=at(20), sent=at(20)))
    report = build(store)
    assert report["sequences"] is None
    assert not [k for k in report["rows"].keys() if k.startswith(("seq.", "seqbox."))]
    assert (reports.render_text(report, md=True), reports.render_text(report)) == before
    page = client(root).get("/reports?period=30d")
    assert page.status_code == 200 and 'id="sequences"' not in page.text
    # A LinkedIn item of an enrolment is not mail: still no section.
    outreach.write_item(root, outreach.Item(
        id="2026-10-20T0900-linkedin-kestrel-metrics-daan-visser", state="sent",
        channel="linkedin", company=DAAN[0], contact=DAAN[1], body="Hi", created=at(20),
        sent=at(20), enrolment="2026-10-16T0900-trial-x"))
    assert build(store)["sequences"] is None
    # An email item that carries an enrolment is enough to show the section.
    sent_item(root, store, INES, at(20))
    s = build(store)["sequences"]
    assert s["sequences"] == [] and [m["sent"] for m in s["mailboxes"]] == [1]
