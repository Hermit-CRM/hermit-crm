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

"""The queue behind scheduled email (spec part 08): schedule, unschedule, retry,
move to the front, pause, and the worker tick `hermitcrm send due`.

    ready ──schedule──> queued ──tick──> sent        unschedule / a guard ──> ready
                         (send_at)                    failed ──retry──> ready

`sendplan` decides when, `send` does the sending; this module is the glue that
reads and writes items, so the page, the CLI and the launchd job all do exactly
the same things. A queue change rewrites the `send_at` values that changed in
one commit.

The worker runs every few minutes (launchd or a systemd timer), so it is cheap
when there is nothing to do: it looks at the queued items first and opens the
store (every company) only when one is due. One send per tick, whatever is
overdue: a Mac that slept for two hours re-plans, it does not catch up in a burst.
With a mailboxes list (mailboxes.py) that is one send per mailbox per tick, each
from its own address and paused on its own.
"""

from __future__ import annotations

import dataclasses
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from . import mailboxes, outreach, send, sendplan, setup, suppress
from .store import Store, load_config

logger = logging.getLogger("hermitcrm.sendqueue")

MAX_PER_TICK = 1
GIT_WAIT_SECONDS = 5.0
SCAN_EVERY_MINUTES = 30       # the delivery-report scan runs at most this often
SCAN_FIRST_DAYS = 14          # how far back the very first scan looks
SENT_RECENTLY_DAYS = 3        # no scan when nothing was sent for this long and nothing is queued


# --------------------------------------------------------------- store, git


def wait_for_git(root: Path | str, seconds: float = GIT_WAIT_SECONDS) -> bool:
    """Wait for another git process (the web app, the daily sync) to let go of
    the index; True when it is free. A lock left by a crash is not ours to remove."""
    lock = Path(root) / ".git" / "index.lock"
    deadline = time.monotonic() + seconds
    while lock.exists():
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.25)
    return True


def open_store(root: Path | str, config: dict | None = None) -> tuple[Store, "Pusher"]:
    """The store the way the CLI opens it, committing through the same write path,
    waiting for a held index.lock first. The pusher pushes once, after the tick."""
    from . import cli, pipeline
    from .gitops import GitOps

    config = config if config is not None else load_config(root)
    store = cli.build_store(Path(root))
    git = GitOps(root, push_enabled=bool(config.get("push_enabled", True)),
                 remote=config.get("remote", "origin"))
    pusher = Pusher(git)

    def on_write(message: str) -> None:
        paths = store.take_touched()
        pipeline.write(store)
        wait_for_git(root)
        if git.commit(message, [*paths, "PIPELINE.md"]):
            pusher.dirty = True

    store.on_write = on_write
    return store, pusher


@dataclass
class Pusher:
    git: object
    dirty: bool = False

    def push(self) -> None:
        """One push for everything the tick committed, in the foreground: the
        process ends right after, and a background thread would not finish."""
        if self.dirty and self.git.push_enabled and self.git.has_remote():
            self.git.push_sync()
        self.dirty = False


# ------------------------------------------------------------------- queue


def queued_items(root: Path | str, items: list | None = None) -> list:
    """Queued items by when they go out (those without a time last). `items`:
    outreach.items already read."""
    rows = [i for i in (items if items is not None else outreach.items(root))
            if i.state == "queued"]
    return sorted(rows, key=lambda i: (i.send_at is None, i.send_at or datetime.max,
                                       i.queued or datetime.min, i.id))


def _slot(store: Store, item, send_at, mailbox: str = "") -> sendplan.Slot:
    return sendplan.Slot(id=item.id, company=item.company, domain=send._domain(
        _contact_email(store, item)), follow_up=outreach.in_thread(item.kind),
        queued=item.queued or datetime.min, send_at=send_at, mailbox=mailbox)


def _contact_email(store: Store, item) -> str:
    company = store.get(item.company)
    contact = company.contacts.get(item.contact) if company is not None else None
    return contact.email if contact is not None else ""


@dataclass
class PlanResult:
    times: dict                    # item id -> send_at, for every item it could place
    queue: list                    # the queued items as they were read
    roster: mailboxes.Roster
    sent_map: dict                 # interaction id -> mailbox ({} without a list)
    boxes: dict | None             # box id -> PlanConfig of the usable boxes; None: one


def plan_now(store: Store, settings: send.SendSettings, now: datetime, *, front: str = "",
             everything: bool = False, new=()) -> PlanResult:
    """The plan for the queue as it is on disk: what `replan` writes and the dry run of
    `schedule` shows, so the two never differ. An item keeps its time unless it is
    overdue or outside the window; `everything` re-plans all of them, `front` puts one
    first, `new` are ready items planned as if they were queued now (the dry run).
    With a mailboxes list each item is planned in its box (`mailboxes.item_box`), and
    only boxes that may send now get times."""
    roster = mailboxes.load(load_config(store.root))
    every = outreach.items(store.root)
    queue = [i for i in every if i.state == "queued"]
    smap: dict = {}
    boxes = None
    if not roster.implicit:
        smap = mailboxes.sent_map(store, every)
        boxes = mailboxes.plan_configs(roster, settings, send.SendState.load(store.root), now)
    history = send.sent_history(store, smap)
    if boxes is not None:
        history = mailboxes.history_for(roster, history)
    fresh = {i.id for i in new}
    slots = []
    for item in [*(i for i in queue if i.id not in fresh), *new]:
        keep = None if everything or item.id == front or item.id in fresh else item.send_at
        box = mailboxes.item_box(roster, item, smap, store) if boxes is not None else None
        slot = _slot(store, item, keep, box.id if box is not None else "")
        if item.id in fresh:           # what schedule stamps before it plans for real
            slot = dataclasses.replace(slot, queued=now)
        if item.id == front:
            slot = dataclasses.replace(slot, follow_up=True, queued=datetime.min, send_at=None)
        slots.append(slot)
    times = sendplan.plan(slots, history, now, settings.plan, boxes)
    return PlanResult(times, queue, roster, smap, boxes)


