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

"""The Library editor (sequences phase 6, task 5): create, edit and remove a
sequence in the app without ever silently changing anything else in a
hand-written sequences.toml. Everything here is fictional."""

import html
import re
import subprocess
import tomllib
from datetime import date, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.datastructures import URL, QueryParams

from hermitcrm import enrolments, outreach, seqrun, sequences
from hermitcrm.sequences import SequenceProblems
from hermitcrm.setup import set_config_values
from hermitcrm.store import load_config
from hermitcrm.web import create_app
from outreach_fakes import FakeAI, ai, fake_page
from send_fakes import MARA, NOW, make_folder
from sequence_fakes import AIMIX, TRIAL, at_step, prepare, write_trial

WHO = "/".join(MARA)
DAAN = "kestrel-metrics/daan-visser"
OLIVER = "tallpine-software/oliver-hart"

EVERY = '''
[[sequence]]
id = "every"
name = "Every option"
approach = "Team build-out"
pool = "warm"
call_stops = []
track_opens = true

  [[sequence.step]]
  type = "email"
  mode = "auto"
  text = "template"
  subject = { en = "A question", de = "Eine Frage" }
  body = "Hi {first},\\n\\nA note.\\n"

  [[sequence.step]]
  type = "call"
  wait_days = 2
  skip_after_days = 3
  brief = "Ask who owns onboarding."

  [[sequence.step]]
  type = "email"
  wait_days = 1
  mode = "manual"
  skip_after_days = 2
  thread = "new"
  text = "ai"
  brief = "Follow up on the question."
  framework = "premise-body-ask"

  [[sequence.step]]
  type = "email"
  wait_days = 3
  thread = "reply"
  text = "template"
  body = { nl = "Hoi {first}", en = "Hi {first}" }

  [[sequence.step]]
  type = "linkedin"
  action = "connect"
  wait_days = 1
  text = "template"
  body = "Hi {first}, glad to connect."
  pitch = "Thanks, {first}."

  [[sequence.step]]
  type = "linkedin"
  action = "message"
  text = "ai"
  brief = "Ask one question."

  [[sequence.step]]
  type = "whatsapp"
  text = "template"
  body = "Hi {first}"

  [[sequence.step]]
  type = "task"
  wait_days = 2
  title = "Decide: keep or drop"
'''

SHIPPED = '''
[[sequence]]
id = "shipped-one"
name = "Shipped: one email"

  [[sequence.step]]
  type = "email"
  text = "template"
  subject = "A question about {company}"
  body = "Hi {first},\\n\\nA question.\\n"
'''

# A hand-written file the editor must not disturb: an indented header, a quoted
# one, a spaced one, a body sub-table, U+2028 in a string, a multi-line string
# holding a header line, comments, a trailing table, and CRLF line ends.
HAND = (
    '# Written by hand.\n'
    'owner = "Sam Example"\n'
    '\n'
    '  [[sequence]]          # indented\n'
    '  id = "first"\n'
    '  name = "First"\n'
    '    [[sequence.step]]\n'
    '    type = "task"\n'
    '    title = "Line\u2028separated"\n'
    '    brief = """\n'
    '[[sequence]]\n'
    'id = "not-a-sequence"\n'
    '"""\n'
    '\n'
    '[["sequence"]] # quoted\n'
    'id = "second"\n'
    'name = "Second"\n'
    '\n'
    '[[sequence.step]]\n'
    'type = "email"\n'
    'text = "template"\n'
    'subject = "Hello"\n'
    '\n'
    '[sequence.step.body]\n'
    'en = "Hi {first}"\n'
    'de = "Hallo {first}"\n'
    '\n'
    '# about the third one\n'
    '\n'
    '[[ sequence ]]\n'
    'id = "third"\n'
    'name = "Third"\n'
    '[[sequence.step]]\n'
    'type = "call"\n'
    '\n'
    '[notes]\n'
    'kept = "yes"\n'
).replace("\n", "\r\n")


def lines_keys(text: str) -> list[str]:
    return [line.split(" = ")[0].strip() for line in text.splitlines() if " = " in line]


def commits(root) -> list[str]:
    out = subprocess.run(["git", "log", "--format=%s"], cwd=root, capture_output=True,
                         text=True, check=True).stdout
    return out.splitlines()


def raw(root) -> str:
    path = Path(root) / sequences.FILENAME
    return path.read_bytes().decode("utf-8") if path.exists() else ""


def write_raw(root, text: str) -> None:
    (Path(root) / sequences.FILENAME).write_bytes(text.encode("utf-8"))


def table(root, sid):
    return sequences.table_of(sequences.load(root).get(sid))


def saved(store, t, **kw):
    kw.setdefault("base", sequences.fingerprint(store.root))
    return sequences.save(store, t, **kw)


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(seqrun, "STEP_LOCK_WAIT", 0.0)
    root, store, _ = make_folder(tmp_path)
    return root, store


