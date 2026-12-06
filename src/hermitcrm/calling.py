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

"""Click to call: phone numbers read out of a phone field, and the links that
hand one to your own phone.

Hermit never places a call. It gives the number to a phone: a tel: link (on a
Mac, FaceTime calling through the iPhone; on a phone, the dialler), a QR code of
that link to scan, or a link another calling app opens. The call leaves from
your own phone, so the person you call sees your own number; nothing has to be
registered with anyone or verified. Nothing here touches the store or the
network.

A dialled value holds only "+" and digits: nothing else from a phone field
ever reaches a link.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

DEVICES = ("device", "qr", "link")
DEVICE_LABELS = {"device": "This device", "qr": "My phone (QR code)", "link": "Another app"}

# Pieces of a phone field: one number each.
_SPLIT = re.compile(r"[\n\r,;|]")
# A number as written starts with +, ( or a digit and in between holds only
# digits, spaces and ( ) . - /. _RUN takes a whole run of those characters in
# one go, with nothing after the star that could fail, so every character is
# read once and a junk field costs linear time; the run is then cut back to its
# last digit in plain Python. Digits are ASCII only: a dialled value holds
# nothing but "+" and 0-9 (\d would also take the digits of other scripts).
_RUN = re.compile(r"(?:\([ \t]*\+|[+(0-9])[0-9 \t().\-/]*")
_TRUNK = re.compile(r"\([ \t]*0[ \t]*\)")
_DIGITS = "0123456789"
# A real number with its separators is far shorter; a longer run is junk, and
# skipping it keeps the bracket work below bounded.
MAX_RUN = 64
_SCHEME = re.compile(r"^([a-z][a-z0-9+.\-]*):")
_REFUSED_SCHEMES = {"javascript", "data", "vbscript", "file", "blob", "about"}
_BAD_LINK_CHARS = re.compile(r"[\s\x00-\x1f\x7f\"'<>`]")
MIN_DIGITS, MAX_DIGITS = 5, 15


@dataclass(frozen=True)
class Number:
    """One phone number: as written (`raw`, what the page shows), as dialled
    (`dial`: "+" and digits, or digits only when no country code was written)
    and its label ("mobile"), if it has one."""

    raw: str
    dial: str
    label: str = ""

    @property
    def international(self) -> bool:
        return self.dial.startswith("+")

    @property
    def digits(self) -> str:
        return self.dial.lstrip("+")


def _squash(text: str) -> str:
    return " ".join(text.split())


def _dial(run: str) -> str:
    """The run as "+" and digits: a (0) after a country code dropped, a leading
    00 read as +. A number without one stays digits only: never guessed."""
    head = run.lstrip("( \t")  # "(+44) 20 ..." has its country code in brackets
    if head.startswith(("+", "00")):
        run = _TRUNK.sub("", run)
    digits = "".join(ch for ch in run if ch in _DIGITS)
    if head.startswith("+"):
        return "+" + digits
    if digits.startswith("00"):
        return "+" + digits[2:]
    return digits


def _label(before: str, after: str) -> str:
    before = _squash(before)
    if before.endswith(":"):
        before = before[:-1].rstrip()
    after = _squash(after)
    if after.startswith("(") and after.endswith(")"):
        after = after[1:-1].strip()
    return after or before


def _to_last_digit(run: str) -> str:
    """The run cut back to its last digit ("" when it has none)."""
    end = len(run)
    while end and run[end - 1] not in _DIGITS:
        end -= 1
    return run[:end]


def _balanced(run: str) -> str:
    """The run cut back to where its brackets close: in "+49 30 23125 222 (2nd
    line)" the "(2" opens a label, not part of the number. Only ever given a
    run of at most MAX_RUN characters."""
    while run.count("(") > run.count(")"):
        run = _to_last_digit(run[:run.rfind("(")])
    return run


def _read_piece(piece: str) -> Number | None:
    # The first run that holds a whole number. (Taking the first *usable* run
    # rather than the very first lets "line 2: +44 ..." still be read.)
    for match in _RUN.finditer(piece):
        run = _to_last_digit(match.group())
        if not run or len(run) > MAX_RUN:
            continue
        run = _balanced(run)
        dial = _dial(run)
        if MIN_DIGITS <= len(dial.lstrip("+")) <= MAX_DIGITS:
            end = match.start() + len(run)
            return Number(raw=_squash(run), dial=dial,
                          label=_label(piece[:match.start()], piece[end:]))
    return None


def parse_numbers(text) -> list[Number]:
    """Every number in a phone field, in order, each once. Separators between
    numbers: a new line, comma, semicolon or |. A label goes before the number
    with a colon ("mobile: ...") or after it, in brackets or not."""
    if not isinstance(text, str):
        return []
    found: list[Number] = []
    seen: set[str] = set()
    for piece in _SPLIT.split(text):
        number = _read_piece(piece)
        if number and number.dial not in seen:
            seen.add(number.dial)
            found.append(number)
    return found


def tel_href(number: Number) -> str:
    return "tel:" + number.dial


def whatsapp_number(phone) -> Number | None:
    """The first number of a phone field written with its country code: WhatsApp
    needs one, and Hermit never guesses it."""
    return next((n for n in parse_numbers(phone) if n.international), None)


def whatsapp_link(number: Number, text: str) -> str:
    """`https://wa.me/<digits>?text=<text>`: digits only, the text URL-encoded
    (every character but letters, digits and -._~), its trailing line breaks
    left out. Hermit opens the chat; the person presses send."""
    from urllib.parse import quote
    return f"https://wa.me/{number.digits}?text={quote(text.rstrip(chr(10) + chr(13)), safe='')}"


def link_problem(template) -> str:
    """"" when `template` is a usable link for another calling app, else why not."""
    template = template if isinstance(template, str) else ""
    if "{number}" not in template and "{digits}" not in template:
        return "Put {number} or {digits} where the phone number goes."
    scheme = _SCHEME.match(template)
    if not scheme:
        return "Start the link with what the app expects, like sip: or https://."
    if scheme.group(1) in _REFUSED_SCHEMES:
        return "That kind of link is not allowed."
    if _BAD_LINK_CHARS.search(template):
        return "The link may not contain spaces, quotes or angle brackets."
    return ""


def link_href(template, number: Number) -> str:
    if link_problem(template):
        return ""
    return template.replace("{number}", number.dial).replace("{digits}", number.digits)


def _stored(number: Number) -> str:
    if not number.label:
        return number.raw
    # A label that starts with a digit or bracket would be read back as part of
    # the number: keep it in brackets then.
    if re.match(r"[0-9(+]", number.label):
        return f"{number.raw} ({number.label})"
    return f"{number.raw} {number.label}"


def plan_own_numbers(raw) -> tuple[list[str], str]:
    """Your own numbers from a text field (one per line) or a list: the values
    to store, and "" or the first problem (then no values)."""
    if isinstance(raw, (list, tuple)):
        raw = "\n".join(str(item) for item in raw)
    values: list[str] = []
    seen: set[str] = set()
    for line in str(raw or "").splitlines():
        line = line.strip()
        if not line:
            continue
        found = parse_numbers(line)
        if len(found) != 1:
            return [], f'"{line}" is not a phone number.'
        number = found[0]
        if not number.international:
            return [], f"Write {number.raw} with its country code, like +49 30 23125 111."
        if number.dial in seen:
            return [], f"{number.raw} is there twice."
        seen.add(number.dial)
        values.append(_stored(number))
    return values, ""


def own_numbers(config: dict) -> list[Number]:
    """The registered numbers, as far as they can be read: junk is skipped."""
    entries = config.get("my_numbers")
    if not isinstance(entries, list):
        return []
    own: list[Number] = []
    for entry in entries:
        found = parse_numbers(entry)
        if found and found[0].international and all(n.dial != found[0].dial for n in own):
            own.append(found[0])
    return own


def current_from(config: dict) -> Number | None:
    """The number you call from now: the chosen one, else the first."""
    own = own_numbers(config)
    chosen = config.get("call_from")
    for number in own:
        if number.dial == chosen:
            return number
    return own[0] if own else None


def device(config: dict) -> str:
    """How the menu dials, falling back to a tel: link for anything unusable."""
    choice = config.get("call_device")
    if choice == "qr":
        return "qr"
    if choice == "link" and not link_problem(config.get("call_link")):
        return "link"
    return "device"


def subject(to: Number, own: list[Number], current: Number | None) -> str:
    """The subject of the call you log; it names your line when you have several."""
    text = f"Called {to.raw}"
    if len(own) > 1 and current is not None:
        text += f" from {current.label or current.raw}"
    return text


def links(phone, config: dict, contact_url: str) -> list[dict]:
    """One call link per number of a phone field, for a table row. It dials the
    way the Call menu does (`dials` is True). A row cannot hold a QR code, so
    for the QR device the link opens the contact's page with the Call menu
    open instead (`dials` is False)."""
    how = device(config)
    template = config.get("call_link")
    found = []
    for number in parse_numbers(phone):
        if how == "qr":
            href, dials = f"{contact_url}?call=1", False
        elif how == "link":
            href, dials = link_href(template, number), True
        else:
            href, dials = tel_href(number), True
        found.append({"number": number, "href": href, "dials": dials})
    return found


def menu(contact_phone, company_phone, config: dict,
         qr: Callable[[str], str] | None = None) -> dict:
    """Everything the Call menu shows. `qr` draws a code for a tel: link and may
    raise vcard.CardError; without it a QR device dials as a tel: link."""
    from .vcard import CardError

    own = own_numbers(config)
    current = current_from(config)
    how = device(config)
    template = config.get("call_link")

    def row(number: Number) -> dict:
        found = {"number": number, "href": tel_href(number), "qr": "", "problem": "",
                 "subject": subject(number, own, current)}
        if how == "link":
            found["href"] = link_href(template, number)
        elif how == "qr" and qr is not None:
            try:
                found["qr"] = qr(tel_href(number))
                found["href"] = ""
            except CardError as error:
                found["problem"] = str(error)
        return found

    contact = [row(n) for n in parse_numbers(contact_phone)]
    company = [row(n) for n in parse_numbers(company_phone)]
    devices = [("device", DEVICE_LABELS["device"]), ("qr", DEVICE_LABELS["qr"])]
    if not link_problem(template):
        devices.append(("link", DEVICE_LABELS["link"]))
    return {"contact": contact, "company": company, "own": own, "current": current,
            "device": how, "devices": devices, "has_numbers": bool(contact or company)}
