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

"""The sending mailboxes (sequences design 6.8): the ``mailboxes`` list in config.toml.

Each entry is one Gmail mailbox mail can go out from::

    mailboxes = [{id = "a", from = "kim@example.com", smtp_user = "kim@example.com",
                  smtp_host = "smtp.gmail.com", imap_host = "imap.gmail.com", heir = true}]

``load(config)`` reads the list into a ``Roster``. Without the key the roster is one
implicit box, ``default``, built from the ``send_*`` settings, and everything works as
before. ``settings_for(base, box)`` turns a box into the ``SendSettings`` the send path
already uses, and ``secret_name(id)`` names its app password (``send_password_<id>``).

A mistake in the list (a repeated id, no heir, a ``from`` that is not in my_addresses)
goes in ``Roster.problems``; the box concerned is left out, and whoever sends refuses to
while there are problems. Reading mail is not stopped by them.

The heir is the box marked ``heir = true``: mail and enrolments with an empty mailbox
or ``default`` that are not sent yet go from it, and it does not move when ``send_from``
changes. Mail already sent with an empty mailbox went out before the list, from the
``send_*`` account: it belongs to the box on that account (``Roster.pre_list``), or to
no box when there is none (``sent_by``).

For the planner: ``sent_map(store)`` says which box sent each logged email,
``item_box`` which box a queued item goes from, ``usable`` whether a box may send now,
and ``plan_configs`` gives the planner one PlanConfig per usable box (None without a
list: the planner then works as it always did).
"""

from __future__ import annotations

import dataclasses
import re
from dataclasses import dataclass

from datetime import datetime, timedelta

from . import outreach, send, sendplan
from .models import normalise_email, valid_email
from .store import load_config

DEFAULT_ID = "default"
DEFAULT_POOL = "main"
# Keep equal to the id part of secrets.BOX_NAME (send_password_<id>).
ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,23}$")
ENTRY_KEYS = frozenset({"id", "from", "name", "smtp_host", "smtp_port", "smtp_user",
                        "imap_host", "pool", "daily_cap", "ramp", "paused", "heir"})


@dataclass(frozen=True)
class Box:
    id: str
    from_addr: str
    name: str
    smtp_host: str
    smtp_port: int
    smtp_user: str
    imap_host: str
    pool: str
    daily_cap: int
    ramp: tuple[int, ...]
    paused: bool
    heir: bool


@dataclass(frozen=True)
class Roster:
    boxes: tuple[Box, ...]
    implicit: bool = False
    heir: str = ""
    problems: tuple[str, ...] = ()
    # The box on the send_* account (same_account), which sent what went out before the
    # list; "" when no box of the list is that account. The implicit box: itself.
    pre_list: str = ""

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(b.id for b in self.boxes)

    def get(self, id: str) -> Box | None:
        return next((b for b in self.boxes if b.id == id), None)

    def resolve(self, mailbox: str) -> Box | None:
        """The box an item's `mailbox` names; '' and 'default' are the heir. None when
        it names nothing (the item is held, never sent from another address)."""
        mailbox = str(mailbox or "").strip()
        if mailbox in ("", DEFAULT_ID):
            return self.get(self.heir) if self.heir else None
        return self.get(mailbox)

    def pool(self, name: str) -> list[Box]:
        return [b for b in self.boxes if b.pool == name]


def secret_name(box_id: str) -> str:
    return f"send_password_{box_id}"


def implicit_box(base: send.SendSettings) -> Box:
    return Box(DEFAULT_ID, base.from_addr, base.owner_name, base.smtp_host, base.smtp_port,
               base.smtp_user, base.imap_host, DEFAULT_POOL, base.daily_cap, base.ramp,
               base.paused, True)


def _int(entry: dict, key: str, default: int, low: int = 0) -> int:
    raw = entry.get(key)
    if raw is None or raw == "":
        return default
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < low:
        raise ValueError(f"{key} must be a whole number of {low} or more")
    return raw


def _text(entry: dict, key: str, default: str) -> str:
    raw = entry.get(key)
    return default if raw is None else str(raw).strip()


