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

"""Sending approved outreach email from the app (spec part 08).

    ready ──> Schedule ──> queued ──> worker tick ──> guards ──> SMTP ──> log ──> sent
              (planner)    send_at    `send due`       hold or    message_id   interaction,
                                                       pause      first        source: outreach

Nothing here uses an AI: it is plain Python on a schedule, so it keeps going
when the web app is closed and can be run from the CLI with `--dry-run`. The
person still approves every message; this module only sends what they approved,
exactly as approved, once.

The order inside one send is what makes a crash recoverable:

  1. the guards run (nothing is written if one holds the item);
  2. `message_id` and `send_tries` are written on the item and committed;
  3. the message goes out over SMTP;
  4. the interaction is logged and the item becomes `sent`, in one commit.

If the process dies between 3 and 4, the next tick finds a queued item that
already has a `message_id`, looks for that Message-ID in the Sent folder, and
logs it when it is there; only when it is not does it send again, with the same
Message-ID. Standard library only (`smtplib`, `imaplib`, `email`, `fcntl`).
"""

from __future__ import annotations

import dataclasses
import hashlib
import imaplib
import json
import logging
import os
import re
import smtplib
import socket
import ssl
import subprocess
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from email import message_from_bytes
from email import policy as email_policy
from email.message import EmailMessage, Message
from email.utils import format_datetime, formataddr, getaddresses, make_msgid
from pathlib import Path

from . import attachments as attachments_mod
from . import dateformat, mailtls, messaging, outreach, playbook, secrets, sendplan, suppress
from .i18n import english, gettext as _, ngettext
from .models import do_not_contact, normalise_email, valid_email
from .store import Store, load_config

try:                      # not on Windows: the lock is then a plain exclusive file
    import fcntl
except ImportError:       # pragma: no cover
    fcntl = None

AUTH, QUOTA, TEMPORARY, RECIPIENT, REFUSED = "auth", "quota", "temporary", "recipient", "refused"
# These two fail the one mail (the server refused its size or its files, or a file is
# gone) and nothing else: sending is not paused and the address is not suppressed.
TOO_LARGE, ATTACHMENT = "too-large", "attachment"
RETRY_MINUTES = 15       # a temporary error moves send_at this far
MAX_TRIES = 3            # then the item is failed
TIMEOUT = 30.0
# Why a mail is held when its approval fingerprint does not match. A sequence pauses
# with these words as its note, and only then does `sequence reapprove` resume it.
NEVER_APPROVED = "it was never approved in the app"
CHANGED_AFTER_APPROVAL = "the text or the address changed after it was approved"
SEND_NOW_WAIT = 10.0     # seconds Send now waits for a tick that holds the lock
STATE_FILE = "hermitcrm-send.json"
BOX_PAUSE_FIELDS = ("kind", "message", "since", "until")     # SendState.boxes[id]
LOCK_FILE = "hermitcrm-send.lock"
# SendState.update's lock. Not LOCK_FILE: the tick holds that one (flock) for its whole
# run and pauses from inside it, and a second flock on the same file, even in the same
# process, would wait for itself.
STATE_LOCK_FILE = "hermitcrm-send-state.lock"

# What each common provider needs. Only Gmail and Google Workspace are tested;
# Microsoft has switched off password sign-in, as on the BCC page.


def _provider_note(key: str) -> str:
    """How to get the app password for one provider, in the page's language."""
    return {
        "gmail": _('Needs 2-Step Verification, then an app password named "Hermit CRM". '
                   "A Workspace admin can switch app passwords off, and changing the "
                   "account password revokes them."),
        "icloud": _("An app-specific password. Not tested end to end."),
        "fastmail": _("An app password with SMTP and IMAP access. Not tested end to "
                      "end."),
        "outlook": _("Microsoft has switched off password sign-in for most accounts, so "
                     "this usually fails. Use a Gmail or Fastmail mailbox for sending."),
    }[key]


def _provider_label(key: str) -> str:
    """The provider's name in the picker, in the page's language."""
    return {
        "gmail": _("Gmail / Google Workspace"),
        "icloud": _("iCloud Mail (untested)"),
        "fastmail": _("Fastmail (untested)"),
        "outlook": _("Outlook.com / Microsoft 365"),
    }[key]


_PROVIDERS = {
    "gmail": {"label": "Gmail / Google Workspace", "smtp_host": "smtp.gmail.com",
              "smtp_port": 587, "imap_host": "imap.gmail.com", "tested": True, "works": True,
              "password_url": "https://myaccount.google.com/apppasswords"},
    "icloud": {"label": "iCloud Mail (untested)", "smtp_host": "smtp.mail.me.com",
               "smtp_port": 587, "imap_host": "imap.mail.me.com", "tested": False,
               "works": True, "password_url": "https://account.apple.com"},
    "fastmail": {"label": "Fastmail (untested)", "smtp_host": "smtp.fastmail.com",
                 "smtp_port": 587, "imap_host": "imap.fastmail.com", "tested": False,
                 "works": True, "password_url": ""},
    "outlook": {"label": "Outlook.com / Microsoft 365", "smtp_host": "smtp.office365.com",
                "smtp_port": 587, "imap_host": "outlook.office365.com", "tested": False,
                "works": False, "password_url": ""},
}


class _Providers(Mapping):
    """PROVIDERS that reads in the page's language when it is printed."""

    def __getitem__(self, key: str) -> dict:
        provider = dict(_PROVIDERS[key])
        provider["label"] = _provider_label(key)
        provider["note"] = _provider_note(key)
        return provider

    def __iter__(self):
        return iter(_PROVIDERS)

    def __len__(self) -> int:
        return len(_PROVIDERS)


PROVIDERS = _Providers()


# ----------------------------------------------------------------- settings


@dataclass(frozen=True)
class SendSettings:
    enabled: bool = False
    paused: bool = False
    owner_name: str = ""
    from_addr: str = ""
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: str = ""
    imap_host: str = "imap.gmail.com"
    keychain_service: str = "hermitcrm-send"
    window: tuple = (8 * 60 + 30, 17 * 60 + 30)
    days: tuple = (0, 1, 2, 3, 4)
    ramp: tuple = (10, 20, 30, 40)
    daily_cap: int = 50
    min_gap: int = 3
    company_gap_hours: int = 24
    grace: int = 10
    overdue: int = 20
    block_countries: tuple = ()
    my_addresses: tuple = ()
    attachment_max_mb: int = 10  # all the files of one mail together (1 to 25)
    problems: tuple = ()         # config values that could not be read (defaults were used)
    # Which mailbox these settings send as (see mailboxes.py) and where its app password
    # is kept; `fallback_secret` is the older shared one, for the heir on the same account.
    mailbox: str = "default"
    secret: str = "send_password"
    fallback_secret: str = ""
    # A `mailboxes` list is in config.toml: each mailbox has its own from address, so
    # these settings need no send_from of their own (the list's problems stop sending).
    listed: bool = False

    @property
    def domain(self) -> str:
        return self.from_addr.rpartition("@")[2]

    @property
    def plan(self) -> sendplan.PlanConfig:
        return sendplan.PlanConfig(days=self.days, window=self.window, ramp=self.ramp,
                                   daily_cap=self.daily_cap, min_gap=self.min_gap,
                                   company_gap_hours=self.company_gap_hours,
                                   grace=self.grace, overdue=self.overdue)

    @property
    def missing(self) -> str:
        """'' when it can send, else what is missing (for Settings and doctor). With a
        mailboxes list the Sending settings themselves send nothing: each mailbox's
        from address is checked by mailboxes.load (and in my_addresses) instead."""
        if self.listed and self.mailbox == "default":
            return ""
        if not self.from_addr or not valid_email(self.from_addr):
            return _("no sending address: set send_from (or owner_email) in Settings > Sending")
        if self.from_addr not in self.my_addresses:
            return _("%(addr)s is not one of my_addresses; add it, so mail you send "
                     "from it is recognised as yours") % {"addr": self.from_addr}
        return ""


def _int(config: dict, key: str, default: int, problems: list, low: int = 0) -> int:
    raw = config.get(key)
    try:
        value = default if raw is None or raw == "" else int(raw)
    except (TypeError, ValueError):
        problems.append(_("%(key)s: %(raw)r is not a number; using %(default)s")
                        % {"key": key, "raw": raw, "default": default})
        return default
    if value < low:
        problems.append(_("%(key)s: %(value)s is too low; using %(default)s")
                        % {"key": key, "value": value, "default": default})
        return default
    return value


def settings_from_config(config: dict) -> SendSettings:
    """Everything send_* in config.toml, parsed once. A value that cannot be
    read falls back to its default and is listed in `problems`."""
    c = config or {}
    problems: list[str] = []
    d = SendSettings()
    from_addr = normalise_email(str(c.get("send_from") or c.get("owner_email") or ""))
    try:
        window = sendplan.parse_window(c.get("send_window") or "08:30-17:30")
    except ValueError as exc:
        problems.append(_("send_window: %(error)s; using 08:30-17:30") % {"error": exc})
        window = d.window
    try:
        days = sendplan.parse_days(c.get("send_days") or ["mon", "tue", "wed", "thu", "fri"])
    except ValueError as exc:
        problems.append(_("send_days: %(error)s; using Monday to Friday") % {"error": exc})
        days = d.days
    ramp_raw = c.get("send_ramp")
    ramp: list[int] = []
    for value in ramp_raw if isinstance(ramp_raw, list) else list(d.ramp):
        try:
            ramp.append(max(0, int(value)))
        except (TypeError, ValueError):
            problems.append(_("send_ramp: %(value)r is not a number; the ramp is ignored")
                            % {"value": value})
            ramp = []
            break
    countries = tuple(sorted({str(x).strip().upper() for x in
                              (c.get("send_email_block_countries") or []) if str(x).strip()}))
    port = _int(c, "send_smtp_port", d.smtp_port, problems, 1)
    return SendSettings(
        enabled=bool(c.get("send_enabled")), paused=bool(c.get("send_paused")),
        owner_name=" ".join(str(c.get("owner_name") or "").split()), from_addr=from_addr,
        smtp_host=str(c.get("send_smtp_host") or d.smtp_host).strip(), smtp_port=port,
        smtp_user=str(c.get("send_smtp_user") or from_addr).strip(),
        imap_host=str(c.get("send_imap_host") if c.get("send_imap_host") is not None
                      else d.imap_host).strip(),
        keychain_service=str(c.get("send_keychain_service") or d.keychain_service).strip(),
        window=window, days=days, ramp=tuple(ramp),
        daily_cap=_int(c, "send_daily_cap", d.daily_cap, problems),
        min_gap=_int(c, "send_min_gap_minutes", d.min_gap, problems, 1),
        company_gap_hours=_int(c, "send_company_gap_hours", d.company_gap_hours, problems),
        grace=_int(c, "send_grace_minutes", d.grace, problems),
        overdue=_int(c, "send_overdue_minutes", d.overdue, problems, 1),
        block_countries=countries,
        attachment_max_mb=min(25, _int(c, "send_attachment_max_mb", d.attachment_max_mb,
                                       problems, 1)),
        my_addresses=tuple(sorted({normalise_email(a) for a in c.get("my_addresses") or []}
                                  | ({normalise_email(c.get("owner_email"))}
                                     if c.get("owner_email") else set()))),
        problems=tuple(problems), listed="mailboxes" in c)


PLAN_CAP = 50   # the daily cap the plan starts from; Settings warns above it


