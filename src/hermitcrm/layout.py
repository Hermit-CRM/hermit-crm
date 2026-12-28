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

"""layout.toml: the order and visibility of page sections, hidden fields, and
the columns of the Companies and Contacts lists.

The file is optional, and so is every table and key in it. Absent, the pages
are what they always were. It is data, not a template: it names sections and
fields that ship with Hermit CRM, so an upgrade cannot break it, and a section
a later version adds is never hidden by a file written before it existed
(sections you do not list keep their default order, after the ones you do).

Hiding a field is a display matter only. The value stays in the file, and a
form that does not show a field does not send it, so saving it keeps the value
(`web.py` drops the keys a form did not carry).

The app reads the file on every request through an mtime cache, so an edit
shows on the next page load. A broken file never breaks a page: a syntax error
means the default layout, and a wrong name or value is skipped while the rest
applies. `validate` says what was wrong, for `hermitcrm check`.
"""

from __future__ import annotations

import difflib
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from .i18n import gettext as _, ngettext

FILENAME = "layout.toml"

# Each page's sections, in their default order. The name is the section's
# anchor on the page too, except `enrich` (the Enrich and Fetch from URL
# buttons). On the two record pages the
# default order runs down the left column, then the middle, then the right.
SECTIONS = {
    "company": ("details", "enrich", "stage-history", "merge",
                "quick-add", "tasks", "timeline",
                "contacts", "deal", "files"),
    "contact": ("details", "merge", "delete",
                "quick-add", "tasks", "timeline",
                "company", "deal", "people", "files"),
    "home": ("next", "to-file", "going"),
}

# The columns of the company and contact pages, left to right, and the column
# each of their sections lives in. A section stays in its column: `sections`
# in layout.toml orders the sections inside each column, and cannot move one
# to another column. Home has no columns.
SIDES = ("left", "middle", "right")
SIDE = {
    "company": {"details": "left", "enrich": "left", "stage-history": "left", "merge": "left",
                "quick-add": "middle", "tasks": "middle",
                "timeline": "middle",
                "contacts": "right", "deal": "right", "files": "right"},
    "contact": {"details": "left", "merge": "left", "delete": "left",
                "quick-add": "middle", "tasks": "middle", "timeline": "middle",
                "company": "right", "deal": "right", "people": "right", "files": "right"},
}

# Section names an older layout.toml may still list: read and ignored, with no
# problem reported. The Message drafts box is gone (Outreach replaced it),
# Home's What needs doing, Replies you owe and Keep in touch are one Today list
# now (`next`, today.py), and the company page's next step line is gone (its
# first open task heads Upcoming).
RETIRED_SECTIONS = ("drafts", "doing", "owed", "keep-in-touch", "next-step")

# Field names an older layout.toml may still list: read and ignored, with no
# problem reported. A company's `notes` box is gone (company text is dated
# notes now), so hiding it hides nothing.
RETIRED_FIELDS = {"company": ("notes",)}

# Built-in fields a record page may hide (its header line, its form and the
# list columns). The page header keeps what it is made of: a company's name
# and stage, a contact's name.
FIELDS = {
    "company": ("website", "linkedin", "country", "source", "lost_reason",
                "requalify_on", "value_eur_month", "product_oneliner", "next_step",
                "next_step_due", "next_step_status", "next_step_type", "tags"),
    "contact": ("title", "role", "language", "email", "phone", "linkedin"),
}
HEADER_FIELDS = {"company": ("name", "stage"), "contact": ("first_name", "last_name")}

# The built-in columns of the two list pages, in their default order (custom
# fields with `show_in` that list sit after `source` and at the end). Any
# custom field of the list's record type can be a column too.
COLUMNS = {
    "companies": ("name", "country", "stage", "source", "tags", "last_touch",
                  "next_step", "next_type", "next_step_due", "links"),
    "contacts": ("name", "company_name", "title", "email", "phone", "linkedin",
                 "last_touch", "interaction_count"),
}
LIST_SCOPE = {"companies": "company", "contacts": "contact"}
COLUMN_OF_FIELD = {"next_step_type": "next_type"}  # a field whose column is named otherwise

