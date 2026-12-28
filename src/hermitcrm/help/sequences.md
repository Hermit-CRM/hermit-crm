# Sequences

Several steps to one person over working days (emails, calls, LinkedIn and WhatsApp messages, tasks): you read and approve every text once, each step then runs on its day, and a reply stops it.

## What a sequence is

A sequence is a list of steps: an email, a call, a LinkedIn note or message,
a WhatsApp message or a task, each with a wait in working days after the step
before. An enrolment is one contact going through it. You approve all of an
enrolment's texts once, up front; after that each step comes due by itself.
Automatic emails go out on their day; every other step is yours to do, and
shows on Today.

A step can be skipped: a LinkedIn step for someone with no profile, a WhatsApp
step without a phone number with a country code, any step you skip by hand or
one left undone past its `skip_after_days`. No text may lean on another step
having happened: a contact may skip a call or never see an email, so each text
stands on its own. Do not write "as I said on the phone". The one exception
is an email with `thread = "reply"`: it goes out only when an earlier email of
the enrolment did.

**Sequences** in the menu (`/sequences`) has six tabs:

- **Due**: the steps that are yours today, as on Today.
- **Review**: the enrolments waiting for you to read and approve their texts,
  and the ones whose AI texts are still being written.
- **Active**: what runs, with *Pause* and *Stop*.
- **Needs you**: paused enrolments, and texts that changed after you approved
  them (**Read and approve again**).
- **Finished**: every step behind them, or stopped, with the reason.
- **Library**: your sequences, to create, edit and remove.

*Pause all* stops everything going out until you *Resume all*.

## Enrolling

*Enrol in a sequence* on a contact or company page, or *Enrol these in a
sequence* above the Contacts table (it takes the table's search and filters,
up to 200 people), opens a preview. Nothing is written yet. It lists who would
be enrolled, with the earliest day of each step and the steps that are skipped
for them (no LinkedIn profile, no phone number with a country code), and who
is left out and why: already in a sequence (or their company is), a company in
a closed or parked stage, a second contact of a company in the batch, a
template field that is empty for them. Where a rule is a judgement (someone
you wrote to recently, a missing approach), *Enrol anyway* takes them in; a
fact such as do-not-contact, the suppression list or a closed company never
can be lifted. *Enrol N* enrols the people listed.

**AI steps.** A step with `text = "ai"` (an email or a LinkedIn note or
message) is written by your AI tool after you enrol: it reads their website
once, then drafts each AI step in order, and each draft is shown the steps
before it so it says something new. This runs in the background; the preview
says how many drafts it costs. When the AI is not available they wait under
Review as "not prepared": *Prepare again* there once it is. A WhatsApp text is
always a template.

## Review and approve

Everyone enrolled waits under *Review* until you approve them; nothing is sent
before that. A card shows every step in order with its text and day. Edit a
text and *Save* it (*Approve* also saves what you typed, then approves that);
*Regenerate* writes an AI step again (the old text is kept under Earlier
versions). A card lists its problems: a check that fails (a gap to fill, a
subject too long) or a later text that repeats an earlier one. *Approve* is off
until they are fixed. *Decline* takes them out with a reason. *Approve the N
without problems* shows the list first, and an enrolment whose texts change
before you confirm stays in Review.

Approving is sending: the enrolment's automatic emails then go out on their
days without another question.