def cap_warning(cap: int) -> str:
    """What Settings says about a daily cap: nothing up to PLAN_CAP."""
    if cap > sendplan.SOFT_CEILING:
        return _("%(cap)s a day is more than %(ceiling)s. That is allowed for at most "
                 "%(max)s send-days in a row; the third is held at %(ceiling)s. A mailbox "
                 "that sends this much for long ends up in spam.") % {
            "cap": cap, "ceiling": sendplan.SOFT_CEILING, "max": sendplan.MAX_DAYS_OVER}
    if cap > PLAN_CAP:
        return _("%(cap)s a day is above the plan of %(plan)s. Raise it in steps and watch "
                 "bounces and replies; if either gets worse, go back down.") % {
            "cap": cap, "plan": PLAN_CAP}
    return ""


def password_stored(settings: SendSettings, root, *, env=None, runner=subprocess.run,
                    platform=None) -> bool:
    """Whether an app password is saved for the sending mailbox (never raises, never
    returns the password): what Settings uses to say "stored" only when it is."""
    try:
        return bool(get_password(settings, root, env=env, runner=runner, platform=platform))
    except SendError:
        return False


def get_password(settings: SendSettings, root, *, env=None, runner=subprocess.run,
                 platform=None) -> str:
    """The sending mailbox's app password (environment, .secrets.toml, then the OS
    store; account = the SMTP user), without the spaces Google shows in it. A
    mailbox reads its own secret (`settings.secret`); the heir also falls back to
    the older shared one when it is the same account (`fallback_secret`)."""
    password = ""
    for name in (settings.secret, settings.fallback_secret):
        if name and not password:
            password = secrets.get(name, root,
                                   {"send_keychain_service": settings.keychain_service},
                                   account=settings.smtp_user, env=env, runner=runner,
                                   platform=platform)
    if not password:
        who = settings.smtp_user or _("the sending mailbox")
        if settings.secret != "send_password":
            raise SendError(AUTH, _("no app password found for %(who)s (mailbox "
                                    "%(mailbox)s): save it in Settings > Sending (or set "
                                    "%(env)s)") % {"who": who, "mailbox": settings.mailbox,
                                                   "env": secrets.env_name(settings.secret)})
        raise SendError(AUTH, _("no app password found for %(who)s: save it in Settings > "
                                "Sending (or set HERMITCRM_SEND_PASSWORD)") % {"who": who})
    return password.replace(" ", "")


def refuse_password_override(config: dict | None, password: str | None) -> None:
    """With a mailboxes list every mailbox has its own password, so a one-off
    password for "the" mailbox would be sent to the wrong one."""
    if password and config is not None and "mailboxes" in config:
        raise SendError(REFUSED, _("a one-off password cannot be used when config.toml has a "
                                   "mailboxes list: each mailbox reads its own app password"))


# ------------------------------------------------------------------- errors


class SendError(Exception):
    """A send or a mailbox check failed. `kind` decides what happens next
    (AUTH/REFUSED/QUOTA pause, TEMPORARY retries, RECIPIENT fails the item) and
    `text` is the server's own words, shown as they are."""

    def __init__(self, kind: str, text: str, code: int | None = None):
        super().__init__(text)
        self.kind, self.text, self.code = kind, text, code

    def __str__(self) -> str:
        return self.text


def _text(value) -> str:
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    return " ".join(str(value or "").split())


_QUOTA = re.compile(r"5\.4\.5|sending (quota|limit)|quota exceeded|too many (messages|recipients)",
                    re.I)
_RECIPIENT = re.compile(r"5\.1\.\d|user unknown|does not exist|no such user|unknown user|"
                        r"mailbox unavailable|address rejected|invalid recipient|"
                        r"recipient (address )?rejected", re.I)
# The server refused this one message for its size or its files (Gmail: 552 5.2.3
# "exceeded ... size limits", 552 5.7.0 for a blocked file type).
_TOO_LARGE = re.compile(r"too large|message size|size limit|exceeds? (the )?(fixed |maximum )?"
                        r"(message )?size|5\.3\.4|5\.2\.3", re.I)


def _cert_error(exc: BaseException) -> SendError:
    """A certificate that does not verify is a settings problem, not a bad moment:
    retrying cannot fix it, so it pauses sending (REFUSED, lifted by a passing Send a
    test to myself) and says in plain words what is wrong, with the raw error after."""
    return SendError(REFUSED, _("the mail server's certificate could not be verified "
                                "(self-signed, expired or the wrong host name): %(error)s")
                     % {"error": _text(exc)})


def classify_smtp(exc: BaseException) -> SendError:
    """Turn what smtplib raised into a SendError, keeping the server's text."""
    if isinstance(exc, SendError):
        return exc
    if isinstance(exc, ssl.SSLCertVerificationError):
        return _cert_error(exc)
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return SendError(AUTH, f"{exc.smtp_code} {_text(exc.smtp_error)}", exc.smtp_code)
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        who, (code, text) = next(iter(exc.recipients.items()))
        return _by_code(int(code), f"{who}: {_text(text)}", recipient=True)
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return _by_code(int(exc.smtp_code), _text(exc.smtp_error), recipient=False)
    if isinstance(exc, smtplib.SMTPNotSupportedError):
        return SendError(REFUSED, _text(exc))
    if isinstance(exc, smtplib.SMTPResponseException):
        return _by_code(int(exc.smtp_code), _text(exc.smtp_error), recipient=False)
    if isinstance(exc, (smtplib.SMTPServerDisconnected, socket.timeout, ssl.SSLError, OSError)):
        return SendError(TEMPORARY, _text(exc) or type(exc).__name__)
    return SendError(TEMPORARY, f"{type(exc).__name__}: {_text(exc)}")


def _by_code(code: int, text: str, recipient: bool) -> SendError:
    shown = f"{code} {text}"
    if 400 <= code < 500:
        return SendError(TEMPORARY, shown, code)
    if _QUOTA.search(text):
        return SendError(QUOTA, shown, code)
    if not recipient and (code == 552 or _TOO_LARGE.search(text)):
        return SendError(TOO_LARGE, shown, code)
    if code in (530, 534, 535) or "authentication" in text.lower():
        return SendError(AUTH, shown, code)
    if recipient or _RECIPIENT.search(text):
        return SendError(RECIPIENT, shown, code)
    return SendError(REFUSED, shown, code)


# ------------------------------------------------------------------ message


def text_hash(subject: str, body: str, attachments=()) -> str:
    """The hash kept at Schedule time: an edit to the subject, the body or the files
    changes it. Without files it is what it always was, so an item scheduled before
    files existed is not taken for edited."""
    text = f"{subject}\n{body}"
    if attachments:
        text += "\n" + "\n".join(a.file for a in attachments)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:20]


def item_hash(item, address: str = "", sender: str = "") -> str:
    """The approval fingerprint of an item. For an item outside a sequence it is the
    text and who it goes to: the company, the contact and `address`, so a contact
    whose email is changed after Schedule does not get (or redirect) the mail.
    Without an address it is exactly `text_hash`. A sequence's item is
    approved once and sent days later, so its fingerprint also covers who it goes
    to and where it belongs: the company, the contact, the address the mail goes
    to (`address`, the contact's email; see `approval_hash`), the mailbox, the
    enrolment and the step. A change to any of them needs a new approval.
    `sender`: the From address of the item's mailbox (`approval_sender`); empty, it
    adds nothing, which is the fingerprint every release before it stamped."""
    base = text_hash(item.subject, item.body, item.attachments)
    if not item.enrolment:
        if not address:
            return base
        text = "\n".join([base, item.company, item.contact, address.lower()])
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:20]
    parts = [base, item.company, item.contact, address, item.mailbox, item.enrolment,
             str(item.step)]
    if item.pitch:      # a LinkedIn connect's message after they accept (phase 3)
        parts.append(item.pitch)
    if sender:
        parts.append("from:" + sender.lower())
    text = "\n".join(parts)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:20]


def _roster(store: Store, roster=None, config: dict | None = None):
    """The mailboxes list: `roster` when the caller has it, else read from `config`, else
    from config.toml on disk (the source the stamp is made from)."""
    if roster is not None:
        return roster
    from . import mailboxes
    return mailboxes.load(config if config is not None else load_config(store.root))


def approval_sender(store: Store, item, roster=None) -> str:
    """The From address a sequence's email is approved with: that of the box its
    `mailbox` names in the mailboxes list. "" outside a sequence, for LinkedIn and
    WhatsApp, without a list, and when the mailbox names no box of the list (the
    heir's "" or "default", a box that is gone): those keep the old fingerprint.
    `roster`: the mailboxes list, when the caller has it."""
    name = str(item.mailbox or "").strip()
    if not item.enrolment or item.channel != "email" or not name:
        return ""
    roster = _roster(store, roster)
    if roster.implicit:
        return ""
    box = roster.get(name)
    return box.from_addr if box is not None else ""


def approval_hash(store: Store, item, roster=None) -> str:
    """`item_hash` with the address the message would go to now and the From
    address of its mailbox: what approval stamps and what sending compares, so a
    contact whose email changed after approval is held, and so is a mail whose
    box got another From address by hand. A LinkedIn or WhatsApp item counts its
    own channel's address (the profile, the number), not the email (phase 3)."""
    if not item.enrolment:
        return item_hash(item, _channel_address(store, item))
    return item_hash(item, _channel_address(store, item),
                     approval_sender(store, item, roster))


def approval_matches(store: Store, item, roster=None) -> bool:
    """Is the item's stamp its approval as it is now? The stamp with the From
    address (`approval_hash`), or one made before the From address counted (the
    same without it), which so stays approved after the upgrade. The same goes for a
    mail outside a sequence scheduled before its address counted. Every comparison
    with an approval stamp goes through here."""
    if not item.send_hash:
        return False
    now = approval_hash(store, item, roster)
    if item.send_hash == now:
        return True
    if not item.enrolment:
        return item.send_hash == text_hash(item.subject, item.body, item.attachments)
    return item.send_hash == item_hash(item, _channel_address(store, item))


def box_gone(store: Store, item, roster=None) -> str:
    """With a mailboxes list: why a sequence's email whose mailbox is not in the
    list cannot go; else "". Removed by hand: the reason the send path holds it with
    (`mailboxes.gone`, "move it to another mailbox or add that one back"). While the
    list has a problem (a box left out for a mistake in its entry): the problem
    itself, since fixing the entry, not a move, is what helps. Said before "changed
    after approval", and approve and approve again refuse while it holds, so a new
    stamp never quietly loses the From address. "" without a list."""
    if not item.enrolment or item.channel != "email":
        return ""
    from . import mailboxes
    roster = _roster(store, roster)
    if roster.implicit:
        return ""
    smap = {} if str(item.mailbox or "").strip() else mailboxes.sent_map(store)
    if mailboxes.item_box(roster, item, smap, store) is not None:
        return ""
    if roster.problems:
        return mailboxes.problem_line(roster)
    return mailboxes.gone(item, smap, store)


def _channel_address(store: Store, item) -> str:
    if item.channel == "email":
        return _address(store, item)
    from .calling import whatsapp_number
    company = store.get(item.company)
    contact = company.contacts.get(item.contact) if company is not None else None
    if contact is None:
        return ""
    if item.channel == "whatsapp":
        number = whatsapp_number(contact.phone or "")
        return number.dial if number is not None else ""
    return (contact.linkedin or "").strip()


def new_message_id(domain: str) -> str:
    return make_msgid(domain=domain or "localhost")


def thread_refs(company, item) -> tuple[str, str]:
    """(In-Reply-To, References) for an answer or follow-up: the Message-ID of the
    interaction it follows (your unanswered mail) or answers (their reply), when
    that mail has one."""
    key = item.follows or item.reply_to
    found = next((i for i in company.interactions if i.id == key), None) if key else None
    mid = (found.message_id if found is not None else "").strip()
    return (mid, mid) if mid.startswith("<") and mid.endswith(">") else ("", "")


_ADDRESS = re.compile(r"^[^@\s,;<>\"]+@[^@\s,;<>\"]+$")


