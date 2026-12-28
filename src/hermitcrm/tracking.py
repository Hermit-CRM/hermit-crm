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

"""Open tracking (sequences spec 6.14): off by default, twice.

A sequence's email is tracked only when all of these hold: `tracking_enabled` and
`tracking_understood` in config.toml (the Settings tick), `track_opens = true` on
its sequence, the company's country is known and not in `tracking_block_countries`,
and its sending domain has a relay in `tracking_hosts`. Anything else: no token,
no HTML part, no request. With tracking off, nothing in this module reads a
secret or opens a connection.

The relay is the user's own (relay/PROTOCOL.md): the mail carries a 1x1 image
`<relay>/o/<token>.gif`, and `pull` asks the relay for the events every 15 minutes
from the send job. Opens are shown and never acted on.
"""

from __future__ import annotations

import json
import logging
import re
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlparse

from .models import ISO_3166_ALPHA2, normalise_country

logger = logging.getLogger("hermitcrm.tracking")

# The keys in config.toml. None of them is in DEFAULT_CONFIG, so a new folder's
# config.toml keeps its bytes; agents never write them (AGENT_SEND_RULES).
ENABLED, UNDERSTOOD, HOSTS, BLOCK = ("tracking_enabled", "tracking_understood",
                                     "tracking_hosts", "tracking_block_countries")