**After approval.** You can still edit a text that is not sent: it must pass
the checks, and it stays approved because you wrote it. A text that changed
some other way (the file edited by hand, a new email address or phone number)
is held and shows under *Needs you* as **Read and approve again**, with exactly
what would go out and where; nothing of it is sent until you approve it again.
A contact or company page shows the sequence they are in ("In sequence Trial:
step 2 of 4, next: call on Tue 20 Oct") with Pause and Stop.

## Steps that are yours

A sequence sends its automatic emails by itself. Every other step is yours,
and shows on Today under **Sequence steps due**, and under *Due*, on the day
it is due:

- **A call**: *Call* opens the contact's call menu. Log the call as usual: that
  completes the step. A call logged as a conversation (the sequence's
  `call_stops`) ends the sequence; no answer or voicemail does not.
- **A task**: *Done* when you did it.
- **WhatsApp**: *Open WhatsApp* opens the message, written and approved, in
  WhatsApp (a new tab). Send it there, then click *Sent*: the exact text is
  logged on their page. It needs a phone number with a country code (+44 ...).
- **LinkedIn**: *LinkedIn session* takes you to the session, where the step is
  a card like any other ([LinkedIn](/help/sending#linkedin)).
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

## When a sequence stops

Each run checks these first, counted from the day the enrolment was created,
so a reply that came while it waited in Review counts too:

- **A reply** stops it: an incoming email, call, message or other interaction
  from the contact or anyone at their company (a meeting counts as a meeting).
  The send job reads the sending mailbox for replies
  ([Replies and out-of-office mail](/help/sending#replies-and-out-of-office-mail)),
  and checks it once more just before each send.
- **A meeting**, logged or in the calendar import's next seven days, stops it.
- **A call** logged with an outcome in the sequence's `call_stops` stops it.
- **A bounce**, an **opt-out** or a **do-not-contact** tag stops it.
- **A closed company**: moving the company to a closed or parked stage stops
  it. When you untick the box that skips its open drafts on the Disqualify
  form, it pauses instead.
- **An out-of-office** pauses it until the return date in the mail, else for
  `sequence_ooo_days`; it carries on by itself.
- A contact or company that is no longer in the CRM, or a mail held back at
  send time, pauses it; it shows under *Needs you*.

Stopping skips every open text of the enrolment. A stopped enrolment never
starts again; enrolling the person again is a new enrolment. After the last
step it is finished.

## Mailboxes

An approved enrolment is pinned to one mailbox of its sequence's pool, and all
its emails go from that address. How mailboxes are chosen, paused and moved is
on Sending: [Several mailboxes](/help/sending#several-mailboxes).

## The Library and sequences.toml

You write sequences in *Sequences > Library*, or by hand in `sequences.toml`
in your data folder; both are the same file. *New sequence* and *Edit* open a
sequence as a form: its steps in order, each with its type, its wait in working
days, and its texts (one for every language, or one per language). *Add a
step*, *Move up* and *Remove step* change the form only; *Save* writes it to
`sequences.toml` and checks it as the app reads it. Saving rewrites that
sequence's part of the file and leaves every other line as it is; a file laid
out in a way the Library cannot change safely is left alone, and you edit it
by hand. A file changed since you opened the form (by hand, or in another
window) is not overwritten: open it again. A shipped sequence you edit becomes
your own copy (*Back to the shipped version* undoes it). Renaming a sequence
with open enrolments asks you to tick *Rename anyway*; they keep running under
the old id. *Remove* takes a sequence out of the file; with open enrolments it
asks you to tick *Remove anyway*.

Hermit CRM comes with three sequences, *Cold email: four emails*, *Cold, several
channels* and *LinkedIn first*, with texts in English, German, Dutch and French.
They name no product, so make them yours in the Library before you use them.
Their emails are cold email, and cold email needs the recipient's consent in
some countries (Germany, for example): see
[Cold email and consent](/help/sequences#cold-email-and-consent). `send_email_block_countries`
keeps a country's companies out of email.

A change applies to new enrolments. Running enrolments keep their own copy of
the steps, and enrolments waiting in Review keep the texts they were given. One
whose AI texts are being written blocks the edit until it is in Review; one
whose preparation failed blocks it until you prepare it again or decline it.

In the file, a sequence is a `[[sequence]]` table with its steps under it:

```
[[sequence]]
id = "trial"                      # lower case, digits, hyphens
name = "Trial: email, call, email"
pool = "main"                     # the mailboxes its emails go from
call_stops = ["conversation"]     # call outcomes that end it
track_opens = false               # true: open tracking, only if on in Settings

  [[sequence.step]]
  type = "email"                  # email | call | linkedin | whatsapp | task
  wait_days = 0                   # working days after the step before
  mode = "auto"                   # email: auto | manual (yours to send)
  text = "template"               # template | ai
  subject = "A question about {company}"
  body = "Hi {first},\n\nHow does {company} handle onboarding today?\n\n{owner_first_name}\n"

  [[sequence.step]]
  type = "call"
  wait_days = 2
  skip_after_days = 2             # skipped when not done by then
  brief = "Ask who owns onboarding."

  [[sequence.step]]
  type = "email"
  wait_days = 3
  thread = "reply"                # Re: the first email
  body = { en = "Hi {first}, ...", de = "Hallo {first}, ..." }
```

A template can use `{first}`, `{last}`, `{company}`, `{title}`,
`{owner_first_name}`, `{owner_name}` and your own company and contact fields
marked for messaging (a contact field holds what differs per person, such as a
personal link). A contact for whom a field is empty, or whose language has no text,
is left out when you enrol. A sequence has 1 to 12 steps.

An email step with a template text can carry files: `files = ["academy/shots/{shot}.png"]`
lists paths inside the data folder, and they may use the same fields, so each
person gets their own file. A contact whose file is not there is left out when
you enrol. The files are attached when the enrolment is written and count in its
approval, like the text.

`auto_approve = true` on a sequence approves an enrolment the moment it is
enrolled when its texts pass every check, so its emails go out on their days
without a click. Approving is sending: set it only for a text you have read and
approved yourself. An enrolment with a problem still waits under *Review*.
`hermitcrm sequence validate` checks the file and `hermitcrm check` names a
sequence with a problem; such a sequence is left out of the Library list until
it is fixed. The commands are on [CLI](/help/cli).

## Reports

Reports has a **Sequences** section once you have an enrolment: per sequence,
per step and per mailbox. See [Reports](/help/reports#sequences).

## Agents and MCP

Over MCP an agent can read sequences and enrolments (`list_sequences`,
`list_enrolments`, `show_enrolment`; the texts with `show_outreach`). No tool
enrols, approves, moves, edits a sequence or sends, and `undo` refuses a
sequence's commits, the Library's changes included. An agent with a shell
enrols, pauses, resumes, stops or runs a sequence only when you ask it in that
conversation, and may edit `sequences.toml` when asked: approving and
reapproving are the person's; see the agent rules in the folder's `CLAUDE.md`
and `AGENTS.md`, and [AI agents](/help/ai-agents#what-an-agent-cannot-do-over-mcp).

## Cold email and consent

When sending is on, Hermit sends from your own mailbox. Cold email needs the
recipient's consent in some countries (Germany, for example); you are the
sender and the controller, and you decide whom to write to. Hermit does not
check the law of your country. `send_email_block_countries` keeps a country's
companies out of email altogether ([Countries](/help/sending#countries)), and
the [Disclaimer](/help/disclaimer#sending-email) says the same.

Related: [Sending](/help/sending), [Outreach bot](/help/outreach), [Reports](/help/reports), [AI agents](/help/ai-agents)