def build_message(item, to: str, settings: SendSettings, *, message_id: str,
                  in_reply_to: str = "", references: str = "",
                  when: datetime | None = None, attachments=(),
                  pixel_url: str | None = None) -> EmailMessage:
    """The mail exactly as approved: plain text, UTF-8, the item's subject and body.
    By default no BCC, no HTML, no tracking, no List-Unsubscribe (a one-to-one mail
    that looks like a newsletter is what filters punish). `attachments` are
    (attachments.Attachment, bytes) pairs, added after the text.

    `pixel_url` (open tracking, worked out by `SmtpSender.message_for` through
    `tracking.applies`): the mail becomes multipart/alternative, the plain part
    exactly as it is without it, plus an HTML part of the same text with a 1x1
    image. None is the code of every untracked mail."""
    if not _ADDRESS.match(to or ""):
        raise SendError(RECIPIENT, _("%(address)r is not an email address") % {"address": to})
    msg = EmailMessage()
    msg["From"] = formataddr((settings.owner_name, settings.from_addr)) \
        if settings.owner_name else settings.from_addr
    msg["To"] = to
    msg["Subject"] = " ".join((item.subject or "").split())
    msg["Date"] = format_datetime((when or datetime.now()).astimezone())
    msg["Message-ID"] = message_id
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = references or in_reply_to
    body = item.body
    plain = body.isascii() and max((len(line) for line in body.split("\n")), default=0) < 900
    msg.set_content(body, cte="7bit" if plain else "quoted-printable")
    if pixel_url:
        from .tracking import html_part
        # Before the files: an alternative cannot be added after an attachment.
        msg.add_alternative(html_part(body, pixel_url), subtype="html", cte="quoted-printable")
    for att, data in attachments:
        maintype, _sep, subtype = (att.type or "application/octet-stream").partition("/")
        msg.add_attachment(data, maintype=maintype, subtype=subtype or "octet-stream",
                           filename=att.name)
    return msg


# ---------------------------------------------------------------- transport


def connect(settings: SendSettings, password: str, factory=None, timeout: float = TIMEOUT):
    """An authenticated SMTP connection: STARTTLS on 587, SSL on 465."""
    ssl_port = settings.smtp_port == 465
    factory = factory or (mailtls.smtp_ssl if ssl_port else mailtls.smtp)
    conn = None
    try:
        conn = factory(settings.smtp_host, settings.smtp_port, timeout=timeout)
        conn.ehlo()
        if not ssl_port:
            conn.starttls(context=ssl.create_default_context())
            conn.ehlo()
        # smtplib's login tries every mechanism the server lists: a wrong password then
        # costs two failed logins (PLAIN, then LOGIN), and a server that drops the line
        # after the first would look like a temporary error that is retried. One attempt.
        features = getattr(conn, "esmtp_features", None)
        if isinstance(features, dict) and "PLAIN" in features.get("auth", "").upper().split():
            features["auth"] = "PLAIN"
        conn.login(settings.smtp_user, password)
        return conn
    except BaseException as exc:
        _quit(conn)
        raise classify_smtp(exc) from exc


def _quit(conn) -> None:
    if conn is None:
        return
    try:
        conn.quit()
    except Exception:       # a broken connection is not worth a failure
        try:
            conn.close()
        except Exception:
            pass


class SmtpSender:
    """Sends one approved item over SMTP; satisfies outreach.Sender. The item's
    `message_id` must already be written (see deliver)."""

    def __init__(self, store: Store, settings: SendSettings, password: str,
                 smtp_factory=None, timeout: float = TIMEOUT, new_thread: bool = False,
                 config: dict | None = None):
        self.store, self.settings, self.password = store, settings, password
        self.smtp_factory, self.timeout = smtp_factory, timeout
        self.new_thread = new_thread    # no In-Reply-To: what it follows went from another box
        self.config = config            # config.toml, for open tracking (read when needed)

    def message_for(self, item) -> EmailMessage:
        company = self.store.get(item.company)
        contact = company.contacts.get(item.contact) if company is not None else None
        if contact is None:
            raise SendError(RECIPIENT, _("%(record)s is not in the CRM any more")
                            % {"record": item.record})
        to = normalise_email(contact.email)
        if not valid_email(to):
            raise SendError(RECIPIENT, _("%(contact)s has no email address")
                            % {"contact": contact.name})
        reply_to, refs = ("", "") if self.new_thread else thread_refs(company, item)
        return build_message(item, to, self.settings, message_id=item.message_id,
                             in_reply_to=reply_to, references=refs, when=self.store.now(),
                             attachments=self.files_of(item), pixel_url=self.pixel_for(item))

    def pixel_for(self, item) -> str | None:
        """The tracking image of a tracked mail, else None (plain text). Only an item
        with a `track_token` is looked at, and every check of `tracking.applies` is
        made again now: one that fails sends the mail plain. Never raises."""
        if not item.track_token:
            return None
        from . import tracking
        try:
            config = self.config if self.config is not None else load_config(self.store.root)
            relay = tracking.applies(self.store, item, config, domain=self.settings.domain)
            return tracking.pixel_url(relay, item.track_token) or None
        except Exception:                   # tracking must never stop a mail
            logger.exception("open tracking for %s failed; sending it plain", item.id)
            return None

    def files_of(self, item) -> list:
        """(Attachment, bytes) for every file of the item, read now. One that has gone
        missing or changed fails this mail and nothing else (local_hold looks first;
        this is the last look before the bytes are sent)."""
        out = []
        for att in item.attachments:
            try:
                path = self.store.attachment_path(item.company, att.file)
                if not attachments_mod.intact(path):
                    raise SendError(ATTACHMENT, _("%(name)s is missing or has changed")
                                    % {"name": att.name})
                out.append((att, path.read_bytes()))
            except (OSError, ValueError) as exc:
                raise SendError(ATTACHMENT, _("%(name)s cannot be read: %(error)s")
                                % {"name": att.name, "error": exc}) from exc
        return out

    def send(self, item) -> outreach.SendResult:
        if not item.message_id:
            raise SendError(REFUSED, f"{item.id} has no Message-ID yet (internal error)")
        msg = self.message_for(item)
        conn = connect(self.settings, self.password, self.smtp_factory, self.timeout)
        try:
            conn.send_message(msg)
        except BaseException as exc:
            raise classify_smtp(exc) from exc
        finally:
            _quit(conn)
        return outreach.SendResult(sent=True, detail=f"sent to {msg['To']} as {item.message_id}")


class OutreachLogger:
    """Logs a sent mail as an outbound interaction (source `outreach`), the body
    byte for byte as it went out, with the approach of the item. The
    store flips the item to `sent` in the same commit (sent_by_interaction) and
    lends the interaction the item's framework there, unchecked: the mail is out,
    so a hand-written value in the file must not stop the log."""

    def __init__(self, store: Store, when: datetime | None = None):
        self.store, self.when = store, when

    def log(self, item, result) -> None:
        self.store.create_interaction(
            item.company, "email", "out", subject=" ".join((item.subject or "").split()),
            contact=item.contact, date=self.when or self.store.now(), body=item.body,
            attachments=list(item.attachments),
            source="outreach",
            message_id=item.message_id, approach=item.approach)


# ------------------------------------------------------------------ mailbox

_LIST_LINE = re.compile(rb'^\((?P<flags>[^)]*)\) (?:"[^"]*"|NIL) (?P<name>.+)$')


def special_folders(lines) -> dict[str, str]:
    """{'sent': name, 'all': name} found by their special-use flags, never by
    their (localised) names; INBOX is the one name IMAP fixes."""
    found: dict[str, str] = {"inbox": "INBOX"}
    for line in lines or []:
        if isinstance(line, tuple):
            line = line[0]
        m = _LIST_LINE.match(line if isinstance(line, bytes) else str(line).encode())
        if not m:
            continue
        flags = {f.lower() for f in m.group("flags").decode("utf-8", "replace").split()}
        name = m.group("name").decode("utf-8", "replace").strip()
        name = name[1:-1] if name.startswith('"') and name.endswith('"') else name
        if "\\sent" in flags:
            found.setdefault("sent", name)
        if "\\all" in flags:
            found.setdefault("all", name)
    return found


def imap_date(day: date) -> str:
    return f"{day.day:02d}-{day.strftime('%b')}-{day.year}"


logger = logging.getLogger("hermitcrm.send")

def _numbers(data: list) -> list[int]:
    out = []
    for chunk in data:
        if isinstance(chunk, bytes):
            out += [int(x) for x in chunk.split() if x.isdigit()]
    return out


_UID_IN = re.compile(rb"\bUID (\d+)")


# A NO that means "not now" rather than "not this": the RFC 5530 response codes and
# the wording Gmail and Exchange use when busy or throttling. It stays a temporary
# failure, so a busy server never makes the scan skip mail or the guard skip a check.
# Not [SERVERBUG] (Dovecot's answer for one corrupt mail, which never heals) and
# not [LIMIT] (a set too large: fetch fewer, not later).
_BUSY = re.compile(r"\[(UNAVAILABLE|THROTTLED|INUSE)\]|temporar(il)?y|try again|throttl"
                   r"|rate limit|server (is )?busy", re.I)


def _busy(answer) -> bool:
    return bool(_BUSY.search(_text(answer) if isinstance(answer, (bytes, str))
                             else " ".join(_text(a) for a in answer or []
                                           if isinstance(a, (bytes, str)))))


def _uid_parts(data: list) -> list[tuple[int | None, bytes]]:
    """(uid, bytes) per message in a UID FETCH answer. Servers put "UID n" before
    the literal or after it (in the next element); other lines are skipped."""
    out: list[tuple[int | None, bytes]] = []
    for i, item in enumerate(data):
        if not (isinstance(item, tuple) and len(item) > 1):
            continue
        found = _UID_IN.search(item[0] or b"")
        if found is None and i + 1 < len(data) and isinstance(data[i + 1], bytes):
            found = _UID_IN.search(data[i + 1])
        out.append((int(found.group(1)) if found else None, item[1]))
    return out


def _parse_headers(raw) -> Message | None:
    if not raw:
        return None
    try:
        return message_from_bytes(raw, policy=email_policy.default)
    except Exception:
        return None


def _imap_text(exc: BaseException) -> str:
    arg = exc.args[0] if exc.args else exc
    return _text(arg)


