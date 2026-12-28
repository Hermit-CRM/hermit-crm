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

"""Help: short Markdown pages, read by people (``/help``, ``hermitcrm help``) and by
AI agents (``hermitcrm help <topic>`` from the data folder's CLAUDE.md). The
website's /docs/ and llms-full.txt are built from these same pages (from the
release tarball, by website/build.py), so they are the one source for all three.

The pages live next to this file as ``<topic>.md`` and ship as package data.
``render`` is a small converter (headings, paragraphs, lists, fenced code,
tables, inline code, bold, links) with no dependency; everything is HTML
escaped. ``topic_for`` maps a request path to the topic its Help link opens.
"""

from __future__ import annotations

import html
import re
from pathlib import Path


HERE = Path(__file__).resolve().parent

# Fixed order: the index first, then the nav order, then the reference pages.
TOPICS = [
    "index", "pipeline", "calendar", "tasks", "companies", "contacts", "interactions",
    "quick-capture", "messages", "playbook", "outreach", "sending", "sequences", "learning", "reports", "adjust", "settings", "import", "extension", "enrich", "ask",
    "merge", "search", "cli", "backups", "data-format", "ai-agents", "feedback", "disclaimer", "changelog",
    # Make it yours: one recipe per kind of change, read by the user's own agent
    # after `adjust` (the rules).
    "adjust-fields", "adjust-look", "adjust-messages", "adjust-connect", "adjust-feature",
    "adjust-dashboards", "adjust-bulk", "adjust-layout", "adjust-routines", "adjust-stages",
]


def topics() -> list[str]:
    return list(TOPICS)


def path_for(topic: str) -> Path | None:
    """The file of a topic; None for a name that is not one of TOPICS. The file
    name is taken from TOPICS, never from the request."""
    known = next((t for t in TOPICS if t == topic), None)
    return HERE / f"{known}.md" if known else None


def _locale_module():
    """hermitcrm.i18n, or None when this file is read on its own (website build
    loads the help package without the app around it)."""
    try:
        from .. import i18n
    except ImportError:
        return None
    return i18n


def translated_path(topic: str) -> Path | None:
    """The file for a topic in the page's language, when there is one.

    A translated page lives beside the catalogs: `locales/<language>/help/
    <topic>.md`. English is the source, so it never has a copy here.
    """
    known = next((t for t in TOPICS if t == topic), None)
    i18n = _locale_module()
    if known is None or i18n is None or i18n.current() == i18n.DEFAULT:
        return None
    path = i18n.LOCALES / i18n.current() / "help" / f"{known}.md"
    return path if path.is_file() else None


def read(topic: str) -> str | None:
    """The Markdown of a topic, or None when there is no such topic.

    In a translated language the page's translation wins; without one the
    English page is read, and `translated` says so (the page prints a note).
    """
    path = path_for(topic)
    if path is None:
        return None
    path = translated_path(topic) or path
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return None


def translated(topic: str) -> bool:
    """Whether this topic exists in the page's language (English always does)."""
    i18n = _locale_module()
    if i18n is None or i18n.current() == i18n.DEFAULT:
        return True
    return translated_path(topic) is not None


def title_of(text: str) -> str:
    for line in text.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return ""


def summary_of(text: str) -> str:
    """The one-line summary: the first paragraph after the title."""
    lines = text.splitlines()
    seen_title = False
    for line in lines:
        if line.startswith("# "):
            seen_title = True
            continue
        if seen_title and line.strip() and not line.startswith("#"):
            return line.strip()
    return ""


def titles() -> list[tuple[str, str]]:
    """(topic, title) for every topic that has a page."""
    out = []
    for topic in TOPICS:
        text = read(topic)
        if text is not None:
            out.append((topic, title_of(text) or topic))
    return out


# ------------------------------------------------------------- topic mapping


def topic_for(path: str) -> str:
    """The help topic for a request path (the nav's Help link)."""
    path = (path or "/").split("?", 1)[0].rstrip("/") or "/"
    parts = path.strip("/").split("/")
    if path == "/":
        return "index"
    if path in ("/pipeline", "/today"):
        return "pipeline"
    head = parts[0]
    if head == "help":
        return "index"
    if head == "yours" and len(parts) > 1 and parts[1] == "routines":
        return "adjust-routines"
    if head == "ask":
        return "ask"
    if head == "yours":
        return "adjust"
    if path == "/settings/playbook" or path.startswith("/settings/playbook/"):
        return "playbook"
    if head in ("settings", "setup", "inbox", "bcc"):
        return "settings"
    if head == "quick-capture":
        return "quick-capture"
    if head == "capture":  # the old path; the page is /extension now
        return "extension"
    if head == "d":  # a dashboard: how they are made
        return "adjust-dashboards"
    if head in ("calendar", "tasks", "messages", "reports", "import", "extension",
                "contacts", "outreach", "search", "sequences"):
        return head
    if head == "companies":
        tail = parts[-1]
        if tail == "merge":
            return "merge"
        if tail in ("enrich", "fetch") or (len(parts) > 1 and parts[-2] == "enrich"):
            return "enrich"
        if "interactions" in parts:
            return "interactions"
        if "contacts" in parts:
            return "contacts"
        return "companies"
    return "index"


# ------------------------------------------------------------ the converter