def _parse(entry: dict, base: send.SendSettings) -> Box:
    """One entry as a Box; ValueError says what is wrong with it."""
    from_addr = normalise_email(str(entry.get("from") or ""))
    if not valid_email(from_addr):
        raise ValueError(f"from {entry.get('from')!r} is not an email address")
    ramp = entry.get("ramp")
    if ramp is None:
        ramp_t = base.ramp
    elif (isinstance(ramp, list)
          and all(isinstance(n, int) and not isinstance(n, bool) and n >= 0 for n in ramp)):
        ramp_t = tuple(ramp)
    else:
        raise ValueError("ramp must be a list of whole numbers")
    paused, heir = entry.get("paused", False), entry.get("heir", False)
    if not isinstance(paused, bool) or not isinstance(heir, bool):
        raise ValueError("paused and heir must be true or false")
    pool = _text(entry, "pool", DEFAULT_POOL) or DEFAULT_POOL
    return Box(
        id=str(entry.get("id") or ""), from_addr=from_addr,
        name=" ".join(_text(entry, "name", base.owner_name).split()),
        smtp_host=_text(entry, "smtp_host", base.smtp_host) or base.smtp_host,
        smtp_port=_int(entry, "smtp_port", base.smtp_port, 1),
        smtp_user=normalise_email(_text(entry, "smtp_user", from_addr)) or from_addr,
        imap_host=_text(entry, "imap_host", base.imap_host),
        pool=pool, daily_cap=_int(entry, "daily_cap", base.daily_cap), ramp=ramp_t,
        paused=paused, heir=heir)


def load(config: dict, base: send.SendSettings | None = None) -> Roster:
    """The roster in config. No `mailboxes` key: one implicit box, no problems."""
    config = config or {}
    base = base if base is not None else send.settings_from_config(config)
    if "mailboxes" not in config:
        return Roster((implicit_box(base),), implicit=True, heir=DEFAULT_ID,
                      pre_list=DEFAULT_ID)
    raw = config["mailboxes"]
    if not isinstance(raw, list):
        return Roster((), problems=("mailboxes must be a list of tables, one per mailbox",))
    problems: list[str] = []
    boxes: list[Box] = []
    mine = set(base.my_addresses)
    heirs: list[str] = []
    for n, entry in enumerate(raw, 1):
        if not isinstance(entry, dict):
            problems.append(f"entry {n} is not a table with an id and a from address")
            continue
        label = f"entry {n} ({entry.get('id')!r})" if entry.get("id") else f"entry {n}"
        if entry.get("heir") is True:
            heirs.append(str(entry.get("id") or n))
        bid = entry.get("id")
        if not isinstance(bid, str) or not ID_PATTERN.match(bid):
            problems.append(f"{label}: the id must be lowercase letters, digits or _, "
                            "starting with a letter, at most 24 long")
            continue
        if bid == DEFAULT_ID:
            problems.append(f"{label}: 'default' is the name of the heir, not an id")
            continue
        unknown = sorted(str(k) for k in entry if k not in ENTRY_KEYS)
        if unknown:
            problems.append(f"{label}: {', '.join(unknown)} is not a mailbox setting "
                            f"(known: {', '.join(sorted(ENTRY_KEYS))})")
            continue
        try:
            parsed = _parse(entry, base)
        except ValueError as exc:
            problems.append(f"{label}: {exc}")
            continue
        if parsed.from_addr not in mine:
            problems.append(f"{label}: {parsed.from_addr} is not one of my_addresses; add it")
            continue
        for other in boxes:
            if other.id == bid:
                problems.append(f"{label}: the id {bid!r} is used twice")
            elif other.from_addr == parsed.from_addr:
                problems.append(f"{label}: {parsed.from_addr} is the from address of "
                                f"{other.id!r} too")
            elif other.smtp_user == parsed.smtp_user:
                problems.append(f"{label}: the smtp_user {parsed.smtp_user} is used by "
                                f"{other.id!r} too")
            else:
                continue
            break
        else:
            boxes.append(parsed)
    if not raw:
        problems.append("the list is empty; remove the key, or add a mailbox marked heir = true")
    elif not heirs:
        problems.append("no mailbox is marked heir = true; the heir takes mail that names "
                        "no mailbox")
    elif len(heirs) > 1:
        problems.append(f"more than one mailbox is marked heir = true ({', '.join(heirs)}); "
                        "exactly one is")
    heir = heirs[0] if len(heirs) == 1 and any(b.id == heirs[0] for b in boxes) else ""
    pre_list = next((b.id for b in boxes if same_account(b, base)), "")
    return Roster(tuple(boxes), implicit=False, heir=heir, problems=tuple(problems),
                  pre_list=pre_list)