@pytest.fixture
def shipped(monkeypatch):
    monkeypatch.setattr(sequences, "default_text", lambda: SHIPPED)


# ------------------------------------------------------------------ dump


def test_dump_round_trips_every_option():
    for text, sid in ((EVERY, "every"), (TRIAL, "trial"), (SHIPPED, "shipped-one")):
        lib = sequences.parse(text)
        assert lib.problems == []
        seq = lib.sequences[sid]
        again = sequences.parse(sequences.dump(sequences.table_of(seq)))
        assert again.problems == [] and again.sequences == {sid: seq}
    every = sequences.parse(EVERY).sequences["every"]
    assert every.call_stops == () and every.track_opens and every.pool == "warm"
    assert {s.type for s in every.steps} == set(sequences.STEP_TYPES)
    assert {s.mode for s in every.steps if s.type == "email"} == {"auto", "manual"}
    assert "call_stops = []" in sequences.dump(sequences.table_of(every))


def test_dump_is_deterministic():
    seq = sequences.parse(EVERY).sequences["every"]
    t = sequences.table_of(seq)
    text = sequences.dump(t)
    assert text == sequences.dump(sequences.table_of(seq)) and text.endswith("\n")
    assert not text.endswith("\n\n") and text.startswith("[[sequence]]\n")
    shuffled = {k: t[k] for k in reversed(list(t))}
    shuffled["step"] = [{k: s[k] for k in reversed(list(s))} for s in t["step"]]
    assert sequences.dump(shuffled) == text
    keys = lines_keys(text)
    assert keys[:6] == ["id", "name", "approach", "pool", "call_stops", "track_opens"]
    order = ["type", "wait_days", "skip_after_days", "mode", "text", "thread", "action",
             "title", "brief", "framework", "subject", "body", "pitch"]
    step3 = lines_keys(text.split("[[sequence.step]]")[3])
    assert step3 == [k for k in order if k in step3]
    assert 'body = {en = "Hi {first}", nl = "Hoi {first}"}' in text     # LANGUAGES order
    assert sequences.dump({"id": "x", "name": "X", "step": []}).count("call_stops = []") == 1


def test_dump_escapes():
    tricky = 'Say "hi" \\ {{ literal }}\tand\u2028then \U0001F600 done\n'
    t = {"id": "x", "name": 'A "quoted" \\ name', "call_stops": ["conversation"],
         "step": [{"type": "email", "text": "template", "subject": tricky,
                   "body": {"en": tricky, "fr": "\u00e9t\u00e9 \u007f"}}]}
    data = tomllib.loads(sequences.dump(t))["sequence"][0]
    assert data["name"] == t["name"]
    assert data["step"][0]["subject"] == tricky
    assert data["step"][0]["body"] == {"en": tricky, "fr": "\u00e9t\u00e9 \u007f"}
    # The form normalises line ends and refuses control characters.
    form = {"id": "x", "name": "X", "step-1-type": "email", "step-1-text": "template",
            "step-1-subject": "One", "step-1-body": "a\r\nb\rc"}
    got, problems = sequences.table_from_form(form)
    assert problems == [] and got["step"][0]["body"] == "a\nb\nc"
    for bad in ("\x7f", "\x01", "\x1b", "\x00"):
        _, problems = sequences.table_from_form({**form, "step-1-body": f"a{bad}b"})
        assert problems and "control character" in problems[0] and "step 1" in problems[0]
    _, problems = sequences.table_from_form({**form, "step-1-body": "tab\there\nnext"})
    assert problems == []


# ------------------------------------------------------------------ blocks


def test_blocks_find_every_header_kind():
    found = sequences.blocks(HAND)
    assert [sid for _, _, sid in found] == ["first", "second", "third"]
    first, second, third = found
    assert HAND[first[0]:].startswith("  [[sequence]]")
    assert 'id = "not-a-sequence"' in HAND[first[0]:first[1]]      # inside the string
    assert HAND[second[0]:].startswith('[["sequence"]]')
    assert "[sequence.step.body]" in HAND[second[0]:second[1]]
    assert "about the third" not in HAND[second[0]:second[1]]
    assert HAND[third[0]:].startswith("[[ sequence ]]")
    assert "[notes]" not in HAND[third[0]:third[1]]
    assert sequences.blocks("") == [] and sequences.blocks('sequence = []\n') == []


def test_a_header_inside_a_value_is_not_a_header():
    text = ('weird = [\n  [["sequence"]],\n]\n'
            "lit = '''\n[[sequence]]\n'''\n"
            '[[sequence]]\nid = "real"\nname = "Real"\n')
    assert tomllib.loads(text)["weird"] == [[["sequence"]]]
    [(start, end, sid)] = sequences.blocks(text)
    assert sid == "real" and text[start:end].startswith('[[sequence]]\nid = "real"')