_FENCE = re.compile(r"^```")
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_ANCHOR_PIN = re.compile(r"\s*\{#([A-Za-z0-9_-]+)\}\s*$")
_UL = re.compile(r"^[-*]\s+(.*)$")
_OL = re.compile(r"^\d+\.\s+(.*)$")
_TABLE_SEP = re.compile(r"^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_CODE_SPAN = re.compile(r"`([^`]+)`")
_BOLD = re.compile(r"\*\*(.+?)\*\*")
_LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
# An autolink, <https://example.com/x>, as it reads once escaped. Only http(s):
# the address is the link text, without the angle brackets.
_AUTOLINK = re.compile(r"&lt;(https?://[^\s<>]+?)&gt;")


def _safe_href(url: str) -> str:
    """Only http(s), site-relative and fragment links become hrefs."""
    if url.startswith(("http://", "https://", "/", "#")):
        return url
    return ""


def inline(text: str) -> str:
    """Escape, then code spans, bold, links and <https://...> autolinks (code
    spans stay literal)."""
    out = []
    for i, part in enumerate(_CODE_SPAN.split(text)):
        if i % 2:  # inside backticks
            out.append(f"<code>{html.escape(part)}</code>")
            continue
        part = html.escape(part, quote=True)
        part = _BOLD.sub(r"<strong>\1</strong>", part)

        def link(m: re.Match) -> str:
            href = _safe_href(html.unescape(m.group(2)))
            if not href:
                return m.group(0)
            # Links out of the app open in a new tab, as they do elsewhere in
            # the app, so the page you were reading stays where it was.
            new_tab = ' target="_blank" rel="noopener"' if href.startswith(("http://", "https://")) else ""
            return f'<a href="{html.escape(href, quote=True)}"{new_tab}>{m.group(1)}</a>'

        def autolink(m: re.Match) -> str:
            href = html.escape(html.unescape(m.group(1)), quote=True)
            return f'<a href="{href}" target="_blank" rel="noopener">{m.group(1)}</a>'

        out.append(_AUTOLINK.sub(autolink, _LINK.sub(link, part)))
    return "".join(out)


def _table_row(line: str) -> list[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        line = line[:-1]
    return [cell.strip() for cell in line.split("|")]


def heading_anchor(title: str) -> str:
    """The id a help sub-heading gets: "AI: Enrich and Ask" -> "ai-enrich-and-ask"."""
    plain = re.sub(r"[`*\[\]]|\]\([^)]*\)", "", title)
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-") or "section"


def render(text: str) -> str:
    """Markdown to HTML. Unknown constructs render as paragraphs."""
    lines = text.splitlines()
    out: list[str] = []
    para: list[str] = []
    list_tag = ""
    items: list[str] = []
    anchors: set[str] = set()
    i = 0

    def flush_para() -> None:
        if para:
            out.append(f"<p>{inline(' '.join(s.strip() for s in para))}</p>")
            para.clear()

    def flush_list() -> None:
        nonlocal list_tag
        if list_tag:
            out.append(f"<{list_tag}>" + "".join(f"<li>{inline(it)}</li>" for it in items)
                       + f"</{list_tag}>")
            items.clear()
            list_tag = ""

    while i < len(lines):
        line = lines[i]
        if _FENCE.match(line):
            flush_para()
            flush_list()
            code: list[str] = []
            i += 1
            while i < len(lines) and not _FENCE.match(lines[i]):
                code.append(lines[i])
                i += 1
            out.append("<pre><code>" + html.escape("\n".join(code)) + "</code></pre>")
            i += 1
            continue
        if not line.strip():
            flush_para()
            flush_list()
            i += 1
            continue
        m = _HEADING.match(line)
        if m:
            flush_para()
            flush_list()
            level = len(m.group(1))
            title = m.group(2).strip()
            pin = _ANCHOR_PIN.search(title)
            if pin:   # "## Titel {#anchor}": the anchor a translation keeps
                title = title[:pin.start()]
            if level == 1:
                out.append(f"<h1>{inline(title)}</h1>")
            else:
                # Sub-headings get an id, so a page can link straight to its
                # topic: Settings' "How it works" goes to /help/settings#bcc-capture.
                anchor = pin.group(1) if pin else heading_anchor(title)
                while anchor in anchors:
                    anchor += "-"
                anchors.add(anchor)
                out.append(f'<h{level} id="{anchor}">{inline(title)}</h{level}>')
            i += 1
            continue
        if line.lstrip().startswith("|") and i + 1 < len(lines) and _TABLE_SEP.match(lines[i + 1]):
            flush_para()
            flush_list()
            head = _table_row(line)
            rows = []
            i += 2
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                rows.append(_table_row(lines[i]))
                i += 1
            out.append("<table><thead><tr>" + "".join(f"<th>{inline(c)}</th>" for c in head)
                       + "</tr></thead><tbody>"
                       + "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in row) + "</tr>"
                                 for row in rows)
                       + "</tbody></table>")
            continue
        m = _UL.match(line) or _OL.match(line)
        if m and not line.startswith(" "):
            flush_para()
            tag = "ul" if _UL.match(line) else "ol"
            if list_tag != tag:
                flush_list()
                list_tag = tag
            items.append(m.group(1))
            i += 1
            continue
        if list_tag and line.startswith("  "):
            items[-1] += " " + line.strip()  # continuation of the last item
            i += 1
            continue
        flush_list()
        para.append(line)
        i += 1
    flush_para()
    flush_list()
    return "\n".join(out)