def settings_for(base: send.SendSettings, box: Box) -> send.SendSettings:
    """The SendSettings that send as this box. The implicit box is `base` itself."""
    if box.id == DEFAULT_ID:
        return base
    return dataclasses.replace(
        base, from_addr=box.from_addr, owner_name=box.name, smtp_host=box.smtp_host,
        smtp_port=box.smtp_port, smtp_user=box.smtp_user, imap_host=box.imap_host,
        daily_cap=box.daily_cap, ramp=box.ramp, mailbox=box.id, secret=secret_name(box.id),
        fallback_secret="send_password" if box.heir and same_account(box, base) else "")


# ------------------------------------------------------------------ planning


def sent_map(store, items=None) -> dict[str, str]:
    """{interaction id: mailbox} for every email the app sent: the `mailbox` of the
    outreach item whose `sent_with` is that interaction ("" = sent before the list:
    see `sent_by`). Built once
    per tick or replan and passed down. `items`: outreach.items already read."""
    rows = items if items is not None else outreach.items(store.root)
    return {i.sent_with: i.mailbox for i in rows if i.sent_with and i.channel == "email"}


# The mailbox of sent history from before the list when no box is on the send_* account:
# not an id (ids start with a letter), so it counts for no box's cap, ramp or gap, while
# the company spread, which looks at all the history, still sees it.
NO_BOX = "-"


def sent_by(roster: Roster, mailbox) -> str:
    """The box id a SENT email's `mailbox` stands for. "" and "default" went out before
    the list, from the send_* account: the box on that account (`Roster.pre_list`), else
    "" (no box of the list). Not for mail not sent yet: that goes from the heir."""
    mailbox = str(mailbox or "").strip()
    if mailbox in ("", DEFAULT_ID):
        return roster.pre_list
    return mailbox


def history_for(roster: Roster, sent) -> list[sendplan.Sent]:
    """The sent history with "" and "default" as the box on the send_* account, which
    so keeps the count and the ramp of what it sent before the list; with no box on that
    account as NO_BOX (no box's count, the company spread still). A new box starts at
    week 1 of its ramp."""
    return [dataclasses.replace(s, mailbox=sent_by(roster, s.mailbox) or NO_BOX)
            if s.mailbox in ("", DEFAULT_ID) else s for s in sent]


def _last_sender(company, sent_map: dict, contact: str = "",
                 roster: Roster | None = None) -> str | None:
    """The mailbox of the last email the app sent to this company (to `contact` when
    given); None when it sent none. With `roster`, mail from before the list is the box
    on the send_* account ("" when none is: `sent_by`)."""
    mine = [it for it in company.interactions
            if it.source == "outreach" and it.channel == "email" and it.direction == "out"
            and it.date is not None and (not contact or it.contact == contact)]
    if not mine:
        return None
    last = max(mine, key=lambda it: (it.date, it.id))
    box = sent_map.get(last.id, "")
    return sent_by(roster, box) if roster is not None else box


def wanted(item, sent_map: dict, store=None, roster: Roster | None = None) -> str:
    """The mailbox id an email item asks for, before it is looked up: its own
    `mailbox` when set; for a follow-up the box that sent the message it follows; for
    a reply to their reply the box that last wrote to that contact (else to the
    company); "" (the heir) for anything else. With `roster`, mail sent before the
    list is the box on the send_* account (`sent_by`), and with none on it the heir."""
    if str(item.mailbox or "").strip():
        return str(item.mailbox).strip()
    if item.follows:
        box = sent_map.get(item.follows, "")
        return sent_by(roster, box) if roster is not None else box
    if item.reply_to and store is not None:
        company = store.get(item.company)
        if company is not None:
            last = _last_sender(company, sent_map, item.contact, roster)
            if last is None:
                last = _last_sender(company, sent_map, roster=roster)
            return last or ""
    return ""