class Mailbox:
    """The sending mailbox over IMAP, read-only: has anyone written since an item
    was approved, is a Message-ID in Sent, which delivery reports came in. It uses
    the same user and app password as SMTP (one app password covers both at
    Google). A context manager; every failure is a SendError."""

    def __init__(self, settings: SendSettings, password: str, factory=None,
                 timeout: float = TIMEOUT):
        self.settings, self.password = settings, password
        self.factory = factory or mailtls.imap_ssl
        self.timeout = timeout
        self.conn = None
        self.folders: dict[str, str] = {}

    def __enter__(self) -> "Mailbox":
        host, user = self.settings.imap_host, self.settings.smtp_user
        try:
            self.conn = self.factory(host, 993, timeout=self.timeout)
        except ssl.SSLCertVerificationError as exc:
            raise _cert_error(exc) from exc
        except (OSError, imaplib.IMAP4.error) as exc:
            raise SendError(TEMPORARY, _("could not reach %(host)s: %(error)s")
                            % {"host": host, "error": _text(exc)}) from exc
        try:
            self.conn.login(user, self.password)
            _typ, lines = self.conn.list()
            self.folders = special_folders(lines)
        except imaplib.IMAP4.error as exc:
            self.close()
            raise SendError(AUTH, _("%(host)s refused the login for %(user)s: %(error)s")
                            % {"host": host, "user": user, "error": _imap_text(exc)}) from exc
        except OSError as exc:
            self.close()
            raise SendError(TEMPORARY, _("connection to %(host)s failed: %(error)s")
                            % {"host": host, "error": _text(exc)}) from exc
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        if self.conn is not None:
            try:
                self.conn.logout()
            except Exception:
                pass
            self.conn = None

    def _search(self, folder: str, *criteria, refused_ok: bool = False) -> list[bytes] | None:
        """Message numbers matching `criteria`. `refused_ok`: None when the server
        answers the search itself with NO or BAD (it does not support the
        criterion); a lost connection is a SendError either way."""
        quoted = '"' + folder.replace('"', '\\"') + '"'
        try:
            typ, data = self.conn.select(quoted, readonly=True)
            if typ != "OK":
                raise SendError(TEMPORARY, _("could not open %(folder)s: %(answer)r")
                                % {"folder": folder, "answer": data})
        except (imaplib.IMAP4.error, OSError) as exc:
            raise SendError(TEMPORARY, _("reading %(folder)s failed: %(error)s")
                            % {"folder": folder, "error": _imap_text(exc)}) from exc
        try:
            typ, data = self.conn.search(None, *criteria)
        except imaplib.IMAP4.abort as exc:
            raise SendError(TEMPORARY, _("reading %(folder)s failed: %(error)s")
                            % {"folder": folder, "error": _imap_text(exc)}) from exc
        except imaplib.IMAP4.error as exc:          # BAD: the command itself was refused
            if refused_ok and not _busy(_imap_text(exc)):
                return None
            raise SendError(TEMPORARY, _("reading %(folder)s failed: %(error)s")
                            % {"folder": folder, "error": _imap_text(exc)}) from exc
        except OSError as exc:
            raise SendError(TEMPORARY, _("reading %(folder)s failed: %(error)s")
                            % {"folder": folder, "error": _imap_text(exc)}) from exc
        if typ != "OK":
            if refused_ok and not _busy(data):
                return None
            raise SendError(TEMPORARY, _("search in %(folder)s failed: %(answer)r")
                            % {"folder": folder, "answer": data})
        return data[0].split() if data and data[0] else []

    def scan_folder(self) -> str:
        """All Mail where the provider has one (it holds archived and filtered
        mail), else the inbox."""
        return self.folders.get("all") or self.folders["inbox"]

    def replied_since(self, address: str, since: date) -> bool:
        """Is there mail from `address` in the mailbox on or after `since`?"""
        return bool(self.mail_from(address, since))

    def mail_from(self, address: str, since: date) -> list[Message | None]:
        """The headers of the mail from `address` on or after `since`; None for a
        hit whose header could not be read (the guard counts it as a reply)."""
        folder = self.scan_folder()
        numbers = self._search(folder, "FROM", f'"{address}"', "SINCE", imap_date(since))
        return self._headers_of(numbers)

    def thread_replies(self, message_ids: list[str], since: date) -> list[Message | None]:
        """The headers of the mail on or after `since` whose In-Reply-To or
        References names one of `message_ids`, from whatever address."""
        folder = self.scan_folder()
        numbers: list[bytes] = []
        for message_id in message_ids:
            bare = message_id.strip().strip("<>")
            if not bare:
                continue
            for header in ("In-Reply-To", "References"):
                found = self._search(folder, "HEADER", header, f'"{bare}"', "SINCE",
                                     imap_date(since), refused_ok=True)
                if found is None:
                    # The server refused the criterion itself (not a lost connection):
                    # that is no sign of a reply. Skip the thread search for this
                    # send; mail from the contact, the mailbox scan (which reads the
                    # headers itself) and the CRM checks still apply.
                    logger.warning("the mail server refused a search on %s (%s); the "
                                   "thread check is skipped for this send", header, folder)
                    return self._headers_of(numbers)
                for n in found:
                    if n not in numbers:
                        numbers.append(n)
        return self._headers_of(numbers)

    def _headers_of(self, numbers: list[bytes]) -> list[Message | None]:
        """Headers of messages in the folder the last search selected, by
        sequence number (BODY.PEEK: nothing is marked read)."""
        out: list[Message | None] = []
        for number in numbers:
            try:
                typ, parts = self.conn.fetch(number, "(BODY.PEEK[HEADER])")
            except (imaplib.IMAP4.error, OSError) as exc:
                raise SendError(TEMPORARY, _("reading mail failed: %(error)s")
                                % {"error": _imap_text(exc)}) from exc
            raw = next((p[1] for p in parts or [] if isinstance(p, tuple) and len(p) > 1), None)
            out.append(_parse_headers(raw) if typ == "OK" else None)
        return out

    def _select(self, folder: str) -> str:
        """Select `folder` read-only; its UIDVALIDITY, "" when the server gives none."""
        quoted = '"' + folder.replace('"', '\\"') + '"'
        try:
            typ, data = self.conn.select(quoted, readonly=True)
            if typ != "OK":
                raise SendError(TEMPORARY, _("could not open %(folder)s: %(answer)r")
                                % {"folder": folder, "answer": data})
            _typ, values = self.conn.response("UIDVALIDITY")
        except (imaplib.IMAP4.error, OSError) as exc:
            raise SendError(TEMPORARY, _("reading %(folder)s failed: %(error)s")
                            % {"folder": folder, "error": _imap_text(exc)}) from exc
        value = (values or [None])[0]
        if isinstance(value, bytes):
            value = value.decode("ascii", "replace")
        return str(value).strip() if value else ""

    def _uid(self, command: str, *args, refused_ok: bool = False,
             busy_fails: bool = True) -> list | None:
        """`refused_ok`: None when the server answers this command with NO or BAD
        (a message it will not give); a lost connection is a SendError either
        way, and so is a busy server unless `busy_fails` is off."""
        try:
            typ, data = self.conn.uid(command, *args)
        except (imaplib.IMAP4.abort, OSError) as exc:
            raise SendError(TEMPORARY, _("UID %(command)s failed: %(error)s")
                            % {"command": command, "error": _imap_text(exc)}) from exc
        except imaplib.IMAP4.error as exc:
            if refused_ok and not (busy_fails and _busy(_imap_text(exc))):
                return None
            raise SendError(TEMPORARY, _("UID %(command)s failed: %(error)s")
                            % {"command": command, "error": _imap_text(exc)}) from exc
        if typ != "OK":
            if refused_ok and not (busy_fails and _busy(data)):
                return None
            raise SendError(TEMPORARY, _("UID %(command)s failed: %(answer)r")
                            % {"command": command, "answer": data})
        return data or []

    def new_uids(self, folder: str, cursor: dict, since: date) -> tuple[str, list[int]]:
        """(UIDVALIDITY, the UIDs to read, oldest first): after the cursor's last
        UID when it is for this folder and validity, else every message since
        `since` (a first scan, a lost cursor, a folder the server renumbered)."""
        validity = self._select(folder)
        last = int(cursor.get("last_uid") or 0)
        if (validity and last > 0 and cursor.get("folder") == folder
                and cursor.get("validity") == validity):
            data = self._uid("SEARCH", "UID", f"{last + 1}:*")
            uids = [u for u in _numbers(data) if u > last]   # "n:*" always names the highest
        else:
            uids = _numbers(self._uid("SEARCH", "SINCE", imap_date(since)))
        return validity, sorted(set(uids))

    def headers(self, folder: str, uids: list[int], chunk: int = 100) -> dict[int, Message]:
        """{uid: headers}, fetched with BODY.PEEK[HEADER] in chunks. A chunk the
        server refuses, for whatever reason, is fetched one message at a time; a
        message it still refuses is left out (a busy server is a SendError)."""
        self._select(folder)
        out: dict[int, Message] = {}
        for i in range(0, len(uids), chunk):
            part = uids[i:i + chunk]
            data = self._uid("FETCH", ",".join(str(u) for u in part), "(BODY.PEEK[HEADER])",
                             refused_ok=True, busy_fails=False)
            if data is None:
                data = []
                for uid in part:
                    data += self._uid("FETCH", str(uid), "(BODY.PEEK[HEADER])",
                                      refused_ok=True) or []
            for uid, raw in _uid_parts(data):
                parsed = _parse_headers(raw)
                if uid is not None and parsed is not None:
                    out[uid] = parsed
        return out

    def raw(self, folder: str, uid: int) -> bytes | None:
        """The whole message (BODY.PEEK[]: it stays unread); None when the server
        will not give it."""
        self._select(folder)
        for found, raw in _uid_parts(self._uid("FETCH", str(uid), "(BODY.PEEK[])",
                                               refused_ok=True) or []):
            if found == uid:
                return raw
        return None

    def has_sent(self, message_id: str) -> bool:
        """Is this Message-ID in the Sent folder (found by its \\Sent flag)?"""
        folder = self.folders.get("sent")
        if not folder:
            raise SendError(TEMPORARY, _("the mailbox has no folder flagged \\Sent, so a "
                                        "send that may have gone out cannot be checked"))
        bare = message_id.strip().strip("<>")
        return bool(self._search(folder, "HEADER", "Message-ID", f'"{bare}"'))

    def fetch(self, folder: str, numbers: list[bytes]) -> list[bytes]:
        out = []
        try:
            for number in numbers:
                typ, parts = self.conn.fetch(number, "(BODY.PEEK[])")
                raw = next((p[1] for p in parts or [] if isinstance(p, tuple) and len(p) > 1),
                           None)
                if typ == "OK" and raw:
                    out.append(raw)
        except (imaplib.IMAP4.error, OSError) as exc:
            raise SendError(TEMPORARY, _("reading mail failed: %(error)s")
                            % {"error": _imap_text(exc)}) from exc
        return out

    def reports_since(self, since: date) -> list[bytes]:
        """Raw delivery reports (from mailer-daemon or postmaster) since `since`."""
        folder = self.folders.get("all") or self.folders["inbox"]
        numbers: list[bytes] = []
        for sender in ("mailer-daemon", "postmaster"):
            numbers += self._search(folder, "FROM", f'"{sender}"', "SINCE", imap_date(since))
        seen, unique = set(), []
        for n in numbers:
            if n not in seen:
                seen.add(n)
                unique.append(n)
        return self.fetch(folder, unique)


# ----------------------------------------------------------- state and lock


def runtime_dir(root: Path | str) -> Path:
    """Inside .git when there is one: runtime state is never a file in the data,
    so it is never committed and needs no .gitignore line."""
    git = Path(root) / ".git"
    return git if git.is_dir() else Path(root)