def replan(store: Store, settings: send.SendSettings, now: datetime, *, front: str = "",
           everything: bool = False, write: bool = True, message: str = "",
           pin: bool = True) -> dict[str, datetime]:
    """Give every queued item a time. By default an item keeps the time it was shown
    unless it is overdue or outside the window; `everything` re-plans all of them,
    `front` puts one item first. Returns {id: send_at} for the whole queue and,
    with `write`, saves the ones that changed in one commit. With a mailboxes list,
    approved mail that names no mailbox is pinned first (`mailboxes.pin_unpinned`);
    `pin` False: the caller just did that."""
    if write and pin:
        _pin(store, settings, now)
    planned = plan_now(store, settings, now, front=front, everything=everything)
    times, queue = planned.times, planned.queue
    if not write:
        return times
    changed = [i for i in queue if times.get(i.id) != i.send_at]
    if changed:
        text = message or (f"outreach: plan {len(changed)} send time"
                           f"{'s' if len(changed) != 1 else ''}")
        with store.lock:
            # Re-read each one under the lock: a tick may have sent it since the queue was
            # read, and writing the old copy back would put a sent mail back in the queue.
            written = []
            for old in changed:
                item = outreach.get_item(store.root, old.id)
                if item is None or item.state != "queued":
                    continue
                item.send_at = times.get(old.id)
                outreach.write_item(store.root, item)
                written.append(item.path)
            if written:
                store.notify(text, written)
    return times


@dataclass
class ScheduleResult:
    scheduled: list = field(default_factory=list)       # items (queued, with send_at)
    refused: dict = field(default_factory=dict)         # item id -> why not
    times: dict = field(default_factory=dict)           # item id -> send_at
    dry_run: bool = False

    def lines(self, store: Store | None = None) -> list[str]:
        out = []
        for item in self.scheduled:
            at = self.times.get(item.id)
            out.append(f"{item.id} | {at:%a %d %b %H:%M}" if at else
                       f"{item.id} | no free slot in {sendplan.HORIZON_DAYS} days")
        out += [f"{i} | not scheduled: {why}" for i, why in self.refused.items()]
        return out


def _schedulable(store: Store, item, settings: send.SendSettings, config: dict) -> str:
    if item.state != "ready":
        return f"it is {item.state}; only a ready item can be scheduled"
    if item.channel != "email":
        return "only email is scheduled (LinkedIn is a session)"
    why = send.local_hold(store, item, settings, scheduled=False, config=config)
    return why or send.opt_out_problem(store, item)


def schedule(store: Store, item_ids, settings: send.SendSettings | None = None,
             now: datetime | None = None, *, dry_run: bool = False,
             keep_hash: bool = False) -> ScheduleResult:
    """Approved items into the queue, with a time each. What cannot be scheduled is
    listed with the reason and left alone. One commit; `dry_run` writes nothing and
    shows the times. `keep_hash` (the sequence runner): the approval fingerprint
    stamped at approval stays, an item without one is refused, and only then is a
    sequence's item accepted."""
    config = load_config(store.root)
    settings = settings or send.settings_from_config(config)
    now = now or store.now()
    if not settings.enabled:
        raise outreach.OutreachError("sending is off: turn it on in Settings > Sending")
    if settings.missing:
        raise outreach.OutreachError(settings.missing)
    result = ScheduleResult(dry_run=dry_run)
    taken = []
    for item_id in item_ids:
        item = outreach.get_item(store.root, item_id)
        if item is None:
            result.refused[item_id] = "no such outreach item"
            continue
        if item.enrolment and not keep_hash:
            result.refused[item_id] = ("it belongs to a sequence: the sequence releases it "
                                       "on its day")
            continue
        if keep_hash and not item.send_hash:
            result.refused[item_id] = send.NEVER_APPROVED
            continue
        try:
            why = _schedulable(store, item, settings, config)
        except send.SendError as err:
            why = err.text
        if why:
            result.refused[item_id] = why
            continue
        taken.append(item)
    if not taken:
        return result
    if dry_run:
        mine = {i.id for i in taken}
        planned = plan_now(store, settings, now, new=taken)
        result.times = {k: v for k, v in planned.times.items() if k in mine}
        for item in taken:
            item.send_at = result.times.get(item.id)
        result.scheduled = taken
        return result
    queued_now = []
    from . import tracking
    track = tracking.from_config(config).on        # off: nothing below asks about it
    with store.lock:
        for old in taken:
            item = outreach.get_item(store.root, old.id)       # under the lock: still ready?
            if item is None or item.state != "ready":
                result.refused[old.id] = "it changed while it was being scheduled"
                continue
            item.state, item.queued, item.send_at = "queued", now, None
            if not keep_hash:
                item.send_hash = send.text_hash(item.subject, item.body, item.attachments)
            if track and not item.track_token:
                item.track_token = tracking.token_for(store, item, config)   # kept once written
            item.send_note = item.send_error = ""
            outreach.write_item(store.root, item)
            queued_now.append(item)
        if queued_now:
            store.notify(f"outreach: schedule {len(queued_now)} email"
                         f"{'s' if len(queued_now) != 1 else ''}", [i.path for i in queued_now])
    if not queued_now:
        return result
    times = replan(store, settings, now, message="outreach: plan send times")
    result.times = {i.id: times.get(i.id) for i in queued_now}
    result.scheduled = [outreach.get_item(store.root, i.id) for i in queued_now]
    return result