def test_layouts_the_editor_refuses(folder):
    root, store = folder
    # A step table after another table still belongs to the last sequence in
    # TOML; the editor's block would miss it, so it refuses rather than guess.
    text = TRIAL + '\n[notes]\nkept = "yes"\n\n[[sequence.step]]\ntype = "task"\ntitle = "Late"\n'
    write_trial(root, text)
    assert len(sequences.load(root).get("trial").steps) == 5
    t = table(root, "trial")
    t["name"] = "Changed"
    with pytest.raises(SequenceProblems, match="cannot edit safely"):
        saved(store, t, old_id="trial")
    assert raw(root) == text and "cannot edit safely" in sequences.editable(root, "trial")


def test_remove_in_the_middle_keeps_the_rest(folder):
    root, store = folder
    other = TRIAL.replace('id = "trial"', 'id = "other"')
    last = TRIAL.replace('id = "trial"', 'id = "last"')
    write_trial(root, "# top\n" + TRIAL + "\n\n# about other\n" + other + "\n" + last)
    sequences.remove(store, "other", base=sequences.fingerprint(root))
    assert raw(root) == "# top\n" + TRIAL + "\n\n# about other\n" + last


# ------------------------------------------------------------------ save


def test_save_keeps_every_other_sequence_and_table(folder):
    root, store = folder
    write_raw(root, HAND)
    data = tomllib.loads(HAND)
    for sid, start, after in (("second", '[["sequence"]]', "\r\n# about the third one"),
                              ("third", "[[ sequence ]]", "\r\n[notes]"),
                              ("first", "  [[sequence]]", '\r\n[["sequence"]]')):
        write_raw(root, HAND)
        t = table(root, sid)
        t["name"] = f"Renamed {sid}"
        assert saved(store, t, old_id=sid) == f"sequences: {sid} saved"
        new = raw(root)
        assert new[:HAND.index(start)] == HAND[:HAND.index(start)]
        assert new.endswith(HAND[HAND.index(after):])
        assert "\n" not in new.replace("\r\n", "")              # CRLF kept, also in the block
        got = tomllib.loads(new)
        assert [s for s in got["sequence"] if s["id"] != sid] == \
            [s for s in data["sequence"] if s["id"] != sid]
        assert {k: v for k, v in got.items() if k != "sequence"} == \
            {k: v for k, v in data.items() if k != "sequence"}
        assert sequences.load(root).get(sid).name == f"Renamed {sid}"
    # A new sequence goes at the end, after one blank line; nothing before it moves.
    write_raw(root, HAND)
    t = sequences.table_of(sequences.parse(SHIPPED).sequences["shipped-one"])
    t["id"] = "fourth"
    saved(store, t)
    new = raw(root)
    assert new.startswith(HAND) and new[len(HAND):].startswith("\r\n[[sequence]]\r\n")
    assert tomllib.loads(new)["notes"] == {"kept": "yes"}
    assert [s["id"] for s in tomllib.loads(new)["sequence"]] == \
        ["first", "second", "third", "fourth"]


def test_a_table_the_form_flagged_is_refused_not_written(folder):
    root, store = folder
    both, problems = sequences.table_from_form({**BASE_FORM, "step-1-body-de": "Hallo"})
    assert problems
    with pytest.raises(ValueError):
        sequences.dump(both)
    with pytest.raises(SequenceProblems, match="language"):
        saved(store, both)
    assert not (root / sequences.FILENAME).exists()


def test_a_new_file_and_one_without_a_last_newline(folder):
    root, store = folder
    t = sequences.table_of(sequences.parse(SHIPPED).sequences["shipped-one"])
    t["id"] = "mine"
    assert not (root / sequences.FILENAME).exists()
    saved(store, t)
    assert raw(root) == sequences.dump(t)
    write_raw(root, "# no newline at the end")
    saved(store, t)
    assert raw(root) == "# no newline at the end\n\n" + sequences.dump(t)


def test_edit_refused_for_invalid_toml(folder):
    root, store = folder
    write_raw(root, "[[sequence]\nid = 'x'\n")
    before = commits(root)
    t = sequences.table_of(sequences.parse(SHIPPED).sequences["shipped-one"])
    with pytest.raises(SequenceProblems, match="not valid TOML"):
        saved(store, t)
    assert raw(root) == "[[sequence]\nid = 'x'\n" and commits(root) == before
    assert "not valid TOML" in sequences.editable(root, "x")


def test_edit_refused_for_inline_array_of_sequences(folder):
    root, store = folder
    text = ('sequence = [{ id = "inline", name = "Inline", '
            'step = [{ type = "task", title = "Do it" }] }]\n')
    write_raw(root, text)
    assert "inline" in sequences.load(root).sequences      # load reads it ...
    t = table(root, "inline")
    t["name"] = "Changed"
    with pytest.raises(SequenceProblems, match="cannot edit safely"):
        saved(store, t, old_id="inline")
    t["id"] = "another"
    with pytest.raises(SequenceProblems, match="cannot edit safely"):
        saved(store, t)
    with pytest.raises(SequenceProblems, match="cannot edit safely"):
        sequences.remove(store, "inline", base=sequences.fingerprint(root))
    assert raw(root) == text
    assert "cannot edit safely" in sequences.editable(root, "inline")
    write_raw(root, '[sequence]\nid = "table"\n')
    with pytest.raises(SequenceProblems, match="array"):
        saved(store, t)


