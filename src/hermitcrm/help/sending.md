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
`References`, so it threads under the mail it follows. The mail is plain text,
UTF-8, exactly as approved: no HTML, no links in a first touch (unless its framework
allows one), no tracking
pixel, no BCC and no List-Unsubscribe header (a one-to-one mail that looks like
a newsletter is what filters punish). It is logged once, as an outbound email
with `source: outreach`; a later BCC import of the same mail adds nothing.

### Files

An email can carry files: on the Outreach card, a draft or a ready email has a
**Files** box. Pick files, drop them on the box, paste a screenshot, or choose
**attach again** for a file already on that company (the deck you sent last
time). Changing the files needs a draft or a ready item; a scheduled one must be
unscheduled first, because the text you approved and the files go together:
the hash taken at Schedule time covers both, so a file added, removed or changed
later holds the item back with a note instead of sending something you did not
approve. A file that has gone missing from the folder holds it back too.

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
suppressed address and the worker never sends to one.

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

A sequence is a series of emails, calls, LinkedIn and WhatsApp messages and
tasks to one person, spaced out over working days. You write the sequences in
*Sequences > Library*, or by hand in `sequences.toml` in your data folder;
**Sequences** in the menu runs them.

**The Library.** *New sequence* and *Edit* open a sequence as a form: its
steps in order, each with its type, its wait in working days, and its texts
(one for every language, or one per language). *Add a step*, *Move up* and
*Remove step* change the form only; *Save* writes it to `sequences.toml` and
checks it as the app reads it. Saving rewrites that sequence's part of the
file and leaves every other line as it is; a file laid out in a way the
Library cannot change safely is left alone, and you edit it by hand. A
shipped sequence you edit becomes your own copy (*Back to the shipped
version* undoes it). A change applies to new enrolments: running ones keep
their own copy of the steps, and one whose AI texts are being written blocks
the edit until it is in *Review*.

**Enrol.** *Enrol in a sequence* on a contact or company page, or *Enrol these
in a sequence* above the Contacts table (it takes the table's search and
filters, up to 200 people), opens a preview. Nothing is written yet. It lists
who would be enrolled, with the earliest day of each step and the steps that
are skipped for them (no LinkedIn profile, no phone number with a country
code), and who is left out and why. Where a rule is a judgement (someone you
wrote to recently, a missing approach), *Enrol anyway* takes them in; a fact
such as do-not-contact or a closed company never can be lifted. *Enrol N*
enrols the people listed.

**AI steps.** A step with `text = "ai"` (an email or a LinkedIn note or
message) is written by your AI tool after you enrol: it reads their website
once, then drafts each AI step in order, and each draft is shown the steps
before it so it says something new. This runs in the background; the preview
says how many drafts it costs. When the AI is not available they wait under
Review as "not prepared": *Prepare again* there once it is. A WhatsApp text is
always a template.

**Review.** Everyone enrolled waits under *Review* until you approve them;
nothing is sent before that. A card shows every step in order with its text and
day. Edit a text and *Save* it (*Approve* also saves what you typed, then
approves that); *Regenerate* writes an AI step again (the old
text is kept under Earlier versions). A card lists its problems: a check that
fails (a gap to fill, a subject too long) or a later text that repeats an
earlier one. *Approve* is off until they are fixed. *Decline* takes them out
with a reason. *Approve the N without problems* shows the list first, and an
enrolment whose texts change before you confirm stays in Review.

**After approval.** Each step runs on its day; a reply, a meeting, a bounce, an
opt-out or a closed company stops the sequence by itself. *Active* lists what
runs, with *Pause* and *Stop*; *Pause all* stops everything going out until you
*Resume all*. You can still edit a text that is not sent: it must pass the
checks, and it stays approved because you wrote it. A text that changed some
other way (the file edited by hand, a new email address or phone number) is
held and shows under *Needs you* as **Read and approve again**, with exactly
what would go out and where; nothing of it is sent until you approve it again.
A contact or company page shows the sequence they are in ("In sequence Trial:
step 2 of 4, next: call on Tue 20 Oct") with Pause and Stop.

## Sequence steps that are yours

A sequence sends its automatic emails by itself. Every other step is yours,
and shows on Today under **Sequence steps due** on the day it is due:

- **A call**: *Call* opens the contact's call menu. Log the call as usual: that
  completes the step. A call logged as a conversation (the sequence's
  `call_stops`) ends the sequence; no answer or voicemail does not.
- **A task**: *Done* when you did it.
- **WhatsApp**: *Open WhatsApp* opens the message, written and approved, in
  WhatsApp (a new tab). Send it there, then click *Sent*: the exact text is
  logged on their page. It needs a phone number with a country code (+44 ...).
- **LinkedIn**: *LinkedIn session* takes you to the session, where the step is
  a card like any other (see below).
- **A manual email**: *Send now* while sending is on; with sending off,
  *Open in mail* and *Log it* once you sent it from your own mail program.

Every row also has *Skip*, which skips that step and moves the sequence on. A
step with `skip_after_days` in its sequence is skipped by itself when it is
still undone that many working days later (a LinkedIn step after three).

A row offers its WhatsApp, mail or LinkedIn link only when the message may go
out now: the sequence is still running and at that step, the person has not
replied or booked a meeting (logged a minute ago counts), and the text and the
number or address are the ones you approved. Otherwise the row says why and
offers *Skip* alone; a changed text is approved again on its sequence's page
(Read and approve again). If you sent a message anyway, log it on their page.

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
  mail on its way (add a new mailbox and Move instead); an edit of
  `config.toml` by hand is not caught.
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
