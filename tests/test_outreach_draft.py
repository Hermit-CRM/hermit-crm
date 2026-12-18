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

"""Outreach, part 03: the first-touch draft, clean_answer's hard checks (one
retry), the outreach/ files and their commits, the manual sender, the CLI."""

from __future__ import annotations

import socket

import pytest

from hermitcrm import cli, outreach, scrape
from hermitcrm.enrich import EnrichError
from hermitcrm.store import Store, split_file
from outreach_fakes import NOW, FakeAI, ai, default_draft, demo, drop_company_notes, fake_page, git

GOOD = ("Hi Mara,\n\nThe second office this autumn caught my eye.\nWe help founders build "
        "a sales team that sells without them.\nWhere does it hurt most right now: "
        "pipeline, conversion or deal size?\n\nSam")
FINDINGS = [outreach.Finding("Opened a second office", "https://a.example.com", "trigger",
                             "high"),
            outreach.Finding("Maybe hiring", "https://a.example.com", "trigger", "low")]
PROOF = ["Took a five-person team from 2 to 9 deals a quarter."]


def ctx(**kw):
    channel = kw.pop("channel", "email")
    base = dict(kind="first-touch", channel=channel, rules=outreach.channel_rules(channel),
                findings=FINDINGS, proof=PROOF,
                offer_lines=["We build your first sales team."])
    base.update(kw)
    return outreach.CheckContext(**base)


def answer(body=GOOD, subject="Your second office", findings_used=(1,),
           proof_used=(), pitch=""):
    return {"subject": subject, "body": body, "pitch": pitch,
            "findings_used": list(findings_used), "proof_used": list(proof_used)}


def problems(data, **kw):
    return outreach.clean_answer(data, ctx(**kw)).problems


# ---------------------------------------------------------------- clean_answer


def test_a_good_draft_passes():
    draft = outreach.clean_answer(answer(proof_used=PROOF), ctx())
    assert draft.problems == []
    assert draft.findings_used == [1] and draft.proof_used == PROOF
    assert draft.body.endswith("Sam\n")


# A made-up proof line in English, as the seller wrote it; the German draft below says it
# in German. Named apart from PROOF, the list the other tests use.
MADE_UP_PROOF = ("A made-up example: a 30-person software company doubled its qualified "
                 "pipeline in two quarters.")


def test_the_prompt_asks_for_proof_in_the_message_language(folder):
    result, fake = built(folder, limit=1)
    prompt = fake.of("draft")[0]["prompt"]
    assert result.items[0].language == "de"
    assert ("--- proof (cite only these, word for word, in proof_used; in the message, say "
            "it in the message's language) ---") in prompt
    assert ("cite it word for word in proof_used; in the message, say it in the message's "
            "language") in outreach.SHAPES[outreach.REPLY]


def test_a_translated_proof_passes_when_proof_used_keeps_the_playbook_words():
    ctx = outreach.CheckContext(proof=[MADE_UP_PROOF],
                                rules={"subject_max": 60, "body_max_words": 120})
    data = {"subject": "Ihr zweites Büro", "pitch": "", "findings_used": [],
            "body": "Hallo Mara,\n\nDas zweite Büro ist mir aufgefallen. Ein Softwareunternehmen "
                    "mit 30 Leuten hat seine Pipeline in zwei Quartalen verdoppelt.\nWo hakt es "
                    "gerade am meisten?\n\nSam\n",
            "proof_used": [MADE_UP_PROOF]}
    assert outreach.clean_answer(data, ctx).problems == []


@pytest.mark.parametrize("body,count", [
    (GOOD.replace("deal size?", "deal size."), 0),
    (GOOD.replace("right now:", "right now? Or:"), 2),
])
def test_exactly_one_question(body, count):
    found = problems(answer(body))
    assert f"the message asks {count} questions; it must ask exactly one" in found


def test_a_question_inside_quotes_does_not_count():
    # The quoted line is on their page, so a finding says it word for word (the quote check).
    said = [outreach.Finding('Opened a second office; their page asks "who sells when you '
                             'don\'t?"', "https://a.example.com", "trigger", "high")]
    body = GOOD.replace("The second office", 'Your line "who sells when you don\'t?" and '
                        "the second office")
    assert problems(answer(body), findings=said) == []
    french = GOOD.replace("deal size?", "deal size ?")
    assert problems(answer(french), findings=said) == []


@pytest.mark.parametrize("opening", ["I saw your second office.", "Ich habe gesehen, dass.",
                                     "Ik zag jullie kantoor.", "Je vois que.",
                                     "I'm writing because."])
def test_an_opening_i_is_refused(opening):
    body = GOOD.replace("The second office this autumn caught my eye.", opening)
    assert any(p.startswith("it opens with") for p in problems(answer(body)))
    # "In" or "Ideas" are not "I"
    body = GOOD.replace("The second office this autumn caught my eye.",
                        "In autumn you opened a second office.")
    assert problems(answer(body)) == []


