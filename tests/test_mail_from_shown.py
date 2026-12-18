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

"""Which mailbox a mail goes from, shown before it goes (sequences loose ends, item 2):
on the Outreach cards of queued and ready email items with a box, on the enrolment
page, and in the `sequence reapprove` listing; "chosen when you approve" for an
enrolment in review. Without a mailboxes list the pages are what they were. Every
address is on example.com or example.org."""

from __future__ import annotations

import re

import jinja2
from send_fakes import NOW
from test_seqrun_mailboxes import (client_for, configure, enrol, folder, item,  # noqa: F401
                                   no_network, two)

from hermitcrm import cli, mailboxes, outreach, seqrun
from hermitcrm.store import load_config

A_LINE = "From sam@mail.example.com (mailbox a)"
CHOSEN = "From: chosen when you approve (pool main)"


def approved(store):
    e = seqrun.approve(store, enrol(store).id, now=NOW)
    seqrun.run(store.root, now=NOW, store=store)
    return e


def test_the_line_itself(tmp_path):
    root, store, settings = folder(tmp_path, two())
    config = load_config(root)
    it = outreach.Item(id="x", state="queued", channel="email", company="c", contact="p",
                       mailbox="b")
    assert mailboxes.from_line(config, it) == "From kim@example.com (mailbox b)"
    it.mailbox = ""
    assert mailboxes.from_line(config, it) == ""
    assert mailboxes.from_line(config, it, review_pool="main") == CHOSEN
    it.mailbox = "gone"
    assert mailboxes.from_line(config, it, review_pool="main") == ""
    it.mailbox, it.channel = "a", "linkedin"
    assert mailboxes.from_line(config, it) == ""
    it.channel = "email"
    assert mailboxes.from_line({k: v for k, v in config.items() if k != "mailboxes"},
                               it) == ""


def test_a_pinned_mail_shows_its_from_address(tmp_path):
    root, store, settings = folder(tmp_path, two())
    e = approved(store)
    assert item(root, e, 1).state == "queued"
    client = client_for(root)
    outreach_page = client.get("/outreach?tab=scheduled").text
    assert A_LINE in outreach_page
    page = client.get(f"/sequences/{e.id}").text
    assert page.count(A_LINE) == 2              # steps 1 and 3, both not sent yet
    assert CHOSEN not in page


def test_an_enrolment_in_review_says_it_is_chosen_at_approval(tmp_path):
    root, store, settings = folder(tmp_path, two())
    e = enrol(store)
    client = client_for(root)
    page = client.get(f"/sequences/{e.id}").text
    assert page.count(CHOSEN) == 2
    assert "(mailbox " not in page
    assert CHOSEN in client.get("/sequences?tab=review").text


def test_the_reapprove_listing_names_the_from_address(tmp_path, capsys):
    root, store, settings = folder(tmp_path, two())
    e = approved(store)
    configure(root, store, mailboxes=two(a={"from": "sam@example.com",
                                             "smtp_user": "sam@mail.example.com"}))
    assert cli.main(["--data", str(root), "sequence", "reapprove", e.id]) == 1
    out = capsys.readouterr().err        # code 1: on stderr
    assert out.count("From sam@example.com (mailbox a)") == 2, out
    # without a list: no From line
    root, store, settings = folder(tmp_path, name="nolist")
    e = approved(store)
    path = root / "outreach" / f"{item(root, e, 3).id}.md"
    path.write_text(path.read_text(encoding="utf-8").replace("Did my note", "Did my mail"),
                    encoding="utf-8")
    assert cli.main(["--data", str(root), "sequence", "reapprove", e.id]) == 1
    out = capsys.readouterr().err        # code 1: on stderr
    assert "To: mara@" in out and "From " not in out


MARKED = re.compile(r"\{#from#\}.*?\{#/from#\}", re.S)


def _without_marks(client):
    """The page templates with what this change added (between `{#from#}` and
    `{#/from#}`) taken out: the templates as they were before it."""
    env = client.app.state.templates.env
    source_loader = env.loader
    names = ["outreach.html", "sequence_card.html"]
    stripped = {n: MARKED.sub("", source_loader.get_source(env, n)[0]) for n in names}
    for n in names:
        assert stripped[n] != source_loader.get_source(env, n)[0], n
    env.loader = jinja2.ChoiceLoader([jinja2.DictLoader(stripped), source_loader])
    env.bytecode_cache = None
    env.cache.clear()


def test_without_a_list_the_pages_are_as_they_were(tmp_path):
    root, store, settings = folder(tmp_path)
    e = approved(store)
    review = enrol(store, "kestrel-metrics/daan-visser")
    pages = ["/outreach?tab=scheduled", "/outreach?tab=ready", "/sequences?tab=review",
             "/sequences?tab=active", f"/sequences/{e.id}", f"/sequences/{review.id}"]
    client = client_for(root)
    now = {p: client.get(p).text for p in pages}
    assert now == {p: client.get(p).text for p in pages}          # the same twice
    assert item(root, e, 1).id in now["/outreach?tab=scheduled"]
    assert "onboarding" in now[f"/sequences/{review.id}"]
    assert all("(mailbox " not in t and "chosen when you approve" not in t
               for t in now.values())
    _without_marks(client)
    before = {p: client.get(p).text for p in pages}
    assert now == before
