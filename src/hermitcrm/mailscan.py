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
logs it as a reply. A subject that starts with a reply or forward prefix is a
person (someone answering an out-of-office), whatever it says after, unless the
mail itself says it is an automatic reply (`X-Autoreply`, `X-Autorespond`,
`Precedence: auto_reply`, `Auto-Submitted: auto-replied`).
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from email.message import Message
from email.utils import getaddresses
from pathlib import Path

from . import bcc, enrolments, outreach, send, suppress
from .store import Store, load_config

RETURN_MAX_DAYS = 60          # a "return date" further ahead than this is not one
RETURN_TEXT_CHARS = 2000      # an out-of-office says when it is back near the top

# Re: AW: Antw: SV: R: RV: Fw: Fwd: WG: TR:, optionally numbered (Re[2]:).
REPLY_PREFIX = re.compile(r"^\s*(re|aw|antw|sv|r|rv|fw|fwd|wg|tr)\s*(\[\d+\])?\s*:", re.I)
_OOO_PHRASES = (
    "out of office", "out of the office", "automatic reply", "auto-reply", "autoreply",
    "abwesenheitsnotiz", "abwesend", "automatische antwort",
    "afwezigheidsbericht", "afwezig", "automatisch antwoord",
    "réponse automatique", "reponse automatique", "absence du bureau", "absent",
    # What Exchange writes in other EU languages: it sends no Auto-Submitted:
    # auto-replied, only auto-generated, so the subject is all there is.
    "respuesta automática", "respuesta automatica", "risposta automatica",
    "automatiskt svar", "automatisk svar", "resposta automática", "resposta automatica",
    "odpowiedź automatyczna", "automaattinen vastaus", "automatická odpověď",
)
# The phrase starts the subject and is followed by ":" (with an optional space
# before it, as French puts one) or by the end: "Out of office tomorrow? Let's
# talk" is a person.
_OOO_SUBJECT = re.compile(
    r"^\s*(" + "|".join(re.escape(p) for p in _OOO_PHRASES) + r")\s*(:|$)", re.I)
# "Has left the company", narrowly: "no longer at the office this week" or "ne
# travaille plus le vendredi" is an out-of-office, not a departure.
_LEFT = re.compile(
    r"\bno longer (with|works? (for|at)|employed (by|at|with)|working (for|at))\b|"
    r"\bleft the (company|firm|organi[sz]ation)\b|"
    r"nicht mehr (bei|für) |nicht mehr im unternehmen|"
    r"niet meer (werkzaam|in dienst|actief) bij|"
    r"ne (fait plus partie|travaille plus (chez|pour|au sein))", re.I)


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
    # A person answering an out-of-office never carries this header, so a
    # "Re: ..." subject with it is still an auto-reply (design call 31).
    if str(headers.get("Auto-Submitted") or "").strip().lower().startswith("auto-replied"):
        return True
    subject = _subject(headers)
    if REPLY_PREFIX.match(subject):
        return False                # the prefix overrules the subject phrases only
    return bool(_OOO_SUBJECT.match(subject))


def is_report(headers: Message) -> bool:
    """A machine's report about a mail: a delivery report or a read receipt."""
    return headers.get_content_type() == "multipart/report"


def is_delivery_report(headers: Message) -> bool:
    """A bounce: a delivery-status report, or mail from mailer-daemon or
    postmaster. A read receipt (disposition-notification) is not one."""
    if (is_report(headers)
            and str(headers.get_param("report-type", "") or "").lower() == "delivery-status"):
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
    """Does an auto-reply say the person has left the company? It wins over a
    return date ("as of 31 December I am no longer with ...")."""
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


# ------------------------------------------------------------------ the scan

CURSOR_FILE = "hermitcrm-mailscan.json"   # in send.runtime_dir: never committed
REPLY_WINDOW_DAYS = 30        # a contact mailed this recently is watched for replies
FIRST_SCAN_DAYS = 14          # how far back a first scan (or a lost cursor) looks
MAX_HEADERS = 2000            # headers read per scan; the rest wait for the next one
MAX_FULL = 200                # whole mails fetched per scan
REFUSED_TRIES = 3             # scans a message the server will not give holds the cursor
_STAMP = "%Y-%m-%dT%H:%M"