def item_box(roster: Roster, item, sent_map: dict, store=None) -> Box | None:
    """The box an email item goes from (see `wanted`). None when that names a box
    that is not in the list: the item is held, never sent from another address."""
    return roster.resolve(wanted(item, sent_map, store, roster))


GONE = ("its mailbox {} is not in config.toml any more; move it to another mailbox or add "
        "that one back")


# A try was written (a Message-ID) in a box that is gone: it may be out already.
GONE_TRIED = ("its mailbox {} is not in config.toml any more, and an earlier try to send it "
              "may already have gone out from that mailbox; look in its Sent folder before "
              "you move it to another mailbox or add that one back")
# A try written before the list, from send_from, and the box it resolves to now is another
# account, whose Sent folder cannot tell.
SENT_ELSEWHERE = ("an earlier try to send it may already have gone out from {}; look in that "
                  "mailbox's Sent folder before you send it again")


# The same without a mailboxes list: there is no other mailbox to move it to.
GONE_NO_LIST = ("its mailbox {} is not in config.toml any more, and without a mailboxes "
                "list there is no other mailbox to send it from; add that mailbox back "
                "(Settings > Sending > Mailboxes) or skip it")
GONE_TRIED_NO_LIST = ("its mailbox {} is not in config.toml any more, and an earlier try to "
                      "send it may already have gone out from that mailbox; look in its Sent "
                      "folder before you add that mailbox back (Settings > Sending > "
                      "Mailboxes) or skip it")


def gone(item, sent_map: dict, store=None, *, listed: bool = True) -> str:
    """Why an item whose mailbox resolves to nothing is held. `listed`: there is a
    mailboxes list (without one the item cannot be moved to another mailbox)."""
    name = wanted(item, sent_map, store) or DEFAULT_ID
    if not listed:
        return (GONE_TRIED_NO_LIST if item.message_id else GONE_NO_LIST).format(name)
    return (GONE_TRIED if item.message_id else GONE).format(name)


CHOSEN_AT_APPROVAL = "From: chosen when you approve (pool {})"


def from_line(config: dict, item, *, review_pool: str | None = None) -> str:
    """What a page says about where an email goes from, only where that is decided:
    "From <address> (mailbox <id>)" when the item names a box of the list;
    `review_pool` (an enrolment in review, not pinned yet): "chosen when you
    approve". "" for anything else, and always without a mailboxes list (the pages
    are then what they were)."""
    if "mailboxes" not in (config or {}) or item is None or item.channel != "email":
        return ""
    roster = load(config)
    if roster.implicit:
        return ""
    name = str(item.mailbox or "").strip()
    box = roster.get(name) if name else None
    if box is not None:
        return f"From {box.from_addr} (mailbox {box.id})"
    if not name and review_pool is not None:
        return CHOSEN_AT_APPROVAL.format(review_pool or DEFAULT_POOL)
    return ""


def same_account(box: Box, base: send.SendSettings) -> bool:
    """Is this box the account send_* names (the one mail went from before the list)?"""
    return (box.id == DEFAULT_ID
            or (box.smtp_user == base.smtp_user.lower()
                and box.smtp_host.lower() == base.smtp_host.lower()))


def problem_line(roster: Roster) -> str:
    """'' when the list is fine, else why nothing is sent (reading goes on)."""
    if not roster.problems:
        return ""
    return f"the mailboxes in config.toml have a problem: {roster.problems[0]}"


def login_paused(state: send.SendState, box_id: str, now: datetime) -> bool:
    """Is this box paused because its login (or its server) refused us? Such a box is
    not read either; a box paused in config.toml or for its quota still is."""
    entry = state.boxes.get(box_id) or {}
    return entry.get("kind") in (send.AUTH, send.REFUSED) and bool(state.box_paused(box_id, now))


def usable(box: Box, state: send.SendState, now: datetime) -> str:
    """'' when this box may send now, else why not. The implicit box's `paused` is the
    global Pause button, which is checked where it always was, not here."""
    if box.paused and box.id != DEFAULT_ID:
        return "paused in config.toml"
    return state.box_paused(box.id, now)