def schedule_all_ready(store: Store, settings: send.SendSettings | None = None,
                       now: datetime | None = None, *, dry_run: bool = False) -> ScheduleResult:
    """Every ready email item, oldest approval first."""
    ready = sorted((i for i in outreach.items(store.root)
                    if i.state == "ready" and i.channel == "email" and not i.enrolment),
                   key=lambda i: (i.ready or datetime.min, i.id))
    return schedule(store, [i.id for i in ready], settings, now, dry_run=dry_run)


def unschedule(store: Store, item_id: str, now: datetime | None = None) -> outreach.Item:
    """Back to ready, nothing else touched. The others keep their times: a gap in
    the plan is harmless, and moving them would change what the page showed."""
    with store.lock:
        item = outreach._refresh(store, item_id)         # under the lock: a tick may have sent it
        outreach.refuse_sequence_item(item, "pause the sequence (hermitcrm sequence pause)")
        if item.state != "queued":
            raise outreach.OutreachError(f"{item.id} is {item.state}; only a queued item can "
                                         "be unscheduled")
        item.state, item.send_note = "ready", "unscheduled"
        item.queued = item.send_at = None
        item.send_hash = ""
        outreach.write_item(store.root, item)
        store.notify(f"outreach: unschedule {item.record}", [item.path])
    return item


def retry(store: Store, item_id: str) -> outreach.Item:
    """A failed item back to ready, to schedule or send again."""
    item = outreach._refresh(store, item_id)
    outreach.refuse_sequence_item(item, "resume the sequence (hermitcrm sequence resume)")
    if item.state != "failed":
        raise outreach.OutreachError(f"{item.id} is {item.state}; only a failed item can "
                                     "be retried")
    # The Message-ID stays: it is how a later send knows to ask Sent first.
    item.state, item.send_note, item.send_error = "ready", "retry", ""
    item.send_tries = 0
    with store.lock:
        outreach.write_item(store.root, item)
        store.notify(f"outreach: retry {item.record}", [item.path])
    return item


def move_to_front(store: Store, item_id: str, settings: send.SendSettings | None = None,
                  now: datetime | None = None) -> outreach.Item:
    """Make this the next to go out; every other queued item moves one slot later
    (the whole queue is planned again, with this one first)."""
    settings = settings or send.settings_from_config(load_config(store.root))
    item = outreach._refresh(store, item_id)
    outreach.refuse_sequence_item(item, "a sequence's mail goes out on its own day")
    if item.state != "queued":
        raise outreach.OutreachError(f"{item.id} is {item.state}; only a queued item can "
                                     "be moved")
    replan(store, settings, now or store.now(), front=item.id, everything=True,
           message=f"outreach: {item.record} to the front of the queue")
    return outreach._refresh(store, item_id)


# ------------------------------------------------------------ pause, resume


def pause(store: Store) -> None:
    """The kill switch: `send_paused = true`, committed. Effective from the next tick."""
    _set_paused(store, True)


def resume(store: Store, mailbox: str = "") -> list[str]:
    """Lift both pauses: the button and any automatic one (login, quota, bounces),
    the automatic pause of each mailbox of a list included. Returns what was lifted,
    for the message. `mailbox`: only that mailbox's own pause (see resume_box)."""
    if mailbox:
        return resume_box(store, mailbox)
    lifted = []
    if load_config(store.root).get("send_paused"):
        _set_paused(store, False)
        lifted.append("the Pause button")
    state = send.SendState.load(store.root)
    if state.paused:
        lifted.append(state.message or f"the {state.kind} pause")
        state.resume()
    for box_id, entry in sorted(state.boxes.items()):
        if state.resume_box(box_id):
            lifted.append(f"mailbox {box_id} ({entry.get('message') or entry.get('kind')})")
    return lifted


def resume_box(store: Store, mailbox: str) -> list[str]:
    """Lift one mailbox's automatic pause (a refused login, its quota). A mailbox
    paused in config.toml stays paused: that is changed in Settings. Without a
    mailboxes list there is no mailbox to name: plain resume is the way."""
    roster = mailboxes.load(load_config(store.root))
    if roster.implicit:
        raise outreach.OutreachError("config.toml has no mailboxes list; resume sending "
                                     "without naming a mailbox")
    state = send.SendState.load(store.root)
    box = roster.get(mailbox)
    if box is None and mailbox not in state.boxes:
        known = ", ".join(roster.ids) or "none"
        raise outreach.OutreachError(f"there is no mailbox {mailbox} in config.toml "
                                     f"(known: {known})")
    entry = state.boxes.get(mailbox) or {}
    lifted = []
    if state.resume_box(mailbox):
        lifted.append(f"mailbox {mailbox} ({entry.get('message') or entry.get('kind')})"
                      + ("; it stays paused in config.toml (paused = true), change that in "
                         "Settings > Sending" if box is not None and box.paused else ""))
    if box is not None and box.paused and not lifted:
        raise outreach.OutreachError(f"mailbox {mailbox} is paused in config.toml "
                                     "(paused = true); change that in Settings > Sending")
    return lifted


def _set_paused(store: Store, value: bool) -> None:
    setup.set_config_values(Path(store.root) / "config.toml", {"send_paused": value})
    setup.commit_config(store.root, store.notify)


# ------------------------------------------------------------------ status