KEYS = (ENABLED, UNDERSTOOD, HOSTS, BLOCK)
SECRET = "tracking_secret"              # secrets.NAMES: .secrets.toml or the OS store
KEYCHAIN_SERVICE = "hermitcrm-tracking"
KEYCHAIN_ACCOUNT = "relay"
# Every EU and EEA country plus Switzerland and the UK: a pixel needs consent there
# (ePrivacy Directive art. 5(3) and its national laws), so by default only contacts
# elsewhere are tracked. Wider than the spec's first list, on purpose.
DEFAULT_BLOCK = ("AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "ES", "FI", "FR", "GR",
                 "HR", "HU", "IE", "IS", "IT", "LI", "LT", "LU", "LV", "MT", "NL", "NO",
                 "PL", "PT", "RO", "SE", "SI", "SK", "CH", "GB")
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
_DOMAIN = re.compile(r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")


@dataclass(frozen=True)
class Tracking:
    """The tracking settings of config.toml, read once. `on` is what counts."""
    enabled: bool = False
    understood: bool = False
    hosts: dict = field(default_factory=dict)       # sending domain -> relay base URL
    block: frozenset = frozenset(DEFAULT_BLOCK)
    problems: tuple = ()
    # False while the block list holds an entry that is not a country code (`EU`,
    # `Germany`): it would block nothing, so then no mail is tracked (fail closed).
    block_ok: bool = True

    @property
    def on(self) -> bool:
        """Switched on, the risk understood, and at least one relay."""
        return self.enabled and self.understood and bool(self.hosts)

    def relay_for(self, domain: str) -> str:
        return self.hosts.get((domain or "").strip().lower(), "") if self.on else ""


def relay_problem(url: str) -> str:
    """'' when `url` can be a relay's base address, else why not: https only (http
    only on this computer), a host, no query, no user name or password."""
    try:
        parsed = urlparse(url)
        host = parsed.hostname or ""
        parsed.port                       # noqa: B018  (raises on a bad port)
    except ValueError:
        return f"{url!r} is not a web address"
    if parsed.scheme == "http" and host in LOCAL_HOSTS:
        pass
    elif parsed.scheme != "https":
        return f"{url!r}: a relay is reached over https (http only on localhost)"
    if not host:
        return f"{url!r} has no host name"
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        return f"{url!r}: give only the address, without a user, a query or a #"
    return ""


def clean_domain(value) -> str:
    domain = str(value or "").strip().lower().rstrip(".")
    return domain if _DOMAIN.match(domain) else ""


def country_code(value) -> str:
    """The ISO 3166 code of a block-list entry (`uk` is `GB`, like company files),
    '' when it is not one: `EU`, `Germany`, a number, an empty entry."""
    if not isinstance(value, str):
        return ""
    code = normalise_country(value)
    return code if code in ISO_3166_ALPHA2 else ""


def block_list(raw) -> tuple[frozenset, list]:
    """`tracking_block_countries` as codes, and the entries that are not codes."""
    values = raw if isinstance(raw, (list, tuple)) else []
    codes = [(v, country_code(v)) for v in values]
    return frozenset(c for _, c in codes if c), [v for v, c in codes if not c]


def from_config(config: dict | None) -> Tracking:
    """The settings; a value that cannot be used is left out and named in `problems`
    (a host that is not https, a domain that is not one)."""
    c = config or {}
    problems: list[str] = []
    hosts: dict[str, str] = {}
    raw = c.get(HOSTS)
    if raw is not None and not isinstance(raw, dict):
        problems.append(f"{HOSTS} is a table: sending domain = relay address")
    for key, value in (raw.items() if isinstance(raw, dict) else []):
        domain = clean_domain(key)
        url = str(value or "").strip().rstrip("/")
        why = relay_problem(url) if domain else f"{key!r} is not a domain name"
        if why:
            problems.append(f"{HOSTS}: {why}")
            continue
        hosts[domain] = url
    block, bad = block_list(c[BLOCK]) if BLOCK in c else (frozenset(DEFAULT_BLOCK), [])
    if BLOCK in c and not isinstance(c[BLOCK], (list, tuple)):
        problems.append(f"{BLOCK} is a list of country codes; using the default")
        block = frozenset(DEFAULT_BLOCK)
    if bad:
        problems.append(f"{BLOCK}: {', '.join(repr(v) for v in bad)} "
                        f"{'is not a country code' if len(bad) == 1 else 'are not country codes'}"
                        " (ISO 3166, e.g. DE; EU and EEA are not codes): no mail is tracked "
                        "until the list is fixed")
    return Tracking(enabled=c.get(ENABLED) is True, understood=c.get(UNDERSTOOD) is True,
                    hosts=hosts, block=block, problems=tuple(problems), block_ok=not bad)


def status_line(config: dict | None) -> tuple[str, str]:
    """(level, text) for doctor's one line: "ok" or "warn". Reads config only: no
    request and no secret lookup (the secret is checked by `doctor_line`)."""
    t = from_config(config)
    if not t.enabled:
        return "ok", "off"
    if not t.understood:
        return "warn", ("switched on, but the risk is not ticked as understood "
                        "(Settings > Sending > Open tracking), so it stays off")
    if not t.hosts:
        return "warn", "switched on, but no relay is set (tracking_hosts), so it stays off"
    if not t.block_ok:
        return "warn", (f"switched on, but {BLOCK} has an entry that is not a country code, "
                        "so no mail is tracked until it is fixed")
    return "ok", "on: " + ", ".join(f"{d} via {u}" for d, u in sorted(t.hosts.items()))


def secret(root, *, env=None, runner=None, platform=None) -> str:
    """The relay secret ('' when none): the environment, .secrets.toml, then the OS
    store. Only called while tracking is on."""
    import subprocess

    from . import secrets
    return secrets.get(SECRET, root, {"tracking_keychain_service": KEYCHAIN_SERVICE},
                       account=KEYCHAIN_ACCOUNT, env=env, runner=runner or subprocess.run,
                       platform=platform)


# ---------------------------------------------------------------- the mail

TOKEN = re.compile(r"^[0-9a-f]{32}$")


def new_token() -> str:
    """A random 128-bit token: it names no person and no address."""
    import secrets as random
    return random.token_hex(16)


def sending_domain(store, item, config: dict) -> str:
    """The domain of the From address an email item goes from (its mailbox's)."""
    from . import mailboxes, send
    settings = send.settings_from_config(config)
    roster = mailboxes.load(config, settings)
    if roster.implicit:
        return settings.domain
    box = mailboxes.item_box(roster, item, mailboxes.sent_map(store), store)
    return mailboxes.settings_for(settings, box).domain if box is not None else ""


def applies(store, item, config: dict | None, *, domain: str | None = None) -> str:
    """The relay a mail is tracked through, '' when it is not tracked. Tracking on
    (switch, tick and relays), an email of a sequence whose enrolment exists and
    whose sequence has `track_opens = true`, a company with a country not in the
    block list, and a relay for the sending domain (`domain`, else worked out from
    the item's mailbox). Asked when the item is queued and again when it is sent."""
    t = from_config(config)
    if not t.on or not t.block_ok or item.channel != "email" or not item.enrolment:
        return ""
    from . import enrolments, sequences
    e = enrolments.get(store.root, item.enrolment)
    if e is None:
        return ""
    seq = sequences.load(store.root, config).get(e.sequence)
    if seq is None or not seq.track_opens:
        return ""
    company = store.get(item.company)
    country = normalise_country(company.country) if company is not None else ""
    if not country or country in t.block:
        return ""
    return t.relay_for(sending_domain(store, item, config) if domain is None else domain)


def token_for(store, item, config: dict | None) -> str:
    """A new token when the mail is to be tracked (`applies`), else ''. Never raises:
    a problem leaves the mail untracked."""
    try:
        return new_token() if applies(store, item, config) else ""
    except Exception:
        logger.exception("open tracking for %s could not be checked; not tracked", item.id)
        return ""


def pixel_url(relay: str, token: str) -> str:
    """`<relay>/o/<token>.gif`, or '' without a relay or with a malformed token."""
    if not relay or not TOKEN.match(token or ""):
        return ""
    return f"{relay.rstrip('/')}/o/{token}.gif"


def html_part(body: str, pixel: str) -> str:
    """The HTML part of a tracked mail: the approved text, escaped, a paragraph per
    block between blank lines and <br> for a single line break, then the image.
    No link and nothing else."""
    import html
    blocks = [b for b in re.split(r"\n(?:[ \t]*\n)+", body.replace("\r\n", "\n").strip("\n")) if b]
    paras = "".join(f"<p>{html.escape(b).replace(chr(10), '<br>' + chr(10))}</p>\n"
                    for b in blocks)
    return (f"<html><body>\n{paras}<img src=\"{html.escape(pixel)}\" width=\"1\" "
            "height=\"1\" alt=\"\">\n</body></html>\n")


# ---------------------------------------------------------------- pulling

PULL_EVERY_MINUTES = 15     # the send job asks the relays at most this often
HUMAN_AFTER_MINUTES = 3     # an open sooner after sending is a scanner, not a person
SKEW_MINUTES = 2            # a relay clock further off than this is reported
TIMEOUT = 5.0               # per relay; the pull runs after the tick's send
MAX_BYTES = 4 * 1024 * 1024
CLASSES = ("apple-proxy", "google-proxy", "other")
_MINUTE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")
_STAMP = "%Y-%m-%dT%H:%M"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """The relay answers itself or not at all: a redirect would carry the secret's
    request somewhere else, so it is refused."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code,
                                     "it answered with a redirect, which is not followed",
                                     headers, fp)


def _open(request, timeout: float):
    return urllib.request.build_opener(_NoRedirect()).open(request, timeout=timeout)


def _minute(value) -> datetime | None:
    text = str(value or "")
    if not _MINUTE.match(text):
        return None
    try:
        return datetime.strptime(text, _STAMP)
    except ValueError:
        return None


def _utc(local: datetime) -> datetime:
    """A naive local time (every item date) as UTC."""
    return local.astimezone(timezone.utc).replace(tzinfo=None)


def _local(utc: datetime) -> datetime:
    """A naive UTC minute (the relay's) as naive local time, to the minute."""
    return utc.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None, second=0,
                                                                  microsecond=0)


def pull_due(root, config: dict | None, now: datetime, state=None) -> bool:
    """Is it time to ask the relays? Only while tracking is on, at most every 15
    minutes (the stamp is in the send state), and only when some item has a token.
    With none yet the stamp is written all the same, so the outreach files are not
    scanned again for 15 minutes. Reads no secret."""
    if not from_config(config).on:
        return False
    if state is None:
        from .send import SendState
        state = SendState.load(root)
    last = _minute(state.tracking.get("pulled"))
    if last is not None and last <= now < last + timedelta(minutes=PULL_EVERY_MINUTES):
        return False
    if any_token(root):
        return True
    state.set_tracking(pulled=now.strftime(_STAMP))     # nothing to ask about yet
    return False


def any_token(root) -> bool:
    """Cheap: does any outreach item carry a tracking token? Only the front matter
    is looked at, and the scan stops at the first. Without one there is nothing to
    ask a relay about, so nothing is asked."""
    from . import outreach
    folder = outreach.outreach_dir(root)
    # Newest first (the file names start with the date): a token is most likely there.
    for path in sorted(folder.glob("*.md"), reverse=True) if folder.is_dir() else []:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, ValueError):
            continue
        if "\ntrack_token: " in text.split("\n---", 1)[0]:
            return True
    return False


