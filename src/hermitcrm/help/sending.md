# Sending

Sends the email you approved from the Outreach page, now or spaced over the working day, from a mailbox of its own; LinkedIn is a paced session where you click Send yourself. You approve every message.

Until now the outreach bot only wrote and checked: you copied each message into
your mail or LinkedIn, and logging it afterwards marked the item sent. That is
fine at five a day and breaks at fifty. Sending adds two things, both off until
you turn them on, and neither one writes anything you did not approve.

## Set it up (about 30 minutes, once)

1. **A separate mailbox.** Use a mailbox on its own domain (for example
   `sam@try-example.com`, not your main address). Cold email can hurt the
   reputation of the domain it is sent from; a separate one keeps your main
   domain safe. Give the new domain SPF, DKIM and DMARC (a DMARC record with
   `p=none` is enough at this volume).
2. **An app password.** With Gmail or Google Workspace: turn on 2-Step
   Verification, then make an app password named "Hermit CRM"
   (<https://myaccount.google.com/apppasswords>). A Workspace admin can switch
   app passwords off, and changing the account password revokes them. Only
   Gmail and Google Workspace are tested; iCloud and Fastmail should work;
   Microsoft has switched off password sign-in, so Outlook.com and Microsoft
   365 do not.
3. **Settings > Email & calendar > Sending.** Pick the provider, the sending
   address and the app password (kept in the Keychain or `.secrets.toml`, never
   in `config.toml`), tick **Sending is on**, press **Send a test to myself**
   (a wrong password shows the server's exact reply), then **Turn on scheduled
   sending**. One app password covers sending and the reply check. (An empty IMAP server switches the
   reply check, the Sent check and the bounce scan off: then a send that stopped halfway cannot be
   looked up in Sent, so use it only if your provider has no IMAP.)
4. **An opt-out line** (optional). If your playbook sets `opt_out:` in
   `MESSAGING.md`, one sentence or one per language, a cold first touch carries
   it and a scheduled one is held when it was edited out. Without it nothing is
   added and nothing is checked. The **Opted out** button and the suppression
   list work either way.
5. **Energy settings.** The Mac must not sleep on power during the window:
   launchd runs nothing while it sleeps. `hermitcrm doctor` reads the setting
   and warns; it never changes it.

## What it does

On the Ready tab each email card has **Send now** and **Schedule**, and **Schedule
all ready email** shows the proposed times first and asks you to confirm. A
queued card says when it goes out ("goes out Tue 20 Oct, 09:47"); the
**Scheduled** tab lists them with **Unschedule**, **Send now** and **Move to
front**. The strip at the top of the page shows today's count against the cap,
the next send and **Pause**, the kill switch: one click, effective from the
next tick.

A job (`hermitcrm send due`, every 3 minutes) sends **one** queued email per run.
Before each send it checks again:

- sending is on, not paused, inside the window, under today's cap, and the last
  send was at least the minimum gap ago;
- the text is still exactly what you approved (an edit on the page, or by hand
  in the file, puts it back to Ready). A file set to `queued` by hand or by an
  agent, without pressing **Schedule**, is held the same way and goes back to
  Ready ("it was never scheduled in the app"); **Send now** still sends it;
- the contact has an email address that is not on the suppression list, and the
  company is still open and not do-not-contact;
- **nobody there has written to you** since you approved it: in the CRM, and in
  the sending mailbox itself (one IMAP search, only when an item is about to go
  out). If they did, it goes back to Ready with "they wrote to you on 16 Oct".
  An out-of-office does not count. For a sequence's mail, a reply from anyone
  in the thread of its earlier mails counts too;
- the checks still pass, and, when your playbook has an opt-out line, a cold
  first touch still carries it.

Nothing is dropped silently: whatever holds an item puts it back on the Ready
tab with the reason.

### The spacing

How many a day, and when:

| Setting | Default | Meaning |
|---|---|---|
| `send_window`, `send_days` | `08:30-17:30`, Mon-Fri | when mail may go out, in your time zone |
| `send_daily_cap` | 50 | the most per day, after the ramp |
| `send_ramp` | `[10, 20, 30, 40]` | the cap for weeks 1, 2, 3... counted from the first send |
| `send_min_gap_minutes` | 3 | the least time between two sends |
| `send_company_gap_hours` | 24 | two contacts at one company (or one email domain) go out a day apart |
| `send_grace_minutes` | 10 | the earliest slot after Schedule, so a mistake can be undone |
| `send_overdue_minutes` | 20 | later than this an item is planned again, never sent in a burst |
| `send_attachment_max_mb` | 10 | all the files of one email together, in MB (1 to 25); see "Files" below |
| `send_email_block_countries` | none | countries never emailed (see below) |
| `send_reply_scan_minutes` | 10 | how often the mailbox is read for replies (see "Replies and out-of-office mail"); 0 switches it off |
| `sequence_ooo_days` | 7 | how long a sequence pauses after an out-of-office that names no return date |

The gap between two sends is the window divided by the day's cap, times a factor
between 0.6 and 1.4 that depends only on the item (so the page and the worker
agree), never below the minimum gap: at 50 a day about 11 minutes, at 10 about
54. Follow-ups and replies to interest go first, then first touches in the order
they were queued. An item keeps the time the page showed unless it is overdue.
A Mac that slept for two hours plans what is overdue again and sends one at a
time; it never catches up in a burst.

**How much is too much.** 50 a day is the plan, reached from 10 a day in the
first week, 20 in the second, 30 and 40 after that. Raise `send_daily_cap` (and
the ramp) in steps, only while replies hold up and bounces stay low. More than 150 a day for more than one or two days in a row is
strongly discouraged (a mailbox that does it ends up in spam), so after two
send-days above 150 the third is held at 150 whatever the setting says.
Settings says the same next to the box. Reputation, not the provider's limit
(Gmail allows 2,000 a day), is the ceiling, and a brand new domain deserves a
slower start than the default ramp: lower `send_ramp` if you are unsure.

**Send now** ignores the window and the gap (a reply to interest should not wait
for a slot), but it counts toward today's cap, runs the same checks and is
refused while sending is paused. It is meant for replies and one-offs.

### When it goes wrong

| What happened | What it does |
|---|---|
| The login is refused (a revoked app password) | Pauses everything (with [several mailboxes](/help/sending#several-mailboxes), only that mailbox); a red banner on every page shows the server's own words; nothing retries until a new **Send a test** passes |
| The mail server's certificate cannot be verified (self-signed, expired or for another host name) | Pauses everything with the same banner, which says what is wrong; fix the host name or the server, then a passing **Send a test** lifts it |
| The daily quota is exceeded | Pauses (that mailbox only, with several) until the next window, then plans again |
| A temporary error (421, 450, a timeout, no network) | Tries again in 15 minutes, up to 3 times, then the item is failed. Without an incoming mail server, the retry is held back to Ready instead (see below) |
| The address does not exist | The item is failed and the address goes on the suppression list |
| The server refuses the one message: too large (code 552 or "message size exceeds"), or a file type it blocks | That item is failed with the server's words. Sending is **not** paused and the address is **not** suppressed: attach fewer or smaller files, or send a link, then **Retry** |
| The process stopped between sending and logging | The next run looks for the Message-ID in Sent: found, it logs it; not found, it sends again with the same Message-ID. Never twice |
| An earlier try may have gone out and **no incoming mail server** is set, so Sent cannot be checked | The scheduled sender does not send it again. The item goes back to Ready with the note "may have gone out ... look in Sent". Look in Sent in your mail app: if the mail is there, it went out (skip the item); if not, press **Send now** |
| Hermit stopped after it started sending (logging failed, say a full disk) | The item goes back to Ready with "it may have gone out. Look in Sent ... before you send it again", not "could not send it" |
| Too many bounced (more than 3 of the last 50, or over 5%) | Pauses with a banner: a list-quality problem, check where the addresses came from |

Each message gets a `Message-ID` on your sending domain, written on the item and
committed **before** it goes out; a follow-up or reply carries `In-Reply-To` and
`References`, so it threads under the mail it follows. By default the mail is
plain text, UTF-8, exactly as approved: no HTML, no links in a first touch (unless
its framework allows one), no tracking pixel, no BCC and no List-Unsubscribe header
(a one-to-one mail that looks like a newsletter is what filters punish). Only
[open tracking](/help/sending#open-tracking), off unless you switch it on, adds an
HTML copy. It is logged once, as an outbound email with `source: outreach`; a
later BCC import of the same mail adds nothing.

### Files

An email can carry files: on the Outreach card, a draft or a ready email has a
**Files** box. Pick files, drop them on the box, paste a screenshot, or choose
**attach again** for a file already on that company (the deck you sent last
time). Changing the files needs a draft or a ready item; a scheduled one must be
unscheduled first, because the text you approved and the files go together:
the hash taken at Schedule time covers both, so a file added, removed or changed
later holds the item back with a note instead of sending something you did not
approve. A file that has gone missing from the folder holds it back too. The hash
covers the contact's email address as well: change it after Schedule and the mail
comes back to ready, to be scheduled again for the new address.

All the files of one email together may not pass `send_attachment_max_mb`
(default 10, at most 25), because mail grows by about a third on the wire and
most servers refuse more than 25 MB. The mail then has the approved text first
and each file after it, and the logged email carries the same files (not copies).
LinkedIn messages cannot carry files.

The card warns, without stopping you, when the text says "attached", "anbei",
"im Anhang", "in bijlage", "ci-joint" or "pièce jointe" and no file is attached,
and when a cold **first** email carries a file: unexpected attachments are one of
the things spam filters look for, so a link, or sending the file after they reply,
usually works better.

## Bounces and opt-outs

Every half hour, while something is queued or went out in the last three days,
the sending mailbox is searched for delivery reports (from mailer-daemon or
postmaster). An address that bounced goes on the **suppression list**
(`outreach/suppressed.toml`: address, reason, date, item), a note goes on the
contact's timeline and the item is flagged. The planner never schedules a
suppressed address and the worker never sends to one. A report counts only when
it names a mail you sent (its Message-ID) and the address that mail went to:
anyone can write a delivery report, and a made-up one is ignored. A provider that
leaves the Message-ID out is not recognised either; add such an address by hand
with `hermitcrm outreach opt-out company/contact`.

**Opted out** (on a reply under Replies to interest, on the contact page, or
`hermitcrm outreach opt-out company/contact`) puts the address on the list and
skips every open item for that person. Delete a table from the file to mail an
address again.

## Replies and out-of-office mail

While a sequence is open, or a mail went out in the last 30 days, the send job
reads the **new** mail in the sending mailbox every `send_reply_scan_minutes`
(All Mail where the provider has one, else the inbox), also with sending off or
paused. Only the headers are read first. A mail is fetched whole only when it
answers one of the app's own mails (its `In-Reply-To` or `References`), comes
from a contact in a sequence or mailed in the last 30 days, or is a delivery
report. Everything else is never fetched or kept. Your own mail is skipped, and
so are read receipts, newsletters and other list mail, and an answer in the
thread from a colleague on your own email domain.

- **A reply** is logged on the contact's timeline as an incoming email (source
  `reply-import`, without the quoted thread), on the contact the mail went to,
  even when someone else at their company answered. A sequence stops on it at
  the next run. The BCC import and the scan never log one mail twice, also when
  you forwarded the reply to the BCC address. A reply you typed in by hand
  before the scan read it can show twice.
- **An out-of-office** is never logged. It pauses the person's active sequence
  until the return date it names (in English, German, Dutch or French), or for
  `sequence_ooo_days` when it names none;
  the sequence carries on by itself on that day. "No longer with the company"
  pauses it with no end: look, then resume or stop it. The same mail never
  pauses a sequence twice, and it never undoes a pause you made yourself. A
  subject that starts with `Re:` or `AW:` is a person, not an out-of-office,
  unless the mail itself says it is an automatic reply.
- **A sender that cannot be verified** is skipped with one line in the log, when
  the mail is not an answer to one of yours: the mailbox's own check
  (`Authentication-Results`) says the From may be forged.
- **A bounce** is handled as in "Bounces and opt-outs" above.

A refused login pauses sending, as a send does; any other failure is one line
in the send log and waits for the next interval; a message the server will not
hand over is skipped with one line. `hermitcrm doctor` says when
replies are not read and why (no IMAP server, the send job not installed, a
refused login, the scan switched off), warns when the reads have failed for a
while, and warns when the mailbox has no All Mail folder: a reply you move out of the inbox before the scan then goes unseen.
`send_reply_scan_minutes = 0` switches the scan off; the check just before each
send still looks for mail from that contact, and a reply then stops a sequence
once it is logged (by hand or by the BCC import).

## Sequences

A sequence sends several steps to one person over working days: emails, calls,
LinkedIn and WhatsApp messages and tasks. Its automatic emails go out through
the sending described here, after you approved its texts. How to write, enrol,
review and stop one is on [Sequences](/help/sequences).

## Sequence steps that are yours

The steps a sequence leaves to you (a call, a task, a WhatsApp message, a
LinkedIn step, a manual email) show on Today under **Sequence steps due**. What
each row offers is on [Sequences](/help/sequences#steps-that-are-yours).

## Several mailboxes

One mailbox sends about 50 a day before it starts to look like a bulk sender.
To send more, send from several: **Settings > Sending > Mailboxes**
([/settings/mailboxes](/settings/mailboxes)). Without a list nothing changes:
mail goes from the Sending settings, as before. With a list each mailbox has its
own address, so `send_from` is not needed.

**A mailbox** is one address mail can go out from, with its own app password
(a Gmail or Google Workspace mailbox, best on a domain of its own), its own
daily cap and ramp, and its own **Pause**. The window, the days, the gaps
between sends and the countries you never email are the Sending settings, for
all of them. Each mailbox is read for replies and bounces, as one mailbox was.

**Adding one.** *Add a mailbox*: an id (a short name such as `kim`), the
address, the app password, and the servers when they are not Gmail's. Press
**Test** on its row: it logs in and sends one line to you from that address.
The first mailbox starts from your Sending settings, so the address you send
from today becomes mailbox one. Every address must be one of your addresses
(Settings adds it). The password is kept in the Keychain or `.secrets.toml`,
one per mailbox, never in `config.toml`.

**The heir.** The first mailbox is marked *heir*. Mail that names no mailbox
goes from it: a single email from the Outreach page, mail you approved before
the list existed. To make another one the heir, tick *Make this the heir* on
it; that is refused while mail that names no mailbox is waiting, because it
would then go from the new heir.

**Mail sent before the list** went from the Sending settings' account. The
mailbox on that account (the same login and SMTP server) keeps its count and
its ramp, so adding a list to a folder that already sends does not start the
ramp again, and it is asked for replies to it. A new mailbox starts its own
ramp at week 1. When no mailbox is that account, the old mail counts for no
mailbox's cap or ramp, but it still spaces mail to the same company, and a
follow-up to it goes from the heir as a new thread.

**The pool.** Mailboxes belong to a pool, `main` unless you name another. A
sequence sends from the mailboxes of its pool (`pool = "..."` in
`sequences.toml`, `main` by default), so a sequence for one market can use its
own mailboxes.

**One company, one mailbox.** When you approve an enrolment it is pinned to
one mailbox, and all its emails go from that address:

- the mailbox of the company's other running (active or paused) enrolment,
  else the mailbox that last wrote to the company, when it may send;
- else the mailbox of the pool with the least mail planned for the next seven
  days, for its cap.

A mailbox that cannot send (paused, a refused login) is passed over. When none
of the pool can send, the enrolment is pinned all the same and waits under
*Needs you*; only a pool with no mailbox at all refuses the approval.

Where it is decided, the page says it before the mail goes: "From
kim@example.com (mailbox b)" on the Outreach card of a queued or ready email
with a mailbox, on the enrolment's page, and in `hermitcrm sequence
reapprove`. An enrolment waiting for review says "From: chosen when you
approve (pool main)".

A follow-up goes from the mailbox that sent the mail it follows, also outside
a sequence; an answer to their reply from the mailbox that last wrote to that
person (else to their company, else the heir). Mail never goes from another
address on its own: when its mailbox cannot send, it waits.

**Mail approved before the list.** On its first run after you add the list,
the send job pins every email that is approved but not sent to the mailbox it
would go from (the heir, or the mailbox of its thread), and the enrolments with
it, in one commit ("send: pinned 3 queued mails to their mailbox"). A sequence
that was running carries on from the address that started it.

**When a mailbox stops.** A refused login or a full daily quota pauses that
mailbox only; the others go on sending. The red banner names the mailbox and
its server's words, the Outreach strip has a *Resume* for it, and a passing
**Test** lifts a login pause. Its enrolments show under *Needs you* ("waiting
on mailbox kim: ...") with **Move**. A problem in the list itself (two
mailboxes with one login, no heir, an address that is not yours) stops all
sending with one plain line, until it is fixed; replies are still read.

**Move.** *Move* on the card of a running or paused enrolment (or `hermitcrm
sequence move ID --mailbox M`) pins it to another mailbox of its pool. Its next email
then starts a new thread from the new address, so read and approve its texts
again. If a send from the old mailbox may have gone out halfway, Move looks in
that mailbox's Sent folder first; when it cannot, tick *I checked* on the page
after you looked yourself (on the command line, `--checked` followed by the code
it prints).

**Pause and Remove.** *Pause* keeps a mailbox's mail waiting; it is still read
for replies. *Remove* is refused while an enrolment is pinned to it or its mail
is not sent yet (Move the enrolments, or wait until the mail is sent or skip
it), for the heir while there are others, and for 30 days after its last send,
so replies to it are still read: pause it instead. Removing the last mailbox
removes the list: mail goes from the Sending settings again.

**What doctor shows.** `hermitcrm doctor` has a line per mailbox: its address,
today's count against its cap, its ramp week, and ok or why it is paused; then
whether its password is stored and, while a sequence is open, whether replies
are read from it. With
`--online` it logs in to each, and looks up the SPF, DMARC and DKIM records of
each sending domain (it needs `dig`; DKIM only for Google's selector, and
`gmail.com` is skipped).

**Limits.**

- A mailbox you take out of `config.toml` by hand is no longer read for
  replies. Remove it on the page, which waits until its replies are in.
- An empty SMTP or IMAP server on the page means the Sending one. To stop a
  mailbox from being read, edit `config.toml` (`imap_host = ""`). A mailbox
  that is not read is not asked for replies before another mailbox writes to
  the same person; one whose login is paused is, so that mail waits until it
  can be read.
- A daily cap or a ramp equal to the Sending value is not written for the
  mailbox, so it follows the Sending value when that changes. Write another
  number to fix it.
- The page refuses to change a mailbox's address, login or servers while it has
  mail on its way (add a new mailbox and Move instead). A sequence's email is
  approved with its mailbox's From address, so after an edit of `from` in
  `config.toml` by hand it is held until you approve it again. Not covered: mail
  an earlier version approved (until it is approved again), the display name,
  the login and the servers, mail outside a sequence, and `send_from` without a
  mailboxes list.
- `hermitcrm sequence move --checked` needs the code it prints, so a check
  cannot be skipped by accident.

## LinkedIn

LinkedIn's User Agreement (8.2) forbids automated sending, and a restricted account
is lost for good, so Hermit does not send on LinkedIn, ever. The **LinkedIn
session** on the Outreach page puts one approved touch in front of you at a time:

1. **Start session.** Counters at the top: invites today 0/20, the last 7 days
   0/80, messages today 0/40, this session 0/10.
2. A card shows the person and the text (a connection note up to 300 characters,
   a message up to 600). **Open profile & copy** copies the text and opens their
   profile in a new tab. You click Connect, Add a note, paste, Send.
3. Back on the card: **Sent** logs an outbound LinkedIn message with the exact
   text; **Already connected** turns the card into the message that would have
   followed the note; **Couldn't send** asks why (profile gone, LinkedIn's
   weekly-limit message, something else). The weekly-limit message pauses invites
   until the 7-day count drops.
4. The next card unlocks after a 45-120 second countdown that varies. After 10
   touches the session is done and the next can start two hours later.

The queue is answers and follow-ups to people you already talk to, then
connection notes, then messages to people who accepted. Sent invites wait under
**Waiting to accept**; **Accepted** brings the person's message into the queue.
An invite pending for 21 days gets a reminder to withdraw it: many pending
invites count against the account.

A sequence's LinkedIn step is a card here on the day it is due, oldest first,
counted against the same caps. With the cap reached it waits; after three
working days the sequence skips it and moves on. On a sequence's connection
note, **Already connected (skips this step)** skips it when there is no message
to send after it; a later LinkedIn message step still goes. A sequence's
message card has **Not connected**, which skips that step. Mark **Accepted**
when they accept: a later message step needs it. A card never shows for a
sequence that is paused or stopped. Realistic volume is about 20 invites and
30-40 messages to connections a day. 50-100 invites a day is not available by
any method.

## Countries

German and Austrian law (UWG §7(2) no. 2, TKG §174) require prior consent for
advertising email, business to business included, and an opt-out line does not
cure that. The UK and the Netherlands are looser for B2B. This is not legal
advice. `send_email_block_countries` (Settings > Sending > Never email these
countries) keeps a country's companies out of the queue; the card then suggests
LinkedIn. It is empty by default: each folder decides.

## Open tracking

Off by default, and most folders should leave it off. With it on, a sequence's
email gets a second, HTML copy of the same text with a 1x1 image in it. When the
recipient's mail app loads the image from your relay, the relay notes the minute.
Hermit asks the relay for those notes every 15 minutes and shows them as "Opened
3 times, last today 10:12" under the email on the enrolment's page, on a call
that is due after it (such calls come first on Today and under Sequences > Due),
and as an *opened* column in Reports. An open never stops, starts or skips a step.

**Consent.** In the EU such a pixel needs the recipient's consent (ePrivacy
Directive, article 5(3); CNIL, April 2026), and cold email rarely has it. You are the sender and decide where it is
allowed. This is not legal advice.

**Unreliable.** Read the numbers as a hint, never as a fact:

- Apple Mail often loads every image itself, through Apple's proxy, whether the
  mail is read or not. Those opens do not count.
- A security scanner often fetches images as the mail arrives. An open less than a
  full 3 minutes after sending does not count.
- Your own views of the sent copy in your mail app, and the copy quoted in a reply,
  load the image too: they count as opens.
- Mail apps that block images show nothing, so "not opened" means little.

**What it takes.** All four, or nothing is tracked:

1. Settings > Sending > Open tracking: tick "I understand", switch it on, and give
   a relay per sending domain (`example.com = https://t.example.com`) and the
   relay's secret. The secret is kept in `.secrets.toml` or your system's
   password store, never in `config.toml`.
2. `track_opens = true` on the sequence in `sequences.toml`. An agent may set it;
   it does nothing until you switch tracking on in Settings.
3. The contact's company has a country, and it is not in *Never track these
   countries*. The default list is every EU and EEA country plus Switzerland and
   the UK. A company without a country is never tracked. The list takes ISO
   country codes only: `EU` or `EEA` is refused, and an entry that is not a code
   in `config.toml` stops all tracking until it is fixed (doctor names it).
4. The email goes from a sending domain that has a relay.

A mail that does not meet all four goes out exactly as without tracking: plain
text, no image, no request anywhere. Manual emails and your replies to a contact are never tracked.

**The relay** is yours: a small Cloudflare Worker whose code is in the `relay/`
folder of the source, with `PROTOCOL.md` on how to deploy it under your own
domain. It stores the token, the minute and whether the fetch came from Apple's
or Google's image proxy, for 90 days; no IP address and no browser string. The
token is random and means nothing without your folder. Cloudflare, as the host,
sees the IP address of each fetch.

**The settings** are `tracking_understood`, `tracking_enabled`, `tracking_hosts`
and `tracking_block_countries` in `config.toml`. `tracking_understood` is a
setting like any other: ticking it is how you say you read the above. Each
tracked email records `track_token`, `opens`, `opened` and `open_last` in its
outreach file. The approval of a text does not cover the image, so switching
tracking on or off never sends an approved text back for review. When the relay
cannot be reached, the send job says so in one line and goes on; when its clock
is off by more than 2 minutes, the doctor says so.

## From the command line

```
hermitcrm send test [--mailbox ID]   log in over SMTP and IMAP and mail a test to yourself
hermitcrm send status             on/off, today's count against the cap, the queue, why paused
hermitcrm send due [--dry-run]    one tick of the worker
hermitcrm send pause | resume [--mailbox ID]   the kill switch, and lifting a pause
hermitcrm sequence move ID --mailbox M [--checked CODE]   pin an enrolment to another mailbox
hermitcrm outreach schedule ID... | --all-ready [--dry-run]
hermitcrm outreach unschedule ID | front ID | retry ID | send-now ID
hermitcrm outreach opt-out COMPANY/CONTACT
hermitcrm schedule install --send
```

Agents never schedule or send unless you ask in that conversation: there is no
MCP tool for it, and the folder's `AGENTS.md` says so. The real limit on any
damage is the daily cap and the window.

Related: [Outreach bot](/help/outreach), [Playbook](/help/playbook), [Settings](/help/settings), [CLI](/help/cli)