def status(store: Store, settings: send.SendSettings, now: datetime | None = None) -> dict:
    """What the strip on the Outreach page and `send status` show. With a mailboxes
    list, today's count and cap are the sums over its mailboxes (each cap after its
    ramp), paused ones included: a paused mailbox has its own line too."""
    now = now or store.now()
    state = send.SendState.load(store.root)
    roster = mailboxes.load(load_config(store.root), settings)
    history = send.sent_history(store, {} if roster.implicit else mailboxes.sent_map(store))
    boxes = _box_status(store, settings, state, now, roster, history)
    if boxes.get("boxes"):
        count = sum(b["count"] for b in boxes["boxes"])
        cap = sum(b["cap"] for b in boxes["boxes"])
    else:
        count, cap = send.cap_status(store, settings, now, history)
    queue = queued_items(store.root)
    timed = [i.send_at for i in queue if i.send_at is not None]
    paused_by = ("the Pause button" if settings.paused else
                 state.message if state.is_paused(now) else "")
    overdue = [i for i in queue if i.send_at is not None
               and i.send_at <= now - timedelta(minutes=settings.overdue)]
    return {"enabled": settings.enabled, "paused": bool(paused_by), "paused_by": paused_by,
            "pause_kind": "manual" if settings.paused else state.kind,
            "missing": settings.missing, "sent_today": count, "cap": cap,
            "queued": len(queue), "overdue": len(overdue),
            "next": min((t for t in timed if t >= now), default=None),
            "last_sent": history[-1].when if history else None,
            "window": f"{settings.window[0] // 60:02d}:{settings.window[0] % 60:02d}-"
                      f"{settings.window[1] // 60:02d}:{settings.window[1] % 60:02d}",
            "days": ", ".join(sendplan.WEEKDAYS[d].capitalize() for d in settings.days),
            "problems": [*settings.problems, *(f"mailboxes: {p}" for p in roster.problems)],
            **boxes}


def _box_status(store: Store, settings: send.SendSettings, state: send.SendState,
                now: datetime, roster: mailboxes.Roster, history: list) -> dict:
    """{"boxes": [{id, from, count, cap, paused, resumable}]} with a mailboxes list
    (`paused` is why the box may not send, "" when it may; `resumable` when that is
    an automatic pause Resume lifts); {} without one. `history` carries mailboxes."""
    if roster.implicit:
        return {}
    history = mailboxes.history_for(roster, history)
    rows = []
    for box in roster.boxes:
        count, cap = send.cap_status(store, mailboxes.settings_for(settings, box), now, history,
                                     roster=roster)
        rows.append({"id": box.id, "from": box.from_addr, "count": count, "cap": cap,
                     "paused": mailboxes.usable(box, state, now),
                     "resumable": bool(state.box_paused(box.id, now))})
    return {"boxes": rows}


def strip_line(info: dict) -> str:
    """'Email: on · 23/35 today · next 10:42 · 08:30-17:30 · [Pause]' as text, and
    each paused mailbox of a list after it."""
    if not info["enabled"]:
        return "Email sending: off"
    head = "paused: " + info["paused_by"] if info["paused"] else "on"
    nxt = f" · next {info['next']:%a %H:%M}" if info["next"] and not info["paused"] else ""
    line = (f"Email: {head} · {info['sent_today']}/{info['cap']} today · "
            f"{info['queued']} queued{nxt} · {info['days']} {info['window']}")
    for box in info.get("boxes") or []:
        if box["paused"]:
            line += f" · mailbox {box['id']} paused: {box['paused']}"
    return line


# ------------------------------------------------- bounces and opt-outs (M3)


def _when(item) -> datetime:
    return item.sent or item.queued or item.ready or datetime.min


def bounce_counts(root: Path | str) -> tuple[int, int]:
    """(sends, bounces) over the last BOUNCE_WINDOW mails the app sent: a bounce is a
    sent (or refused) mail whose address went on the list as bounced."""
    mine = [i for i in outreach.items(root) if i.message_id and i.state in ("sent", "failed")]
    last = sorted(mine, key=_when, reverse=True)[:suppress.BOUNCE_WINDOW]
    try:
        bounced = {e.item for e in suppress.load(root) if e.reason == "bounced" and e.item}
    except suppress.SuppressError:
        bounced = set()
    return len(last), sum(1 for i in last if i.id in bounced)


def _bounced_item(store: Store, bounce: suppress.Bounce):
    """(the mail of ours this report is about, the address it went to), or (None, "").

    A delivery report is a mail like any other: anyone can write one. What a
    stranger cannot know is the Message-ID of a mail you sent, and the one person
    who does know it, its recipient, may only speak for their own address. So the
    report has to name both; without that check one mail could put any contact on
    the list, or pause all sending."""
    wanted = bounce.message_id.strip()
    item = next((i for i in outreach.items(store.root)
                 if wanted and i.message_id.strip() == wanted), None)
    if item is None:
        return None, ""
    company = store.get(item.company)
    contact = company.contacts.get(item.contact) if company is not None else None
    mailed = send.normalise_email(contact.email) if contact is not None else ""
    if not mailed or mailed not in (bounce.address, bounce.original):
        return None, ""
    return item, mailed


def apply_bounce(store: Store, bounce: suppress.Bounce, now: datetime) -> str:
    """One hard bounce of a mail you sent: the address on the suppression list, a note
    on the contact's timeline, the item flagged, in one commit. '' when the address was
    already on the list (a report read twice changes nothing) and when the report does
    not prove it is about a mail of yours (see `_bounced_item`)."""
    item, address = _bounced_item(store, bounce)
    if item is None:
        logger.warning("a delivery report was ignored: it does not match a mail sent from here")
        return ""
    if suppress.is_suppressed(store.root, address):
        return ""
    why = f"{bounce.status} {bounce.reason}".strip()
    message = f"outreach: {address} bounced"
    with store.batch(message):
        suppress.add(store.root, address, "bounced", now.strftime("%Y-%m-%d"), item.id)
        item.send_note = f"bounced: {why}"[:300]
        outreach.write_item(store.root, item)
        store.notify(message, [suppress.FILE, item.path])
        # Not the server's words: a note reads as yours, also to an AI that drafts
        # from the timeline. They are on the outreach item.
        store.create_interaction(
            item.company, "note", "", contact=item.contact, date=now, source="outreach",
            body=f"The email to {address} bounced. The address is on the "
                 "suppression list: nothing more is sent to it.\n")
    return f"{address} bounced ({why})"


