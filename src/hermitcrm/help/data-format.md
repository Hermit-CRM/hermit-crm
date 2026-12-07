# Data format

Every record is a Markdown file with YAML front matter in a fixed key order; the files are the only source of truth.

```text
<data>/
  config.toml                 settings, every key optional and commented with its default
  messages.toml               optional draft wording, merged over the package defaults
  layout.toml                 optional page layout: section order, hidden fields, list columns
  .secrets.toml               optional secrets (gitignored, mode 600)
  .hermitcrm-format              data format version, one integer, committed
  PIPELINE.md                 generated, never edit by hand
  CLAUDE.md, AGENTS.md        rules for AI agents
  .claude/settings.json       git commands Claude Code may not run (see Backups and undo)
  .claude/skills/hermit/SKILL.md  the /hermit skill: Claude Code runs `hermitcrm help adjust` (Make it yours)
  .claude/skills/hermit-*/SKILL.md  five everyday skills: daily, log, research, weekly, import (see AI agents)
  MESSAGING.md                your outreach playbook (hermitcrm help playbook)
  outreach/<id>.md            one outreach item each; outreach/suppressed.toml, addresses never mailed again
  dashboards/<name>.toml      optional pages of your own at /d/<name> (see Dashboards)
  inbox/                      BCC and calendar items waiting for a decision
  routines.toml               optional routines: a morning brief, AI drafts (see Routines)
  drafts/                     drafts the routines wrote, waiting on Home; handled.tsv remembers closed ones
  companies/<slug>/company.md
  companies/<slug>/contacts/<contact-slug>.md
  companies/<slug>/interactions/<id>.md
  companies/<slug>/attachments/<hash>-<name>   files kept with notes, referenced from the interaction
```

Writes are deterministic: known keys in the order below, unknown keys after
them sorted by name and preserved as they were, dates as `YYYY-MM-DD`,
datetimes as `YYYY-MM-DDTHH:MM` (local time), empty values as `key:`, bodies
byte for byte. Two writes of the same data give identical files, so diffs
show only real changes.

## Company (`company.md`)

| Key | Type | Notes |
|---|---|---|
| name | text | required |
| slug | text | equals the folder name; never changes |
| website | text | normalised to include the scheme |
| linkedin | text | |
| country | code or empty | ISO 3166-1 alpha-2; also picks the draft language |
| source | enum | linkedin-search, referral, inbound, event, list, network, other |
| stage | text | one of the stages in `config.toml` (`stages`); by default prospect, engaged, discovery, offer, won, lost, disqualified, temp-disqualified. A name the settings do not list still loads (`check` warns) |
| stage_changed | date | set whenever the stage changes |
| lost_reason | text | required in a stage with the role lost (by default `lost`); optional in a closed or parked stage (`disqualified`, `temp-disqualified`); cleared otherwise |
| requalify_on | date or empty | only in a parked stage (by default `temp-disqualified`): the day it goes back to the entry stage (`prospect`) |
| value_eur_month | int or empty | |
| product_oneliner | text | |
| next_step | text | one line |
| next_step_due | date or empty | |
| next_step_status | enum | open or done |
| next_step_done_on | date | the day it was marked done; omitted otherwise |
| tags | list | may be `[]` |
| stage_history | list of maps | see below; omitted while empty |
| created, updated | datetime | |

`tasks` is a list of maps, absent until there is one, on a company **and** on
a contact:

```yaml
tasks:
  - {text: send the pricing page, due: 2026-09-24}
  - {text: check whether the audit landed, done: true, done_on: 2026-09-21}
```

`text` is required; `due`, `done` and `done_on` (the day it was ticked off,
written by the app) are optional. A company's next step is derived, not
stored: it is the open task due first across the company's `tasks`, its
contacts' `tasks` and the `next_step` fields, which older files use and which
are read as one more task.

