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

"""The three sequences Hermit CRM ships, in English, German, Dutch and French
(sequences phase 6, task 8). They go out in the person's name, so beyond
loading they are held to the house rules: every text stands on its own (spec
6.1), plain words, the agreed forms of address, and the channel checks pass
for a contact in every language."""
import re
import tomllib

import pytest

from hermitcrm import enrolments, outreach, seqedit, seqrun, sequences
from hermitcrm.models import DEFAULT_CALL_OUTCOMES
from hermitcrm.setup import set_config_values
from send_fakes import NOW, make_folder
from sequence_fakes import OPT_OUT

IDS = ("cold-email", "cold-multichannel", "linkedin-first")
SHAPES = {
    "cold-email": ["email", "email", "email", "email"],
    "cold-multichannel": ["email", "linkedin", "call", "email", "linkedin", "email"],
    "linkedin-first": ["linkedin", "linkedin", "email", "call"],
}
GREETING = {"en": "Hi {first},", "de": "Guten Tag {first} {last},",
            "nl": "Beste {first},", "fr": "Bonjour {first},"}

# Words that say another step happened (a call, an earlier email, an
# invitation), or that only make sense after one. A step can be skipped, so
# no text may lean on another: not even an email in the first one's thread.
LEANING = {
    "en": ["as i said", "as mentioned", "as promised", "as discussed", "following up",
           "follow up on", "follow-up on", "my last email", "my last message",
           "my previous", "my earlier", "earlier email", "previous email", "my email",
           "my note", "my message", "see below", "on the phone", "i called",
           "i tried to call", "tried calling", "tried to reach", "my call", "our call",
           "voicemail", "we spoke", "spoke earlier", "just checking in", "checking in",
           "circling back", "circle back", "bumping", "top of your inbox",
           "thanks for connecting", "thank you for connecting", "thanks for accepting",
           "my invitation", "my invite", "connection request", "sent you",
           "wrote to you", "reaching out again", "writing again", "once more",
           "haven't heard", "have not heard", "didn't hear", "did not hear", "no reply",
           "last week"],
    "de": ["wie besprochen", "wie erwähnt", "wie gesagt", "wie angekündigt",
           "wie versprochen", "meine letzte", "meiner letzten", "meine vorherige",
           "meiner vorherigen", "meine e-mail", "meiner e-mail", "meine nachricht",
           "meiner nachricht", "siehe unten", "telefonisch", "telefonat", "angerufen",
           "anzurufen", "zu erreichen versucht", "mailbox", "anrufbeantworter",
           "nachfassen", "nachhaken", "noch einmal", "erneut", "vernetzung",
           "kontaktanfrage", "einladung", "angenommen", "keine antwort",
           "nicht geantwortet", "geschrieben", "letzte woche"],
    "nl": ["zoals besproken", "zoals gezegd", "zoals beloofd", "zoals vermeld",
           "mijn vorige", "mijn laatste", "mijn eerdere", "eerdere mail", "vorige mail",
           "mijn mail", "mijn bericht", "hieronder", "gebeld", "telefonisch",
           "voicemail", "nabellen", "opvolgen", "even checken", "nogmaals", "opnieuw",
           "connectieverzoek", "uitnodiging", "bedankt voor het connecten",
           "geaccepteerd", "geen reactie", "niets gehoord", "niet gereageerd",
           "geschreven", "vorige week"],
    "fr": ["comme convenu", "comme indiqué", "comme évoqué", "comme mentionné",
           "comme promis", "comme je vous le disais", "mon dernier", "ma dernière",
           "mon précédent", "ma précédente", "message précédent", "mon e-mail",
           "mon email", "mon message", "ci-dessous", "appelé", "téléphone", "répondeur",
           "relance", "je reviens vers vous", "revenir vers vous", "suite à mon",
           "suite à notre", "à nouveau", "de nouveau", "invitation",
           "demande de connexion", "merci d'avoir accepté", "accepté",
           "sans réponse", "pas eu de réponse", "écrit", "la semaine dernière"],
}
BRIEF_LEANING = ["as i said", "following up", "follow up on", "my email", "my last",
                 "my message", "my note", "did you get", "did you see", "did you read"]