def _host(relay: str) -> str:
    return urlparse(relay).hostname or relay


def _fetch(opener, relay: str, cursor: str, key: str) -> dict:
    url = f"{relay}/events?after={quote(cursor, safe='')}"
    if relay_problem(relay):                  # checked when read; once more before a request
        raise ValueError(relay_problem(relay))
    request = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {key}", "Accept": "application/json",
        "User-Agent": "hermitcrm-tracking"})
    with opener(request, timeout=TIMEOUT) as response:
        raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("the answer is too large")
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("events"), list):
        raise ValueError("the answer is not the relay protocol (no events list)")
    return data


def _why(exc: BaseException) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code == 401:
            return "it refused the secret (401): save the relay's secret again in Settings"
        return f"HTTP {exc.code} {exc.reason}"
    if isinstance(exc, urllib.error.URLError):
        return f"cannot be reached: {exc.reason}"
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return f"no answer within {TIMEOUT:.0f} seconds"
    if isinstance(exc, (ValueError, UnicodeDecodeError)):
        return f"a broken answer: {exc}"
    return f"{type(exc).__name__}: {exc}"


def _events(data: dict) -> list[tuple[str, datetime, str]]:
    """(token, UTC minute, class) of the well-formed events; the rest is dropped."""
    out = []
    for raw in data.get("events") or []:
        if not isinstance(raw, dict):
            continue
        token, when, kind = str(raw.get("token") or ""), _minute(raw.get("time")), \
            str(raw.get("class") or "")
        if TOKEN.match(token) and when is not None and kind in CLASSES:
            out.append((token, when, kind))
    return out