def test_a_reply_to_interest_needs_the_offer_line():
    found = problems(answer(), kind="reply-to-interest")
    assert "a reply to interest must say the offer line from the playbook" in found
    body = GOOD.replace("We help founders build a sales team that sells without them.",
                        "We build  your first\nsales team.")
    assert "a reply to interest must say the offer line from the playbook" not in problems(
        answer(body), kind="reply-to-interest")


@pytest.mark.parametrize("link", ["https://calendly.com/sam/30min",
                                  "https://meetings.hubspot.com/sam",
                                  "https://outlook.office.com/bookwithme/user/abc"])
def test_a_calendar_link_is_refused(link):
    body = GOOD.replace("\n\nSam", f"\nBook here: {link}\n\nSam")
    assert any("calendar link" in p for p in problems(answer(body)))


def test_any_link_in_a_first_touch_is_refused():
    body = GOOD.replace("\n\nSam", "\nSee https://www.example.com/case\n\nSam")
    assert any(p.startswith("it contains a link") for p in problems(answer(body)))


@pytest.mark.parametrize("slot", ["Free on Tuesday at 3pm.", "Dienstag um 14 Uhr passt.",
                                  "Mardi à 14h30 ?", "How about 10:30 on the 21st.",
                                  "Could we speak this week at your convenience.",
                                  "Dinsdag om 14:00."])
def test_a_proposed_time_slot_is_refused(slot):
    body = GOOD.replace("\n\nSam", f"\n{slot}\n\nSam")
    assert any(p.startswith("it proposes a time") for p in problems(answer(body)))


@pytest.mark.parametrize("kind", [outreach.REPLY, outreach.FOLLOW_UP])
def test_a_reply_or_follow_up_keeps_their_subject_however_long(kind):
    # The thread's subject is theirs ("Re: ..."), so the 60 character limit is a
    # first touch's rule only; the prompt tells the AI the same.
    thread = ctx(kind=kind)
    long_re = "Re: " + "x" * 80

    def subject_problems(text_ctx, subject):
        found = outreach.check_text(subject, "Thanks. We build your first sales team. Where?",
                                    "", text_ctx)
        return [p for p in found if p.startswith("the subject is")]

    assert subject_problems(thread, long_re) == []
    # still refused where the subject is ours to write
    assert subject_problems(ctx(), long_re) == [
        "the subject is 84 characters; at most 60"]
    # and a missing subject is still caught on a reply
    assert "an email needs a subject" in outreach.check_text(
        "", "Thanks. We build your first sales team. Where?", "", thread)


def test_length_rules_per_channel():
    long_subject = "x" * 61
    assert "the subject is 61 characters; at most 60" in problems(answer(subject=long_subject))
    long_body = GOOD.replace("Sam", "word " * 120 + "Sam")
    assert any(p.startswith("the email is") for p in problems(answer(long_body)))
    note = "Hi Mara, the second office caught my eye. Where does it hurt most?" + " x" * 150
    pitch = "Hi Mara, thanks for connecting. We build sales teams. Where does it hurt?"
    found = problems(answer(note, subject="", pitch=pitch), channel="linkedin")
    assert any(p.startswith("the connection note is") for p in found)
    found = problems(answer("Hi Mara, the office caught my eye. Where does it hurt?",
                            pitch=pitch * 10), channel="linkedin")
    assert any(p.startswith("the pitch message is") for p in found)


def test_unknown_findings_or_proof_are_refused():
    found = problems(answer(findings_used=(1, 2, 7), proof_used=["Doubled revenue."]))
    assert "it cites finding 2, which is not a usable finding given" in found  # low
    assert "it cites finding 7, which is not a usable finding given" in found
    assert any(p.startswith("it cites proof that is not in the playbook") for p in found)


def test_a_leftover_gap_is_refused_only_when_research_could_fill_it():
    body = GOOD.replace("The second office this autumn caught my eye.",
                        "[One thing you noticed.]")
    assert any(p.startswith("it leaves a gap to fill") for p in problems(answer(body)))
    assert problems(answer(body, findings_used=()), findings=[]) == []


def test_the_opt_out_line_is_added_for_cold_email_and_not_counted():
    line = "Not relevant? Tell me and I won't write again."
    # 114 words; 124 with the line, which does not count
    draft = outreach.clean_answer(answer(GOOD.replace("Sam", "word " * 80 + "Sam")),
                                  ctx(opt_out=line))
    assert draft.body.rstrip("\n").endswith(line) and draft.problems == []


def test_not_a_draft_at_all_is_rejected():
    for data in (None, "text", answer(body=""), answer(body="```\ncode\n```")):
        with pytest.raises(outreach.Rejected):
            outreach.clean_answer(data, ctx())