def test_edit_refused_for_an_id_defined_twice(folder):
    root, store = folder
    write_trial(root, TRIAL + TRIAL)
    t = sequences.table_of(sequences.parse(TRIAL).sequences["trial"])
    t["id"] = "another"
    with pytest.raises(SequenceProblems, match="'trial' is defined twice"):
        saved(store, t)
    assert "defined twice" in sequences.editable(root, "trial")


def test_save_validates_like_load(folder):
    root, store = folder
    set_config_values(root / "config.toml", {"call_outcomes": ["talked", "no answer"]})
    with (root / "fields.toml").open("a", encoding="utf-8") as f:
        f.write('\n[[field]]\nkey = "segment"\nlabel = "segment"\ntype = "text"\n'
                'applies_to = "company"\nmessaging = true\nshow_in = ["detail"]\n')
    t = sequences.table_of(sequences.parse(SHIPPED).sequences["shipped-one"])
    t["id"] = "mine"
    with pytest.raises(SequenceProblems, match="call_stops 'conversation'"):
        saved(store, t)
    t["call_stops"] = ["talked"]
    t["step"][0]["body"] = "Hi {first}, how is {segment} going?"
    assert saved(store, t) == "sequences: mine saved"
    t["step"][0]["body"] = "Hi {nickname}"
    with pytest.raises(SequenceProblems, match="unknown field"):
        saved(store, t, old_id="mine")
    t["step"][0]["body"] = "Hi {first}"
    t["step"][0].update(text="ai", brief="Ask one question.", framework="no-such-framework")
    with pytest.raises(SequenceProblems, match="unknown framework"):
        saved(store, t, old_id="mine")
    t["step"][0]["framework"] = "premise-body-ask"
    assert saved(store, t, old_id="mine") == "sequences: mine saved"
    t["step"] = []
    with pytest.raises(SequenceProblems, match="has no steps"):
        saved(store, t, old_id="mine")


def test_a_problem_elsewhere_in_the_file_does_not_block_a_new_sequence(folder):
    root, store = folder
    write_raw(root, '[[sequence]]\nid = "broken"\nname = "Broken"\n')
    t = sequences.table_of(sequences.parse(SHIPPED).sequences["shipped-one"])
    t["id"] = "mine"
    assert saved(store, t) == "sequences: mine saved"
    assert "broken" not in sequences.load(root).sequences
    assert "mine" in sequences.load(root).sequences


def test_unchanged_form_saves_nothing(folder):
    root, store = folder
    hand = TRIAL.replace('id = "trial"', 'id = "trial"   # a comment the editor keeps')
    write_trial(root, hand)
    before = commits(root)
    assert saved(store, table(root, "trial"), old_id="trial") == ""
    assert raw(root) == hand and commits(root) == before


def test_stale_form_is_refused(folder):
    root, store = folder
    write_trial(root)
    base = sequences.fingerprint(root)
    t = table(root, "trial")
    t["name"] = "Changed"
    write_trial(root, TRIAL + "\n# a line added by hand\n")
    with pytest.raises(SequenceProblems, match="changed since"):
        sequences.save(store, t, old_id="trial", base=base)
    with pytest.raises(SequenceProblems, match="changed since"):
        sequences.remove(store, "trial", base=base)
    assert raw(root) == TRIAL + "\n# a line added by hand\n"


def test_new_with_a_shipped_id_is_refused(folder, shipped):
    root, store = folder
    t = table(root, "shipped-one")
    with pytest.raises(SequenceProblems, match="shipped"):
        saved(store, t)
    write_trial(root)
    t2 = table(root, "trial")
    t2["id"] = "shipped-one"
    with pytest.raises(SequenceProblems, match="shipped"):
        saved(store, t2, old_id="trial")
    t3 = table(root, "trial")
    t3["id"] = "trial-copy"
    saved(store, t3)
    with pytest.raises(SequenceProblems, match="already"):
        saved(store, t3, old_id="trial")


def test_editing_a_shipped_sequence_writes_the_folders_own(folder, shipped):
    root, store = folder
    assert sequences.origin(root, "shipped-one") == "shipped"
    assert sequences.editable(root, "shipped-one") == ""
    t = table(root, "shipped-one")
    assert saved(store, t, old_id="shipped-one") == ""          # no change, no copy
    assert not (root / sequences.FILENAME).exists()
    t["name"] = "Mine now"
    assert saved(store, t, old_id="shipped-one") == "sequences: shipped-one saved"
    assert sequences.origin(root, "shipped-one") == "override"
    assert sequences.load(root).get("shipped-one").name == "Mine now"
    assert tomllib.loads(raw(root))["sequence"][0]["id"] == "shipped-one"