def _cursor_path(root: Path | str) -> Path:
    return send.runtime_dir(root) / CURSOR_FILE


def load_cursors(root: Path | str) -> dict:
    """Every mailbox's cursor; a file that cannot be read counts as empty (the
    next scan then looks back FIRST_SCAN_DAYS, and what it finds twice changes
    nothing twice)."""
    try:
        data = json.loads(_cursor_path(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def cursor(root: Path | str, settings: send.SendSettings) -> dict:
    found = load_cursors(root).get(settings.smtp_user)
    return found if isinstance(found, dict) else {}


def _save_cursor(root: Path | str, user: str, **values) -> None:
    data = load_cursors(root)
    entry = data.get(user) if isinstance(data.get(user), dict) else {}
    data[user] = {**entry, **values}
    path = _cursor_path(root)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def mark_tried(root: Path | str, settings: send.SendSettings, now: datetime) -> None:
    """A scan was tried now (also one that cannot log in): the next waits
    `send_reply_scan_minutes`."""
    _save_cursor(root, settings.smtp_user, tried=now.strftime(_STAMP))


def bounce_stamp(root: Path | str, settings: send.SendSettings) -> str:
    """When a mailbox of a mailboxes list last had its delivery reports read
    (sendqueue.scan_bounces); "" for never. Without a list that time is in the send
    state file, as it always was."""
    return str(cursor(root, settings).get("bounces") or "")


def mark_bounce_scan(root: Path | str, settings: send.SendSettings, now: datetime) -> None:
    _save_cursor(root, settings.smtp_user, bounces=now.strftime(_STAMP))


def _stamp(value) -> datetime | None:
    try:
        return datetime.strptime(str(value), _STAMP)
    except ValueError:
        return None


def last_scan(known: dict) -> datetime | None:
    """When the scan last finished, from a mailbox's cursor."""
    return _stamp(known.get("scan")) if known.get("scan") else None


def last_try(known: dict) -> datetime | None:
    """When a scan was last started (also one that failed)."""
    return _stamp(known.get("tried")) if known.get("tried") else None


def interval(config: dict) -> int:
    """`send_reply_scan_minutes`; 0 or less means the scan is off."""
    return _minutes(config)


def _minutes(config: dict) -> int:
    """0 or less: the scan is switched off (design call 32)."""
    try:
        return int(config.get("send_reply_scan_minutes", 10))
    except (TypeError, ValueError):
        return 10


def _recently_sent(items: list, now: datetime) -> list:
    since = now - timedelta(days=REPLY_WINDOW_DAYS)
    return [i for i in items if i.state == "sent" and i.message_id
            and i.sent is not None and i.sent >= since]


def due(root: Path | str, settings: send.SendSettings, config: dict, now: datetime) -> bool:
    """Is a mailbox scan due? Cheapest check first: switched on
    (`send_reply_scan_minutes` above 0), set up to read the mailbox, not tried
    in the last `send_reply_scan_minutes`, and something to watch (an
    open enrolment, or a mail sent in the last REPLY_WINDOW_DAYS). Per mailbox:
    `settings` of one box of a mailboxes list (`mailboxes.settings_for`) ask about
    that box, with its own cursor (by its SMTP user) and its own last try."""
    minutes = _minutes(config)
    if minutes <= 0 or not (settings.imap_host and settings.smtp_user) or settings.missing:
        return False
    tried = _stamp(cursor(root, settings).get("tried"))
    if tried is not None and now - tried < timedelta(minutes=minutes):
        return False
    if enrolments.any_open(root):
        return True
    return bool(_recently_sent(outreach.items(root), now))


@dataclass
class _Found:
    """A message the scan fetches whole: a delivery report, or mail with an owner."""
    uid: int
    headers: Message
    bounce: bool = False
    company: str = ""
    contact: str = ""
    item: outreach.Item | None = None   # the item of ours it answers (case 3)
    raw: bytes | None = None


def _sender(headers: Message) -> str:
    found = getaddresses([str(headers.get("From") or "")])
    return send.normalise_email(found[0][1]) if found else ""


def _watched(store: Store, items: list, now: datetime) -> dict[str, tuple[str, str]]:
    """{address: (company, contact)} of the contacts with an open enrolment or
    a mail sent to them in the last REPLY_WINDOW_DAYS."""
    enrolled = sorted({(e.company, e.contact) for e in enrolments.every(store.root)
                       if e.is_open})
    mailed = sorted({(i.company, i.contact) for i in _recently_sent(items, now)})
    out = {}
    # An address two contacts share goes to the one in a sequence.
    for company_slug, contact_slug in enrolled + mailed:
        company = store.get(company_slug)
        person = company.contacts.get(contact_slug) if company is not None else None
        address = send.normalise_email(person.email) if person is not None else ""
        if address:
            out.setdefault(address, (company_slug, contact_slug))
    return out


def scan(store: Store, settings: send.SendSettings, state: send.SendState, now: datetime,
         imap_factory=None, password: str | None = None, *, box: send.Mailbox | None = None,
         config: dict | None = None) -> list[str]:
    """Read the new mail in the sending mailbox: log the replies from people in
    a sequence or mailed lately, pause a sequence on an out-of-office, suppress
    what bounced. Only mail that has an owner (or is a delivery report) is read
    whole; nothing else is fetched or kept. Returns the report lines. Raises
    send.SendError only when the mailbox cannot be opened or searched; a message
    that breaks is one line and the scan goes on."""
    config = config if config is not None else load_config(store.root)
    mark_tried(store.root, settings, now)
    if box is not None:
        found, lines, moved = _read(store, settings, now, box)
    else:
        pw = password or send.get_password(settings, store.root)
        with send.Mailbox(settings, pw, imap_factory) as opened:
            found, lines, moved = _read(store, settings, now, opened)
    lines += _write(store, state, now, found, config)
    _save_cursor(store.root, settings.smtp_user, scan=now.strftime(_STAMP), **moved)
    return lines


def _read(store: Store, settings: send.SendSettings, now: datetime,
          box: send.Mailbox) -> tuple[list[_Found], list[str], dict]:
    """Phase A, no lock held: which new messages matter, and their raw bytes.
    Returns them, the skip lines, and the cursor fields to save."""
    root = store.root
    known = cursor(root, settings)
    folder = box.scan_folder()
    validity, uids = box.new_uids(folder, known, (now - timedelta(days=FIRST_SCAN_DAYS)).date())
    same = known.get("folder") == folder and known.get("validity") == validity
    last = int(known.get("last_uid") or 0) if same else 0
    uids = uids[:MAX_HEADERS]
    heads = box.headers(folder, uids) if uids else {}
    items = outreach.items(root)
    ours = {i.message_id.strip().lower(): i for i in items if i.message_id}
    mine = my_addresses(settings)
    watched = _watched(store, items, now) if uids else {}
    own = own_domains(settings)
    found: list[_Found] = []
    lines: list[str] = []
    refused: list[int] = []
    for uid in uids:
        headers = heads.get(uid)
        if headers is None:
            # Deleted since the search, or the server will not give it: counted
            # as handled, so one such message never stops the scan.
            lines.append(f"mailbox: message {uid} skipped (the server did not give its header)")
        else:
            try:
                hit = _classify(uid, headers, ours, mine, own, watched)
            except Exception as exc:   # one bad message must not stop the scan
                lines.append(f"mailbox: message {uid} skipped ({type(exc).__name__})")
                hit = None
            if hit is not None:
                if len(found) >= MAX_FULL:
                    break          # this one and the rest wait for the next scan
                hit.raw = box.raw(folder, uid)
                if hit.raw is None:
                    refused.append(uid)
                    lines.append(f"mailbox: message {uid} skipped (the server did not give it)")
                else:
                    found.append(hit)
        last = max(last, uid)
    moved = {"folder": folder, "validity": validity, "last_uid": last}
    # The server gave no header at all, or refused every mail worth reading:
    # likelier a server problem than bad messages, so nothing moves and the next
    # scan tries again. After REFUSED_TRIES scans on the same message only that
    # message is passed over (the rest are read again), so it cannot hold the
    # scan for good. A message refused while others come through is skipped at
    # once.
    held = uids[0] if uids and not heads else (refused[0] if refused and not found else None)
    stuck = known.get("stuck") if isinstance(known.get("stuck"), dict) else {}
    if held is not None:
        tries = int(stuck.get("tries") or 0) + 1 if stuck.get("uid") == held else 1
        if tries < REFUSED_TRIES:
            _save_cursor(root, settings.smtp_user, stuck={"uid": held, "tries": tries})
            raise send.SendError(send.TEMPORARY,
                                 f"the server refused message {held} in {folder}")
        start = int(known.get("last_uid") or 0) if same else 0
        moved["last_uid"] = max(start, held)
        lines = [f"mailbox: message {held} skipped after {tries} refused tries"]
    if stuck:
        moved["stuck"] = {}
    return found, lines, moved


def my_addresses(settings: send.SendSettings) -> set[str]:
    return {send.normalise_email(a) for a in (*settings.my_addresses, settings.from_addr,
                                              settings.smtp_user) if a}


def own_domains(settings: send.SendSettings) -> set[str]:
    """The domains of your own addresses, free-mail domains left out: a colleague
    there answering a forward of a mail is not the contact replying."""
    return {a.rpartition("@")[2] for a in my_addresses(settings)} - bcc.FREEMAIL


def is_list_mail(headers: Message) -> bool:
    """A newsletter or mailing-list mail, not a person writing."""
    precedence = str(headers.get("Precedence") or "").strip().lower()
    # List-Unsubscribe alone is not enough: sales tools add it to one-to-one mail.
    return headers.get("List-Id") is not None or precedence in ("bulk", "list", "junk")


def _answered(headers: Message, ours: dict) -> outreach.Item | None:
    """The item of ours this mail answers: In-Reply-To first (the mail it
    answers), else the latest of ours in References."""
    replied = referenced_ids(_only(headers, "In-Reply-To"))
    item = next((ours[r] for r in sorted(replied) if r in ours), None)
    if item is not None:
        return item
    named = [ours[r] for r in referenced_ids(headers) if r in ours]
    return max(named, key=lambda i: (i.sent or datetime.min, i.id), default=None)


def _only(headers: Message, name: str) -> Message:
    part = Message()
    for value in headers.get_all(name) or []:
        part[name] = str(value)
    return part


def _classify(uid: int, headers: Message, ours: dict, mine: set, own: set,
              watched: dict) -> _Found | None:
    sender = _sender(headers)
    if sender in mine:
        return None                    # our own mail (a follow-up, a copy in All Mail)
    own_id = str(headers.get("Message-ID") or "").strip().lower()
    if own_id and own_id in ours:
        return None
    if is_delivery_report(headers):
        return _Found(uid, headers, bounce=True)
    if is_report(headers):
        return None                    # a read receipt: nobody wrote
    item = _answered(headers, ours)
    if item is not None:
        domain = sender.rpartition("@")[2]
        theirs = {a.rpartition("@")[2] for a, who in watched.items()
                  if who == (item.company, item.contact)}
        if domain in own and domain not in theirs:
            # A colleague answering a forward of our mail. Not when the person
            # mailed shares the domain (a test sequence to a colleague, a mail
            # provider missing from bcc.FREEMAIL).
            return None
        return _Found(uid, headers, company=item.company, contact=item.contact, item=item)
    if sender in watched and not is_list_mail(headers):
        company, contact = watched[sender]
        return _Found(uid, headers, company=company, contact=contact)
    return None


def _write(store: Store, state: send.SendState, now: datetime, found: list[_Found],
           config: dict) -> list[str]:
    """Phase B: every write in one commit."""
    from . import sendqueue, seqrun          # sendqueue's tick calls this module
    todo = [f for f in found if f.raw]
    if not todo:
        return []
    lines: list[str] = []
    counts = {"reply": 0, "ooo": 0, "bounce": 0}
    with store.batch("mailbox") as ctx:
        for f in todo:
            try:
                if f.bounce:
                    for bounce in suppress.parse_dsn(f.raw):
                        done = sendqueue.apply_bounce(store, bounce, now)
                        if done:
                            lines.append(done)
                            counts["bounce"] += 1
                    continue
                mail = bcc.parse_mail(f.raw, now, mode="off")
                if is_auto_reply(f.headers):
                    lines += _out_of_office(store, seqrun, f, mail, now, config, counts)
                    continue
                if f.item is None and mail.unverified:
                    # Only the From says who wrote it, and the server doubts it: a
                    # forged "reply" would stop a sequence and end up on the timeline.
                    lines.append(f"mailbox: message {f.uid} skipped (the sender's address "
                                 "could not be verified)")
                    continue
                line = _reply(store, f, mail)
                if line:
                    lines.append(line)
                    counts["reply"] += 1
            except Exception as exc:   # one bad message must not stop the scan
                lines.append(f"mailbox: message {f.uid} skipped ({type(exc).__name__})")
        ctx["message"] = _commit_message(counts)
    if counts["bounce"]:
        lines += sendqueue.bounce_check(store, state, now)
    return lines


def _commit_message(counts: dict) -> str:
    parts = []
    if counts["reply"]:
        parts.append(f"{counts['reply']} repl{'y' if counts['reply'] == 1 else 'ies'} read")
    if counts["ooo"]:
        parts.append(f"{counts['ooo']} out of office")
    if counts["bounce"]:
        parts.append(f"{counts['bounce']} bounced")
    return "mailbox: " + ", ".join(parts or ["read"])


def _out_of_office(store: Store, seqrun, f: _Found, mail, now: datetime, config: dict,
                   counts: dict) -> list[str]:
    """Pause the active enrolments this out-of-office answers; the mail itself
    is never logged."""
    if f.item is not None and f.item.enrolment:
        e = enrolments.get(store.root, f.item.enrolment)
        targets = [e] if e is not None else []
    else:                               # a mail outside a sequence, or no thread at all
        targets = enrolments.open_for(store.root, f.company, f.contact)
    day = mail.date.date()
    lines = []
    for e in targets:
        if e.state != "active" or e.created is None or day < e.created.date():
            continue
        # "No longer with" (narrow phrases) wins over a date: "as of 31 December
        # I am no longer with the firm" must not resume mailing them then.
        until = None if has_left(mail.text) else (
            return_date(mail.text, now.date())
            or now.date() + timedelta(days=_ooo_days(config)))
        if seqrun.pause_for_auto_reply(store, e.id, mail.message_id, until, now=now):
            counts["ooo"] += 1
            lines.append(f"out of office: {e.id} paused until {until:%Y-%m-%d}" if until
                         else f"out of office: {e.id} paused: they may have left the company")
    return lines


def _ooo_days(config: dict) -> int:
    try:
        return max(1, int(config.get("sequence_ooo_days", 7)))
    except (TypeError, ValueError):
        return 7


def _reply(store: Store, f: _Found, mail) -> str:
    """Log the reply on the owner's timeline, once: '' when it is there already."""
    company = store.get(f.company, refresh=True)     # a BCC import may have logged it
    person = company.contacts.get(f.contact) if company is not None else None
    if person is None:
        raise LookupError(f"{f.company}/{f.contact} is not in the CRM any more")
    body = bcc.strip_quoted(mail.text)
    if (bcc.logged_in_company(company, mail.message_id)
            or bcc.same_mail_logged(company, f.contact, mail.date, body)):
        return ""
    when = mail.date
    if f.item is not None and f.item.sent is not None:
        when = max(when, f.item.sent)
    store.create_interaction(f.company, "email", "in", subject=mail.subject,
                             contact=f.contact, date=when, body=body,
                             source="reply-import", message_id=mail.message_id)
    return f"reply from {person.name} ({f.company}/{f.contact})"
