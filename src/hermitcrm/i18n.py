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
from contextvars import ContextVar, Token
from pathlib import Path

DEFAULT = "en"

HERE = Path(__file__).resolve().parent
LOCALES = HERE / "locales"
DOMAIN = "messages"

# A language's name in that language, for the settings picker. A catalog for a
# code that is not listed here shows its code instead of a name.
NAMES = {
    "de": "Deutsch",
    "en": "English",
    "es": "Español",
    "fr": "Français",
    "nl": "Nederlands",
}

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
    rows = [("auto", "Automatic (your browser)")]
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


# ------------------------------------------------------------- gettext lookups


def gettext(message: str) -> str:
    """Translate one msgid in the current language."""
    return _catalog(str(LOCALES), current()).gettext(message)


def ngettext(singular: str, plural: str, count: int) -> str:
    """Translate a singular/plural pair in the current language."""
    return _catalog(str(LOCALES), current()).ngettext(singular, plural, count)


def install_jinja(env) -> None:
    """Give a Jinja2 environment `{% trans %}` and `_()` for the current language.

    The callables read the context variable per call, so a compiled template is
    reused across requests and across languages (templatecache.py).
    """
    env.add_extension("jinja2.ext.i18n")
    env.install_gettext_callables(gettext, ngettext, newstyle=True)