# ------------------------------------------------------------ retry and drafter


@pytest.fixture
def folder(tmp_path):
    return demo(tmp_path)


def drafter_for(store, *drafts):
    fake = FakeAI(drafts=list(drafts))
    return outreach.AIDrafter(store, ai(fake), {"owner_name": "Sam Example"}), fake


def draft_once(store, drafter):
    company = store.get("lindenhof-data")
    research = outreach.Research(findings=list(FINDINGS))
    approach = outreach.playbook.load(store.root).approach("Scaling the sales team")
    return drafter.draft("first-touch", company, company.contacts["mara-keller"], research,
                         "email", approach=approach)


def test_one_retry_fixes_a_broken_draft(folder):
    root, store = folder
    bad = answer(GOOD.replace("The second office", "I saw the second office"))
    drafter, fake = drafter_for(store, bad, answer())
    draft = draft_once(store, drafter)
    assert draft.problems == [] and draft.attempts == 2
    prompts = [c["prompt"] for c in fake.of("draft")]
    assert "Your previous draft broke these rules" not in prompts[0]
    assert "Your previous draft broke these rules" in prompts[1]
    assert "it opens with \"I\"" in prompts[1]
    assert all(c["tools"] == "" for c in fake.calls)
    # German contact: the culture norms and the language are in the prompt
    assert "Language: German" in prompts[0] and "du" in prompts[0]
    assert "Sign as: Sam." in prompts[0]


SIE_GOOD = GOOD.replace("Hi Mara,", "Guten Tag Frau Keller,")


@pytest.mark.parametrize("greeting, address_form, flagged", [
    ("Hallo Mara,", "Sie", True), ("Hi Mara,", "Sie", True), ("Liebe Mara,", "Sie", True),
    ("Guten Tag Frau Keller,", "Sie", False), ("Guten Tag Mara Keller,", "Sie", False),
    ("Sehr geehrte Frau Keller,", "Sie", False),
    ("Hallo Mara,", "du", False), ("Hallo Mara,", "", False)])
def test_a_sie_contact_is_not_greeted_by_first_name(greeting, address_form, flagged):
    body = GOOD.replace("Hi Mara,", greeting)
    found = problems_for_body(body, address_form=address_form)
    assert any("Sie" in p and "first name" in p for p in found) is flagged


def problems_for_body(body, **kw):
    return outreach.check_text("Your second office", body, "", ctx(**kw))


def test_the_sie_check_runs_on_the_pitch_message_too():
    pitch = "Hallo Mara,\n\nWas hält Sie davon ab?"
    found = outreach.check_text("", SIE_GOOD, pitch, ctx(channel="linkedin",
                                                         address_form="Sie"))
    assert any("pitch message" in p and "Sie" in p for p in found)


def test_a_sie_contacts_draft_carries_the_formal_norms_and_the_greeting(folder):
    root, store = folder
    company = store.get("lindenhof-data")
    contact = company.contacts["mara-keller"]
    contact.extra["address_form"] = "Sie"
    drafter, fake = drafter_for(store, answer(SIE_GOOD))
    research = outreach.Research(findings=list(FINDINGS))
    approach = outreach.playbook.load(store.root).approach("Scaling the sales team")
    draft = drafter.draft("first-touch", company, contact, research, "email",
                          approach=approach)
    assert draft.problems == [] and draft.attempts == 1
    assert draft.norms[0].startswith("formality: formal: Sie")
    assert "greeting: Guten Tag Herr {last}, or Guten Tag Frau {last}," in draft.norms
    prompt = fake.of("draft")[0]["prompt"]
    assert "Guten Tag Herr {last}" in prompt and "formal: Sie" in prompt


def test_a_sie_contact_greeted_by_first_name_is_retried(folder):
    root, store = folder
    company = store.get("lindenhof-data")
    contact = company.contacts["mara-keller"]
    contact.extra["address_form"] = "Sie"
    drafter, fake = drafter_for(store, answer(GOOD.replace("Hi Mara,", "Hallo Mara,")),
                                answer(SIE_GOOD))
    research = outreach.Research(findings=list(FINDINGS))
    approach = outreach.playbook.load(store.root).approach("Scaling the sales team")
    draft = drafter.draft("first-touch", company, contact, research, "email",
                          approach=approach)
    assert draft.problems == [] and draft.attempts == 2
    assert "first name" in fake.of("draft")[1]["prompt"]


def test_after_one_retry_the_draft_is_shown_with_the_problem_marked(folder):
    root, store = folder
    bad = answer(GOOD.replace("deal size?", "deal size."))
    drafter, fake = drafter_for(store, bad, bad, answer())
    draft = draft_once(store, drafter)
    assert len(fake.of("draft")) == 2 and draft.attempts == 2
    assert draft.problems == ["the message asks 0 questions; it must ask exactly one"]
    assert draft.body.startswith("Hi Mara,")


