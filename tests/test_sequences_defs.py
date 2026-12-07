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


"""Sequence definitions (sequences.toml): parse, validate, render."""

import pytest

from hermitcrm import cli, sequences
from sequence_fakes import TASK_STEP, TRIAL, write_trial


def test_the_shipped_library_is_valid():
    # Its three sequences and their texts: tests/test_shipped_sequences.py.
    lib = sequences.parse(sequences.default_text())
    assert lib.sequences and lib.problems == []


SHIPPED_IDS = set(sequences.parse(sequences.default_text()).sequences)


def test_trial_parses():
    assert TASK_STEP in TRIAL and TRIAL.count(TASK_STEP) == 1
    lib = sequences.parse(TRIAL)
    seq = lib.sequences["trial"]
    assert lib.problems == []
    assert [s.type for s in seq.steps] == ["email", "call", "email", "task"]
    assert [s.n for s in seq.steps] == [1, 2, 3, 4]
    assert seq.steps[2].thread == "reply" and seq.steps[0].mode == "auto"
    assert seq.steps[0].thread == "new"                 # the first email always starts a thread
    assert seq.call_stops == ("conversation",) and seq.pool == "main"
    assert not seq.has_ai
    assert seq.text(seq.steps[0], "subject", "de") == "A question about {company}"


def test_a_text_by_language():
    text = TRIAL.replace('subject = "A question about {company}"',
                         'subject = { en = "A question", de = "Eine Frage" }')
    seq = sequences.parse(text).sequences["trial"]
    assert seq.text(seq.steps[0], "subject", "de") == "Eine Frage"
    assert seq.text(seq.steps[0], "subject", "nl") is None


@pytest.mark.parametrize("old, new, says", [
    ('id = "trial"', 'id = "Trial One"', "id"),
    ('type = "call"', 'type = "fax"', "type 'fax'"),
    ("wait_days = 2\n  skip_after_days = 2", "wait_days = -1\n  skip_after_days = 2", "wait_days"),
    ("skip_after_days = 2", "skip_after_days = 0", "skip_after_days"),
    ('subject = "A question about {company}"', "", "subject"),
    ("{first},\\n\\nHow", "{nickname},\\n\\nHow", "unknown field {nickname}"),
    ('title = "Decide: keep or drop"', "", "title"),
    ('text = "template"\n  subject', 'text = "telepathy"\n  subject', "text 'telepathy'"),
])
def test_a_problem_names_the_sequence_and_the_step(old, new, says):
    assert old in TRIAL
    lib = sequences.parse(TRIAL.replace(old, new, 1))
    assert "trial" not in lib.sequences or says == "id"
    assert lib.sequences == {}
    assert any(says in p for p in lib.problems), lib.problems


def test_a_skip_after_on_an_automatic_email_is_a_problem():
    text = TRIAL.replace("wait_days = 0\n", "wait_days = 0\n  skip_after_days = 2\n", 1)
    assert any("automatic email" in p for p in sequences.parse(text).problems)
    manual = text.replace('wait_days = 0\n', 'wait_days = 0\n  mode = "manual"\n', 1)
    assert sequences.parse(manual).problems == []


def test_other_problems():
    twice = TRIAL + TRIAL
    lib = sequences.parse(twice)
    assert any("twice" in p for p in lib.problems) and "trial" not in lib.sequences
    assert any("no steps" in p for p in sequences.parse('[[sequence]]\nid = "x"\nname = "X"\n').problems)
    many = '[[sequence]]\nid = "x"\nname = "X"\n' + '  [[sequence.step]]\n  type = "task"\n  title = "t"\n' * 13
    assert any("12" in p for p in sequences.parse(many).problems)
    assert any("call_stops" in p for p in sequences.parse(
        TRIAL.replace('name = "Trial', 'call_stops = ["chat"]\nname = "Trial'),
        call_outcomes=("conversation", "voicemail message")).problems)


def test_a_custom_field_is_known_only_through_the_folder():
    text = TRIAL.replace("{first},\\n\\nHow", "{first} at {segment},\\n\\nHow")
    assert any("unknown field {segment}" in p for p in sequences.parse(text).problems)
    assert sequences.parse(text, custom_fields=("segment",)).problems == []


def test_broken_toml_is_one_problem_not_a_crash(tmp_path):
    write_trial(tmp_path, "[[sequence]\nid = ")
    lib = sequences.load(tmp_path)
    assert set(lib.sequences) == SHIPPED_IDS          # only the shipped ones
    assert len(lib.problems) == 1 and "sequences.toml" in lib.problems[0]


def test_load_reads_the_folder(tmp_path):
    write_trial(tmp_path)
    assert set(sequences.load(tmp_path).sequences) == SHIPPED_IDS | {"trial"}
    assert sequences.validate(tmp_path) == []


def test_render():
    assert sequences.render("Hi {first} at {company} {{ok}}", {"first": "Mara", "company": "Lindenhof"}) \
        == "Hi Mara at Lindenhof {ok}"
    with pytest.raises(sequences.SequenceError, match="unknown field {x}"):
        sequences.render("{x}", {"first": "Mara"})
    with pytest.raises(sequences.SequenceError, match="{first} is empty"):
        sequences.render("{first}", {"first": ""})


def test_check_reports_a_broken_sequences_file(tmp_path, capsys):
    from outreach_fakes import demo
    root, _ = demo(tmp_path)
    write_trial(root, "[[sequence]\nid = ")
    assert cli.main(["--data", str(root), "check"]) == 1
    out = capsys.readouterr()
    assert "sequences.toml" in out.out + out.err


def test_a_lone_brace_is_a_problem_and_never_rendered(tmp_path):
    write_trial(tmp_path, TRIAL.replace("Hi {first},", "Hi {first,", 1))
    [problem] = sequences.validate(tmp_path)
    assert "step 1" in problem and "a lone { or }" in problem
    with pytest.raises(sequences.SequenceError, match="a lone"):
        sequences.render("Hi {first, and {company}", {"first": "Mara", "company": "L"})
    with pytest.raises(sequences.SequenceError, match="a lone"):
        sequences.render("Hi first}", {})
    assert sequences.render("{{x}} and {{", {}) == "{x} and {"


def test_a_broken_folder_sequence_also_hides_the_shipped_one_with_its_id(tmp_path, monkeypatch):
    monkeypatch.setattr(sequences, "default_text", lambda: TRIAL)
    assert sequences.load(tmp_path).get("trial") is not None
    write_trial(tmp_path, TRIAL.replace("wait_days = 3", "wait_days = 99"))
    lib = sequences.load(tmp_path)
    assert lib.get("trial") is None and any("'trial' step 3" in p for p in lib.problems)