@dataclass
class SendState:
    """Why sending is paused beyond the Pause button (which is config
    `send_paused`): a login that fails, a daily quota, a bounce spike. Kept in
    `.git/hermitcrm-send.json`. A damaged file reads as paused: fail closed (and so
    every mailbox of a list is paused with it).

    The web app and the worker both write it, so every change (pause, resume, per
    mailbox or for all, and the scan time) goes through `update`: under a lock the
    file is read again, the one change is made and it is saved. Nobody writes back
    an old copy over another's pause. The object a change was made on is then the
    file as it is now."""

    root: Path
    paused: bool = False
    kind: str = ""
    message: str = ""
    since: str = ""
    until: str = ""          # a quota pause ends by itself at the next window
    bounce_scan: str = ""    # when delivery reports were last read
    damaged: bool = False
    # A pause per mailbox (several mailboxes, spec 6.8): {id: {"kind", "message", "since",
    # "until"}}. Saved only when there is one, so a folder without a list keeps its file.
    boxes: dict = field(default_factory=dict)
    # Open tracking (tracking.py): {"pulled": minute, "cursors": {relay: cursor},
    # "skew": text}. Saved only when there is something, like `boxes`.
    tracking: dict = field(default_factory=dict)

    @property
    def path(self) -> Path:
        return runtime_dir(self.root) / STATE_FILE

    @classmethod
    def load(cls, root: Path | str) -> "SendState":
        state = cls(root=Path(root))
        try:
            data = json.loads(state.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("not an object")
        except FileNotFoundError:
            return state
        except (OSError, ValueError) as exc:
            state.damaged, state.paused, state.kind = True, True, "state"
            state.message = _("%(path)s cannot be read (%(error)s); press Resume once you "
                              "have checked the Sent folder") % {"path": state.path, "error": exc}
            return state
        state.paused = bool(data.get("paused"))
        for key in ("kind", "message", "since", "until", "bounce_scan"):
            setattr(state, key, str(data.get(key) or ""))
        boxes = data.get("boxes")
        if isinstance(boxes, dict):
            state.boxes = {str(k): {f: str(v.get(f) or "") for f in BOX_PAUSE_FIELDS}
                           for k, v in boxes.items() if isinstance(v, dict)}
        tracked = data.get("tracking")
        if isinstance(tracked, dict):
            cursors = tracked.get("cursors")
            state.tracking = {"pulled": str(tracked.get("pulled") or ""),
                              "skew": str(tracked.get("skew") or ""),
                              "cursors": {str(k): str(v or "") for k, v in cursors.items()}
                              if isinstance(cursors, dict) else {}}
        return state

    def save(self) -> None:
        """Write the file as this object has it (whole, then renamed into place, so a
        reader never sees half a file and takes it for damaged)."""
        data = {"paused": self.paused, "kind": self.kind, "message": self.message,
                "since": self.since, "until": self.until, "bounce_scan": self.bounce_scan}
        if self.boxes:
            data["boxes"] = self.boxes
        if self.tracking:
            data["tracking"] = self.tracking
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)
        self.damaged = False

    def _values(self) -> tuple:
        return (self.paused, self.kind, self.message, self.since, self.until,
                self.bounce_scan, json.dumps(self.boxes, sort_keys=True),
                json.dumps(self.tracking, sort_keys=True))

    @classmethod
    def update(cls, root: Path | str, fn) -> "SendState":
        """Under a lock (fcntl, in .git): read the file again, apply `fn` to it, save
        it when `fn` changed something (a folder that never paused keeps no file).
        Returns the state as it is now."""
        handle = open(runtime_dir(root) / STATE_LOCK_FILE, "a") if fcntl is not None else None
        try:
            if handle is not None:
                fcntl.flock(handle, fcntl.LOCK_EX)
            state = cls.load(root)
            before = state._values()
            fn(state)
            if state._values() != before:
                state.save()
            return state
        finally:
            if handle is not None:
                try:
                    fcntl.flock(handle, fcntl.LOCK_UN)
                finally:
                    handle.close()

    def _change(self, fn) -> None:
        """`update` with `fn`, then this object becomes what was saved."""
        fresh = SendState.update(self.root, fn)
        for f in dataclasses.fields(self):
            setattr(self, f.name, getattr(fresh, f.name))

    def pause(self, kind: str, message: str, now: datetime, until: datetime | None = None):
        since = now.strftime("%Y-%m-%dT%H:%M")
        end = until.strftime("%Y-%m-%dT%H:%M") if until else ""

        def change(s: "SendState") -> None:
            s.paused, s.kind, s.message, s.since, s.until = True, kind, message, since, end

        self._change(change)

    def resume(self, kinds: tuple = ()) -> bool:
        """Clear the pause; True when there was one. A mailbox's own pause stays.
        `kinds`: only a pause of one of these kinds, decided on the file as it is now
        (a newer pause of another kind written meanwhile stays)."""
        was: list[bool] = []

        def change(s: "SendState") -> None:
            if kinds and s.kind not in kinds:
                was.append(False)
                return
            was.append(s.paused)
            s.paused, s.kind, s.message, s.since, s.until = False, "", "", "", ""

        self._change(change)
        return was[0]

    def pause_box(self, box_id: str, kind: str, message: str, now: datetime,
                  until: datetime | None = None) -> None:
        """Pause one mailbox of a list (its login failed, its quota is used up). The
        implicit `default` box has no pause of its own: that is the global one."""
        if box_id == "default":
            raise ValueError("the implicit mailbox is paused with pause(), not per mailbox")
        entry = {"kind": kind, "message": message, "since": now.strftime("%Y-%m-%dT%H:%M"),
                 "until": until.strftime("%Y-%m-%dT%H:%M") if until else ""}

        def change(s: "SendState") -> None:
            s.boxes[box_id] = dict(entry)

        self._change(change)

    def resume_box(self, box_id: str, kinds: tuple = ()) -> bool:
        """Clear one mailbox's pause; True when it had one. `kinds`: only a pause of
        one of these kinds, decided on the file as it is now."""
        was: list[bool] = []

        def change(s: "SendState") -> None:
            entry = s.boxes.get(box_id)
            if entry is None or (kinds and entry.get("kind") not in kinds):
                was.append(False)
                return
            was.append(s.boxes.pop(box_id, None) is not None)

        self._change(change)
        return was[0]

    def is_paused(self, now: datetime) -> bool:
        stamp = now.strftime("%Y-%m-%dT%H:%M")
        if self.paused and self.kind == QUOTA and self.until and not self.damaged:
            if stamp >= self.until:
                def change(s: "SendState") -> None:
                    # Decided again on the file: a pause written since (a login that
                    # failed) is not a quota that ran out.
                    if s.paused and s.kind == QUOTA and s.until and stamp >= s.until:
                        s.paused, s.kind, s.message, s.since, s.until = False, "", "", "", ""

                self._change(change)
        return self.paused

    def box_paused(self, box_id: str, now: datetime) -> str:
        """Why this mailbox is paused ('' when it is not, or its `until` has passed)."""
        entry = self.boxes.get(box_id)
        if not entry:
            return ""
        if entry.get("until") and now.strftime("%Y-%m-%dT%H:%M") >= entry["until"]:
            return ""
        return entry.get("message") or _("paused (%(kind)s)") % {
            "kind": entry.get("kind") or _("unknown")}

    def set_tracking(self, **values) -> None:
        """Open tracking's own stamps (`pulled`, `cursors`, `skew`), merged in."""
        def change(s: "SendState") -> None:
            s.tracking = {**s.tracking, **values}

        self._change(change)

    def mark_scan(self, now: datetime) -> None:
        stamp = now.strftime("%Y-%m-%dT%H:%M")

        def change(s: "SendState") -> None:
            s.bounce_scan = stamp

        self._change(change)


class SendLock:
    """At most one send at a time across processes: a non-blocking flock on a file
    in .git (a plain exclusive file where there is no fcntl). `wait` seconds of
    patience for Send now; the worker passes 0 and simply stops when another
    tick holds it."""

    def __init__(self, root: Path | str, wait: float = 0.0):
        self.path = runtime_dir(root) / LOCK_FILE
        self.wait = wait
        self._file = None

    def __enter__(self) -> "SendLock":
        deadline = time.monotonic() + self.wait
        while True:
            if self._try():
                return self
            if time.monotonic() >= deadline:
                raise SendBusy(_("another send is running; try again in a moment"))
            time.sleep(0.2)

    def _try(self) -> bool:
        if fcntl is None:        # pragma: no cover
            try:
                self._file = open(self.path, "x")
                return True
            except FileExistsError:
                if time.time() - self.path.stat().st_mtime > 600:
                    self.path.unlink(missing_ok=True)
                return False
        handle = open(self.path, "a")
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False
        self._file = handle
        return True

    def __exit__(self, *exc) -> None:
        if self._file is not None:
            try:
                if fcntl is not None:
                    fcntl.flock(self._file, fcntl.LOCK_UN)
            finally:
                self._file.close()
                self._file = None
                if fcntl is None:    # pragma: no cover
                    self.path.unlink(missing_ok=True)


class SendBusy(Exception):
    """Another send holds the lock."""


# ------------------------------------------------------------- caps, history


def sent_history(store: Store, sent_map: dict | None = None) -> list[sendplan.Sent]:
    """Every email the app has sent (interactions with source outreach), for the
    caps and the company spread. Mail you send from Gmail yourself is not here.
    `sent_map` (mailboxes.sent_map) gives each its mailbox; "" when not in it."""
    sent_map = sent_map or {}
    out = []
    for company in store.companies.values():
        for it in company.interactions:
            if it.source == "outreach" and it.channel == "email" and it.direction == "out" \
                    and it.date is not None:
                contact = company.contacts.get(it.contact)
                out.append(sendplan.Sent(when=it.date, company=company.slug,
                                         domain=_domain(contact.email if contact else ""),
                                         mailbox=sent_map.get(it.id, "")))
    return sorted(out, key=lambda s: s.when)


def _domain(address: str) -> str:
    return normalise_email(address).rpartition("@")[2]


def cap_status(store: Store, settings: SendSettings, now: datetime,
               history: list | None = None, roster=None) -> tuple[int, int]:
    """(sent today, today's cap). Settings of one box of a mailboxes list
    (`mailboxes.settings_for`): only that box's mail counts, and what was sent before
    the list counts for the box on the `send_*` account (`mailboxes.sent_by`); `history` then needs its mailboxes (a sent_map), and
    `roster` saves reading config.toml again."""
    if settings.mailbox != "default":
        from . import mailboxes
        if roster is None:
            roster = mailboxes.load(load_config(store.root))
        if history is None:
            history = sent_history(store, mailboxes.sent_map(store))
        history = [s for s in mailboxes.history_for(roster, history)
                   if s.mailbox == settings.mailbox]
    history = history if history is not None else sent_history(store)
    counts = sendplan.count_by_day(history)
    cap = sendplan.day_cap(now.date(), sendplan.first_send_day(history), counts, settings.plan)
    return counts.get(now.date(), 0), cap


def next_window_start(now: datetime, settings: SendSettings) -> datetime:
    """The next time the window opens after `now` (tomorrow's, or the next send day's)."""
    start = settings.window[0]
    day = now.date()
    for _i in range(8):
        day += timedelta(days=1)
        if day.weekday() in settings.days:
            return datetime(day.year, day.month, day.day) + timedelta(minutes=start)
    return now + timedelta(days=1)


# ------------------------------------------------------------------- guards


def opt_out_problem(store: Store, item) -> str:
    """'' unless a cold first email lost the opt-out line. The line is optional: a
    playbook without `opt_out` adds none and nothing is checked. When it has one,
    the drafter adds it to the body and here we check it is still there."""
    if item.channel != "email" or item.kind != outreach.FIRST_TOUCH:
        return ""
    rules = outreach.channel_rules(item.channel, messaging.load_messages(store.root))
    if not rules.get("opt_out", True):
        return ""
    line = outreach.opt_out_line(store.root, item.kind, item.channel, item.language or "en",
                                 rules)
    if not line:
        return ""
    if outreach._norm_space(line) not in outreach._norm_space(item.body):
        return _("the opt-out line from the playbook is missing from the text")
    return ""


def blocked_country(settings: SendSettings, company) -> str:
    """The company's country when email to it is switched off in Settings >
    Sending, else "". Used at send time and by a sequence's preview."""
    country = (company.country or "").upper()
    return country if country and country in settings.block_countries else ""