def test_no_usable_answer_twice_fails(folder):
    root, store = folder
    drafter, fake = drafter_for(store, EnrichError("the CLI timed out"), "not json")
    draft = draft_once(store, drafter)
    assert draft.failed == "the AI returned no JSON object" and draft.attempts == 2


# --------------------------------------------------------------- files, commits


def built(folder, limit=3, drafts=None, research=None, framework=""):
    root, store = folder
    fake = FakeAI(research=research, drafts=drafts)
    researcher = outreach.ScrapeResearcher(ai(fake), fetcher=fake_page, today=NOW.date())
    drafter = outreach.AIDrafter(store, ai(fake), {"owner_name": "Sam Example"})
    sel = outreach.select(store, where=["stage=prospect"], limit=limit)
    return outreach.build(store, sel, researcher, drafter, now=NOW, framework=framework), fake


def commits(root) -> list[str]:
    return git(root, "log", "--format=%s").splitlines()


def test_build_writes_checked_items_one_commit_per_step(folder):
    root, store = folder
    before = len(commits(root))
    result, fake = built(folder)
    assert [i.state for i in result.items] == ["drafted"] * 3
    assert all(i.checks == [] for i in result.items)
    log = commits(root)[:len(commits(root)) - before]
    assert len(log) == 6
    # the scrape's finding, and the company's own note the draft is also written from
    assert log[-1] == ("outreach: research lindenhof-data/mara-keller (scrape, 2 findings)")
    assert log[-2] == "outreach: draft lindenhof-data/mara-keller (email, first touch): checks passed"
    for sha in git(root, "log", f"-{6}", "--format=%h").split():
        files = git(root, "show", "--name-only", "--format=", sha).split()
        # the research step also writes what it found as notes on the contact
        assert [f for f in files if f.startswith("outreach/")] and \
            all(f.startswith("outreach/") or f == "PIPELINE.md"
                or (f.startswith("companies/") and "/interactions/" in f and "-note-" in f)
                for f in files)
    item = result.items[0]
    assert item.id == "2026-10-16T0900-email-lindenhof-data-mara-keller"
    assert item.approach == "Scaling the sales team" and item.language == "de"
    # the trigger is cited; the company's own note is a finding too, left unused here
    assert [(f.text, f.used) for f in item.findings] == [
        ("Opened a second office this autumn", True),
        ("Demo company. Data pipelines for mid-size insurers.", False)]
    assert item.body.rstrip("\n").endswith("Sam")  # no opt-out line unless the playbook has one
    assert item.ai_body == item.body and item.model and item.seconds is not None
    assert item.norms and item.norms[0].startswith("formality: informal: du")


def test_item_files_are_deterministic_and_keep_the_body_byte_for_byte(folder):
    root, store = folder
    result, _ = built(folder, limit=1)
    item = result.items[0]
    path = root / item.path
    text = path.read_bytes()
    again = outreach.get_item(root, item.id)
    assert outreach.item_text(again).encode() == text            # read, write: same bytes
    meta, body = split_file(text.decode())
    absent = ("attachments", "exemplars_used", "language_pick", "stage_override",
              "lead_rule", "enrolment", "step", "mailbox",
              *outreach.TRACK_KEYS)   # absent until they apply
    assert list(meta) == [k for k in outreach.ITEM_KEYS if k not in absent]
    # a hand edit with odd whitespace survives a step byte for byte
    odd = "Hi Mara,  \n\n\tThe second office caught my eye.\nWhere does it hurt most?\n\n\nSam\n"
    meta["checks"] = []
    path.write_text(text.decode().split("\n---\n", 1)[0] + "\n---\n" + odd, encoding="utf-8")
    item, found = outreach.mark_ready(store, item.id)
    assert split_file(path.read_text())[1] == odd
    assert outreach.get_item(root, item.id).body == odd


def test_ready_rechecks_the_text_and_records_the_edit(folder):
    root, store = folder
    result, _ = built(folder, limit=1)
    item = result.items[0]
    path = root / item.path
    head, body = path.read_text().split("\n---\n", 1)
    path.write_text(head + "\n---\n" + body.replace("caught my eye", "stood out"),
                    encoding="utf-8")
    before = len(commits(root))
    ready, found = outreach.mark_ready(store, item.id)
    assert found == [] and ready.state == "ready" and ready.edit_distance == 3
    assert len(commits(root)) == before + 1
    assert commits(root)[0] == "outreach: ready lindenhof-data/mara-keller (email)"
    files = git(root, "show", "--name-only", "--format=", "HEAD").split()
    assert files == [item.path]   # the notes were written with the research, not now
    fresh = Store(root)
    fresh.load()
    [note] = [i for i in fresh.get("lindenhof-data").interactions
              if i.is_note and i.contact]   # the company's own note is not about her
    assert note.contact == "mara-keller"
    assert "Opened a second office this autumn\nSource: https://lindenhof-data.example.com" \
        in note.body
    assert fresh.get("lindenhof-data").stage == "prospect"  # a note is not a touch
    with pytest.raises(outreach.OutreachError, match="only a drafted item"):
        outreach.mark_ready(store, item.id)


