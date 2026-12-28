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

"""What language a page is in (Issue #273).

English is the source language: a `msgid` is the English sentence itself, so a
string that has no translation reads exactly as it always has. Translations are
compiled gettext catalogs under `hermitcrm/locales/<language>/LC_MESSAGES/`;
`hermitcrm/locales/messages.pot` is the template and each `.po` beside the
catalogs is what an editor edits. A language exists for the app as soon as its
compiled `messages.mo` is in the package — nothing here lists languages by hand.

At runtime only the standard library `gettext` and `jinja2.ext.i18n` are used.
Babel is a development dependency (`dev` extra): it extracts and compiles the
catalogs (docs/i18n.md).

The language of a request is, in this order:

1. the `language` setting in config.toml (Settings > Appearance), when it names
   a language with a catalog;
2. the browser's `Accept-Language` header;
3. English.

The choice is kept in a context variable, so one process can serve two browsers
in different languages, and a background job that renders nothing pays nothing.
"""

from __future__ import annotations

import functools
import gettext as _gettext
from collections.abc import Mapping
from contextlib import contextmanager
from contextvars import ContextVar, Token
from pathlib import Path

DEFAULT = "en"

HERE = Path(__file__).resolve().parent
LOCALES = HERE / "locales"
DOMAIN = "messages"

# A language's name in that language, for the settings picker. A catalog for a
# code that is not listed here shows its code instead of a name.
def _name(code: str) -> str:
    """A language's name as the picker prints it, in the page's language."""
    return {"de": gettext("Deutsch"), "en": gettext("English"),
            "es": gettext("Español"), "fr": gettext("Français"),
            "nl": gettext("Nederlands")}[code]


_CODES = ("de", "en", "es", "fr", "nl")


class _Names(Mapping):
    """NAMES that reads in the page's language when it is printed."""

    def __getitem__(self, code: str) -> str:
        if code not in _CODES:
            raise KeyError(code)
        return _name(code)

    def __iter__(self):
        return iter(_CODES)

    def __len__(self) -> int:
        return len(_CODES)


NAMES = _Names()


_language: ContextVar[str] = ContextVar("hermitcrm_language", default=DEFAULT)


# ----------------------------------------------------------------- the catalogs


@functools.lru_cache(maxsize=32)
def _catalog(localedir: str, language: str) -> _gettext.NullTranslations:
    """The compiled catalog for one language; an empty one when there is none.

    Cached per (directory, language): a catalog does not change while the
    process runs. The directory is part of the key so a test can point LOCALES
    at a folder of its own.
    """
    try:
        return _gettext.translation(DOMAIN, localedir=localedir, languages=[language])
    except OSError:                      # no .mo for this language
        return _gettext.NullTranslations()


def available() -> list[str]:
    """The languages the app can answer in, English first.

    A language is available when its compiled catalog is in the package
    (`locales/<code>/LC_MESSAGES/messages.mo`). English is the source language
    and needs no catalog.
    """
    codes = [DEFAULT]
    if LOCALES.is_dir():
        for folder in sorted(LOCALES.iterdir()):
            if folder.is_dir() and (folder / "LC_MESSAGES" / f"{DOMAIN}.mo").is_file():
                if folder.name not in codes:
                    codes.append(folder.name)
    return codes


def name(code: str) -> str:
    """A language's name in its own language (`Deutsch`), else the code itself."""
    return NAMES.get(code, code)


def choices() -> list[tuple[str, str]]:
    """(value, label) rows for the settings picker: automatic, then each language."""
    rows = [("auto", gettext("Automatic (your browser)"))]
    rows += [(code, name(code)) for code in available()]
    return rows


def normalise_setting(value) -> str:
    """A `language` setting from config.toml: `auto`, or a code with a catalog.

    A hand-edited value that names nothing usable means `auto`, the same way an
    unknown `date_format` or `theme` falls back to its default.
    """
    text = str(value or "").strip().lower()
    if text == "auto":
        return "auto"
    return text if text in available() else "auto"


# ------------------------------------------------------------- which language