def test_remove_override_brings_back_shipped(folder, shipped):
    root, store = folder
    write_trial(root)
    t = table(root, "shipped-one")
    t["name"] = "Mine now"
    saved(store, t, old_id="shipped-one")
    assert sequences.remove(store, "shipped-one", base=sequences.fingerprint(root)) == \
        "sequences: shipped-one removed"
    assert commits(root)[0] == "sequences: shipped-one removed"
    assert sequences.load(root).get("shipped-one").name == "Shipped: one email"
    assert raw(root) == TRIAL                                 # back to the file as it was
    with pytest.raises(SequenceProblems, match="shipped"):
        sequences.remove(store, "shipped-one", base=sequences.fingerprint(root))
    with pytest.raises(SequenceProblems, match="no sequence"):
        sequences.remove(store, "nothing-here", base=sequences.fingerprint(root))
    sequences.remove(store, "trial", base=sequences.fingerprint(root))
    assert sequences.load(root).get("trial") is None and raw(root).strip() == ""


def test_a_preparing_enrolment_blocks_the_edit(folder):
    root, store = folder
    prepare(root, store)
    write_trial(root, AIMIX)
    [e] = seqrun.enrol(store, seqrun.preview(store, "aimix", [WHO], now=NOW), now=NOW)
    assert e.state == "preparing"
    assert "being prepared" in sequences.editable(root, "aimix")
    t = table(root, "aimix")
    t["name"] = "Changed"
    with pytest.raises(SequenceProblems, match="being prepared"):
        saved(store, t, old_id="aimix")
    with pytest.raises(SequenceProblems, match="being prepared"):
        sequences.remove(store, "aimix", base=sequences.fingerprint(root))
    assert raw(root) == AIMIX


def snapshot(root) -> dict:
    out = {}
    for sub in ("sequences", "outreach"):
        for p in sorted((Path(root) / sub).rglob("*")):
            if p.is_file():
                out[str(p.relative_to(root))] = p.read_bytes()
    return out


def test_running_enrolments_keep_their_steps(folder):
    root, store = folder
    prepare(root, store)
    write_trial(root)
    made = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO, DAAN, OLIVER], now=NOW),
                        now=NOW)
    es = {e.contact: e for e in made}
    review, active, paused = es["mara-keller"], es["daan-visser"], es["oliver-hart"]
    seqrun.approve(store, active.id, now=NOW)
    seqrun.approve(store, paused.id, now=NOW)
    seqrun.pause(store, paused.id, "holiday")
    before = snapshot(root)
    steps = {e.id: [(s.n, s.type) for s in enrolments.get(root, e.id).steps] for e in made}

    t = table(root, "trial")
    del t["step"][1]                                     # the call goes
    t["step"][0]["mode"] = "manual"
    t["step"][1]["wait_days"] = 9
    t["call_stops"], t["pool"] = [], "warm"
    saved(store, t, old_id="trial")
    assert snapshot(root) == before
    t["id"] = "trial-renamed"
    saved(store, t, old_id="trial")
    assert snapshot(root) == before
    sequences.remove(store, "trial-renamed", base=sequences.fingerprint(root))
    assert snapshot(root) == before
    assert not {"trial", "trial-renamed"} & set(sequences.load(root).sequences)

    later = datetime(2026, 10, 21, 9, 0)
    seqrun.approve(store, review.id, now=NOW)
    e = enrolments.get(root, review.id)
    assert e.state == "active" and e.call_stops == ["conversation"] and e.pool == "main"
    a = at_step(root, active, 2, due=date(2026, 10, 20), ready=NOW)
    seqrun.step_done(store, a.id, step=2)
    a = enrolments.get(root, active.id)
    assert a.steps[1].state == "done" and a.steps[0].mode == "auto"
    item = outreach.get_item(root, a.steps[2].item)
    item.body = item.body.replace("Did my note", "Did my short note")
    outreach.write_item(root, item)
    assert seqrun.reapprove(store, a.id).id == a.id
    seqrun.resume(store, paused.id)
    seqrun.run(root, store=store, now=later)
    for e in made:
        got = enrolments.get(root, e.id)
        assert [(s.n, s.type) for s in got.steps] == steps[e.id]
        assert got.steps[2].wait_days == 3 and got.steps[0].mode == "auto"
        assert got.call_stops == ["conversation"] and got.pool == "main"
    assert enrolments.get(root, paused.id).state == "active"


def test_the_commit_subject_is_plural_and_not_a_runner_commit(folder):
    root, store = folder
    t = sequences.table_of(sequences.parse(SHIPPED).sequences["shipped-one"])
    t["id"] = "mine"
    message = saved(store, t)
    assert message == "sequences: mine saved" == commits(root)[0]
    assert not message.startswith(seqrun._OWN_COMMITS)
    message = sequences.remove(store, "mine", base=sequences.fingerprint(root))
    assert message == "sequences: mine removed" == commits(root)[0]
    assert not message.startswith(seqrun._OWN_COMMITS)