def test_unready_takes_the_approval_back_in_one_commit(folder):
    root, store = folder
    result, _ = built(folder, limit=1)
    item = result.items[0]
    path = root / item.path
    head, body = path.read_text().split("\n---\n", 1)
    path.write_text(head + "\n---\n" + body.replace("caught my eye", "stood out"),
                    encoding="utf-8")
    ready, _ = outreach.mark_ready(store, item.id)
    assert ready.state == "ready" and ready.ready is not None and len(ready.edits) == 1
    before = len(commits(root))
    back = outreach.unready(store, item.id)
    assert (back.state, back.ready, back.edit_distance) == ("drafted", None, None)
    assert back.body == ready.body and "stood out" in back.body    # the approved text stays
    assert len(back.edits) == 1                  # tracked edits are append-only: kept
    assert outreach.get_item(root, item.id) == back
    assert len(commits(root)) == before + 1
    assert commits(root)[0] == "outreach: unready lindenhof-data/mara-keller (email)"
    assert git(root, "show", "--name-only", "--format=", "HEAD").split() == [item.path]
    again, _ = outreach.mark_ready(store, item.id)   # and it can be approved again
    assert again.state == "ready" and again.body == back.body


def test_unready_without_an_edit_restores_the_drafted_file_byte_for_byte(folder):
    root, store = folder
    result, _ = built(folder, limit=1)
    item = result.items[0]
    path = root / item.path
    drafted_bytes = path.read_bytes()
    outreach.mark_ready(store, item.id)
    assert path.read_bytes() != drafted_bytes
    outreach.unready(store, item.id)
    assert path.read_bytes() == drafted_bytes


def test_unready_drops_the_held_back_note_of_the_ready_state(folder):
    root, store = folder
    result, _ = built(folder, limit=1)
    item = result.items[0]
    outreach.mark_ready(store, item.id)
    held = outreach.get_item(root, item.id)
    held.send_note = "they wrote to you since 21 Oct"   # what a guard leaves on a ready card
    outreach.write_item(root, held)
    assert outreach.unready(store, item.id).send_note == ""


def test_only_a_ready_item_can_go_back_to_a_draft(folder):
    root, store = folder
    result, _ = built(folder, limit=3)
    drafted_item, skipped_item, stuck_item = result.items
    outreach.skip(store, skipped_item.id, "bad-timing")
    stuck = outreach.get_item(root, stuck_item.id)
    stuck.state = "queued"
    outreach.write_item(root, stuck)
    before = len(commits(root))
    with pytest.raises(outreach.OutreachError, match="is drafted; only a ready item can go "
                                                     "back to a draft"):
        outreach.unready(store, drafted_item.id)
    with pytest.raises(outreach.OutreachError, match="is skipped; only a ready item"):
        outreach.unready(store, skipped_item.id)
    with pytest.raises(outreach.OutreachError, match="is queued; only a ready item.*"
                                                     "unschedule it first"):
        outreach.unready(store, stuck_item.id)
    stuck.state = "failed"
    outreach.write_item(root, stuck)
    with pytest.raises(outreach.OutreachError, match="is failed; only a ready item.*"
                                                     "retry it first"):
        outreach.unready(store, stuck_item.id)
    with pytest.raises(outreach.OutreachError, match="no outreach item"):
        outreach.unready(store, "nope")
    assert len(commits(root)) == before                  # a refusal writes nothing
    assert outreach.get_item(root, stuck_item.id).state == "failed"


def test_skip_is_one_commit_and_frees_the_contact(folder):
    root, store = folder
    result, _ = built(folder, limit=1)
    item = result.items[0]
    before = len(commits(root))
    with pytest.raises(outreach.OutreachError, match="say why with one of: bad-fit"):
        outreach.skip(store, item.id, "They just hired a sales lead")
    skipped = outreach.skip(store, item.id, "bad-timing", "They just hired a sales lead")
    assert (skipped.state, skipped.skip_reason, skipped.skip_note) == (
        "skipped", "bad-timing", "They just hired a sales lead")
    assert len(commits(root)) == before + 1
    assert commits(root)[0] == "outreach: skip lindenhof-data/mara-keller: bad-timing"
    meta, _ = split_file((root / item.path).read_text())
    assert meta["skip_reason"] == "bad-timing" and meta["skip_note"].startswith("They just")