def from_header(header: str | None) -> str:
    """The best language we have a catalog for, given an Accept-Language header.

    `de-AT;q=0.9, de;q=0.8, en;q=0.5` gives `de`: a regional tag takes its base
    language, the highest quality wins, and a tie keeps the order the browser
    sent. `*` and languages without a catalog are skipped; nothing usable means
    English.
    """
    if not header:
        return DEFAULT
    supported = available()
    ranked: list[tuple[float, int, str]] = []
    for position, part in enumerate(str(header).split(",")):
        token, *params = part.split(";")
        tag = token.strip().lower()
        if not tag:
            continue
        quality = 1.0
        for param in params:
            key, _, value = param.partition("=")
            if key.strip().lower() == "q":
                try:
                    quality = float(value)
                except ValueError:
                    quality = 0.0
        if not 0.0 < quality <= 1.0:
            continue
        base = tag.split("-")[0]
        if base == "*" or base not in supported:
            continue
        ranked.append((-quality, position, base))
    if not ranked:
        return DEFAULT
    ranked.sort()
    return ranked[0][2]


def resolve(setting, header: str | None) -> str:
    """The language for one request: the setting, else the header, else English."""
    wanted = str(setting or "").strip().lower()
    if wanted and wanted != "auto" and wanted in available():
        return wanted
    return from_header(header)


def current() -> str:
    """The language of the page being rendered (English outside a request)."""
    return _language.get()


def set_language(language: str) -> Token:
    """Make `language` the current one until the matching `reset_language`."""
    return _language.set(language)


def reset_language(token: Token) -> None:
    _language.reset(token)


@contextmanager
def english():
    """Text built in here is English, whatever the page's language.

    For what is written to the data folder (a stop note, why a send was held, a
    commit message): the files keep one language, and code that matches on a note
    keeps working. Also a decorator: `@english()` on a function that writes such
    text. The page translates it again where it is shown (`stored`)."""
    token = _language.set(DEFAULT)
    try:
        yield
    finally:
        _language.reset(token)


# ------------------------------------------------------------- gettext lookups


def gettext(message: str) -> str:
    """Translate one msgid in the current language."""
    return _catalog(str(LOCALES), current()).gettext(message)


def ngettext(singular: str, plural: str, count: int) -> str:
    """Translate a singular/plural pair in the current language."""
    return _catalog(str(LOCALES), current()).ngettext(singular, plural, count)


def stored(text) -> str:
    """A saved English sentence in the page's language, as plain text.

    A sentence with a name or a date filled in is no msgid, and neither is a note
    the user typed: those are shown as saved."""
    text = str(text or "")
    return gettext(text) if text else ""      # gettext("") is the catalog's header


def plain(text) -> str:
    """Undo the HTML escaping of a translated text that is not going into HTML.

    `_("Remove %(name)s?", name=...)` in a template escapes the name. A confirm()
    dialog shows text, not HTML, so it would print O&#39;Brien. Only for a value
    that `tojson` escapes next."""
    return text.unescape() if hasattr(text, "unescape") else str(text)


def install_jinja(env) -> None:
    """Give a Jinja2 environment `{% trans %}` and `_()` for the current language.

    The callables read the context variable per call, so a compiled template is
    reused across requests and across languages (templatecache.py).
    """
    env.add_extension("jinja2.ext.i18n")
    env.install_gettext_callables(gettext, ngettext, newstyle=True)
    env.globals["js_catalog"] = js_catalog
    env.filters["stored"] = stored
    env.filters["plain"] = plain


# ------------------------------------------------------------- the scripts' text


def N_(message: str) -> str:
    """Marks a string for the extractor. It is translated where it is used."""
    return message