def local_hold(store: Store, item, settings: SendSettings, *, scheduled: bool,
               config: dict | None = None, now: datetime | None = None) -> str:
    """The guards that need no mailbox. '' = nothing holds it, else the reason in
    plain words (it becomes the item's `send_note`)."""
    if item.channel != "email":
        return _("only email is sent from the app (LinkedIn is a session)")
    if item.enrolment:
        # A sequence's mail: its enrolment first, and its approval whether it goes
        # out on its own or by Send now (spec 6.4).
        why = _sequence_check(store, item, now)
        if why:
            return why
        if not item.send_hash:
            return NEVER_APPROVED
        # The mailboxes list, read once for this item's checks below.
        roster = _roster(store, config=config)
        # A mailbox that is gone has no From address to compare: the mail cannot go
        # (`box_check` holds it, or waits on the list's problem, before every send, and
        # this runs again once the box is back), so the stamp is not taken for changed.
        gone = box_gone(store, item, roster)
        if not gone and not approval_matches(store, item, roster):
            return CHANGED_AFTER_APPROVAL
    else:
        roster, gone = None, ""
    if scheduled and not item.send_hash:
        # The app always stamps the hash when it schedules; an empty one means a hand- or
        # AI-edited file that nobody approved in the app.
        return _("it was never scheduled in the app (no approval fingerprint)")
    if scheduled and not gone and not approval_matches(store, item, roster):
        return _("the text or the address changed after it was scheduled")
    for att in item.attachments:
        path = store.attachment_path(item.company, att.file)
        if not path.is_file():
            return _("the attachment %(name)s is missing from the folder") % {"name": att.name}
        if not attachments_mod.intact(path):
            return _("the attachment %(name)s has changed on disk") % {"name": att.name}
    total = sum(a.size for a in item.attachments)
    if total > settings.attachment_max_mb * 1024 * 1024:
        return _("the attachments add up to %(size)s, more than one email may carry "
                 "(%(max)s MB, send_attachment_max_mb)") % {
            "size": attachments_mod.human_size(total), "max": settings.attachment_max_mb}
    company = store.get(item.company)
    contact = company.contacts.get(item.contact) if company is not None else None
    if company is None or contact is None:
        return _("the contact is not in the CRM any more")
    if not valid_email(contact.email):
        return _("%(contact)s has no email address") % {"contact": contact.name}
    try:
        listed = suppress.lookup(store.root, contact.email)
    except suppress.SuppressError as exc:
        raise SendError(REFUSED, str(exc)) from exc
    if listed is not None:
        return _("%(email)s is on the suppression list (%(reason)s, %(date)s)") % {
            "email": contact.email, "reason": listed.reason, "date": listed.date}
    if company.is_sample:
        return _("it is the made-up sample account")
    # The stage check only: a reply to interest answers someone who wrote to you, and a
    # draft the person asked for on purpose for a company that is not open (the
    # item's stage_override) is theirs to send. Suppression, do-not-contact and the
    # playbook's tag disqualifiers above and below are never lifted.
    if (not store.stages.is_open(company.stage) and item.kind != outreach.REPLY
            and not item.stage_override):
        return _("the company is %(stage)s now") % {"stage": company.stage}
    if do_not_contact(company, contact):
        return _("tagged %(tag)s") % {"tag": outreach.DO_NOT_CONTACT}
    if item.approach:
        approach = playbook.load(store.root).approach(item.approach)
        if approach is not None:
            dq = playbook.disqualify(company, approach)
            if dq.reasons:
                return _("disqualified: %(reasons)s") % {"reasons": "; ".join(dq.reasons)}
    country = blocked_country(settings, company)
    if country:
        return _("email to %(country)s is switched off in Settings > Sending; "
                 "use LinkedIn for this one") % {"country": country}
    if item.ready is not None:
        # From disk, not this Store's memory: the send job, a BCC import or the mailbox
        # scan may have logged a reply from another process a moment ago.
        fresh = store.get(item.company, refresh=True)
        if fresh is None:           # gone, or its file no longer reads: never guess
            return _("the contact is not in the CRM any more")
        wrote = [i for i in fresh.interactions if i.direction == "in" and i.date is not None
                 and i.date > item.ready]
        if wrote:
            latest = max(i.date for i in wrote)
            return _("they wrote to you on %(date)s") % {"date": dateformat.fmt(latest)}
    now_problems = [p for p in outreach.check_item(store, item, config)
                    if p not in item.checks]
    if now_problems:
        return _("a check fails now that did not when it was approved: %(problem)s") % {
            "problem": now_problems[0]}
    if scheduled:
        problem = opt_out_problem(store, item)
        if problem:
            return problem
    return ""


UNREAD_BOX = "could not read mailbox {} for replies"
UNREAD_PREFIX = UNREAD_BOX.split("{}")[0]


def mailbox_hold(item, address: str, box: Mailbox, root=None, *, others=()) -> str:
    """The reply guard against the sending mailbox itself: mail from the contact
    since the day the item was approved; for a sequence's mail, since the day it
    was enrolled (a reply while it waited in review counts), and also a reply
    from any address in the thread of the sequence's mails sent so far. An
    out-of-office does not count (`mailscan.is_auto_reply`); anything it is not
    sure about, or a header that cannot be read, does.

    `others` (a mailboxes list): (id, a function that opens it) for every other
    mailbox that sent to this contact, asked the same; one that cannot be read holds
    the mail (`UNREAD_BOX`), as a reply may be waiting there."""
    return _mailbox_hold(item, address, box, root) or others_hold(item, address, others, root)


def others_hold(item, address: str, others, root=None) -> str:
    """`mailbox_hold` in the other mailboxes that sent to this contact (`others`: id,
    a function that opens it); one that cannot be read holds (`UNREAD_BOX`)."""
    for box_id, open_box in others:
        try:
            with open_box() as other:
                why = _mailbox_hold(item, address, other, root)
        except (SendError, OSError, imaplib.IMAP4.error) as exc:
            return UNREAD_BOX.format(box_id) + f" ({_text(exc)})"
        if why:
            return why
    return ""


def _mailbox_hold(item, address: str, box: Mailbox, root=None) -> str:
    from .mailscan import is_auto_reply
    since = item.ready
    sent_ids: list[str] = []
    if item.enrolment and root is not None:
        from . import enrolments
        e = enrolments.get(root, item.enrolment)
        if e is not None and e.created is not None:
            since = e.created
        if e is not None:
            for step in e.steps:
                other = outreach.get_item(root, step.item) if step.item else None
                if other is not None and other.state == "sent" and other.message_id:
                    sent_ids.append(other.message_id)
    if since is None:
        return ""
    found = _("they wrote to you since %(date)s (found in the sending mailbox)") % {
        "date": dateformat.fmt(since)}
    if any(h is None or not is_auto_reply(h) for h in box.mail_from(address, since.date())):
        return found
    if sent_ids:
        from .mailscan import is_report, my_addresses, own_domains
        mine, own = my_addresses(box.settings), own_domains(box.settings)
        own -= {address.rpartition("@")[2]}   # a domain the contact shares with us is theirs
        for h in box.thread_replies(sent_ids, since.date()):
            if h is None:
                return found
            senders = {normalise_email(a) for _name, a in getaddresses(
                [str(h.get("From") or "")])}
            # Our own mail, a colleague answering a forward of it, an out-of-office
            # or a report (a bounce, a read receipt) is nobody there writing.
            if (senders & mine or any(a.rpartition("@")[2] in own for a in senders)
                    or is_auto_reply(h) or is_report(h)):
                continue
            return found
    return ""


def hold(store: Store, item, reason: str, now: datetime, *,
         replied: bool = False) -> outreach.Item:
    """Put a queued item back to `ready` with the reason; nothing is dropped
    silently, the person decides. One commit. A sequence's mail goes back to
    `planned` instead, its approval kept, and its enrolment pauses or stops."""
    if item.enrolment:
        from . import seqrun
        fresh = seqrun.put_back(store, item, reason)
        seqrun.after_hold(store, item.id, reason, now, replied=replied)
        return fresh
    fresh = outreach._refresh(store, item.id)
    fresh.state, fresh.send_note = "ready", reason
    fresh.queued = fresh.send_at = None
    fresh.send_hash = ""
    message = f"outreach: hold {fresh.record}: {reason}"
    with store.lock:
        outreach.write_item(store.root, fresh)
        store.notify(message, [fresh.path])
    return fresh


# ----------------------------------------------------------------- delivery


@dataclass
class Outcome:
    kind: str                      # sent | recovered | held | paused | retry | failed
    item: outreach.Item
    detail: str = ""
    warnings: list = field(default_factory=list)

    @property
    def done(self) -> bool:
        return self.kind in ("sent", "recovered")


# A try that may have gone out, and nothing to check it with (audit S2).
UNCHECKABLE = ("an earlier try to send it may have gone out, and Hermit cannot check your "
               "Sent folder (no incoming mail server is set in Settings > Sending). Look in "
               "Sent in your mail app: if it is not there, press Send now")
# Hermit stopped after it started sending: the mail may be out (sendqueue.due).
MAY_HAVE_GONE_OUT = ("Hermit stopped while sending it ({error}); it may have gone out. "
                     "Look in Sent in your mail app before you send it again")


@english()
def deliver(store: Store, item_id: str, *, settings: SendSettings, now: datetime | None = None,
            scheduled: bool = True, smtp_factory=None, imap_factory=None,
            password: str | None = None, config: dict | None = None,
            state: SendState | None = None, new_id=new_message_id, roster=None,
            sent_map: dict | None = None, history: list | None = None) -> Outcome:
    """Send one approved item: guards, Message-ID first, SMTP, log. `scheduled`
    False is Send now (a ready or failed item; the text hash is not checked and a
    missing opt-out line is a warning). Never raises for a send problem: the
    Outcome says what happened and the item is left in the right state.

    The mailbox comes first (`mailboxes.item_box`): an item whose mailbox is gone is
    held; with a mailboxes list that has a problem, or a box that is paused or at
    its cap, nothing is sent and the item is left as it is ("paused"). Every step
    after that (password, the Sent lookup, the reply guard, SMTP, a pause) is the
    box's own (`mailboxes.settings_for`). `settings` are the base settings; `roster`,
    `sent_map` and `history` save reading them again (the tick has them)."""
    from . import mailboxes
    root = store.root
    now = now or store.now()
    item = outreach._refresh(store, item_id)
    allowed = ("queued",) if scheduled else ("ready", "queued", "failed")
    if item.state not in allowed:
        raise outreach.OutreachError(
            _("%(id)s is %(state)s; only a %(allowed)s item can be sent")
            % {"id": item.id, "state": item.state, "allowed": " or ".join(allowed)})
    state = state or SendState.load(root)
    config = config if config is not None else load_config(root)
    refuse_password_override(config, password)
    roster = roster if roster is not None else mailboxes.load(config, settings)
    if not roster.implicit and sent_map is None:
        sent_map = mailboxes.sent_map(store)
    box, gone, stop = box_check(store, item, roster, settings, state, now,
                                sent_map=sent_map, history=history)
    if stop:
        return Outcome("paused", item, stop)
    if gone:
        return _held(store, item, gone, now, scheduled)
    own = "" if roster.implicit else box.id          # a box of a list pauses on its own
    base, settings = settings, mailboxes.settings_for(settings, box)
    others, new_thread = [], False
    if not roster.implicit:
        # Every other box that wrote to them may hold their reply (spec 6.8). One with
        # no incoming server is not read, as this box is not without one.
        for other_id in mailboxes.senders(store, roster, item, sent_map):
            other = roster.get(other_id)
            if other_id != box.id and mailboxes.settings_for(base, other).imap_host:
                others.append((other_id, _opener(other, base, state, now,
                                                 imap_factory, root)))
        if item.follows:            # what it follows went from another box: a new thread
            followed = roster.get(mailboxes.sent_by(roster, sent_map.get(item.follows, "")))
            new_thread = followed is None or followed.id != box.id
    warnings: list[str] = []
    attempted = bool(item.message_id)       # written before SMTP: it may have gone out
    wrote = False                           # this run counted its try (see _write_attempt)
    replied = False                         # the reason is mail from them in the mailbox
    try:
        # A new send checks the cheap guards first. One that was attempted before asks
        # Sent first: if it went out, log it, whatever the guards would say now.
        why = "" if attempted else _guards(store, item, settings, scheduled=scheduled,
                                           config=config, now=now)
        if why:
            return _held(store, item, why, now, scheduled)
        pw = password or get_password(settings, root)
        if settings.imap_host:
            with Mailbox(settings, pw, imap_factory) as mbox:
                if attempted and mbox.has_sent(item.message_id):
                    OutreachLogger(store, now).log(item, outreach.SendResult(True, "in Sent"))
                    return Outcome("recovered", outreach._refresh(store, item.id),
                                   _("it had gone out before the last run stopped; "
                                     "logged now"))
                if attempted:
                    why = _guards(store, item, settings, scheduled=scheduled, config=config,
                                  now=now)
                if not why:
                    why = mailbox_hold(item, _address(store, item), mbox, root, others=others)
                    replied = bool(why) and not why.startswith(UNREAD_PREFIX)
        elif attempted and scheduled:
            # No incoming server, so Sent cannot be asked whether the last try went
            # out. The sender never guesses: the person looks and decides (Send now).
            why = UNCHECKABLE
        elif attempted:
            why = _guards(store, item, settings, scheduled=scheduled, config=config, now=now)
        if not why and others and not settings.imap_host:
            # This box cannot be read, but the others that wrote to them can (or hold).
            why = others_hold(item, _address(store, item), others, root)
            replied = bool(why) and not why.startswith(UNREAD_PREFIX)
        if why:
            return _held(store, item, why, now, scheduled, replied=replied)
        if not scheduled:
            warnings += [w for w in (opt_out_problem(store, item),) if w]
        changed = _write_attempt(store, item, settings, new_id, now=now, mailbox=own,
                                 scheduled=scheduled)
        if changed:
            fresh = outreach._refresh(store, item.id)
            if changed == _CHANGED_MEANWHILE:
                return Outcome("held", fresh, changed)      # the person's change stands
            return _held(store, fresh, changed, now, scheduled)
        wrote = True
        sent = SmtpSender(store, settings, pw, smtp_factory, new_thread=new_thread,
                          config=config).send(item)
        OutreachLogger(store, now).log(item, sent)
    except SendError as err:
        # A guard that failed before any mailbox was asked (the suppression list cannot
        # be read) is everyone's problem, not this box's.
        return _failed_send(store, outreach._refresh(store, item.id), err, settings, now,
                            state, counted=wrote,
                            box="" if getattr(err, "everywhere", False) else own)
    return Outcome("sent", outreach._refresh(store, item.id), sent.detail, warnings)