def test_a_draft_that_fails_twice_is_skipped_by_the_bot(folder):
    root, store = folder
    result, _ = built(folder, limit=1, drafts=["no", "no"])
    item = result.items[0]
    assert item.state == "skipped"
    assert item.skip_reason == "bad-draft"
    assert item.skip_note == "no usable draft from the AI: the AI returned no JSON object"
    assert commits(root)[0] == "outreach: skip lindenhof-data/mara-keller (no usable draft)"


def test_nothing_usable_found_falls_back_with_gaps_allowed(folder):
    root, store = folder

    def gappy(prompt):
        data = default_draft(prompt)
        data["body"] = data["body"].replace("Teams at your stage often hit the same wall.",
                                            "[One thing you noticed about the team.]")
        return data

    store.update_company("lindenhof-data", product_oneliner="")
    drop_company_notes(folder, "lindenhof-data")   # a company note is a usable finding
    result, _ = built(folder, limit=1, research={"findings": []}, drafts=[gappy])
    item = result.items[0]
    assert item.checks == [] and "[One thing you noticed" in item.body
    assert any(f.startswith("nothing usable found") for f in item.flags)


def test_manual_sender_never_touches_the_network(folder, monkeypatch):
    root, store = folder

    def no_network(*a, **kw):
        raise AssertionError("the network was touched")

    monkeypatch.setattr(socket, "create_connection", no_network)
    monkeypatch.setattr(socket.socket, "connect", no_network)
    result = outreach.ManualSender().send(outreach.Item())
    assert result.sent is False and result.detail.startswith("not sent")
    assert outreach.ManualLogger().log(outreach.Item(), result) is None


# ---------------------------------------------------------------------- CLI


@pytest.fixture
def fake_cli(monkeypatch):
    fake = FakeAI()
    monkeypatch.setattr(outreach, "default_enricher", lambda config, tier="medium": ai(fake))
    monkeypatch.setattr(scrape, "fetch", lambda url, timeout=10: fake_page(url))
    return fake


def test_done_when_build_writes_three_checked_items(tmp_path, fake_cli, capsys):
    from hermitcrm.datafolder import init_folder

    root = init_folder(tmp_path / "x", demo=True)
    code = cli.main(["outreach", "build", "--where", "stage=prospect", "--channel", "email",
                     "--limit", "3"], root=root)
    out = capsys.readouterr().out
    assert code == 0, out
    found = outreach.items(root)
    assert len(found) == 3 and all(i.state == "drafted" and i.checks == [] for i in found)
    assert out.count("drafted: ") == 3 and "Nothing was sent." in out
    assert {i.record for i in found} == {"lindenhof-data/mara-keller",
                                         "kestrel-metrics/daan-visser",
                                         "saltmarsh-labs/ciaran-doyle"}
    assert git(root, "status", "--porcelain") == ""
    # list, show, ready, skip
    assert cli.main(["outreach", "list"], root=root) == 0
    listing = capsys.readouterr().out
    assert listing.count(" | drafted | ") == 3
    first = sorted(i.id for i in found)[0]
    assert cli.main(["outreach", "show", first], root=root) == 0
    card = capsys.readouterr().out
    assert "Findings:" in card and "Checks: passed" in card and "Subject:" in card
    assert cli.main(["outreach", "ready", first], root=root) == 0
    assert "Not sent." in capsys.readouterr().out
    second = sorted(i.id for i in found)[1]
    assert cli.main(["outreach", "skip", second, "--reason", "wrong-person"], root=root) == 0
    assert cli.main(["outreach", "list", "--state", "ready"], root=root) == 0
    assert capsys.readouterr().out.count(" | ready | ") == 1


def test_cli_unready_puts_a_ready_item_back_to_drafted(tmp_path, fake_cli, capsys):
    from hermitcrm.datafolder import init_folder

    root = init_folder(tmp_path / "x", demo=True)
    assert cli.main(["outreach", "build", "--where", "stage=prospect", "--channel", "email",
                     "--limit", "1"], root=root) == 0
    [item] = outreach.items(root)
    assert cli.main(["outreach", "ready", item.id], root=root) == 0
    capsys.readouterr()
    assert cli.main(["outreach", "unready", item.id], root=root) == 0
    out = capsys.readouterr().out
    assert f"{item.id} is back to a draft" in out and "Not sent." in out
    assert outreach.get_item(root, item.id).state == "drafted"
    assert git(root, "status", "--porcelain") == ""      # one commit, nothing left over
    assert cli.main(["outreach", "unready", item.id], root=root) == 1
    assert "only a ready item can go back to a draft" in capsys.readouterr().err


