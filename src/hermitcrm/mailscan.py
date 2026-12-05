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


"""Reading the sending mailbox for replies, out-of-office mail and bounces
(sequences spec 6.9).

One detector, `is_auto_reply`, is shared by the scan and the send-time guard
(`send.mailbox_hold`). It says "auto-reply" only when it is sure: a message it
is unsure about counts as a person writing, so the guard holds and the scan
logs it as a reply. A subject that starts with a reply or forward prefix is
always a person (someone answering an out-of-office), whatever it says after.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from email.message import Message
from email.utils import getaddresses

RETURN_MAX_DAYS = 60          # a "return date" further ahead than this is not one
RETURN_TEXT_CHARS = 2000      # an out-of-office says when it is back near the top

# Re: AW: Antw: SV: R: RV: Fw: Fwd: WG: TR:, optionally numbered (Re[2]:).
REPLY_PREFIX = re.compile(r"^\s*(re|aw|antw|sv|r|rv|fw|fwd|wg|tr)\s*(\[\d+\])?\s*:", re.I)
_OOO_PHRASES = (
    "out of office", "out of the office", "automatic reply", "auto-reply", "autoreply",
    "abwesenheitsnotiz", "abwesend", "automatische antwort",
    "afwezigheidsbericht", "afwezig", "automatisch antwoord",
    "réponse automatique", "reponse automatique", "absence du bureau", "absent",
)
# The phrase starts the subject and is followed by ":" (with an optional space
# before it, as French puts one) or by the end: "Out of office tomorrow? Let's
# talk" is a person.
_OOO_SUBJECT = re.compile(
    r"^\s*(" + "|".join(re.escape(p) for p in _OOO_PHRASES) + r")\s*(:|$)", re.I)
_LEFT = re.compile(
    r"no longer (with|at|employed|working)|left the (company|firm|organi[sz]ation)|"
    r"nicht mehr (bei|für|im unternehmen)|niet meer (werkzaam|in dienst|"
    r"actief) bij|ne (fait|travaille) plus", re.I)


def _subject(headers: Message) -> str:
    return " ".join(str(headers.get("Subject") or "").split())


def _calendar_reply(headers: Message) -> bool:
    for part in headers.walk() if headers.is_multipart() else [headers]:
        if part.get_content_type() == "text/calendar":
            method = str(part.get_param("method", "") or "").upper()
            if method == "REPLY":
                return True
            try:
                body = part.get_content() if not part.is_multipart() else ""
            except Exception:
                body = ""
            if "METHOD:REPLY" in str(body).upper():
                return True
    return False


def is_auto_reply(headers: Message) -> bool:
    """Is this mail sent by a machine on a person's behalf (out of office,
    vacation notice)? Only when sure; see the module text for the order."""
    if _calendar_reply(headers):
        return False
    if headers.get("X-Autoreply") is not None or headers.get("X-Autorespond") is not None:
        return True
    if str(headers.get("Precedence") or "").strip().lower() == "auto_reply":
        return True
    subject = _subject(headers)
    if REPLY_PREFIX.match(subject):
        return False
    submitted = str(headers.get("Auto-Submitted") or "").strip().lower()
    if submitted.startswith("auto-replied"):
        return True
    return bool(_OOO_SUBJECT.match(subject))


def is_delivery_report(headers: Message) -> bool:
    if headers.get_content_type() == "multipart/report":
        return True
    senders = [a.lower() for _, a in getaddresses([str(headers.get("From") or "")])]
    return any(a.split("@")[0] in ("mailer-daemon", "postmaster") for a in senders)


_ID = re.compile(r"<[^<>\s]+>")


def referenced_ids(headers: Message) -> set[str]:
    """The Message-IDs this mail answers (In-Reply-To and References), each
    lower-cased with its angle brackets; folded header lines are fine."""
    found: set[str] = set()
    for name in ("In-Reply-To", "References"):
        for value in headers.get_all(name) or []:
            found |= {m.lower() for m in _ID.findall(str(value))}
    return found


def has_left(text: str) -> bool:
    """Does an auto-reply say the person has left the company?"""
    return bool(_LEFT.search(text[:RETURN_TEXT_CHARS]))


_MONTHS = {
    1: ("january", "jan", "januar", "januari", "janvier", "janv"),
    2: ("february", "feb", "februar", "februari", "février", "fevrier", "févr", "fevr"),
    3: ("march", "mar", "märz", "maerz", "marz", "maart", "mars"),
    4: ("april", "apr", "avril", "avr"),
    5: ("may", "mai", "mei"),
    6: ("june", "jun", "juni", "juin"),
    7: ("july", "jul", "juli", "juillet", "juil"),
    8: ("august", "aug", "augustus", "août", "aout"),
    9: ("september", "sep", "sept", "septembre"),
    10: ("october", "oct", "oktober", "okt", "octobre"),
    11: ("november", "nov", "novembre"),
    12: ("december", "dec", "dezember", "dez", "décembre", "decembre", "déc"),
}
_MONTH_OF = {name: n for n, names in _MONTHS.items() for name in names}
_MONTH = "(" + "|".join(sorted((re.escape(m) for m in _MONTH_OF), key=len, reverse=True)) + r")\.?"
_YEAR = r"(?:,?\s+(\d{4}))?"
_PATTERNS = (
    ("ymd", re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")),
    ("dmy", re.compile(r"\b(\d{1,2})[./](\d{1,2})[./](\d{4})\b")),
    ("dm", re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(?!\d)")),
    ("d_month", re.compile(r"\b(\d{1,2})\.?\s+" + _MONTH + _YEAR + r"(?![\w])", re.I)),
    ("month_d", re.compile(r"\b" + _MONTH + r"\s+(\d{1,2})(?:st|nd|rd|th)?\b" + _YEAR, re.I)),
)


def _make(year: int | None, month: int, day: int, today: date) -> date | None:
    try:
        found = date(year or today.year, month, day)
    except ValueError:
        return None
    if year is None and found < today:
        try:
            found = date(today.year + 1, month, day)
        except ValueError:
            return None
    return found


def return_date(text: str, today: date) -> date | None:
    """The latest date in the top of an out-of-office mail that lies after
    today and at most RETURN_MAX_DAYS ahead, else None."""
    head = text[:RETURN_TEXT_CHARS]
    found: list[date] = []
    taken: list[tuple[int, int]] = []
    for kind, pattern in _PATTERNS:
        for m in pattern.finditer(head):
            if any(a < m.end() and m.start() < b for a, b in taken):
                continue                  # part of a date an earlier pattern read
            g = m.groups()
            if kind == "ymd":
                d = _make(int(g[0]), int(g[1]), int(g[2]), today)
            elif kind == "dmy":
                d = _make(int(g[2]), int(g[1]), int(g[0]), today)
            elif kind == "dm":
                d = _make(None, int(g[1]), int(g[0]), today)
            elif kind == "d_month":
                d = _make(int(g[2]) if g[2] else None, _MONTH_OF[g[1].lower()], int(g[0]), today)
            else:
                d = _make(int(g[2]) if g[2] else None, _MONTH_OF[g[0].lower()], int(g[1]), today)
            if d is not None:
                taken.append((m.start(), m.end()))
                found.append(d)
    ahead = [d for d in found if today < d <= today + timedelta(days=RETURN_MAX_DAYS)]
    return max(ahead) if ahead else None