def _opener(box, base: SendSettings, state: SendState, now: datetime, imap_factory, root):
    """A function that opens another box of the list to read it for replies; it raises
    a SendError when that box cannot be read (its login is paused, no password)."""
    from . import mailboxes

    def open_box() -> Mailbox:
        if mailboxes.login_paused(state, box.id, now):
            raise SendError(AUTH, _("its login is paused: %(why)s")
                            % {"why": state.box_paused(box.id, now)})
        own = mailboxes.settings_for(base, box)
        if not own.imap_host:
            raise SendError(TEMPORARY, _("no incoming mail server is set for it"))
        return Mailbox(own, get_password(own, root), imap_factory)

    return open_box


def _guards(store: Store, item, settings: SendSettings, **kw) -> str:
    """`local_hold`; a SendError from it is marked as not the mailbox's."""
    try:
        return local_hold(store, item, settings, **kw)
    except SendError as err:
        err.everywhere = True
        raise


def box_check(store: Store, item, roster, settings: SendSettings, state: SendState,
              now: datetime, *, sent_map: dict | None = None,
              history: list | None = None) -> tuple:
    """(box, gone, stop) for an email item about to be sent. `gone`: its mailbox is
    not in the list (the item is held, never sent from another address). `stop`: it
    may not go now and stays as it is: the list has a problem, or (a box of a list)
    the box is paused or today's cap of the box is reached. Without a list only
    `gone` can be set: the global pause and cap are checked where they always were."""
    from . import mailboxes
    if roster.problems:
        return None, "", mailboxes.problem_line(roster)
    if roster.implicit:
        box = roster.resolve(item.mailbox)
        return box, "" if box is not None else mailboxes.gone(item, {}, listed=False), ""
    if state.is_paused(now):        # a pause made while this tick ran (another box's send)
        return None, "", _("paused (%(kind)s): %(message)s") % {
            "kind": state.kind, "message": state.message}
    if sent_map is None:
        sent_map = mailboxes.sent_map(store)
    box = mailboxes.item_box(roster, item, sent_map, store)
    if box is None:
        return None, mailboxes.gone(item, sent_map, store), ""
    if (item.message_id and str(item.mailbox or "").strip() in ("", mailboxes.DEFAULT_ID)
            and not mailboxes.same_account(box, settings)):
        # Tried before the list existed (a try with a list always writes its box), so
        # from send_from's account: this box's Sent folder cannot say whether it went out.
        return box, mailboxes.SENT_ELSEWHERE.format(settings.from_addr or "send_from"), ""
    why = mailboxes.usable(box, state, now)
    if why:
        return box, "", _("mailbox %(box)s is paused: %(why)s") % {"box": box.id, "why": why}
    if history is None:
        history = sent_history(store, sent_map)
    count, cap = cap_status(store, mailboxes.settings_for(settings, box), now, history,
                            roster=roster)
    if count >= cap:
        return box, "", _("mailbox %(box)s: today's cap of %(cap)s is reached "
                          "(%(count)s sent)") % {"box": box.id, "cap": cap, "count": count}
    return box, "", ""


def _address(store: Store, item) -> str:
    company = store.get(item.company)
    contact = company.contacts.get(item.contact) if company is not None else None
    return normalise_email(contact.email) if contact is not None else ""


def _sequence_check(store: Store, item, now: datetime | None) -> str:
    """`seqrun.send_check`, and a reason to hold when it cannot be done (an
    opt-out list that cannot be read, a broken enrolment file): never a send."""
    from . import seqrun
    try:
        return seqrun.send_check(store, item, now or store.now())
    except Exception as exc:
        return _("its sequence could not be checked (%(error)s)") % {"error": exc}


_CHANGED_MEANWHILE = "it changed while it was being checked; nothing was sent"


def _write_attempt(store: Store, item, settings: SendSettings, new_id, *,
                   now: datetime | None = None, mailbox: str = "",
                   scheduled: bool = False) -> str:
    """Step 2: the Message-ID and the try, on disk and committed, before SMTP.

    The checks before took seconds (the mailbox), and someone may have stopped,
    paused, unscheduled or edited the item meanwhile. So under the lock the file
    is read again: when its state, text or approval moved, nothing is written and
    the reason comes back (the change made meanwhile stands). A sequence's mail is
    checked against its enrolment once more here, at the last moment. Returns ""
    when the attempt was written and SMTP may go ahead.

    `mailbox` (a box of a mailboxes list) is written on the item with the attempt,
    also when the item named none and went by its thread or as the heir's: the sent
    history and a later Sent lookup then know which box it was. A sequence's mail
    was approved with the box it resolved to, so its fingerprint is stamped again
    with the box written out (just checked to match above)."""
    with store.lock:
        fresh = outreach.get_item(store.root, item.id)
        if (fresh is None or fresh.state != item.state or fresh.send_hash != item.send_hash
                or fresh.message_id != item.message_id or fresh.mailbox != item.mailbox
                or item_hash(fresh) != item_hash(item)):
            return _CHANGED_MEANWHILE
        if item.enrolment:
            why = _sequence_check(store, item, now)
            if not why and not approval_matches(store, item):
                why = CHANGED_AFTER_APPROVAL
            if why:
                return why
        elif scheduled and not approval_matches(store, item):
            return CHANGED_AFTER_APPROVAL      # the address, edited since the check above
        if mailbox and item.mailbox != mailbox:
            pin_box(store, item, mailbox)
        item.message_id = item.message_id or new_id(settings.domain)
        item.send_tries += 1
        outreach.write_item(store.root, item)
        store.notify(f"outreach: sending {item.record} ({item.id})", [item.path])
    return ""


def pin_box(store: Store, item, box_id: str) -> None:
    """Write `box_id` as the item's mailbox (in memory; the caller writes the file). A
    sequence's mail is approved with the box it resolved to, so when its fingerprint
    matched before, it is stamped again with the box written out; one that did not
    match (changed after approval) stays unapproved. Outside a sequence the mailbox is
    not in the fingerprint. A stamp from before the From address counted that matched
    is stamped again with it."""
    roster = _roster(store) if item.enrolment else None
    matched = bool(item.enrolment) and approval_matches(store, item, roster)
    item.mailbox = box_id
    if matched:
        item.send_hash = approval_hash(store, item, roster)


def _held(store: Store, item, reason: str, now: datetime, scheduled: bool, *,
          replied: bool = False) -> Outcome:
    if scheduled or item.enrolment:     # a sequence's mail by Send now too (spec 6.4)
        return Outcome("held", hold(store, item, reason, now, replied=replied), reason)
    return Outcome("held", item, reason)       # Send now: say why, change nothing


def _failed_send(store: Store, item, err: SendError, settings: SendSettings, now: datetime,
                 state: SendState, counted: bool = True, box: str = "") -> Outcome:
    """Step 8: what each kind of error does (the table in the spec). `counted` is
    whether this run already counted its try; one that failed before the SMTP call
    (the mailbox could not be reached) still counts, or it would be retried forever.
    `box`: the mailbox of a list it went from; a refused login or a used-up quota
    then pauses that box only (the bounce rate stays everyone's)."""
    if err.kind in (AUTH, REFUSED):
        if box:
            state.pause_box(box, err.kind, err.text, now)
            return Outcome("paused", item, _("mailbox %(box)s is paused: %(why)s")
                           % {"box": box, "why": err.text})
        state.pause(err.kind, err.text, now)
        return Outcome("paused", item, _("sending is paused: %(why)s") % {"why": err.text})
    if err.kind == QUOTA:
        if box:
            state.pause_box(box, QUOTA, err.text, now, until=next_window_start(now, settings))
            return Outcome("paused", item, _("mailbox %(box)s reached its daily quota "
                                             "(%(why)s); it resumes at the next window")
                           % {"box": box, "why": err.text})
        state.pause(QUOTA, err.text, now, until=next_window_start(now, settings))
        return Outcome("paused", item, _("the daily quota is reached (%(why)s); sending "
                                         "resumes at the next window") % {"why": err.text})
    if err.kind == RECIPIENT:
        return _fail_item(store, item, err, now, suppressed=True)
    if err.kind in (TOO_LARGE, ATTACHMENT):   # this mail, not the account: no pause, no suppression
        return _fail_item(store, item, err, now, suppressed=False)
    if not counted:
        item.send_tries += 1
    if item.send_tries >= MAX_TRIES:
        return _fail_item(store, item, err, now, suppressed=False,
                          prefix=_("gave up after %(count)s tries: ")
                          % {"count": item.send_tries})
    item.state, item.send_error = "queued", err.text
    item.queued = item.queued or now
    item.send_hash = item.send_hash or approval_hash(store, item)
    item.send_at = (now + timedelta(minutes=RETRY_MINUTES)).replace(second=0, microsecond=0)
    with store.lock:
        outreach.write_item(store.root, item)
        store.notify(f"outreach: retry {item.record} at {item.send_at:%H:%M}: {err.text}",
                     [item.path])
    return Outcome("retry", item, _("not sent (%(why)s); it will try again at %(when)s")
                   % {"why": err.text, "when": f"{item.send_at:%H:%M}"})