def test_build_refuses_when_the_playbook_is_not_ready(tmp_path, fake_cli, capsys):
    from hermitcrm.datafolder import init_folder

    root = init_folder(tmp_path / "x", demo=True)
    (root / "MESSAGING.md").write_text("# Just notes\n", encoding="utf-8")
    git(root, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qam", "x")
    head = git(root, "rev-parse", "HEAD")
    code = cli.main(["outreach", "build", "--where", "stage=prospect"], root=root)
    assert code == 1
    assert "needs a filled playbook first" in capsys.readouterr().err
    assert fake_cli.calls == [] and not (root / "outreach").exists()
    assert git(root, "rev-parse", "HEAD") == head


def test_build_refuses_an_unknown_level_and_an_unknown_kind(tmp_path, fake_cli, capsys):
    from hermitcrm.datafolder import init_folder

    root = init_folder(tmp_path / "x", demo=True)
    assert cli.main(["outreach", "build", "--where", "stage=prospect", "--research",
                     "clay"], root=root) == 1
    assert "use scrape, ai-web or none" in capsys.readouterr().err
    assert cli.main(["outreach", "build", "--where", "stage=prospect", "--kind",
                     "cold-call"], root=root) == 1
    assert "draft type" in capsys.readouterr().err
    assert fake_cli.calls == []


def test_no_owner_name_means_no_name_is_made_up(folder):
    root, store = folder
    fake = FakeAI()
    drafter = outreach.AIDrafter(store, ai(fake), {"owner_name": ""})
    draft_once(store, drafter)
    assert "Sign with the sign-off only: no name" in fake.of("draft")[0]["prompt"]


# ------------------------------------------------- maintainer decisions (16 Oct)


def with_opt_out(root, front: str) -> None:
    path = root / "MESSAGING.md"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("approaches:\n", front + "approaches:\n", 1), encoding="utf-8")


def test_1_the_opt_out_line_is_optional_and_set_in_the_playbook(folder):
    root, store = folder
    drafter, fake = drafter_for(store, answer())
    assert draft_once(store, drafter).body.rstrip("\n").endswith("Sam")  # none by default
    assert "opt-out" not in fake.of("draft")[0]["prompt"]
    with_opt_out(root, "opt_out:\n  en: Not for you? Say so and I won't write again.\n"
                       "  de: Passt nicht? Sag kurz Bescheid, dann schreibe ich nicht mehr.\n")
    assert outreach.playbook.validate_front(outreach.playbook.load(root).front) == []
    drafter, fake = drafter_for(store, answer())
    draft = draft_once(store, drafter)  # Mara is German
    assert draft.body.rstrip("\n").endswith("dann schreibe ich nicht mehr.")
    assert "one is added for you" in fake.of("draft")[0]["prompt"]
    assert outreach.playbook.load(root).opt_out("fr") == \
        "Not for you? Say so and I won't write again."  # falls back to en
    # a save from Settings > Playbook keeps it
    pb = outreach.playbook
    text = (root / "MESSAGING.md").read_text(encoding="utf-8")
    first = pb.parse(text).approaches[0]
    saved, _ = pb.save_form(text, first.name, pb.form_values(first))
    assert pb.parse(saved).opt_out("de").startswith("Passt nicht?")
    bad = outreach.playbook.parse("---\napproaches: []\nopt_out: 5\n---\n")
    assert outreach.playbook.validate_front(bad.front) == [
        "opt_out: one sentence, or one per language (en: ..., de: ...)"]


def test_2_any_gap_refuses_but_a_fallback_keeps_its_gaps_as_needs_hand_edits(folder):
    gappy = GOOD.replace("The second office this autumn caught my eye.", "[Your opening.]")
    assert "it leaves a gap to fill ([Your opening.])" in problems(answer(gappy))
    # no usable finding: the gap stays, and the item says it needs hand edits
    assert problems(answer(gappy, findings_used=()), findings=[FINDINGS[1]]) == []
    root, store = folder

    def fallback(prompt):
        data = default_draft(prompt)
        data["body"] = data["body"].replace("Teams at your stage often hit the same wall.",
                                            "[One thing you noticed.]")
        return data

    store.update_company("lindenhof-data", product_oneliner="")
    drop_company_notes(folder, "lindenhof-data")   # a company note is a usable finding
    result, _ = built(folder, limit=1, research={"findings": []}, drafts=[fallback])
    item = result.items[0]
    assert item.checks == [] and outreach.NEEDS_HAND_EDITS in item.flags
    ready, found = outreach.mark_ready(store, item.id)
    assert found == ["it still has gaps to fill by hand ([One thing you noticed.])"]


def test_3_a_linkedin_note_may_ask_nothing_the_message_after_asks_one():
    pitch = "Thanks for connecting, Mara. We build sales teams. Where does it hurt most?"
    note = "Hi Mara, the second office caught my eye. Good luck with it."
    assert problems(answer(note, subject="", pitch=pitch), channel="linkedin") == []
    found = problems(answer(note + " Busy? Hiring?", subject="", pitch=pitch),
                     channel="linkedin")
    assert "the message asks 2 questions; it must ask at most one" in found
    found = problems(answer(note, subject="", pitch=pitch.replace("?", ".")),
                     channel="linkedin")
    assert "the pitch message asks 0 questions; it must ask exactly one" in found
    assert any("asks 0 questions; it must ask exactly one" in p
               for p in problems(answer(GOOD.replace("deal size?", "deal size."))))