KEYS = {
    "company": ("sections", "hide_sections", "hide_fields"),
    "contact": ("sections", "hide_sections", "hide_fields"),
    "home": ("sections", "hide_sections"),
    "companies": ("columns",),
    "contacts": ("columns",),
}


def _page_name(page: str) -> str:
    """A page's name as the hub prints it ("company page", "Home")."""
    return {"company": _("company page"), "contact": _("contact page"),
            "home": _("Home"), "companies": _("Companies list"),
            "contacts": _("Contacts list")}[page]


_PAGES = ("company", "contact", "home", "companies", "contacts")


class _PageNames(Mapping):
    """PAGE_NAMES that reads in the page's language when it is printed."""

    def __getitem__(self, page: str) -> str:
        if page not in _PAGES:
            raise KeyError(page)
        return _page_name(page)

    def __iter__(self):
        return iter(_PAGES)

    def __len__(self) -> int:
        return len(_PAGES)


PAGE_NAMES = _PageNames()


@dataclass(frozen=True)
class Layout:
    """A read layout.toml, with everything invalid already left out."""

    order: dict = field(default_factory=dict)            # page -> listed sections
    hidden_sections: dict = field(default_factory=dict)  # page -> frozenset
    hidden_fields: dict = field(default_factory=dict)    # company|contact -> frozenset
    columns: dict = field(default_factory=dict)          # companies|contacts -> tuple

    def sections(self, page: str) -> list[str]:
        """The page's visible sections in order: the listed ones first, then
        the rest in their default order."""
        listed = list(self.order.get(page, ()))
        rest = [s for s in SECTIONS.get(page, ()) if s not in listed]
        hidden = self.hidden_sections.get(page, frozenset())
        return [s for s in listed + rest if s not in hidden]

    def side(self, page: str, side: str) -> list[str]:
        """The visible sections of one column of a record page, in order."""
        sides = SIDE.get(page, {})
        return [s for s in self.sections(page) if sides.get(s) == side]

    def hidden(self, page: str, errors=None) -> frozenset:
        """The field keys hidden on a record page. A field the form has an
        error for shows anyway, or nobody could correct it."""
        keys = self.hidden_fields.get(page, frozenset())
        if errors:
            keys = frozenset(k for k in keys
                             if k not in errors and f"custom_{k}" not in errors)
        return keys

    def field_hidden(self, page: str, key: str) -> bool:
        return key in self.hidden_fields.get(page, frozenset())

    def hidden_columns(self, view: str) -> set[str]:
        """Column keys of a list that its record page's hide_fields hide."""
        return {COLUMN_OF_FIELD.get(k, k) for k in self.hidden(LIST_SCOPE[view])}


DEFAULT = Layout()


# ------------------------------------------------------------------- reading


def _hint(name: str, choices) -> str:
    close = difflib.get_close_matches(name, list(choices), n=1)
    if close:
        return f" (did you mean {close[0]}?)"
    return "; known: " + ", ".join(choices) if choices else ""


def _names(value) -> list[str] | None:
    """A TOML list of strings, stripped; None for anything else."""
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        return None
    return [v.strip() for v in value]