# Hype, fake familiarity and filler: none of it in a text that goes out in
# the person's name.
HYPE = {
    "en": ["excited", "thrilled", "game-chang", "game chang", "revolution",
           "cutting-edge", "best-in-class", "world-class", "leverage", "synergy",
           "unlock", "supercharge", "skyrocket", "seamless", "quick question",
           "just checking", "hope this finds you", "hope you are well",
           "hope you're well", "touch base", "no-brainer"],
    "de": ["spannend", "revolution", "einzigartig", "bahnbrechend", "hoffe, es geht",
           "hoffe es geht", "kurz melden", "synergie"],
    "nl": ["spannend", "uniek", "baanbrekend", "revolution", "ik hoop dat alles",
           "hoop dat het goed", "even checken", "synergie"],
    "fr": ["révolution", "incroyable", "unique", "j'espère que vous allez bien",
           "j'espère que tout va bien", "synergie", "petit message"],
}
# How an email signs: the full name under Sie and vous, and under the formal
# Dutch "Met vriendelijke groet," of a first email (set in the test).
SIGN = {"en": "{owner_first_name}\n", "de": "{owner_name}\n", "nl": "{owner_first_name}\n",
        "fr": "{owner_name}\n"}
# The forms of address the person agreed: de Sie, nl je, fr vous.
WRONG_FORM = {
    "de": re.compile(r"\b(du|dich|dir|dein|deine|deinen|deinem|deiner|euch|euer)\b", re.I),
    "nl": re.compile(r"\b(u|uw)\b", re.I),
    "fr": re.compile(r"\b(tu|toi|ton|tes)\b", re.I),
}
# Long but real-looking values: a connection note must still fit LinkedIn.
# The trial's names: a free LinkedIn account allows a 200-character note.
TRIAL_NAMES = {"first": "Mara", "last": "Keller", "company": "Lindenhof Data",
               "title": "Head of Sales", "owner_first_name": "Sam",
               "owner_name": "Sam Example"}
LONG = {"first": "Maximiliane", "last": "Lindqvist-Hohenberg",
        "company": "Northern Lights Analytics Services", "title": "Head of Operations",
        "owner_first_name": "Alexandra", "owner_name": "Alexandra Featherstonehaugh"}


def library() -> sequences.Library:
    """The shipped library; the three are there (so no test passes on none)."""
    lib = sequences.parse(sequences.default_text(), DEFAULT_CALL_OUTCOMES,
                          filename=sequences.SHIPPED)
    assert sorted(lib.sequences) == sorted(IDS)
    return lib


def raw_tables() -> dict[str, dict]:
    return {t["id"]: t for t in tomllib.loads(sequences.default_text())["sequence"]}


def text_steps(seq):
    return [s for s in seq.steps if s.type in sequences.TEXT_TYPES]


def every_text(seq):
    """(step, field, language, text) for every text of `seq`."""
    for step in text_steps(seq):
        for key in sequences.TEXT_FIELDS:
            for lang, value in getattr(step, key).items():
                yield step, key, lang, value


def words(text: str) -> int:
    return len(text.split())


def test_the_shipped_library_has_no_problems():
    lib = library()
    assert lib.problems == []
    assert sorted(lib.sequences) == sorted(IDS)
    raw = raw_tables()
    for sid in IDS:
        seq = lib.sequences[sid]
        assert seq.types == SHAPES[sid], sid
        assert len(seq.steps) <= sequences.MAX_STEPS
        # Written out, not left to the default, and a real call outcome.
        assert raw[sid]["call_stops"] == ["conversation"], sid
        assert set(seq.call_stops) <= set(DEFAULT_CALL_OUTCOMES)
        assert not seq.has_ai and seq.approach == "" and seq.pool == "main"
        emails = [s for s in seq.steps if s.type == "email"]
        assert emails[0].thread == "new" and emails[0].subject
        assert all(s.thread == "reply" and not s.subject for s in emails[1:]), sid
        assert all(s.mode == "auto" for s in emails), sid
        for s in seq.steps:
            if s.type == "call":
                assert s.brief.strip() and s.skip_after_days, (sid, s.n)
            if s.type == "linkedin":
                assert s.text == "template" and not s.pitch, (sid, s.n)
        assert raw[sid]["step"][0]["wait_days"] == 0
        assert all(1 <= s.wait_days <= 5 for s in seq.steps[1:]), sid
        for step, key, lang, value in every_text(seq):
            assert set(sequences.fields_in(value)) <= set(sequences.FIELDS), (sid, step.n)
            assert not sequences.stray_brace(value)
    # And as the app reads it for a folder: nothing to report.
    assert sequences.load(None).problems == []