def plan_configs(roster: Roster, settings: send.SendSettings, state: send.SendState,
                 now: datetime) -> dict[str, sendplan.PlanConfig] | None:
    """{box id: PlanConfig} for the planner: the global window, days, gaps and grace
    with each box's cap and ramp. Only usable boxes are in it, so a paused box's items
    lose their time once and keep none (no new commit every tick). None without a
    list: one mailbox, as before."""
    if roster.implicit:
        return None
    base = settings.plan
    return {b.id: dataclasses.replace(base, daily_cap=b.daily_cap, ramp=b.ramp)
            for b in roster.boxes if not usable(b, state, now)}


# ------------------------------------------------------------------ pinning

LOAD_DAYS = 7           # the load of a box: its mail due in this many days, over its cap
PIN_STATES = ("planned", "ready", "queued", "failed")    # approved, not sent


def _company_box(store, roster: Roster, company: str, sent_map: dict,
                 exclude: str = "") -> str | None:
    """The mailbox a company already has: another running enrolment's, active or
    paused (an empty one is the heir's; one in review or preparing has no mailbox yet),
    else the one that last sent to it. None when it has neither."""
    from . import enrolments
    others = [e for e in enrolments.open_for(store.root, company)
              if e.id != exclude and e.state in ("active", "paused")]
    if others:      # the newest: approved last, then by id
        newest = max(others, key=lambda e: (e.approved or e.created or datetime.min, e.id))
        return newest.mailbox or DEFAULT_ID
    found = store.get(company)
    if found is None:
        return None
    last = _last_sender(found, sent_map, roster=roster)
    return last or None        # mail from before the list, with no box on its account: none


def _loads(store, roster: Roster, boxes: list[Box], now: datetime, sent_map: dict,
           days: tuple[int, ...]) -> dict[str, float]:
    """{box id: load}: its planned and queued email items due within LOAD_DAYS, over its
    daily cap (a cap of 0 is full). `days`: the sending days (send_days)."""
    from . import enrolments, seqrun
    end = now + timedelta(days=LOAD_DAYS)
    counts = {b.id: 0 for b in boxes}
    plans: dict[str, dict] = {}
    for item in outreach.items(store.root):
        if item.channel != "email" or item.state not in ("planned", "queued"):
            continue
        box = item_box(roster, item, sent_map, store)
        if box is None or box.id not in counts:
            continue
        if item.state == "queued":
            if item.send_at is not None and item.send_at > end:
                continue
        else:
            if not item.enrolment:
                continue
            if item.enrolment not in plans:
                e = enrolments.get(store.root, item.enrolment)
                plans[item.enrolment] = (seqrun.earliest_dates(e, now.date(), days)
                                         if e is not None and e.is_open else {})
            when = plans[item.enrolment].get(item.step)
            if when is None or when > end.date():
                continue
        counts[box.id] += 1
    return {b.id: (counts[b.id] / b.daily_cap if b.daily_cap else float("inf"))
            for b in boxes}


def pick(store, roster: Roster, state: send.SendState, pool: str, company: str,
         now: datetime, sent_map: dict, *, exclude: str = "",
         days: tuple[int, ...] | None = None) -> Box | None:
    """The mailbox an enrolment of `company` in `pool` goes from (spec 6.8), decided
    when it is approved: (1) the company's box (another running enrolment's, else the one
    that last sent to it) when it is in the pool and may send; (2) else the pool's
    box with the lowest load that may send (ties by id); (3) else the same over every
    box of the pool. None only for a pool with no box. `exclude`: the enrolment being
    approved, which is not "another". `days`: the sending days (read from config.toml
    when not given)."""
    boxes = sorted(roster.pool(pool), key=lambda b: b.id)
    if not boxes:
        return None
    own = _company_box(store, roster, company, sent_map, exclude)
    if own is not None:
        found = roster.resolve(own)
        if found is not None and found.pool == pool and not usable(found, state, now):
            return found
    if days is None:
        days = send.settings_from_config(load_config(store.root)).days
    loads = _loads(store, roster, boxes, now, sent_map, days)
    ready = [b for b in boxes if not usable(b, state, now)] or boxes
    return min(ready, key=lambda b: (loads[b.id], b.id))