def scan_bounces(store: Store, settings: send.SendSettings, state: send.SendState,
                 now: datetime, imap_factory=None, password: str | None = None, *,
                 box: send.Mailbox | None = None) -> list[str]:
    """Read the delivery reports that came in since the last scan, suppress what bounced
    and pause sending when too many did. Raises send.SendError when the mailbox cannot
    be read; the scan time moves only after a scan that worked. `box`: a mailbox the
    caller has open (the tick shares one login with the reply scan). A mailbox of a
    list keeps its own scan time, next to its reply cursor."""
    from . import mailscan
    stamp = _bounce_stamp(store.root, settings, state)
    since = (datetime.strptime(stamp, "%Y-%m-%dT%H:%M") - timedelta(days=1)
             if stamp else now - timedelta(days=SCAN_FIRST_DAYS)).date()
    if box is not None:
        raws = box.reports_since(since)
    else:
        pw = password or send.get_password(settings, store.root)
        with send.Mailbox(settings, pw, imap_factory) as opened:
            raws = opened.reports_since(since)
    lines = []
    for raw in raws:
        try:
            for bounce in suppress.parse_dsn(raw):
                done = apply_bounce(store, bounce, now)
                if done:
                    lines.append(done)
        except Exception as exc:       # one bad report must not stop the scan
            lines.append(f"a delivery report was skipped ({type(exc).__name__})")
    if settings.mailbox != mailboxes.DEFAULT_ID:
        mailscan.mark_bounce_scan(store.root, settings, now)
    else:
        state.mark_scan(now)
    return lines + bounce_check(store, state, now)


def _bounce_stamp(root: Path | str, settings: send.SendSettings, state: send.SendState) -> str:
    """When this mailbox's delivery reports were last read: the state file's time for
    the one mailbox without a list, the box's own (in its reply cursor) with one."""
    if settings.mailbox != mailboxes.DEFAULT_ID:
        from . import mailscan
        return mailscan.bounce_stamp(root, settings)
    return state.bounce_scan


def bounce_check(store: Store, state: send.SendState, now: datetime) -> list[str]:
    """Pause sending when too many of the last mails bounced (after a scan that
    applied bounces): the pause line, or nothing."""
    sends, bounced = bounce_counts(store.root)
    if not suppress.bounce_pause(sends, bounced):
        return []
    text = (f"{bounced} of the last {sends} emails bounced (more than {suppress.BOUNCE_MAX}, "
            f"or over {suppress.BOUNCE_RATE:.0%}). That is a list-quality problem: check "
            "where the addresses came from")
    state.pause("bounces", text, now)
    return ["paused: " + text]


def opt_out(store: Store, company: str, contact: str, now: datetime | None = None) -> str:
    """They asked not to be written to: the address on the suppression list, every open
    outreach item for them skipped, a note on the timeline; one commit. The planner never
    schedules a suppressed address and the worker never sends to one."""
    now = now or store.now()
    found = store.get(company)
    person = found.contacts.get(contact) if found is not None else None
    if person is None:
        raise outreach.OutreachError(f"no contact {company}/{contact}")
    address = send.normalise_email(person.email)
    if not send.valid_email(address):
        raise outreach.OutreachError(f"{person.name} has no email address to put on the list")
    message = f"outreach: {person.name} opted out"
    with store.batch(message):
        suppress.add(store.root, address, "opted-out", now.strftime("%Y-%m-%d"))
        paths = [suppress.FILE]
        open_items = [i for i in outreach.items(store.root)           # read under the lock
                      if i.company == company and i.contact == contact and i.is_open]
        for item in open_items:
            item.state, item.skip_reason, item.skipped = "skipped", "other", now
            item.skip_note = "opted out"
            item.queued = item.send_at = None
            outreach.write_item(store.root, item)
            paths.append(item.path)
        store.notify(message, paths)
        store.create_interaction(
            company, "note", "", contact=contact, date=now, source="outreach",
            body=f"{person.name} opted out. {address} is on the suppression list"
                 + (f" and {len(open_items)} open outreach item"
                    f"{'s' if len(open_items) != 1 else ''} skipped" if open_items else "")
                 + ": nothing more is written to them.\n")
    return (f"{person.name} opted out: {address} is on the suppression list"
            + (f", {len(open_items)} open item{'s' if len(open_items) != 1 else ''} skipped"
               if open_items else "") + ".")


# ------------------------------------------------------------------ worker


