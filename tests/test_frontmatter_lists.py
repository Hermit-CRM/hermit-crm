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

"""A list of strings in front matter round-trips whatever its values hold
(sequences phase 4: AI checks such as "gaps ([COMPANY NAME])")."""
import pytest

from hermitcrm.models import dump_frontmatter
from hermitcrm.store import build_file, split_file


@pytest.mark.parametrize("values", [
    ["it still has gaps to fill by hand ([COMPANY NAME])"],
    ["gaps (a, b)", "plain"],
    ["{braces}", "a]b", "x,y", "yes", "#hash", "multi\nline"],
    [":x", "z"],
    ["a: b", "c #d", "? q", "-", "& anchor", "*star", "!tag", "%pct", "@at", "`tick"],
])
def test_a_list_of_strings_round_trips(values):
    meta, _ = split_file(build_file({"checks": values}, "body\n"))
    assert meta["checks"] == values


def test_plain_values_are_written_as_before():
    assert dump_frontmatter({"flags": ["a", "b c", "d-e"]}) == "flags: [a, b c, d-e]\n"
    assert dump_frontmatter({"flags": ["yes"]}) == "flags: ['yes']\n"