def test_unknown_keys_block_the_editor(folder):
    root, store = folder
    write_trial(root, TRIAL.replace('name = "Trial', 'colour = "green"\nname = "Trial', 1)
                .replace('title = "Decide', 'owner = "Sam"\n  title = "Decide', 1))
    why = sequences.editable(root, "trial")
    assert "colour" in why and "owner" in why
    t = table(root, "trial")
    t["name"] = "Changed"
    with pytest.raises(SequenceProblems, match="colour"):
        saved(store, t, old_id="trial")
    assert sequences.editable(root, "nothing-here").startswith("no sequence")


# ------------------------------------------------------------------ the form


BASE_FORM = {
    "id": "follow-up", "name": "Follow up", "pool": "main",
    "call_stops_present": "1", "call_stops": ["conversation"],
    "step-1-type": "email", "step-1-wait_days": "0", "step-1-mode": "auto",
    "step-1-text": "template", "step-1-subject": "A question about {company}",
    "step-1-body": "Hi {first},\n\nA question.\n",
}


def test_table_from_form_problems():
    t, problems = sequences.table_from_form(BASE_FORM)
    assert problems == [] and t["call_stops"] == ["conversation"]
    assert sequences.parse(sequences.dump(t)).problems == []
    _, problems = sequences.table_from_form({**BASE_FORM, "step-1-wait_days": "two"})
    assert problems == ["step 1: wait_days is a whole number"]
    _, problems = sequences.table_from_form({**BASE_FORM, "step-1-subject-de": "Eine Frage"})
    assert len(problems) == 1 and "not both" in problems[0]
    many = dict(BASE_FORM)
    for n in range(2, sequences.MAX_STEPS + 2):
        many.update({f"step-{n}-type": "task", f"step-{n}-title": "Do it"})
    _, problems = sequences.table_from_form(many)
    assert any(f"at most {sequences.MAX_STEPS}" in p for p in problems)
    t, _ = sequences.table_from_form({**BASE_FORM, "call_stops": []})
    assert t["call_stops"] == []


# ------------------------------------------------------------------ web


def client_for(root):
    app = create_app(root, {**load_config(root), "push_enabled": False})
    app.state.setup_redirected = True
    app.state.enricher = ai(FakeAI())
    app.state.outreach_fetcher = fake_page
    app.state.store.clock = lambda: NOW
    return TestClient(app, follow_redirects=False)


def flash(response) -> str:
    return QueryParams(URL(response.headers["location"]).query).get("flash", "")


def form_fields(page: str) -> list[tuple[str, str]]:
    """What a browser posts for the editor form (no submit button)."""
    form = re.search(r'<form[^>]*action="/sequences/library/save".*?</form>', page, re.S).group(0)
    out: list[tuple[str, str]] = []
    for tag in re.findall(r"<input\b[^>]*>", form):
        attrs = dict(re.findall(r'([\w-]+)="([^"]*)"', tag))
        if "name" not in attrs:
            continue
        if attrs.get("type") == "checkbox" and " checked" not in tag:
            continue
        out.append((attrs["name"], html.unescape(attrs.get("value", ""))))
    for name, body in re.findall(r'<select[^>]*name="([^"]+)"[^>]*>(.*?)</select>', form, re.S):
        chosen = re.search(r'<option value="([^"]*)" selected', body) or \
            re.search(r'<option value="([^"]*)"', body)
        out.append((name, html.unescape(chosen.group(1))))
    for name, body in re.findall(r'<textarea[^>]*name="([^"]+)"[^>]*>\n?(.*?)</textarea>',
                                 form, re.S):
        out.append((name, html.unescape(body)))
    return out


def post_form(client, fields, action="save"):
    data: dict = {}
    for k, v in fields:
        if k in data:
            data[k] = (data[k] if isinstance(data[k], list) else [data[k]]) + [v]
        else:
            data[k] = v
    data["action"] = action
    return client.post("/sequences/library/save", data=data)


def test_library_new_and_edit_render_the_editor(folder, shipped):
    root, store = folder
    write_trial(root, TRIAL.replace("text = \"template\"\n  subject",
                                    "text = \"template\"\n  subject", 1))
    client = client_for(root)
    library = client.get("/sequences?tab=library").text
    assert 'href="/sequences/library/new"' in library
    assert 'href="/sequences/library/trial/edit"' in library
    assert 'href="/sequences/library/shipped-one/edit"' in library
    assert "/sequences/library/trial/remove" in library
    assert "/sequences/library/shipped-one/remove" not in library     # nothing to remove
    new = client.get("/sequences/library/new")
    assert new.status_code == 200 and 'name="id" value=""' in new.text
    edit = client.get("/sequences/library/trial/edit").text
    assert 'value="Trial: email, call, email, task"' in edit
    assert "Decide: keep or drop" in edit and 'name="old_id" value="trial"' in edit
    assert "<textarea" in edit and ">\nHi {first}," in edit
    copy = client.get("/sequences/library/shipped-one/edit").text
    assert "replaces the shipped one" in copy
    assert client.get("/sequences/library/no-such/edit").status_code == 404