def count(item, events) -> bool:
    """Count an item's events into `opens`, `opened` and `open_last`; True when
    something changed. Likely human: not Apple's proxy, and a full 3 minutes after
    the mail was sent: both are minutes (in UTC), so the event's minute must be
    later than the send's minute + 3 (an event dated before the send is a scanner
    too). Only an event newer than `open_last` counts, so an event seen
    twice (a replay, a lost cursor) is never counted twice."""
    if item.sent is None:
        return False
    first = _utc(item.sent) + timedelta(minutes=HUMAN_AFTER_MINUTES)
    changed = False
    for _, when, kind in sorted(events, key=lambda e: e[1]):
        if kind == "apple-proxy" or when <= first:
            continue
        local = _local(when)
        if item.open_last is not None and local <= item.open_last:
            continue
        item.opens += 1
        item.opened = item.opened or local
        item.open_last = local
        changed = True
    return changed


def pull(store, config: dict | None, now: datetime, *, opener=None, state=None, env=None,
         runner=None, platform=None) -> list[str]:
    """Ask every relay for its new events and count them on the items: the report
    lines. Nothing while tracking is off. A relay that cannot be read is one line,
    and the next relay and the rest of the tick go on. One commit when an item
    changed; the cursors and the stamp are saved after it."""
    t = from_config(config)
    if not t.on:
        return []
    from . import outreach
    from .send import SendState
    root = store.root
    state = state if state is not None else SendState.load(root)
    stamp = now.strftime(_STAMP)
    key = secret(root, env=env, runner=runner, platform=platform)
    if not key:
        state.set_tracking(pulled=stamp)
        return ["open tracking: no relay secret is saved (Settings > Sending > Open "
                "tracking); opens are not read"]
    opener = opener or _open
    cursors = dict(state.tracking.get("cursors") or {})
    lines: list[str] = []
    skews: list[str] = []
    found: dict[str, list] = {}
    for relay in sorted(set(t.hosts.values())):
        host = _host(relay)
        try:
            data = _fetch(opener, relay, cursors.get(relay, ""), key)
        except Exception as exc:          # the relay is down or broken: the tick goes on
            why = _why(exc)               # one line, in the report only
            lines.append(f"open tracking: {host} could not be read ({why}); "
                         "trying again at the next pull")
            continue
        for token, when, kind in _events(data):
            found.setdefault(token, []).append((token, when, kind))
        relay_now = _minute(data.get("now"))
        if relay_now is not None:
            off = (relay_now - _utc(now)).total_seconds() / 60
            if abs(off) > SKEW_MINUTES:
                text = (f"the clock of {host} is {abs(off):.0f} minutes "
                        f"{'ahead of' if off > 0 else 'behind'} this computer's; opens are "
                        "dated by the relay's clock")
                skews.append(text)
                lines.append(f"open tracking: {text}")
        cursor = str(data.get("cursor") or "")
        if _minute(cursor) is not None:
            cursors[relay] = cursor
    changed = []
    if found:
        with store.lock:
            for item in outreach.items(root):
                if item.track_token in found and item.channel == "email" \
                        and count(item, found[item.track_token]):
                    outreach.write_item(root, item)
                    changed.append(item)
            if changed:
                n = sum(1 for _ in changed)
                store.notify(f"tracking: opens on {n} email{'s' if n != 1 else ''}",
                             [i.path for i in changed])
    if changed:
        lines.append(f"open tracking: new opens on {len(changed)} "
                     f"email{'s' if len(changed) != 1 else ''}")
    state.set_tracking(pulled=stamp, cursors=cursors, skew="; ".join(skews))
    return lines


# ---------------------------------------------------------------- showing it


def opens_line(items, today) -> str:
    """"Opened 3 times, last today 10:12" over the given items ("Opened once, ...");
    '' without opens, so nothing is shown."""
    from . import dateformat
    from .i18n import gettext as _, ngettext
    items = [i for i in items if i is not None and i.opens > 0 and i.open_last is not None]
    total = sum(i.opens for i in items)
    if not total:
        return ""
    last = max(i.open_last for i in items)
    days = (today - last.date()).days
    day = _("today") if days == 0 else _("yesterday") if days == 1 else dateformat.fmt(last)
    return ngettext("Opened once, %(when)s", "Opened %(count)s times, last %(when)s",
                    total) % {"count": total, "when": f"{day} {last:%H:%M}"}