# The strings the static scripts print. They cannot use a catalog directly, so
# the page carries them: base.html renders js_catalog() into a JSON script tag
# and static/i18n.js turns it into `t("...")`.
JS_STRINGS: tuple[str, ...] = (
    N_(' Enter: all results · Esc closes · '),
    N_(' MB and was not added.'),
    N_(' Waited '),
    N_(' actions.'),
    N_(' are'),
    N_(' commands.'),
    N_(' for '),
    N_(' is'),
    N_(' message'),
    N_(' messages'),
    N_(' of '),
    N_(' over '),
    N_(' result'),
    N_(' results'),
    N_(' s.'),
    N_(' the menu ([)'),
    N_(' then '),
    N_('(type a request first)'),
    N_('A batch of researched, checked first messages, drafted for you to review. Nothing is sent that you did not approve.'),
    N_('Actions'),
    N_('Activity, funnel and outcomes over a period you choose, each set against the period before.'),
    N_('All results for “'),
    N_('Ask · Adjust'),
    N_('Ask: a question in plain words, about this page or the whole CRM. Adjust: a change to Hermit itself, built by your own AI agent.'),
    N_('Back'),
    N_('Calendar'),
    N_('Close'),
    N_('Close search'),
    N_('Collapse'),
    N_('Collapse menu'),
    N_('Collapse or expand the menu'),
    N_('Command copied.'),
    N_('Companies'),
    N_('Contacts'),
    N_('Could not copy: select the text under What your agent receives.'),
    N_('Could not reach Hermit CRM.'),
    N_('Could not save.'),
    N_('Dismiss'),
    N_('Done'),
    N_('Drop to keep the files in a new note'),
    N_('Every account as a table. Each column has a filter: !text means “does not contain”; the ? next to Filter lists the rest.'),
    N_('Every open deal as a card, in the column of the stage it has reached.'),
    N_('Every person, with the company they belong to.'),
    N_("Every task in one list, with date buttons and a filter per column. A company's next step is its task due first."),
    N_('Expand'),
    N_('Expand menu'),
    N_('Extension'),
    N_('Failed'),
    N_('Go to Companies'),
    N_('Go to Home'),
    N_('Go to Outreach'),
    N_('Go to Pipeline'),
    N_('Go to Tasks'),
    N_('Go to or start'),
    N_('Hermit CRM did not come back. Its log (the serve log, or the terminal it runs in) says why; then start it again.'),
    N_('Hermit CRM restarted'),
    N_('Hermit could not be reached. Is it still running?'),
    N_('Hermit could not show this conversation: '),
    N_('Hermit did not receive the conversation. Go back to the LinkedIn tab with the conversation open and click the “Hermit: conversation” bookmark again. This page only works when that bookmark opens it. If you have not taken the bookmark yet, or it stopped working, take it again from the Extension page.'),
    N_('Home'),
    N_('Ideas to start from, what you have built, and every change with an Undo button.'),
    N_('Import '),
    N_('Importing…'),
    N_('Interrupted'),
    N_('Keep this question to ask again with one click'),
    N_('Keyboard'),
    N_('Keyboard keys: '),
    N_('Keys'),
    N_('Learning'),
    N_('Mail and calendar capture, fields of your own, and the AI.'),
    N_('Make it yours'),
    N_('Messages'),
    N_('Names, tags and people, from any page.'),
    N_('New company'),
    N_('Next'),
    N_('Nothing found for '),
    N_('Nothing was imported: '),
    N_('Outreach'),
    N_('Pick from a calendar'),
    N_('Pipeline'),
    N_('Press Enter for the full results page.'),
    N_('Prompt copied.'),
    N_('Reading the conversation…'),
    N_('Ready'),
    N_('Recent'),
    N_('Refresh'),
    N_('Reload'),
    N_('Reload this page to use it. What you have open was drawn by the old version.'),
    N_('Remove '),
    N_('Reports'),
    N_('Restarting Hermit CRM...'),
    N_('Results'),
    N_('Save'),
    N_('Saved'),
    N_('Saved ✓'),
    N_('Search'),
    N_('Search and commands'),
    N_('Search and commands, from anywhere'),
    N_('Search did not answer. Press Enter for the full results page.'),
    N_('Search, or type what you want to do'),
    N_('Settings'),
    N_('Show the page as it is now; what you typed here is not kept'),
    N_('Something went wrong.'),
    N_('Starting...'),
    N_('Tasks'),
    N_('The bookmarklet: save the page you are on as a company, or a LinkedIn profile as a contact.'),
    N_('The file could not be attached.'),
    N_('The files could not be kept.'),
    N_('The upgrade did not finish'),
    N_('This can take a minute. Keep this page open.'),
    N_('This conversation is too big for Hermit to take in at once.'),
    N_('This list of keys'),
    N_('This page changed underneath you.'),
    N_("This walkthrough, until every step is ticked or you turn it off. Then: what needs doing this week, the replies you owe, and last month's numbers."),
    N_('Type a request first.'),
    N_('Type to search. '),
    N_('Upgraded to v'),
    N_('Upgrading Hermit CRM'),
    N_('Waiting to start'),
    N_('What you sent, and whether it was answered.'),
    N_('What your edits and the answers to your messages teach the outreach bot, as lessons you accept one by one.'),
    N_('Working'),
    N_('Working...'),
    N_("Your tasks on their due date, this week's meetings and the accounts going quiet."),
    N_('copied'),
    N_('copy failed'),
    N_('remove'),
    N_('the full page'),
    N_('whole CRM'),
    N_('”'),
    N_('↑ ↓ choose · Enter opens · '),
)


def js_catalog() -> dict[str, str]:
    """The strings static/*.js looks up through `t()`, in the current language."""
    return {text: gettext(text) for text in JS_STRINGS if text}