def pin_unpinned(store, roster: Roster, sent_map: dict, now: datetime) -> list[str]:
    """Pin approved mail that names no mailbox (approved before the list existed) to
    the box it resolves to now (`item_box`: the heir, or the box of the mail it
    follows), so a later change of the heir never moves it. A sequence's mail whose
    approval matched keeps it (stamped again with the box); one that did not match
    stays unapproved. An item with an open try (a Message-ID) is left alone: the
    send path decides about it. Its enrolment (and any approved one with no
    mailbox) gets the box too. One commit; none when nothing changed. Returns the ids
    of the items pinned. Without a list, or with a problem in it, nothing is done."""
    from . import enrolments
    if roster.implicit or roster.problems:
        return []
    pinned: list = []
    with store.lock:
        changed_e: dict = {}
        for item in outreach.items(store.root):
            if (item.channel != "email" or item.state not in PIN_STATES or item.message_id
                    or str(item.mailbox or "").strip() not in ("", DEFAULT_ID)):
                continue
            box = item_box(roster, item, sent_map, store)
            if box is None:
                continue            # held by the send path, never sent from another box
            send.pin_box(store, item, box.id)
            pinned.append(item)
            if item.enrolment and item.enrolment not in changed_e:
                e = enrolments.get(store.root, item.enrolment)
                if (e is not None and e.is_open
                        and str(e.mailbox or "").strip() in ("", DEFAULT_ID)):
                    e.mailbox = box.id
                    changed_e[e.id] = e
        heir = roster.get(roster.heir) if roster.heir else None
        for e in enrolments.every(store.root):
            if (heir is not None and e.state in ("active", "paused") and e.id not in changed_e
                    and str(e.mailbox or "").strip() in ("", DEFAULT_ID)):
                e.mailbox = heir.id
                changed_e[e.id] = e
        if not pinned and not changed_e:
            return []
        message = (f"send: pinned {len(pinned)} queued mail{'s' if len(pinned) != 1 else ''} "
                   "to their mailbox")
        with store.batch(message):
            paths = [outreach.write_item(store.root, i) for i in pinned]
            paths += [enrolments.write(store.root, e) for e in changed_e.values()]
            store.notify(message, paths)
    return [i.id for i in pinned]


class _Companies:
    """`store.get` for `wanted` without a loaded store: one company read from disk
    when asked (a reply to their reply looks up who last wrote to them)."""

    def __init__(self, root):
        from .store import Store
        self._store = Store(root)
        self._seen: dict = {}

    def get(self, slug: str):
        slug = str(slug or "")
        if slug not in self._seen:
            folder = self._store.company_dir(slug)
            ok = slug and not slug.startswith(".") and "/" not in slug and "\\" not in slug
            self._seen[slug] = (self._store._parse_company_folder(folder)
                                if ok and folder.is_dir() else None)
        return self._seen[slug]


def needs_pin(root, roster: Roster | None = None) -> bool:
    """Cheap, without a store: would `pin_unpinned` pin anything? Approved mail that
    names no mailbox and resolves to a box now (one whose box is gone stays as it is,
    held), or an active or paused enrolment with no mailbox while there is an heir.
    `roster`: the list (read from config.toml when not given)."""
    from . import enrolments
    if roster is None:
        roster = load(load_config(root))
    if roster.implicit or roster.problems:
        return False
    rows = outreach.items(root)
    smap = None
    companies = None
    for item in rows:
        if (item.channel == "email" and item.state in PIN_STATES and not item.message_id
                and str(item.mailbox or "").strip() in ("", DEFAULT_ID)):
            if smap is None:
                smap, companies = sent_map(None, rows), _Companies(root)
            if item_box(roster, item, smap, companies) is not None:
                return True
    if not (roster.heir and roster.get(roster.heir)):
        return False
    return any(e.state in ("active", "paused")
               and str(e.mailbox or "").strip() in ("", DEFAULT_ID)
               for e in enrolments.every(root))