def test_every_text_step_has_all_four_languages():
    for seq in library().sequences.values():
        for step in text_steps(seq):
            assert set(step.body) == set(sequences.LANGUAGES), (seq.id, step.n)
            if step.type == "email" and step.thread == "new":
                assert set(step.subject) == set(sequences.LANGUAGES), (seq.id, step.n)


def test_no_text_leans_on_another_step():
    for seq in library().sequences.values():
        for step, key, lang, value in every_text(seq):
            lowered = value.lower()
            found = [p for p in LEANING[lang] if p in lowered]
            assert not found, (seq.id, step.n, lang, found)
        # A call brief is for the person, in English: it must not send them in
        # with "did you get my email?".
        for step in seq.steps:
            if step.type == "call":
                found = [p for p in BRIEF_LEANING if p in step.brief.lower()]
                assert not found, (seq.id, step.n, found)


def test_the_texts_open_with_them_and_name_the_sender_only_in_the_sign_off():
    """The maintainer's choice of 7 Dec 2026: no self-introduction, the reason
    for writing first. The app refuses a text that opens with I / Ich / Ik / Je
    (outreach.opens_with_i), so the opening line leads with their company."""
    for seq in library().sequences.values():
        for step, key, lang, value in every_text(seq):
            if key != "body":
                continue
            where = (seq.id, step.n, lang)
            assert not outreach.opens_with_i(value), where
            assert not outreach.opens_with_i(sequences.render(value, TRIAL_NAMES)), where
            lines = value.rstrip("\n").splitlines()
            # the sender's name, in any form, only in the sign-off
            assert not any("{owner_" in line for line in lines[:-1]), where
            assert not re.search(r"my name is|mein name ist|mijn naam is|me présenter",
                                 value.lower()), where
            if lang == "fr":
                assert ("Cordialement,\n{owner_name}" in value
                        or value.rstrip().endswith("Cordialement, {owner_name}")), where


def test_the_texts_keep_the_house_style():
    for seq in library().sequences.values():
        firsts = {}
        for step, key, lang, value in every_text(seq):
            where = (seq.id, step.n, key, lang)
            assert "!" not in value and "—" not in value and "–" not in value, where
            assert not [w for w in HYPE[lang] if w in value.lower()], where
            if lang in WRONG_FORM:
                assert not WRONG_FORM[lang].search(value), where
            assert "[" not in value and "http" not in value and "www." not in value, where
            if key != "body":
                continue
            assert value.startswith(GREETING[lang]), where
            questions = value.count("?")
            if step.type == "linkedin" and step.action == "connect":
                assert questions <= 1, where
                assert len(sequences.render(value, TRIAL_NAMES).strip()) <= 200, where
                assert len(sequences.render(value, LONG).strip()) <= 300, where
            else:
                assert questions == 1, where
            if step.type == "email":
                assert value.endswith(SIGN[lang] if lang != "nl" or step.thread != "new"
                                      else "{owner_name}\n"), where
                if step.thread == "new":
                    firsts[lang] = words(value)
                    assert words(value) <= 90, where
                else:       # a follow-up is shorter than the first email
                    assert words(value) < firsts[lang], where
            elif step.action == "message":
                assert len(sequences.render(value, LONG).strip()) <= 600, where
        for step in text_steps(seq):
            for lang, subject in step.subject.items():
                assert len(sequences.render(subject, LONG)) <= 60, (seq.id, lang)


# ------------------------------------------------------------------ enrolling

# The demo contacts the outreach rules let in today, one per language. The
# German one is addressed with Sie (the check then refuses "Hallo Mara,").
PEOPLE = {
    "en": ("tallpine-software", "oliver-hart"),
    "de": ("lindenhof-data", "mara-keller"),
    "nl": ("kestrel-metrics", "daan-visser"),
    "fr": ("saltmarsh-labs", "ciaran-doyle"),
}