def test_new_form_ticks_conversation(folder):
    root, _ = folder
    page = client_for(root).get("/sequences/library/new").text
    assert re.search(r'name="call_stops" value="conversation" checked', page)
    assert not re.search(r'name="call_stops" value="voicemail message" checked', page)
    assert 'name="call_stops_present"' in page


def test_no_call_stops_writes_an_empty_list_and_warns(folder):
    root, store = folder
    client = client_for(root)
    fields = [(k, v) for k, v in form_fields(client.get("/sequences/library/new").text)
              if k != "call_stops"]
    fields = [(k, v) for k, v in fields if k not in ("id", "name", "step-1-subject",
                                                    "step-1-body")]
    fields += [("id", "no-stops"), ("name", "No stops"), ("step-1-subject", "Hello"),
               ("step-1-body", "Hi {first}")]
    r = post_form(client, fields)
    assert r.status_code == 303, r.text
    assert "call_stops = []" in raw(root)
    assert sequences.load(root).get("no-stops").call_stops == ()
    page = client.get("/sequences/library/no-stops/edit").text
    assert "no call outcome ends this sequence" in page


def test_the_form_saves_and_commits(folder):
    root, store = folder
    write_trial(root)
    client = client_for(root)
    fields = form_fields(client.get("/sequences/library/trial/edit").text)
    r = post_form(client, fields)
    assert r.status_code == 303 and flash(r).startswith("Nothing changed")
    assert raw(root) == TRIAL
    changed = [(k, "Trial, shorter" if k == "name" else v) for k, v in fields]
    changed = [(k, "5" if k == "step-3-wait_days" else v) for k, v in changed]
    r = post_form(client, changed)
    assert r.status_code == 303, r.text
    assert "Saved" in flash(r) and commits(root)[0] == "sequences: trial saved"
    seq = sequences.load(root).get("trial")
    assert seq.name == "Trial, shorter" and seq.steps[2].wait_days == 5
    old = sequences.parse(TRIAL).sequences["trial"]
    assert seq.steps[0] == old.steps[0] and seq.steps[3] == old.steps[3]
    # The page the form came from is out of date now: refused, nothing written.
    r = post_form(client, changed)
    assert r.status_code == 200 and "changed since this form was opened" in r.text
    # A problem comes back on the form, by its step; nothing is written.
    base = sequences.fingerprint(root)
    bad = [(k, "" if k == "step-4-title" else base if k == "base" else v) for k, v in changed]
    r = post_form(client, bad)
    assert r.status_code == 200 and "title is required" in r.text
    assert 'id="step-4-problems"' in r.text and commits(root)[0] == "sequences: trial saved"


def test_refresh_add_remove_up_do_not_save(folder):
    root, store = folder
    write_trial(root)
    client = client_for(root)
    before = commits(root)
    fields = form_fields(client.get("/sequences/library/trial/edit").text)
    added = post_form(client, fields, "add")
    assert added.status_code == 200 and 'name="step-5-type"' in added.text
    removed = post_form(client, fields, "remove:2")
    assert 'name="step-4-type"' not in removed.text
    kinds = [v for k, v in form_fields(removed.text) if k.endswith("-type")]
    assert kinds == ["email", "email", "task"]
    up = post_form(client, fields, "up:4")
    kinds = [v for k, v in form_fields(up.text) if k.endswith("-type")]
    assert kinds == ["email", "call", "task", "email"]
    refreshed = post_form(client, [(k, "linkedin" if k == "step-4-type" else v)
                                   for k, v in fields], "refresh")
    assert 'name="step-4-action"' in refreshed.text
    assert raw(root) == TRIAL and commits(root) == before


def test_the_first_submit_button_is_refresh(folder):
    root, _ = folder
    write_trial(root)
    page = client_for(root).get("/sequences/library/trial/edit").text
    form = re.search(r'<form[^>]*action="/sequences/library/save".*?</form>', page, re.S).group(0)
    buttons = re.findall(r'<button[^>]*type="submit"[^>]*>', form)
    assert buttons and 'value="refresh"' in buttons[0]
    assert any('value="save"' in b for b in buttons)
    assert any('value="remove:1"' in b for b in buttons)


def test_a_post_without_the_token_is_refused(folder):
    root, _ = folder
    write_trial(root)
    client = client_for(root)
    fields = [(k, v) for k, v in form_fields(client.get("/sequences/library/trial/edit").text)
              if k != "csrf_token"]
    assert post_form(client, [*fields, ("csrf_token", "wrong")]).status_code == 403
    r = client.post("/sequences/library/trial/remove",
                    data={"base": sequences.fingerprint(root)})
    assert r.status_code == 403 and raw(root) == TRIAL