def heir_bound(store, roster: Roster, sent_map: dict) -> list[str]:
    """What goes from whichever box is the heir, because it names no mailbox: approved
    or queued email items that resolve through the heir, and active or paused
    enrolments with no mailbox (one in review gets its box at approval). Moving
    `heir = true` to another box would move them, so Settings refuses that while
    there is any; the first tick with a list pins them (`pin_unpinned`), but for mail
    with a try open (a Message-ID), which waits on its try."""
    from . import enrolments
    out: list[str] = []
    for item in sorted(outreach.items(store.root), key=lambda i: i.id):
        if (item.channel == "email" and item.state in PIN_STATES
                and str(item.mailbox or "").strip() in ("", DEFAULT_ID)
                and wanted(item, sent_map, store, roster) in ("", DEFAULT_ID)):
            out.append(f"{item.id} ({item.record}) names no mailbox"
                       + (" and has a try to send it open" if item.message_id else ""))
    for e in sorted(enrolments.every(store.root), key=lambda e: e.id):
        if e.state in ("active", "paused") and str(e.mailbox or "").strip() in ("", DEFAULT_ID):
            out.append(f"enrolment {e.id} ({e.record}) names no mailbox")
    return out


def open_work(store, roster: Roster, box_id: str, sent_map: dict) -> list[str]:
    """What still depends on this box, one line each: every open enrolment pinned to
    it, and every email item resolving to it that is queued or has a try open (a
    Message-ID, not sent). Settings refuses to change the box's identity while there
    is any."""
    out = _pinned_enrolments(store, roster, box_id)
    for item in sorted(outreach.items(store.root), key=lambda i: i.id):
        if item.channel != "email":
            continue
        attempted = bool(item.message_id) and item.state in PIN_STATES
        if item.state != "queued" and not attempted:
            continue
        found = item_box(roster, item, sent_map, store)
        if found is None or found.id != box_id:
            continue
        out.append(f"{item.id} ({item.record}) " + (
            "has a try to send it open" if attempted else "is queued"))
    return out


def _pinned(store, roster: Roster, box_id: str) -> list:
    """Every open enrolment pinned to this box (or, active or paused with no
    mailbox, going from it as the heir), by id."""
    from . import enrolments
    box = roster.get(box_id)
    out = []
    for e in sorted(enrolments.every(store.root), key=lambda e: e.id):
        if not e.is_open:
            continue
        mine = str(e.mailbox or "").strip()
        if mine == box_id or (e.state in ("active", "paused") and box is not None
                              and roster.resolve(mine) is box):
            out.append(e)
    return out


def _pinned_enrolments(store, roster: Roster, box_id: str) -> list[str]:
    """`_pinned`, one line each."""
    return [f"enrolment {e.id} ({e.record}) is pinned to it"
            for e in _pinned(store, roster, box_id)]


def unsent_mail(store, roster: Roster, box_id: str, sent_map: dict) -> list:
    """The email items not sent yet that go from this box: approved (planned, ready,
    queued, failed), a try open or not. Without the box they would be held."""
    out = []
    for item in sorted(outreach.items(store.root), key=lambda i: i.id):
        if item.channel == "email" and item.state in PIN_STATES:
            found = item_box(roster, item, sent_map, store)
            if found is not None and found.id == box_id:
                out.append(item)
    return out


def senders(store, roster: Roster, item, sent_map: dict) -> list[str]:
    """The ids of the boxes of the list that sent mail to this item's contact, sorted.
    Mail from before the list counts as the box's on the send_* account; with none on
    it, as no box's (like mail from a box taken out of the list)."""
    company = store.get(item.company)
    if company is None:
        return []
    out = set()
    for it in company.interactions:
        if (it.source == "outreach" and it.channel == "email" and it.direction == "out"
                and it.contact == item.contact):
            box = roster.get(sent_by(roster, sent_map.get(it.id, "")))
            if box is not None:
                out.add(box.id)
    return sorted(out)


# ------------------------------------------------------------------ health

RECENT_DAYS = 30    # a box that sent within this many days is not removed: its replies


def health(store, roster: Roster, base: send.SendSettings, state: send.SendState,
           now: datetime, smap: dict | None = None) -> list[dict]:
    """One row per box for doctor and Settings: id, from, today's count and cap, the
    ramp week (1 before its first send), why it may not send ('' when it may), and
    its last send. The box on the send_* account counts what was sent before the list."""
    smap = smap if smap is not None else sent_map(store)
    history = history_for(roster, send.sent_history(store, smap))
    rows = []
    for box in roster.boxes:
        mine = [s for s in history if s.mailbox == box.id]
        count, cap = send.cap_status(store, settings_for(base, box), now, history,
                                     roster=roster)
        first = sendplan.first_send_day(mine)
        rows.append({"id": box.id, "from": box.from_addr, "count": count, "cap": cap,
                     "week": (now.date() - first).days // 7 + 1 if first else 1,
                     "paused": usable(box, state, now),
                     "last_sent": max((s.when for s in mine), default=None)})
    return rows