@pytest.fixture
def folder(tmp_path):
    root, store, _ = make_folder(tmp_path)
    set_config_values(root / "config.toml", {"owner_name": "Sam Example"})
    path = root / "MESSAGING.md"
    text = path.read_text(encoding="utf-8")
    if "opt_out:" not in text:       # the cold first email carries the opt-out line
        path.write_text(text.replace("approaches:", f'opt_out: "{OPT_OUT}"\napproaches:', 1),
                        encoding="utf-8")
    for n, (lang, (cslug, pslug)) in enumerate(sorted(PEOPLE.items()), start=1):
        store.update_contact(cslug, pslug, language=lang, phone=f"+44 20 7946 01{n:02d}",
                             linkedin=f"https://www.linkedin.com/in/{pslug}-example",
                             custom={"address_form": "Sie"} if lang == "de" else {})
    return root, store


@pytest.mark.parametrize("sid", IDS)
def test_enrolling_in_each_works_in_a_demo_folder(folder, sid):
    root, store = folder
    who = {f"{c}/{p}": lang for lang, (c, p) in PEOPLE.items()}
    plan = seqrun.preview(store, sid, list(who), now=NOW)          # the dry run
    assert [(r.record, r.reason) for r in plan.left_out] == []
    assert sorted(r.record for r in plan.rows) == sorted(who)
    for row in plan.rows:
        assert row.language == who[row.record] and row.skipped == {}, row.record
        assert sorted(row.texts) == [s.n for s in text_steps(plan.sequence)]
        greeting = GREETING[row.language].split("{")[0]
        assert all(body.startswith(greeting) for _, body in row.texts.values()), row.record
    made = seqrun.enrol(store, plan, now=NOW)
    assert len(made) == 4 and all(e.state == "review" for e in made)
    for e in made:
        # Every text passes the channel checks the app runs at approval and at
        # send: one question, no link, the Sie greeting, the word and
        # character limits; and none repeats another.
        assert seqrun.review_problems(store, e) == {}, e.record
        items = [outreach.get_item(root, s.item) for s in e.steps if s.item]
        assert all(i.language == who[e.record] for i in items)
        assert e.call_stops == ["conversation"]
    assert len(enrolments.every(root)) == 4


def test_shipped_library_has_no_problems_with_custom_call_outcomes(tmp_path):
    """A folder that renamed its call outcomes: the shipped sequences load, the
    stop the folder cannot log is left out (the person cannot fix the shipped
    file), and a folder sequence is still held to the folder's outcomes."""
    root, store, _ = make_folder(tmp_path)
    set_config_values(root / "config.toml", {"call_outcomes": ["reached", "no answer"]})
    lib = sequences.load(root)
    assert lib.problems == []
    assert sorted(lib.sequences) == sorted(IDS)
    assert all(s.call_stops == () for s in lib.sequences.values())
    assert seqedit.editable(root, "cold-email") == ""
    (root / sequences.FILENAME).write_text(
        '[[sequence]]\nid = "mine"\nname = "Mine"\ncall_stops = ["conversation"]\n\n'
        '  [[sequence.step]]\n  type = "task"\n  title = "Do it"\n', encoding="utf-8")
    lib = sequences.load(root)
    assert "mine" not in lib.sequences
    assert any("call_stops 'conversation' is not a call outcome" in p for p in lib.problems)
    # With the default outcomes the shipped stop stays.
    set_config_values(root / "config.toml", {"call_outcomes": list(DEFAULT_CALL_OUTCOMES)})
    (root / sequences.FILENAME).unlink()
    lib = sequences.load(root)
    assert lib.problems == []
    assert all(s.call_stops == ("conversation",) for s in lib.sequences.values())


def test_a_shipped_sequence_saves_in_a_folder_with_custom_call_outcomes(tmp_path):
    """The editor's save path compares with the shipped sequence as the folder
    reads it: unchanged is no write, an edit saves a copy with no stop."""
    root, store, _ = make_folder(tmp_path)
    set_config_values(root / "config.toml", {"call_outcomes": ["reached", "no answer"]})
    table = sequences.table_of(sequences.load(root).get("cold-email"))
    assert table["call_stops"] == []
    assert sequences.save(store, table, old_id="cold-email",
                          base=sequences.fingerprint(root)) == ""
    assert not (root / sequences.FILENAME).exists()
    table["name"] = "Cold email: my four emails"
    assert sequences.save(store, table, old_id="cold-email",
                          base=sequences.fingerprint(root)) == "sequences: cold-email saved"
    lib = sequences.load(root)
    assert lib.problems == []
    assert lib.get("cold-email").name == "Cold email: my four emails"
    assert lib.get("cold-email").call_stops == ()
    assert seqedit.origin(root, "cold-email") == "override"