def test_5_an_angle_in_the_reply_of_an_older_prompt_is_ignored():
    assert outreach.clean_answer({**answer(), "angle": "loud"}, ctx()).problems == []
    assert "angle" not in outreach.DRAFT_SCHEMA["properties"]


def test_7_logging_the_message_after_ready_marks_it_sent_in_the_same_commit(folder):
    root, store = folder
    result, _ = built(folder, limit=2)
    mara, daan = result.items
    # drafted, not ready: logging does not touch it
    store.create_interaction("kestrel-metrics", "email", "out", contact="daan-visser",
                             subject="Hi", body="Sent from my mail.\n")
    assert outreach.get_item(root, daan.id).state == "drafted"
    outreach.mark_ready(store, mark := mara.id)
    # another channel is not this message
    store.create_interaction("lindenhof-data", "linkedin", "out", contact="mara-keller",
                             body="Connected.\n")
    assert outreach.get_item(root, mark).state == "ready"
    it = store.create_interaction("lindenhof-data", "email", "out", contact="mara-keller",
                                  subject=mara.subject, body=mara.body)
    sent = outreach.get_item(root, mark)
    assert (sent.state, sent.sent_with) == ("sent", it.id) and sent.sent == it.date
    assert commits(root)[0].endswith(f"; outreach {mark} sent")
    files = git(root, "show", "--name-only", "--format=", "HEAD").split()
    assert sent.path in files and any(f.endswith(f"{it.id}.md") for f in files)
    assert it.approach == "Scaling the sales team"
    # sent is not open: the contact may get a later item, after the cooldown
    sel = outreach.select(store, where=["stage=engaged,prospect"], limit=10)
    reasons = {c.record: c.reason for c in sel.excluded}
    assert reasons["lindenhof-data/mara-keller"].startswith("messaged 0 days ago")


def test_7_outreach_sent_marks_it_by_hand_and_logs_nothing(folder):
    root, store = folder
    result, _ = built(folder, limit=1)
    item = result.items[0]
    interactions = len(store.get("lindenhof-data").interactions)
    sent = outreach.mark_sent(store, item.id)
    assert sent.state == "sent" and sent.sent_with == ""
    assert commits(root)[0] == "outreach: sent lindenhof-data/mara-keller (email)"
    assert len(store.get("lindenhof-data").interactions) == interactions
    with pytest.raises(outreach.OutreachError, match="only a drafted, ready, queued or failed item"):
        outreach.mark_sent(store, item.id)
    assert "lindenhof-data/mara-keller" in [
        c.record for c in outreach.select(store, where=["stage=prospect"]).picked]


def test_8_ready_with_a_failing_check_warns_and_keeps_it(folder):
    root, store = folder
    result, _ = built(folder, limit=1)
    item = result.items[0]
    path = root / item.path
    head, body = path.read_text().split("\n---\n", 1)
    path.write_text(head + "\n---\n" + body.replace("deal size?", "deal size."),
                    encoding="utf-8")
    ready, found = outreach.mark_ready(store, item.id)
    assert ready.state == "ready"
    assert found == ["the message asks 0 questions; it must ask exactly one"]
    assert outreach.get_item(root, item.id).checks == found


def test_9_skip_reasons_and_when_a_skipped_contact_comes_back(folder):
    root, store = folder
    result, _ = built(folder, limit=2)
    mara, daan = result.items
    outreach.skip(store, mara.id, "bad-timing")
    outreach.skip(store, daan.id, "bad-fit", "They sell to consumers")
    sel = outreach.select(store, where=["stage=prospect"], limit=10)
    reasons = {c.record: c.reason for c in sel.excluded}
    assert reasons["lindenhof-data/mara-keller"] == (
        "skipped 0 days ago (bad-timing); back after the cooldown of 30 days")
    assert reasons["kestrel-metrics/daan-visser"] == f"skipped as bad-fit ({daan.id})"
    # after the cooldown: bad-timing is back, bad-fit stays out
    sel = outreach.select(store, where=["stage=prospect"], limit=10,
                          config={"outreach_cooldown_days": 0})
    assert "lindenhof-data/mara-keller" in [c.record for c in sel.picked]
    assert "kestrel-metrics/daan-visser" not in [c.record for c in sel.picked]
    assert outreach.MANUAL_SKIP_REASONS == ("bad-fit", "wrong-person", "bad-timing",
                                            "bad-draft", "already-in-contact", "other")
    assert outreach.SKIP_REASONS == (*outreach.MANUAL_SKIP_REASONS, "company-closed",
                                     "sequence-stopped")