def test_review_waiting_notice_after_save(folder):
    root, store = folder
    prepare(root, store)
    write_trial(root)
    seqrun.enrol(store, seqrun.preview(store, "trial", [WHO, DAAN], now=NOW), now=NOW)
    client = client_for(root)
    fields = form_fields(client.get("/sequences/library/trial/edit").text)
    assert "2 open enrolments" in client.get("/sequences/library/trial/edit").text
    r = post_form(client, [(k, "Trial, again" if k == "name" else v) for k, v in fields])
    assert r.status_code == 303
    page = client.get(r.headers["location"]).text
    assert "2 enrolments of this sequence wait for review with the earlier texts" in page
    assert 'href="/sequences?tab=review"' in page
    # Renaming with open enrolments asks first.
    renamed = [(k, "trial-two" if k == "id" else v) for k, v in
               form_fields(client.get("/sequences/library/trial/edit").text)]
    r = post_form(client, renamed)
    assert r.status_code == 200 and "Rename anyway" in r.text
    assert sequences.load(root).get("trial") is not None
    r = post_form(client, [*renamed, ("rename_ok", "1")])
    assert r.status_code == 303 and sequences.load(root).get("trial-two") is not None
    page = client.get(r.headers["location"]).text      # counted under the id they carry
    assert "2 enrolments of this sequence wait for review with the earlier texts" in page
    r = client.post("/sequences/library/trial-two/remove",
                    data={"csrf_token": client.app.state.csrf_token,
                          "base": sequences.fingerprint(root)})
    assert r.status_code == 303 and "Removed" in flash(r)
    assert sequences.load(root).get("trial-two") is None


def test_a_sequence_with_a_problem_opens_a_fix_it_page(folder):
    root, store = folder
    write_trial(root, TRIAL.replace('title = "Decide: keep or drop"', ""))
    client = client_for(root)
    assert "fix it in sequences.toml" in sequences.editable(root, "trial")
    page = client.get("/sequences/library/trial/edit")
    assert page.status_code == 200
    assert "fix it in sequences.toml" in page.text and "title is required" in page.text
    assert 'action="/sequences/library/save"' not in page.text


def test_an_odd_step_number_never_fails(folder):
    root, _ = folder
    write_trial(root)
    client = client_for(root)
    fields = form_fields(client.get("/sequences/library/trial/edit").text)
    for action in ("up:\u00b2", "remove:\u0663", "remove:" + "9" * 400, "up:-1", "remove:"):
        r = post_form(client, fields, action)
        assert r.status_code == 200, action
        kinds = [v for k, v in form_fields(r.text) if k.endswith("-type")]
        assert kinds == ["email", "call", "email", "task"], action
    assert raw(root) == TRIAL


def test_renaming_an_override_says_the_shipped_one_comes_back(folder, shipped):
    root, store = folder
    t = table(root, "shipped-one")
    t["name"] = "Mine now"
    saved(store, t, old_id="shipped-one")
    client = client_for(root)
    fields = [(k, "my-one" if k == "id" else v) for k, v in
              form_fields(client.get("/sequences/library/shipped-one/edit").text)]
    r = post_form(client, fields)
    assert r.status_code == 200 and "Rename anyway" in r.text
    assert "The shipped shipped-one comes back in the Library under its own id." in r.text
    assert sequences.load(root).get("my-one") is None
    r = post_form(client, [*fields, ("rename_ok", "1")])
    assert r.status_code == 303
    lib = sequences.load(root)
    assert lib.get("my-one").name == "Mine now"
    assert lib.get("shipped-one").name == "Shipped: one email"
    # A plain folder sequence with nothing open renames without asking.
    fields = [(k, "my-two" if k == "id" else v) for k, v in
              form_fields(client.get("/sequences/library/my-one/edit").text)]
    assert post_form(client, fields).status_code == 303
    assert sequences.load(root).get("my-two") is not None


def test_removing_with_open_enrolments_asks_first(folder):
    root, store = folder
    prepare(root, store)
    write_trial(root)
    seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    client = client_for(root)
    library = client.get("/sequences?tab=library").text
    assert 'name="remove_ok" value="1"' in library and "Remove anyway" in library
    data = {"csrf_token": client.app.state.csrf_token, "base": sequences.fingerprint(root)}
    r = client.post("/sequences/library/trial/remove", data=data)
    assert r.status_code == 303 and flash(r).startswith("Not removed: 1 open enrolment")
    assert raw(root) == TRIAL
    r = client.post("/sequences/library/trial/remove", data={**data, "remove_ok": "1"})
    assert r.status_code == 303 and "Removed" in flash(r)
    assert sequences.load(root).get("trial") is None