def due(root: Path | str, *, now: datetime | None = None, dry_run: bool = False,
        smtp_factory=None, imap_factory=None, password: str | None = None,
        store: Store | None = None, tracking_opener=None) -> list[str]:
    """One tick of `hermitcrm send due`: returns the report lines. At most one
    mail per tick (per mailbox, with a mailboxes list). `dry_run` writes and sends
    nothing and says what it would do. The mailbox is read for replies (`mailscan`)
    whatever sending's state, so a sequence stops on a reply with sending off or
    paused; only a refused login, or a damaged send state, stops that too (with a
    list: a mailbox whose own login was refused is not read; the others are).
    Open tracking's relays are asked at most every 15 minutes, only while tracking
    is on (`tracking.pull`, through `tracking_opener` in tests), whatever sending's
    state, and never on a dry run."""
    from . import mailscan                  # it uses this module's apply_bounce
    from . import tracking                  # it imports send, mailboxes: inside, no cycle
    root = Path(root)
    now = now or datetime.now().replace(second=0, microsecond=0)
    config = load_config(root)
    settings = send.settings_from_config(config)
    roster = mailboxes.load(config, settings)
    try:
        send.refuse_password_override(config, password)
    except send.SendError as err:
        return [f"error: {err.text}"]
    if not dry_run and not roster.implicit:
        _pin_first(root, config, settings, roster, now, store)
    state = send.SendState.load(root)
    blocked = state.is_paused(now) and state.kind in (send.AUTH, send.REFUSED, "state")
    readers = [] if blocked else _readers(roster, settings, state, now)
    reply = {b.id for b, bs in readers if mailscan.due(root, bs, config, now)}
    stop = _stopped(settings, state, now, roster)
    queue = [] if stop else queued_items(root)
    waiting = _waiting(root, roster, state, now, queue)
    soon = [i for i in queue if i.id not in waiting and (i.send_at is None or i.send_at <= now)]
    scan = set() if stop else {b.id for b, bs in readers
                               if _scan_due(root, bs, state, queue, now)}
    pull = not dry_run and tracking.pull_due(root, config, now, state)
    if not reply and not scan and not soon and not pull:
        if stop:
            return [stop]
        if not queue:
            return ["nothing queued"]
        ready = [i for i in queue if i.id not in waiting]
        if not ready:
            return [f"nothing due; {len(queue)} queued, all for a paused mailbox"]
        return [f"nothing due; next at {ready[0].send_at:%a %d %b %H:%M} ({len(queue)} queued)"]
    try:
        with send.SendLock(root):
            owned = store is None
            pusher = None
            if owned:
                store, pusher = open_store(root, config)
            try:
                lines = []
                for box, bs in readers:
                    r, s = box.id in reply, box.id in scan
                    if not (r or s):
                        continue
                    tag = "" if roster.implicit else f"mailbox {box.id}: "
                    if dry_run:
                        lines.append(tag + ("would read the sending mailbox for delivery "
                                            "reports" if s else
                                            "would read the sending mailbox for replies"))
                        continue
                    lines += [tag + line for line in
                              _read_mailbox(store, bs, state, config, now, imap_factory,
                                            password, replies=r, bounces=s,
                                            box="" if roster.implicit else box.id)]
                if (reply or scan) and not dry_run and not stop and state.is_paused(now):
                    lines.append(f"paused ({state.kind}): {state.message}")
                elif stop:
                    lines.append(stop)
                elif soon:
                    lines += _tick(store, settings, config, state, now, dry_run, smtp_factory,
                                   imap_factory, password, roster)
                elif not queue:
                    lines.append("nothing queued")
                if pull:                        # after the send: a slow relay never delays it
                    try:
                        lines += tracking.pull(store, config, now, opener=tracking_opener,
                                               state=state)
                    except Exception:           # a bug must not stop the sends
                        logger.exception("open tracking: the pull failed")
                        lines.append("open tracking: the pull failed (an unexpected "
                                     "error; see the log); trying again next time")
            finally:
                if owned and pusher is not None:
                    pusher.push()
            return lines
    except send.SendBusy:
        return ["another send is running; this tick does nothing"]


def _readers(roster: mailboxes.Roster, settings: send.SendSettings, state: send.SendState,
             now: datetime) -> list:
    """[(box, its settings)] of the mailboxes read this tick: every box that loaded
    cleanly, also one paused in config.toml or for its quota, but not one whose own
    login was refused (a passing Send a test, or Resume, reads it again)."""
    return [(b, mailboxes.settings_for(settings, b)) for b in roster.boxes
            if roster.implicit or not mailboxes.login_paused(state, b.id, now)]


def _waiting(root: Path, roster: mailboxes.Roster, state: send.SendState, now: datetime,
             queue: list) -> set[str]:
    """The ids of queued items whose mailbox may not send now (paused in config.toml
    or by itself): they wait without a tick of their own and are never "overdue".
    Told without the store: a reply that names no mailbox counts as not waiting (the
    tick looks again with the store open). Empty without a mailboxes list."""
    if roster.implicit or not queue:
        return set()
    smap = mailboxes.sent_map(None, outreach.items(root))
    out = set()
    for item in queue:
        if not item.mailbox and not item.follows and item.reply_to:
            continue
        box = mailboxes.item_box(roster, item, smap)
        if box is not None and mailboxes.usable(box, state, now):
            out.add(item.id)
    return out


def _stopped(settings: send.SendSettings, state: send.SendState, now: datetime,
             roster: mailboxes.Roster | None = None) -> str:
    """Why nothing is sent this tick, or '' when sending may go ahead. A problem in
    the mailboxes list stops sending (not reading)."""
    if not settings.enabled:
        return "sending is off (Settings > Sending)"
    if settings.paused:
        return "paused: the Pause button is on"
    if state.is_paused(now):
        return f"paused ({state.kind}): {state.message}"
    if roster is not None and roster.problems:
        return mailboxes.problem_line(roster)
    return settings.missing