def parse(data: dict, defs: list | None = None) -> tuple[Layout, list[str]]:
    """(the layout, problems) from a loaded layout.toml.

    `defs` are the folder's custom fields. Without them (the app, which must
    not tie this cache to fields.toml) a name that is not built in is kept as
    a possible custom field, and simply matches nothing if it is not one.
    """
    problems: list[str] = []

    def problem(where: str, what: str) -> None:
        problems.append(f"{FILENAME}: {where}: {what}")

    custom = None
    if defs is not None:
        custom = {scope: [d.key for d in defs if d.applies_to == scope]
                  for scope in ("company", "contact")}
    order, hidden_sections, hidden_fields, columns = {}, {}, {}, {}

    for table, body in data.items():
        if table not in KEYS:
            problem(f"[{table}]", "unknown table" + _hint(table, list(KEYS)))
            continue
        if not isinstance(body, dict):
            problem(table, f"must be a table: put [{table}] on a line of its own")
            continue
        for key, value in body.items():
            where = f"[{table}] {key}"
            if key not in KEYS[table]:
                problem(f"[{table}]", f"unknown key {key}" + _hint(key, KEYS[table]))
                continue
            names = _names(value)
            if names is None:
                problem(where, 'must be a list of names in quotes, like ["a", "b"]')
                continue
            if key in ("sections", "hide_sections"):
                known, what = list(SECTIONS[table]), "section"
            elif key == "hide_fields":
                known, what = list(FIELDS[table]) + (custom or {}).get(table, []), "field"
            else:
                scope = LIST_SCOPE[table]
                known, what = list(COLUMNS[table]) + (custom or {}).get(scope, []), "column"
                if not names:
                    problem(where, "the list is empty; leave the key out for the default columns")
                    continue
            kept: list[str] = []
            for name in names:
                if name in kept:
                    problem(where, f"{name} is listed twice")
                elif key == "hide_fields" and name in HEADER_FIELDS[table]:
                    problem(where, f"{name} is part of the page header and cannot be hidden")
                elif what == "section" and name in RETIRED_SECTIONS:
                    continue
                elif what == "field" and name in RETIRED_FIELDS.get(table, ()):
                    continue
                elif name in known:
                    kept.append(name)
                elif custom is None and what != "section" and name:
                    kept.append(name)   # perhaps a custom field; see the docstring
                else:
                    label = name or '""'
                    problem(where, f"unknown {what} {label}" + _hint(name, known))
            if key == "sections":
                order[table] = tuple(kept)
            elif key == "hide_sections":
                hidden_sections[table] = frozenset(kept)
            elif key == "hide_fields":
                hidden_fields[table] = frozenset(kept)
            elif kept:
                columns[table] = tuple(kept)

    for page, listed in order.items():
        for name in listed:
            if name in hidden_sections.get(page, ()):
                problem(f"[{page}]", f"section {name} is in both sections and "
                                     "hide_sections; it stays hidden")
    for view, names in columns.items():
        scope = LIST_SCOPE[view]
        gone = {COLUMN_OF_FIELD.get(k, k) for k in hidden_fields.get(scope, ())}
        for name in names:
            if name in gone:
                problem(f"[{view}] columns", f"{name} is hidden by hide_fields in "
                                             f"[{scope}], so it never shows")
    return Layout(order, hidden_sections, hidden_fields, columns), problems


def _syntax_problem(exc: tomllib.TOMLDecodeError) -> str:
    message = str(exc)
    found = re.search(r"\s*\(at line (\d+), column (\d+)\)", message)
    if found:
        return (f"{FILENAME}: line {found.group(1)}: "
                f"{message[:found.start()]} (column {found.group(2)})")
    found = re.search(r"\s*\(at end of document\)", message)
    if found:
        return f"{FILENAME}: end of file: {message[:found.start()]}"
    return f"{FILENAME}: syntax: {message}"


def read(path: Path, defs: list | None = None) -> tuple[Layout, list[str]]:
    """(the layout, problems) from one file; the default layout when it cannot
    be read at all."""
    try:
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
    except tomllib.TOMLDecodeError as exc:
        return DEFAULT, [_syntax_problem(exc)]
    except (OSError, UnicodeDecodeError) as exc:
        return DEFAULT, [f"{FILENAME}: file: cannot be read ({exc})"]
    return parse(data, defs)


_cache: dict[Path, tuple[tuple, Layout]] = {}


def load(root: Path | str) -> Layout:
    """The folder's layout, re-read only when the file changed."""
    path = Path(root) / FILENAME
    try:
        st = path.stat()
    except OSError:
        return DEFAULT
    stamp = (st.st_mtime_ns, st.st_size, st.st_ino)
    hit = _cache.get(path)
    if hit is not None and hit[0] == stamp:
        return hit[1]
    layout = read(path)[0]
    _cache[path] = (stamp, layout)
    return layout


