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

"""The thirteen-step walkthrough at /welcome.

Each step knows whether it is done by asking the data, not by remembering that
you clicked something: "your first company" is done when a company exists,
"BCC capture" when the mail settings are saved with a password. Two steps
cannot be detected that way -- nothing tells a web page that a bookmarklet was
dragged to a bookmarks bar -- so those are ticked by hand and remembered in
config.toml as `welcome_done`.
"""

from __future__ import annotations

from dataclasses import dataclass

from .i18n import gettext as _

# Steps you tick yourself, because the app has no way to see them happen.
MANUAL = ("extension", "find")


@dataclass
class Step:
    key: str
    title: str
    why: str
    action: str
    href: str
    done: bool = False
    manual: bool = False


def steps(store, config: dict, setup_state: dict, ai_available: bool,
          adjusted: bool = False) -> list[Step]:
    """`adjusted`: the folder has something made with Make it yours (a
    theme.css, layout.toml, routines.toml, a dashboard or an "ai: adjust:"
    commit; see adjust.has_adjusted)."""
    # The sample account is there to look at; the steps count your own records.
    companies = [c for c in store.companies.values() if not c.is_sample]
    contacts = [c for co in companies for c in co.contacts.values()]
    # A note (a company's free text, a memo about a person) is not something that
    # happened: only a touch -- a call, a mail, a meeting -- ticks "Log what happened".
    interactions = [i for co in companies for i in co.interactions if i.is_touch]
    # A move is a recorded change from one stage to another. Not the stage a
    # company was created in (no from_stage), and not the first stage -> the next
    # (prospect -> engaged by default), which logging the first interaction does
    # on its own -- by hand, by BCC or by the calendar import -- so it would tick
    # this step for a user who never moved one (see Store.create_interaction).
    auto_move = (store.stages.entry, store.stages.advance_target)
    moved = any(e.from_stage and (e.from_stage, e.to_stage) != auto_move
                for co in companies for e in co.stage_history)
    planned = any(co.has_next_step or co.tasks for co in companies) or \
        any(c.tasks for c in contacts)
    ticked = set(config.get("welcome_done") or [])
    drafted = _has_draft(store, {co.slug for co in companies})

    return [
        Step("you", _("Say who you are"),
             _("Your name signs the drafts, and your addresses are how Hermit CRM "
               "tells mail you sent from mail you received. Settings > Appearance "
               "has the date format (YYYY-MM-DD, DD-MM-YYYY, DD/MM/YYYY or "
               "MM/DD/YYYY); pick it before you type your first date."),
             _("Open Settings"), "/settings#you", bool(setup_state.get("you"))),
        Step("approach", _("Say what you sell"),
             _("One sentence on what you sell, who buys it and one result a customer "
               "got. The drafts and the outreach bot read it from your playbook, "
               "MESSAGING.md; the rest of the playbook can wait."),
             _("Open the playbook"), "/settings/playbook", _has_approach(store)),
        Step("company", _("Add your first company"),
             _("A company is a folder with a file in it. Everything else hangs off "
               "one. Its free text is dated notes: the form has one first note box, "
               "and later notes go under Company notes on the company page."),
             _("Add a company"), "/companies/new", bool(companies)),
        Step("contact", _("Add a person at it"),
             _("Contacts live inside their company. Drafts address them by first name "
               "and the timeline says who you spoke to."),
             _("Add a contact"), "/contacts/new", bool(contacts)),
        Step("interaction", _("Log what happened"),
             _("A call, a mail, a meeting. The first one moves a prospect to engaged "
               "on its own, and every one of them is what the reports count. Drafts "
               "read them, with what was said, and your notes on the person and the "
               "company too."),
             _("Open a company"), "/companies", bool(interactions)),
        Step("move", _("Move a deal along"),
             _("Your first logged interaction already moved that company to engaged. "
               "When the deal gets further -- a first real talk about their needs -- "
               "drag it on to discovery on the pipeline. The history is kept, so the "
               "reports can say how long deals spend where."),
             _("Open the pipeline"), "/pipeline", moved),
        Step("plan", _("Write down what comes next"),
             _("Each company has one next step -- the thing that decides where the "
               "deal stands -- and a list of other tasks beside it. Both show on the "
               "calendar on their due date."),
             _("Open the calendar"), "/calendar", planned),
        Step("outreach", _("Draft your first message"),
             _("The outreach bot reads a contact's website, drafts a first message in "
               "your voice and checks it; you review it, and nothing is sent that you "
               "did not approve. It needs an approach filled in on your playbook (the "
               "second step), at least one contact and an AI CLI set up under Settings. "
               "Pick who, press Preview to see who would get a draft, then Build queue.")
             if not ai_available else
             _("The outreach bot reads a contact's website, drafts a first message in "
               "your voice and checks it; you review it, and nothing is sent that you "
               "did not approve. It needs an approach filled in on your playbook (the "
               "second step), at least one contact. "
               "Pick who, press Preview to see who would get a draft, then Build queue."),
             _("Open Outreach"), "/outreach", drafted),
        Step("bcc", _("Capture your mail without typing it"),
             _("Put a tracking address in BCC when you write to a prospect, or forward "
               "a thread to it. Hermit CRM reads that mailbox, matches each message to "
               "a company by the other person's address or domain, and logs it. Mail "
               "it cannot match waits on Home under To file. Pick your mail "
               "provider there and it fills in the server; you need an app password, "
               "not your normal one."),
             _("Set up BCC capture"), "/settings#bcc", bool(setup_state.get("bcc"))),
        Step("calendar", _("Import your meetings"),
             _("Give Hermit CRM your calendar's secret address and meetings with people "
               "it knows are logged as interactions. Nothing is written to your calendar."),
             _("Connect a calendar"), "/settings#calendar",
             bool(setup_state.get("calendar"))),
        Step("extension", _("Save pages as you browse"),
             _("Drag the bookmarklet to your bookmarks bar. On a company's website it "
               "opens a new company; on someone's LinkedIn profile it opens a new "
               "contact with their employer filled in."),
             _("Get the bookmarklet"), "/extension", "extension" in ticked, manual=True),
        Step("find", _("Find anything again"),
             _("The box at the top searches names, tags and people. Every table has a "
               "filter per column: type text to match it, !text for everything that "
               "does not contain it, =text for an exact match, >5 or <5 for numbers "
               "and dates, - for empty and * for not empty. The ? next to Filter has "
               "the list. And Ask the Hermit answers a question in plain words"
               + ("" if ai_available else ", once an AI CLI is set up under Settings")
               + "."),
             _("Try a filter"), "/companies", "find" in ticked, manual=True),
        Step("yours", _("Make it yours"),
             _("Change one thing about Hermit CRM with your own AI agent: try the look "
               "first. You describe it, your agent builds it in your data folder, and every "
               "change is one commit you can undo."),
             _("Try the look"), "/yours?starter=look#describe", adjusted),
    ]


def _has_approach(store) -> bool:
    from hermitcrm import playbook

    root = getattr(store, "root", None)
    return bool(root and any(o.offer_line for o in playbook.load(root).approaches))


def _has_draft(store, own: set[str]) -> bool:
    """An outreach item the bot has written a draft for (`drafted` is set when the
    draft is made and kept through review and sending), on one of your own companies."""
    from hermitcrm import outreach

    root = getattr(store, "root", None)
    return bool(root and any(i.drafted and i.company in own for i in outreach.items(root)))


def progress(all_steps: list[Step]) -> tuple[int, int]:
    return sum(1 for s in all_steps if s.done), len(all_steps)


def should_show(config: dict, all_steps: list[Step]) -> bool:
    """Whether a fresh start lands on /welcome instead of the home page."""
    if config.get("welcome_dismissed"):
        return False
    done, total = progress(all_steps)
    return done < total