def _read_mailbox(store: Store, settings: send.SendSettings, state: send.SendState,
                  config: dict, now: datetime, imap_factory, password, *, replies: bool,
                  bounces: bool, box: str = "") -> list[str]:
    """The reply scan and the bounce scan on one login. A refused login pauses
    sending (`box`, a mailbox of a list: that mailbox only); anything else is one
    line and the next try waits its interval."""
    from . import mailscan

    def pause(kind: str, text: str) -> None:
        if box:
            state.pause_box(box, kind, text, now)
        else:
            state.pause(kind, text, now)

    if replies:
        mailscan.mark_tried(store.root, settings, now)
    try:
        pw = password or send.get_password(settings, store.root)
    except send.SendError as err:
        if not bounces:                     # sending may be off: no pause for this alone
            return [f"replies are not read: {err.text}"]
        pause(err.kind, err.text)
        return [f"paused: {err.text}"]
    lines: list[str] = []
    try:
        with send.Mailbox(settings, pw, imap_factory) as opened:
            if replies:
                lines += mailscan.scan(store, settings, state, now, box=opened, config=config)
            if bounces:
                lines += scan_bounces(store, settings, state, now, box=opened)
    except send.SendError as err:
        if err.kind in (send.AUTH, send.REFUSED):
            pause(err.kind, err.text)
            return lines + [f"paused: {err.text}"]
        what = "the sending mailbox" if replies else "delivery reports"
        return lines + [f"could not read {what} ({err.text}); trying again next time"]
    except Exception:                       # a bug must not stop the sends
        logger.exception("reading the sending mailbox failed")
        return lines + ["could not read the sending mailbox (an unexpected error; see the "
                        "log); trying again next time"]
    return lines


def _scan_due(root: Path, settings: send.SendSettings, state: send.SendState, queue: list,
              now: datetime) -> bool:
    """Is it time to read the delivery reports? Not more often than every half hour, and
    only while something is queued or went out in the last few days. Per mailbox of a
    list (`settings` of that box), each with its own last scan."""
    if not settings.imap_host:
        return False
    stamp = _bounce_stamp(root, settings, state)
    if stamp:
        try:
            last = datetime.strptime(stamp, "%Y-%m-%dT%H:%M")
        except ValueError:
            last = datetime.min
        if now - last < timedelta(minutes=SCAN_EVERY_MINUTES):
            return False
    if queue:
        return True
    cutoff = now - timedelta(days=SENT_RECENTLY_DAYS)
    return any(i.state == "sent" and i.message_id and i.sent and i.sent >= cutoff
               for i in outreach.items(root))


def _scan(store: Store, settings: send.SendSettings, state: send.SendState, now: datetime,
          imap_factory, password) -> list[str]:
    try:
        return scan_bounces(store, settings, state, now, imap_factory, password)
    except send.SendError as err:
        if err.kind in (send.AUTH, send.REFUSED):
            if settings.mailbox != mailboxes.DEFAULT_ID:      # a box of a list: that box
                state.pause_box(settings.mailbox, err.kind, err.text, now)
            else:
                state.pause(err.kind, err.text, now)
            return [f"paused: {err.text}"]
        return [f"could not read delivery reports ({err.text}); trying again next time"]


def _tick(store: Store, settings: send.SendSettings, config: dict, state: send.SendState,
          now: datetime, dry_run: bool, smtp_factory, imap_factory, password,
          roster: mailboxes.Roster | None = None) -> list[str]:
    roster = roster if roster is not None else mailboxes.load(config, settings)
    if not roster.implicit:
        return _tick_boxes(store, settings, config, state, now, dry_run, smtp_factory,
                           imap_factory, roster)
    lines: list[str] = []
    late = [i for i in queued_items(store.root)
            if i.send_at is None or i.send_at <= now - timedelta(minutes=settings.overdue)]
    if late:
        lines.append(_replan_late(store, settings, now, dry_run, late))
    queue = queued_items(store.root)
    due_now = [i for i in queue if i.send_at is not None and i.send_at <= now]
    if not due_now:
        return lines + ["nothing due after planning"]
    if not sendplan.in_window(now, settings.plan):
        return lines + ["outside the sending window; waiting"]
    history = send.sent_history(store)
    count, cap = send.cap_status(store, settings, now, history)
    if count >= cap:
        return lines + [f"today's cap of {cap} is reached ({count} sent); waiting"]
    if history and now - history[-1].when < timedelta(minutes=settings.min_gap):
        return lines + [f"the last send was less than {settings.min_gap} minutes ago; waiting"]
    for item in due_now[:MAX_PER_TICK]:
        lines += _send_one(store, item, settings, settings, config, state, now, dry_run,
                           smtp_factory, imap_factory, password, roster=roster)
    return lines


def _pin_first(root: Path, config: dict, settings: send.SendSettings,
               roster: mailboxes.Roster, now: datetime, store: Store | None) -> None:
    """Pin mail approved before the list (`mailboxes.pin_unpinned`) on every tick with a
    list, whether or not anything is due and whether or not sending is on, so a later
    change of the heir never moves it. Under the send lock (a busy lock: the next tick);
    the store is opened only when something needs pinning."""
    if roster.problems or not mailboxes.needs_pin(root, roster):
        return
    try:
        with send.SendLock(root):
            pusher = None
            if store is None:
                store, pusher = open_store(root, config)
            try:
                _pin(store, settings, now, roster, check=False)
            finally:
                if pusher is not None:
                    pusher.push()
    except send.SendBusy:
        return


def _pin(store: Store, settings: send.SendSettings, now: datetime,
         roster: mailboxes.Roster | None = None, *, check: bool = True) -> list[str]:
    """`mailboxes.pin_unpinned` with a mailboxes list; nothing without one. `check`:
    ask the cheap `mailboxes.needs_pin` first (False: the caller just did)."""
    roster = roster if roster is not None else mailboxes.load(load_config(store.root),
                                                              settings)
    if roster.implicit or (check and not mailboxes.needs_pin(store.root, roster)):
        return []
    return mailboxes.pin_unpinned(store, roster, mailboxes.sent_map(store), now)


def _replan_late(store: Store, settings: send.SendSettings, now: datetime, dry_run: bool,
                 late: list, pin: bool = True) -> str:
    times = replan(store, settings, now, write=not dry_run, pin=pin)
    moved = ", ".join(f"{k}: {times[k]:%a %H:%M}" for k in sorted(times)
                      if k in {i.id for i in late} and k in times)
    return (f"{len(late)} overdue; {'would plan' if dry_run else 'planned'} again"
            + (f" ({moved})" if moved else ""))