Plus any field you defined yourself (see below), and any key Hermit CRM does
not recognise, which is kept and written back untouched.

## Fields of your own

`fields.toml`, beside your data, describes fields Hermit CRM does not have:

```toml
[[field]]
key = "fit_score"          # the front-matter key, and the filter key
label = "fit"              # what the interface calls it
type = "number"            # text, number, date or select
applies_to = "company"     # company, contact or interaction
help = "0 to 100"          # optional, shown under the input
show_in = ["detail", "companies"]   # where it appears
```

`show_in` takes `detail` (the record's own page) plus the tables the record
appears in: `board` and `companies` for a company field, `contacts` for a
contact, `messages` for an interaction. Wherever a field is a column it can be
filtered and sorted like any built-in one. A `select` field needs `options`,
and a field with `enrich = true` and a `description` is offered to the AI when
you press Enrich.

The values are ordinary front matter, so a field you stop describing does not
lose anything: the key stays in the file and comes back the moment you
describe it again. A key that a built-in field already uses is refused, since
a custom field with that name would shadow it.

Hermit CRM had four such fields built in until 0.3.0 -- `my_score`,
`fit_score`, `fte_estimate` and `ae_count` -- which were one person's way of
working rather than a CRM's. An existing folder that used them gets a
`fields.toml` describing them, written automatically, without a single
company file being touched.

No body since format 19: the front matter is the whole file. A company's free text is company notes, which are note interactions with no contact; `hermitcrm check` warns about a body written by hand.

## Page layout

`layout.toml`, beside your data, changes how the pages are laid out and
nothing else: the order of the sections on the company, contact and home
pages and which are hidden, the fields a record page hides, and the columns of
the Companies and Contacts lists.

```toml
[company]
sections = ["timeline"]              # first; the other sections follow in their usual order
hide_sections = ["merge"]
hide_fields = ["value_eur_month"]    # built-in or your own; the value stays in the file

[companies]
columns = ["name", "stage", "fit_score", "country", "next_step"]
```

The file is optional and so is every key; without it the pages are as they
ship. A hidden field keeps its value, also when you save a form that does not
show it. `hermitcrm check` reports unknown names and syntax errors; the app
skips them meanwhile. Every section name, field and column key is in
[Page layout](/help/adjust-layout).

## Dashboards (`dashboards/<name>.toml`)

Optional, one file per dashboard, shown at `/d/<name>`: a `title`, an
optional `pin = true` (a link in the sidebar) and `description`, and one
`[[widget]]` table per widget (a list, a count, bars per value, or a
section of Reports). Widgets use the list pages' own filter keys and filter
syntax, so they never need a migration. Nothing else reads the folder;
`hermitcrm check` validates it line by line. The full reference is
[Dashboards](/help/adjust-dashboards).

## Contact (`contacts/<slug>.md`)

`first_name`, `last_name` (at least one), `slug`, `title`, `linkedin`, `email`
(lower case), `phone`, `role` (champion, decision-maker, influencer,
gatekeeper or empty), `created`, `updated`. `phone` is free text and may hold
several numbers, separated by a comma, semicolon, `|` or a new line, each with
an optional label before it and a colon or after it in brackets
(`mobile: +49 30 23125 111; +44 20 7946 0123 (direct)`); the Call menu reads
each one (see [Contacts](/help/contacts#call)). No body since format 7: notes on a
person are note interactions (`hermitcrm check` lists a body written by hand). A file that still has
a single `name` key is read by splitting on the first space and rewritten with
both keys on its next save.

## Interaction (`interactions/<id>.md`)

`date` (datetime), `channel` (email, linkedin, call, whatsapp, meeting, note), `direction`
(out, in; empty for a note), `contact` (contact slug; empty only in older or
imported files), `subject`, `framework` (optional,
omitted when empty: the id of the outreach framework the message was built with,
such as `house` or `trigger-tension-trust`, lower case letters, digits and hyphens;
it is the item's when logging marks an outreach item sent, and the id stays if the
framework is removed later), `approach` (optional,
omitted when empty: the playbook approach the message was for), `lead_rule` (optional,
omitted when empty: the research rule whose gap led the message, such as `r08`; lower
case letters, digits, hyphens and underscores; it is the item's when logging marks an
outreach item sent), `outcome` (one line; see the configured outcomes), `call_outcome` and
`call_type` (optional, omitted when empty, an outbound call only: what happened on the
line and what the call was for, each one of `call_outcomes` / `call_types` in
`config.toml`, stored as the configured name; a name removed from the list later stays
on the call that has it; migration 26 trims a hand-written one), `result` (legacy: success,
unsuccessful or empty), `source` (manual, bcc-import, calendar-import, migration, outreach),
`message_id` (imports, and email Hermit CRM sent itself: the mail's Message-ID, or
`ical:<UID>:<RECURRENCE-ID>:<attendee>` for a meeting), `attachments` (optional,
omitted when empty, after `message_id`: a list with one flow map per file,
`{file: <hash>-<name>, name: <name>, size: <bytes>, type: <media type>}`; `file` is the
name under `companies/<slug>/attachments/` (twelve hex characters of the SHA-256
of the content, a hyphen, the cleaned name), and `type` is worked out from the name
when read). Body: the message or
notes verbatim. Id: `YYYY-MM-DDTHHMM-<channel>-<direction>-<contact or company>`
(a note: `YYYY-MM-DDTHHMM-note-<contact>`), `-2`, `-3` on collision. A note is a
memo, not a touch: it never moves last touch, outcomes, follow-ups or reports.

## Stage history

`stage_history` is append-only, one map per stage change made through Hermit CRM:
`{date: YYYY-MM-DD, from: <stage>, to: <stage>, reason: <text>}` (`reason`
omitted when empty; `from` is `''` for the stage a company was created in when
that was not the entry stage, the first open one: `prospect` by default). A stage
renamed in Settings is renamed in every entry. Merging combines both lists by date. It feeds the
funnel, time in stage and closing dates on the Reports page.
`hermitcrm backfill-history` reconstructs it from git for older companies.

## Slugs

Lower-case ASCII, words joined by single hyphens, at most 60 characters;
umlauts and accents transliterated (`ä` to `ae`, `é` to `e`); legal suffixes
(gmbh, ag, bv, ltd, inc, sas, ...) dropped from the slug only; `-2`, `-3` on
collision.

## Routine drafts (`drafts/<id>.md`)

Written by a routine run (`routines.toml`, see [Routines](/help/adjust-routines)),
removed when you click *I sent it* (which logs an outbound interaction) or
*Discard*. Front matter: `routine`, `made`, `record` (company slug, or
`company/contact` for a contact routine), `company`, `contact`, `channel`,
`subject`, `basis` (the interaction it follows up), `reason`; the body is the
message. `drafts/handled.tsv` has one line per closed or skipped draft
(routine, record, basis, what, when), so a routine does not write the same one
twice. Last runs are in `inbox/.last-routines.json`, which is not in git.

## Format version and migrations

`.hermitcrm-format` holds one integer. When a release changes the format, the
next command migrates the folder in one commit named
`migrate: data format N → M (...)`, never touching an interaction body (format 6 adds
`.claude/settings.json` and the backup rules in `CLAUDE.md` / `AGENTS.md`; format 7
moves each contact's notes body into note interactions, a line starting
`DD/MM/YYYY:` dated that day, the rest dated the contact's `created`; format 8
adds the `/hermit` skill (a skill file of your own is kept), the "Adjusting
Hermit" rules in `CLAUDE.md` / `AGENTS.md` when they do not mention
`hermitcrm help adjust` yet, and `inbox/.last-routines.json` to `.gitignore`; format 9 tidies one hand-written
interaction key (format 18 drops it again); format 12 adds the
keys scheduling, sending and the LinkedIn session write to every outreach item
(`queued`, `send_at`, `send_hash`, `message_id`, `send_tries`, `send_error`,
`send_note`, `invite_sent`, `accepted`, `pitch_sent`), empty; format 13 allows
`source: outreach` on an interaction and changes no file; format 14 adds the
"Sending mail" rules to `CLAUDE.md` / `AGENTS.md`: an agent never schedules or sends
unasked, see [Sending](/help/sending); formats 15 and 16 trim a hand-written
`framework` and put it in lower case, and drop an empty one, on outreach items and
then on interactions); format 17 drops the `angle` key from outreach items and
format 18 drops it from interactions. Format 19 moves each company's notes body into note interactions (channel `note`, no contact, `source: migration`): a line starting with a date (`21-10-2026`, `21/10/2026`, `21.10.2026` or `2026-10-21`, followed by the end of the line, a space, `:` or `-`) opens a note on that day with the lines under it, text before the first dated line is a note dated at the company's creation (else last update), and `Imported fields (yyyy-mm-dd):` opens one too. The time of day is not kept. `company.md` keeps its front matter byte for byte, `updated` included. Formats 20 and 21 reserve interaction attachments and the source `linkedin-import`,
and format 22 reserves the outreach item key `stage_override` (absent when empty: the
stage of a company that was not open when a draft was made for it on purpose) and
the skip reason `company-closed`, and format 23 reserves the outreach item key
`attachments` (absent when empty: the files that go out with an email, see
[Sending](/help/sending)); none changes a file. Formats 24 and 25 reserve the key
`lead_rule` on outreach items and then on interactions (absent when empty; a
hand-written one is trimmed and put in lower case, and an empty one or one that is not
shaped like a rule id is dropped). Format 26 lets an interaction record a call
outcome and a call type. Formats 27 and 28 reserve what sequences write, and change
no file: on an outreach item the keys `enrolment`, `step` and `mailbox` (absent when
empty), the state `planned` (a sequence's approved mail waiting for its day), the
skip reason `sequence-stopped` and the channel `whatsapp`; on an interaction the
source `reply-import`. A sequence's enrolment is one file in `sequences/<id>.md`,
front matter only, and the definitions are in `sequences.toml`. Format 29 adds the
"Sequences" rules to `CLAUDE.md` / `AGENTS.md`: an agent never approves a sequence.
Format 30 lets an enrolment record `auto_replies`, the Message-IDs of the
out-of-office mails that paused it (absent when none; no file changes).
Format 31 changes one bullet in the "Sending mail" rules of `CLAUDE.md` / `AGENTS.md`:
an agent does not change the `mailboxes` list in `config.toml` either. A file you
edited is left alone.
The latest format is 31;
`hermitcrm migrate --dry-run` lists the files first and `git revert` undoes it. A
folder written by a newer Hermit CRM is refused until you upgrade.

## Commits

One commit per write, with a fixed message shape: `company: <slug> created`,
`company: <slug> stage <old> -> <new>`, `contact: <company>/<slug> updated`,
`interaction: <company> <channel> <direction> <contact> <date>`,
`import: ...`, `bcc: ...`, `calendar: ...`, `bulk: <summary>` for one `hermitcrm set`
(many records, one commit, with its own undo), `routine: <name>: ...`, `ai: ...` for
enrichment and agent-made changes (`ai: adjust: <what>` for a change made through
[Make it yours](/help/adjust)), `pipeline: rebuild`. Rolling back is
`hermitcrm undo <sha>`, a new commit named `Revert "<subject>"` (git's own
revert), or plain git: `git checkout <sha> -- <path>`, then `hermitcrm rebuild`.

Related: [Companies](/help/companies), [Interactions](/help/interactions), [AI agents](/help/ai-agents), [Sending](/help/sending), [CLI](/help/cli)