def pick_columns(layout: Layout, view: str, default: list, extra: list = ()) -> list:
    """The columns a list page shows, in order.

    `default` are the list's columns as they are without a layout; `extra` the
    custom fields of its record type that are not among them. `columns` in
    layout.toml, when set, decides which and in what order (it wins over a
    field's `show_in`); hide_fields of the record page then takes its fields out.
    """
    chosen = list(default)
    names = layout.columns.get(view)
    if names:
        pool = {c.key: c for c in [*default, *extra]}
        chosen = [pool[n] for n in names if n in pool] or chosen
    hidden = layout.hidden_columns(view)
    shown = [c for c in chosen if c.key not in hidden]
    return shown or [c for c in default if c.key not in hidden]


# ----------------------------------------------------- check and the hub


def validate(root: Path | str) -> list[str]:
    """Problems in the folder's layout.toml, one line each; none when absent."""
    path = Path(root) / FILENAME
    if not path.exists():
        return []
    from . import fields
    try:
        defs = fields.load(root)
    except (fields.FieldError, tomllib.TOMLDecodeError, OSError):
        defs = None  # custom field names cannot be judged; fields.toml is the problem
    return read(path, defs)[1]


def _reorder_bit(layout: Layout, page: str, shown: list, default: list) -> str:
    """"timeline first" when one column (or, on Home, the page) starts with
    another section than it does by default; else "sections reordered"."""
    if page not in SIDE:
        return (_("%(section)s first") % {"section": shown[0]}
                if shown and shown[0] != default[0] else _("sections reordered"))
    for side in SIDES:
        mine = layout.side(page, side)
        theirs = [s for s in default if SIDE[page].get(s) == side]
        if mine and theirs and mine[0] != theirs[0]:
            return _("%(section)s first") % {"section": mine[0]}
    return _("sections reordered")


def _hidden_bits(names, kind: str) -> str:
    """One name, or a count with its word: "timeline hidden", "2 fields hidden"."""
    names = sorted(names)
    if len(names) == 1:
        return _("%(name)s hidden") % {"name": names[0]}
    if kind == "section":
        return ngettext("%(count)s section hidden", "%(count)s sections hidden",
                        len(names)) % {"count": len(names)}
    return ngettext("%(count)s field hidden", "%(count)s fields hidden",
                    len(names)) % {"count": len(names)}


def describe(layout: Layout) -> str:
    """One line on what the layout changes, e.g. "company page: timeline first,
    merge hidden, 2 fields hidden"."""
    parts = []
    for page in ("company", "contact", "home"):
        bits = []
        hidden = layout.hidden_sections.get(page, frozenset())
        shown = layout.sections(page)
        default = [s for s in SECTIONS[page] if s not in hidden]
        if shown != default:
            bits.append(_reorder_bit(layout, page, shown, default))
        if hidden:
            bits.append(_hidden_bits(hidden, "section"))
        if layout.hidden_fields.get(page):
            bits.append(_hidden_bits(layout.hidden_fields[page], "field"))
        if bits:
            parts.append(_("%(page)s: %(what)s") % {"page": PAGE_NAMES[page],
                                                    "what": ", ".join(bits)})
    for view in ("companies", "contacts"):
        if layout.columns.get(view):
            chosen = ngettext("%(count)s column chosen", "%(count)s columns chosen",
                              len(layout.columns[view])) % {"count": len(layout.columns[view])}
            parts.append(_("%(page)s: %(what)s") % {"page": PAGE_NAMES[view],
                                                    "what": chosen})
    return "; ".join(parts)


def built_items(root: Path | str) -> list[dict]:
    """The hub's entry for layout.toml: one item while the file exists."""
    if not (Path(root) / FILENAME).exists():
        return []
    return [{
        "kind": "layout",
        "title": _("Page layout"),
        "url": "",
        "detail": describe(load(root)) or _("layout.toml changes nothing yet"),
        "adjust": _("Change my page layout (layout.toml): on the [company] page, show "
                    "[the timeline] first and hide [the Merge section]."),
    }]