def health_line(row: dict) -> str:
    """'kim@example.com, 3 of 35 today, ramp week 2, ok' (or 'paused: why')."""
    return (f"{row['from']}, {row['count']} of {row['cap']} today, ramp week {row['week']}, "
            + (f"paused: {row['paused']}" if row["paused"] else "ok"))


_ASK = object()     # removal_problem: work the last send out


def _removal_advice(roster: Roster, box: Box, pinned: list, mail: list) -> str:
    """What to do about the work that keeps a box in the list. Move takes an
    enrolment, its unsent mail with it, to another mailbox of its pool; mail of no
    such enrolment (a single email, a follow-up) cannot be moved: it is sent or
    skipped. With no other mailbox in the pool there is nowhere to move to yet."""
    ids = {e.id for e in pinned}
    loose = [i for i in mail if not i.enrolment or i.enrolment not in ids]
    advice = []
    if pinned:
        if any(b.id != box.id for b in roster.pool(box.pool)):
            advice.append("Move the enrolments to another mailbox")
        else:
            where = "" if len(roster.boxes) == 1 else f" to pool '{box.pool}'"
            advice.append(f"Add the mailbox that takes over{where} first and Move the "
                          "enrolments to it, or stop them")
    if loose:
        advice.append(("wait until the mail is sent, or skip it" if advice else
                       "Wait until the mail is sent, or skip it"))
    return "; ".join(advice)


def removal_problem(store, roster: Roster, box_id: str, smap: dict, now: datetime,
                    last_sent=_ASK, base: send.SendSettings | None = None) -> str:
    """'' when this box may be removed from the list, else why not: the heir while
    other boxes exist, an open enrolment pinned to it, email not sent yet that goes
    from it (it would be held), or a send in the last RECENT_DAYS (its replies are
    still read: pause it instead). The last box on the Sending settings' own account
    may go however recently it sent: sending and reading go back to that same
    mailbox. `last_sent`: the box's last send (None: never) from `health`, when the
    caller has it. `base`: the Sending settings (read from config.toml when not
    given)."""
    box = roster.get(box_id)
    if box is None:
        return ""
    if box.heir and len(roster.boxes) > 1:
        return ("it is the heir: mail that names no mailbox goes from it. To remove it, "
                "make another mailbox the heir first")
    pinned = _pinned(store, roster, box_id)
    work = [f"enrolment {e.id} ({e.record}) is pinned to it" for e in pinned]
    mail = unsent_mail(store, roster, box_id, smap)
    if work or mail:
        parts = []
        if work:
            more = f" and {len(work) - 2} more" if len(work) > 2 else ""
            parts.append("; ".join(work[:2]) + more)
        if mail:
            ids = [i.id for i in mail[:2]]
            more = f" and {len(mail) - 2} more" if len(mail) > 2 else ""
            parts.append(f"{len(mail)} email{'s' if len(mail) != 1 else ''} not sent yet "
                         f"go{'es' if len(mail) == 1 else ''} from it ({', '.join(ids)}{more})"
                         ", and without it would be held")
        return "it still has work: " + "; ".join(parts) + ". " + _removal_advice(
            roster, box, pinned, mail)
    if len(roster.boxes) == 1 and box.heir:
        base = base if base is not None else send.settings_from_config(load_config(store.root))
        if same_account(box, base):
            return ""
    if last_sent is _ASK:
        mine = [s for s in history_for(roster, send.sent_history(store, smap))
                if s.mailbox == box_id]
        last_sent = max((s.when for s in mine), default=None)
    if last_sent is not None and last_sent >= now - timedelta(days=RECENT_DAYS):
        until = (last_sent + timedelta(days=RECENT_DAYS)).date()
        return (f"it sent mail on {last_sent:%Y-%m-%d}, and replies to it are read for "
                f"{RECENT_DAYS} days after its last send (until {until}). Pause it instead")
    return ""