def _tick_boxes(store: Store, settings: send.SendSettings, config: dict,
                state: send.SendState, now: datetime, dry_run: bool, smtp_factory,
                imap_factory, roster: mailboxes.Roster) -> list[str]:
    """The tick with a mailboxes list: the due mail grouped by its mailbox, in queue
    order, and the first of each box that may send now (not paused, under its cap,
    past its own minimum gap) goes out. Mail whose mailbox is gone is held here, once;
    mail of a paused box waits, neither planned again nor counted overdue. Within one
    tick, after a mail to a company (or its email domain) went out, a due mail to the
    same company or domain from another box waits (the next tick, or its time)."""
    lines: list[str] = []
    root = store.root
    if not dry_run:
        # Mail approved before the list: pinned to the box it goes from now, so a later
        # change of the heir never moves it. Only when there is any (`needs_pin`).
        _pin(store, settings, now, roster)
    every = outreach.items(root)
    smap = mailboxes.sent_map(store, every)
    box_of: dict = {}

    def box(item):
        if item.id not in box_of:
            box_of[item.id] = mailboxes.item_box(roster, item, smap, store)
        return box_of[item.id]

    queue = queued_items(root, every)
    gone = [i for i in queue if box(i) is None]
    for item in gone:
        reason = mailboxes.gone(item, smap, store)
        if dry_run:
            lines.append(f"would hold {item.id}: {reason}")
            continue
        try:
            send.hold(store, item, reason, now)
            lines.append(f"held: {item.id} ({reason})")
        except Exception as exc:                     # never block the rest of the queue
            logger.exception("holding %s failed", item.id)
            lines.append(f"error: {item.id}: {type(exc).__name__}: {exc}")
    paused = {b.id: mailboxes.usable(b, state, now) for b in roster.boxes}

    def may(item) -> bool:
        found = box(item)
        return found is not None and not paused.get(found.id)

    late = [i for i in queue if may(i) and
            (i.send_at is None or i.send_at <= now - timedelta(minutes=settings.overdue))]
    if late:
        lines.append(_replan_late(store, settings, now, dry_run, late, pin=False))
    if late or (gone and not dry_run):
        queue = queued_items(root)          # the new times; a hold may change others
    due_now = [i for i in queue if i.send_at is not None and i.send_at <= now and may(i)]
    if not due_now:
        return lines + ["nothing due after planning"]
    if not sendplan.in_window(now, settings.plan):
        return lines + ["outside the sending window; waiting"]
    history = mailboxes.history_for(roster, send.sent_history(store, smap))
    first: dict = {}
    for item in due_now:
        first.setdefault(box(item).id, item)
    gap = timedelta(minutes=settings.min_gap)
    went: list[tuple[str, str]] = []        # (company, domain) of what went out this tick
    for box_id, item in first.items():
        mine = roster.get(box_id)
        own = mailboxes.settings_for(settings, mine)
        tag = f"mailbox {box_id}: "
        count, cap = send.cap_status(store, own, now, history, roster=roster)
        if count >= cap:
            lines.append(tag + f"today's cap of {cap} is reached ({count} sent); waiting")
            continue
        sent = [s for s in history if s.mailbox == box_id]
        if sent and now - sent[-1].when < gap:
            lines.append(tag + f"the last send was less than {settings.min_gap} minutes ago; "
                         "waiting")
            continue
        domain = send._domain(_contact_email(store, item))
        if any(sendplan._same(item.company, domain, c, d) for c, d in went):
            lines.append(tag + f"{item.id} waits: mail to the same company went out from "
                         "another mailbox this tick")
            continue
        out = _send_one(store, item, settings, own, config, state, now, dry_run,
                        smtp_factory, imap_factory, None, roster=roster, sent_map=smap,
                        history=history)
        if out and out[0].startswith(("sent: ", "recovered: ", "would send ")):
            went.append((item.company, domain))
        lines += [tag + line for line in out]
    return lines


def _send_one(store: Store, item, settings: send.SendSettings, own: send.SendSettings,
              config: dict, state: send.SendState, now: datetime, dry_run: bool,
              smtp_factory, imap_factory, password, **known) -> list[str]:
    """One due item through `send.deliver` (`settings`: the base settings; `own`: the
    settings of its mailbox, for the dry run's guards); the report line."""
    if dry_run:
        try:
            why = send.local_hold(store, item, own, scheduled=True, config=config, now=now)
        except send.SendError as err:
            why = err.text
        return [f"would send {item.id}" if not why else f"would hold {item.id}: {why}"]
    try:
        out = send.deliver(store, item.id, settings=settings, now=now, scheduled=True,
                           smtp_factory=smtp_factory, imap_factory=imap_factory,
                           password=password, config=config, state=state, **known)
    except outreach.OutreachError as exc:        # it changed under us: nothing to send
        return [f"skipped: {item.id} ({exc})"]
    except Exception as exc:                     # a damaged file, a bug: never block the queue
        logger.exception("sending %s failed", item.id)
        error = f"{type(exc).__name__}: {exc}"
        try:  # a Message-ID on disk: a try started, so the mail may be out
            started = bool(outreach.get_item(store.root, item.id).message_id)
        except Exception:
            started = bool(item.message_id)
        reason = (send.MAY_HAVE_GONE_OUT.format(error=error) if started
                  else f"Hermit could not send it ({error})")
        send.hold(store, item, reason, now)
        return [f"error: {item.id}: {reason}"]
    return [f"{out.kind}: {item.id}" + (f" ({out.detail})" if out.detail else "")]