def _fail_item(store: Store, item, err: SendError, now: datetime, suppressed: bool,
               prefix: str = "") -> Outcome:
    """The item failed for good. A sequence's mail goes back to `planned` with its
    approval kept (the enrolment pauses, or stops after a bounce); everything else
    here (the suppression after a hard bounce) is the same for both."""
    item.state, item.send_error = "failed", prefix + err.text
    item.queued = item.send_at = None
    if item.enrolment:
        item.state = "planned"
    else:
        item.send_hash = ""
    paths = [item.path]
    if suppressed:
        company = store.get(item.company)
        contact = company.contacts.get(item.contact) if company is not None else None
        if contact is not None and valid_email(contact.email):
            try:
                suppress.add(store.root, contact.email, "bounced", now.strftime("%Y-%m-%d"),
                             item.id)
                paths.append(suppress.FILE)
            except suppress.SuppressError:
                pass
    with store.lock:
        outreach.write_item(store.root, item)
        store.notify(f"outreach: failed {item.record}: {err.text}", paths)
    if item.enrolment:
        from . import seqrun
        seqrun.after_hold(store, item.id, item.send_error, now)
    return Outcome("failed", item, item.send_error)


# ------------------------------------------------------------ send now, test


def send_now(store: Store, item_id: str, *, settings: SendSettings | None = None,
             now: datetime | None = None, smtp_factory=None, imap_factory=None,
             password: str | None = None, new_id=new_message_id) -> Outcome:
    """Send a ready item now: no window, no gap (a reply to interest should not wait
    for a slot), but it counts toward today's cap, and it is refused while sending
    is off or paused. It runs the same guards and the same send-and-log steps as
    the worker."""
    config = load_config(store.root)
    refuse_password_override(config, password)
    settings = settings or settings_from_config(config)
    now = now or store.now()
    item = outreach._refresh(store, item_id)
    if item.enrolment:
        from . import seqrun
        if not seqrun.may_send_now(store, item):
            outreach.refuse_sequence_item(item, _("it goes out on its own day; only a manual "
                                                  "email step that is due can be sent now"))
    if not settings.enabled:
        raise outreach.OutreachError(_("sending is off: turn it on in Settings > Sending"))
    if settings.missing:
        raise outreach.OutreachError(settings.missing)
    state = SendState.load(store.root)
    if settings.paused:
        raise outreach.OutreachError(_("sending is paused (the Pause button); "
                                       "resume it first"))
    if state.is_paused(now):
        raise outreach.OutreachError(_("sending is paused: %(why)s") % {"why": state.message})
    from . import mailboxes
    roster = mailboxes.load(config, settings)
    if roster.implicit:
        count, cap = cap_status(store, settings, now)
        if count >= cap:
            raise outreach.OutreachError(
                _("today's cap of %(cap)s is reached (%(count)s sent); it can go out "
                  "tomorrow, or raise the cap in Settings") % {"cap": cap, "count": count})
    else:
        # The same reasons the worker has, said instead of skipped. The cap is checked
        # again inside the lock (deliver), where nothing can send in between.
        _box, gone, stop = box_check(store, item, roster, settings, state, now)
        if gone or stop:
            raise outreach.OutreachError(
                stop + (_("; it can go out tomorrow, or raise the cap in Settings")
                        if "cap of" in stop else "") if stop else gone)
    try:
        with SendLock(store.root, wait=SEND_NOW_WAIT):
            return deliver(store, item_id, settings=settings, now=now, scheduled=False,
                           smtp_factory=smtp_factory, imap_factory=imap_factory,
                           password=password, config=config, state=None, new_id=new_id,
                           roster=roster)       # the state read again inside the lock
    except SendBusy as exc:
        raise outreach.OutreachError(str(exc)) from exc


@dataclass
class ProbeResult:
    ok: bool
    lines: list

    def text(self) -> str:
        return " ".join(self.lines)


def probe_settings(config: dict, box_id: str = "") -> tuple[SendSettings | None, str, str]:
    """(settings, box id, why not) for a test or a login check: the mailbox named, by
    default the heir of a mailboxes list (or the one mailbox there is without one).
    The box id is "" without a list."""
    from . import mailboxes
    base = settings_from_config(config)
    roster = mailboxes.load(config, base)
    if roster.implicit:
        if box_id in ("", mailboxes.DEFAULT_ID):
            return base, "", ""
        return None, "", _("config.toml has no mailboxes list, so there is no mailbox "
                           "%(box)s") % {"box": box_id}
    box = roster.get(box_id) if box_id else roster.get(roster.heir)
    if box is None:
        if box_id:
            known = ", ".join(roster.ids) or "none"
            return None, "", _("there is no mailbox %(box)s in config.toml "
                               "(known: %(known)s)") % {"box": box_id, "known": known}
        return None, "", mailboxes.problem_line(roster) or _("the mailboxes list has no heir")
    return mailboxes.settings_for(base, box), box.id, ""


def send_test(root: Path | str, config: dict | None = None, *, smtp_factory=None,
              imap_factory=None, password: str | None = None, now: datetime | None = None,
              to: str = "", box_id: str = "") -> ProbeResult:
    """Settings > Sending > Send a test to myself: log in to SMTP and IMAP and mail
    one line to the owner. A failure shows the server's exact reply. A passing
    test is what ends an auth pause. `box_id`: the mailbox of a list to test (by
    default the heir); a passing test ends that mailbox's login pause."""
    config = config if config is not None else load_config(root)
    refuse_password_override(config, password)
    settings, box_id, problem = probe_settings(config, box_id)
    if settings is None:
        return ProbeResult(False, [_("The test failed: %(problem)s") % {"problem": problem}])
    now = now or datetime.now()
    lines: list[str] = []
    if settings.missing:
        return ProbeResult(False, [settings.missing])
    target = normalise_email(to or config.get("owner_email") or settings.from_addr)
    try:
        pw = password or get_password(settings, root)
        msg = EmailMessage()
        msg["From"] = formataddr((settings.owner_name, settings.from_addr)) \
            if settings.owner_name else settings.from_addr
        msg["To"] = target
        msg["Subject"] = "Hermit CRM: sending works"
        msg["Date"] = format_datetime(now.astimezone())
        msg["Message-ID"] = new_message_id(settings.domain)
        msg.set_content("This is the test from Settings > Sending in Hermit CRM. If you can "
                        "read it, the app password and the SMTP settings are right.\n")
        conn = connect(settings, pw, smtp_factory)
        try:
            conn.send_message(msg)
        except BaseException as exc:
            raise classify_smtp(exc) from exc
        finally:
            _quit(conn)
        sent_line = _("Test mail sent to %(to)s through %(host)s.") % {
            "to": target, "host": settings.smtp_host}
        lines.append((_("Mailbox %(box)s (%(addr)s): ") % {
            "box": box_id, "addr": settings.from_addr} if box_id else "") + sent_line)
    except SendError as err:
        return ProbeResult(False, [_("The test failed: %(problem)s") % {"problem": err.text}])
    if settings.imap_host:
        try:
            with Mailbox(settings, pw, imap_factory) as box:
                note = "" if box.folders.get("sent") else _(
                    " (no folder flagged \\Sent: a send that may have gone out cannot be "
                    "double-checked)")
                lines.append(_("IMAP login to %(host)s works%(note)s.")
                             % {"host": settings.imap_host, "note": note})
        except SendError as err:
            return ProbeResult(False, [*lines, _("IMAP failed, so the reply guard cannot "
                                                "run: %(error)s") % {"error": err.text}])
    state = SendState.load(root)
    if state.resume(kinds=(AUTH, REFUSED, "state")):
        lines.append(_("Sending was paused by a login problem; it can run again."))
    if box_id and state.resume_box(box_id, kinds=(AUTH, REFUSED)):
        lines.append(_("Mailbox %(box)s was paused by a login problem; it can run again.")
                     % {"box": box_id})
    return ProbeResult(True, lines)


def login_check(root: Path | str, config: dict | None = None, *, smtp_factory=None,
                imap_factory=None, password: str | None = None,
                box_id: str = "", env=None, runner=subprocess.run,
                platform=None) -> list[tuple[str, str, str]]:
    """For doctor: log in to SMTP and IMAP without sending anything. Rows of
    (name, status, detail) with status ok/warn/fail. `box_id`: the mailbox of a list
    (by default the heir). `env`, `runner`, `platform`: where its app password is
    looked up (doctor's seams)."""
    config = config if config is not None else load_config(root)
    refuse_password_override(config, password)
    settings, box_id, problem = probe_settings(config, box_id)
    if settings is None:
        return [("smtp login", "fail", problem)]
    if settings.missing:
        return [("smtp login", "fail", settings.missing)]
    rows = []
    try:
        pw = password or get_password(settings, root, env=env, runner=runner,
                                      platform=platform)
        _quit(connect(settings, pw, smtp_factory))
        rows.append(("smtp login", "ok", f"{settings.smtp_user} on {settings.smtp_host}"))
    except SendError as err:
        return [("smtp login", "fail", err.text)]
    if settings.imap_host:
        try:
            with Mailbox(settings, pw, imap_factory):
                pass
            rows.append(("send imap login", "ok", f"{settings.smtp_user} on {settings.imap_host}"))
        except SendError as err:
            rows.append(("send imap login", "fail", err.text))
    return rows


# ------------------------------------------------------------------ banner

_BANNER_WAYS = {
    AUTH: "Nothing is retried until Send a test passes in Settings > Sending.",
    REFUSED: "Nothing is retried until Send a test passes in Settings > Sending.",
    QUOTA: "It resumes by itself at the next sending window.",
    "bounces": "This is a list-quality problem: look at the bounced addresses, then press "
               "Resume on the Outreach page.",
    "state": "Press Resume on the Outreach page."}
_BOX_WAYS = {
    AUTH: "Its mail waits until Send a test for it passes in Settings > Sending; the "
          "other mailboxes go on.",
    REFUSED: "Its mail waits until Send a test for it passes in Settings > Sending; the "
             "other mailboxes go on.",
    QUOTA: "It resumes by itself at the next sending window; the other mailboxes go on."}


def send_banner(root: Path | str, config: dict, now: datetime) -> dict | None:
    """The red banner on every page when sending stopped by itself (a login that
    fails, the daily quota, a bounce spike): the server's own words, and the way
    out. With a mailboxes list also when one mailbox stopped (`box` names it); a
    mailbox paused in config.toml was paused on purpose and has no banner."""
    if not config.get("send_enabled"):
        return None
    state = SendState.load(root)
    if state.is_paused(now):
        way = {
            AUTH: _("Nothing is retried until Send a test passes in Settings > Sending."),
            REFUSED: _("Nothing is retried until Send a test passes in Settings > Sending."),
            QUOTA: _("It resumes by itself at the next sending window."),
            "bounces": _("This is a list-quality problem: look at the bounced addresses, then "
                         "press Resume on the Outreach page."),
            "state": _("Press Resume on the Outreach page.")}.get(state.kind, "")
        return {"kind": state.kind, "message": state.message, "box": "", "way": way}
    if "mailboxes" not in config or not state.boxes:
        return None
    from . import mailboxes
    roster = mailboxes.load(config)
    stopped = [(b, state.box_paused(b.id, now)) for b in roster.boxes]
    stopped = [(b, why) for b, why in stopped if why]
    if not stopped:
        return None
    box, why = stopped[0]
    kind = state.boxes[box.id].get("kind", "")
    others = [b.id for b, _ in stopped[1:]]
    message = f"{box.from_addr}: {why}" + (
        _(" (paused too: mailbox %(boxes)s)") % {"boxes": ", ".join(others)}
        if others else "")
    way = {
        AUTH: _("Its mail waits until Send a test for it passes in Settings > Sending; the "
                "other mailboxes go on."),
        REFUSED: _("Its mail waits until Send a test for it passes in Settings > Sending; "
                   "the other mailboxes go on."),
        QUOTA: _("It resumes by itself at the next sending window; the other mailboxes "
                 "go on.")}.get(kind, "")
    return {"kind": kind, "message": message, "box": box.id, "way": way}
