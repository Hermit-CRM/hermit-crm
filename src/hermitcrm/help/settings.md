# Settings

`/settings`: who you are, mail and calendar capture, backup, appearance, fields of your own, AI (Enrich and Ask the Hermit), outcomes, the daily schedule, access from a phone or an AI client, Support Hermit, and About.

The page has five tabs: **General** (You, AI, Autopilot, After-contact
suggestions, Appearance, Support Hermit, About), **Email & calendar** (BCC capture, Calendar), **Your CRM** (Fields,
Drafts, Task types, Deal stages, Outcomes), **Backup**, and **Advanced** (Schedule, access
from a phone or an AI app, checking the installation). A section that is set
up leads with its status, such as the last import; its form opens under
**Change …**, and **How it works** links to its heading on this page.

Every section writes `config.toml` in the data folder, keeping its comments;
secrets (the mail app password, the calendar URL) go to `.secrets.toml`
(mode 600) or the system's secret store, never to `config.toml`. Hermit CRM looks
for each secret in this order: the environment (`HERMITCRM_BCC_PASSWORD`,
`HERMITCRM_CALENDAR_ICS_URL`), then `.secrets.toml`, then the secret store. The secret
store is the Keychain on macOS and the Secret Service on Linux (GNOME Keyring,
KWallet or KeePassXC, reached through `secret-tool` from `libsecret-tools`);
Settings offers it only when it answers. Without one, secrets are stored in
plain text in `.secrets.toml`, readable only by your user account and never
committed to git. Full-disk encryption protects them when the machine is off.
A Linux keyring is locked while you are logged out: if the daily import runs
then (systemd lingering), keep the app password in `.secrets.toml`. The first time the
web app starts without an owner email it opens this page once; "Skip for now"
goes to the board. The same questions run in the terminal as `hermitcrm setup`.

## You

Your name (its first word signs the drafts) and the addresses you send mail
from, comma-separated. Mail from these addresses counts as outbound; their
non-freemail domains become `bcc_ignore_domains`, so colleagues are never
logged as contacts.

## BCC capture

BCC or forward mail to a tracking address (for Gmail, `you+crm@gmail.com` is
suggested) and Hermit CRM reads it over IMAP with an app password. Gmail needs
2-step verification and an app password; the page shows the Gmail filter to
add so the copies skip your inbox. **Test connection** runs a dry-run import.
Per mail: an exact contact email match logs there; a new person at a company
whose website or contact domain matches becomes a contact. A domain no company
has becomes a new company, named after the domain (`acme-labs.de` becomes
"Acme-labs", rename it any time), with the contact and the interaction in the
same commit -- but only for mail you sent or forwarded yourself, never for a
no-reply sender, and not when a company of that name already exists. Set
`bcc_create_companies = false` in `config.toml` to send those to the review
queue instead. Everything else (personal addresses, a domain that fits several
companies) goes to the review queue, which is **To file** on Home. So does a mail
whose sender your mail server could not verify, since its From may be forged. A
forward is read only from a forward (`Fwd:`), never from the text quoted in a
reply. Dedup is by Message-ID. A mail that cannot be read is counted in the
summary and stays unread in the mailbox; the others are imported. Below the form: the last import (time and summary, or the error)
and **Import now**, which runs the import on the spot.

Attachments come with the mail: a PDF or document is saved with the interaction
it logs (see [Interactions](/help/interactions)), and a mail waiting under **To
file** keeps its files until you log it. Set `bcc_attachments` in `config.toml` to
`documents` (the default: real attachments, not a logo in a signature, a calendar
invite or a signature file), `all` (also pictures shown inside the mail, 20 KB or
larger) or `off`. A file over `attachment_max_mb` is skipped and the import summary
counts it; the mail itself is still logged.

## Sending

Send approved outreach email from the Outreach page, from a mailbox of its own.
The provider (Gmail and Google Workspace are tested), the sending address, an app
password (Keychain or `.secrets.toml`), the window and days, the daily cap
(50; above 150 is held at 150 after two days in a row), the ramp for a new
mailbox (10 a day in week 1), the gaps, and countries never emailed. **Send a test to myself** logs in
over SMTP and IMAP and shows the server's exact reply on failure; **Turn on
scheduled sending** installs the worker job. [How it works](/help/sending).

## Calendar

The secret ICS address of your calendar (Google: Settings, your calendar,
Integrate calendar, secret address in iCal format; `webcal://` is fine). In
Outlook or Microsoft 365: Settings, Calendar, Shared calendars, Publish a
calendar, then copy the ICS link. In iCloud: share the calendar as a public
calendar. Treat the address like a password.
It is tested with a dry run and never shown again. Past meetings with an
external attendee become `meeting` interactions; unmatched ones wait under
**To file** on Home; events in the next 7 days show on the Calendar page. An
invite you declined is skipped, and one you never answered waits under **To file**
when its organizer is not a contact: anyone can put an event in your calendar. Below
the form: the last meeting import and **Import meetings now**.

## Backup

**On this computer.** Every 5 minutes the folder is backed up to a local
repository that can only grow, so a reset, a deleted `.git` or a force-push
loses nothing. **Start local backups** makes the first one and schedules the
rest (only the backup job; the daily sync stays as it is); `hermitcrm
schedule install` does the same and more. The section is *done* once a backup
has run. It lives in `~/.hermitcrm/backups/`, outside the folder; set
`backup_dir` in `config.toml` to keep it elsewhere, such as another disk. A
computer has one backup job: if it already backs up another folder, the
button says so and leaves it alone.

**Online copy (optional).** A git remote (must be **private**: the folder
holds your contacts and mail). Saving sets or updates the remote, tries a
push, and turns `push_enabled` on when it worked. Pushes then run in the
background after every commit and never block. The remote is the copy off
this machine; the local backup is the one nothing can rewrite. See
[Backups and undo](/help/backups).

## Appearance

Night mode: off (`theme = "light"`), on (`"dark"`) or follow the operating
system (`"system"`).

Date format: one format for every date the pages show and every date field
takes (lists, forms, reports, the calendar). Pick `YYYY-MM-DD` (`date_format =
"iso"`, the default), `DD-MM-YYYY` (`"dmy-dash"`), `DD/MM/YYYY` (`"dmy"`) or
`MM/DD/YYYY` (`"mdy"`). Date fields are text boxes in that format, with a
calendar button; `YYYY-MM-DD` is always accepted as well. Your files, exports
and what your AI tool reads stay `YYYY-MM-DD` whatever you pick.

Menu on the left: expanded, with icons and names (`sidebar = "expanded"`, the
default), or collapsed to a narrow column of icons (`"collapsed"`). This is how
the menu starts. The **Collapse menu** button at the foot of the menu, or the
**[** key, switches it, and the browser remembers that choice until you pick a
different start here. A collapsed menu shows its names while you point at it or
move through it with Tab; a dot on an icon stands for its count or warning. On
a phone the menu is always one row you swipe. A `theme.css` can set the start
too, and beats this setting: `:root { --sidebar-start: collapsed; }`.

### Your own look: theme.css

To change colours or fonts, put a file called `theme.css` in your data folder.
The app loads it after its own styles, so whatever it sets wins, and it is
committed with the rest of your data. Delete the file to go back to the
default look. Settings > Appearance says whether the app is using it.

The easiest way is to ask your AI tool, for example "make my Hermit CRM blue"
or "put the titles in the same font as the rest". Point it at this page
(`hermitcrm help settings`). Most looks need one `:root` block. Each colour is
`light-dark(light value, dark value)`, so one line covers both night mode off
and on. The colours most worth changing, with their defaults:

```css
/* My look for Hermit CRM. Delete this file to go back to the default. */
:root {
  --accent: light-dark(#166b4a, #6bc49a);      /* links, buttons, focus */
  --bg: light-dark(#f5f1e8, #1c1b18);          /* page background */
  --surface: light-dark(#fbf9f4, #24221e);     /* cards and tables */
  --text: light-dark(#17181a, #ece7dc);        /* body text */
  --muted: light-dark(#5c574e, #a8a193);       /* secondary text */
  --line: light-dark(#d2c8b4, #3f3a33);        /* borders */
  --line-strong: light-dark(#8f8778, #7a7264); /* borders of fields you type in */
  --sidebar: light-dark(#efebe2, #211f1c);     /* the menu on the left */
}
```

Keep only the lines you change. Fonts are tokens too: `--sans` is the main
font (the system's sans-serif), `--title-font` sets the page titles, the name
in the menu and the numbers on Home (`var(--serif)`, the system's serif), and
`--mono` sets code and text boxes. `--title-font: var(--sans);` puts the titles
in the main font; `--sans: ui-serif, Georgia, serif;` sets everything in a
serif. Every token and its default is in `static/tokens.css` inside the Hermit
CRM package; read it there, do not edit it (an update would overwrite it, and
the website shares it).

The file can also hold ordinary CSS rules, which win over the app's own. A
ready-made cooler look, white and grey with a blue accent and sans-serif titles
(Hermit CRM's look until September 2026):

```css
/* A cooler look: white, grey and blue. Delete this file to go back to the default. */
:root {
  --bg: light-dark(#fbfbfc, #16171b);
  --surface: light-dark(#ffffff, #1e1f24);
  --surface-2: light-dark(#f7f7f9, #23242a);
  --subtle: light-dark(#f2f2f5, #2a2b32);
  --text: light-dark(#1b1b1f, #e6e6ea);
  --muted: light-dark(#5c5c66, #a4a4ae);
  --faint: light-dark(#8e8e98, #7c7c86);
  --line: light-dark(#d9d9de, #34353d);
  --line-strong: light-dark(#8e8e98, #7c7c86);
  --accent: light-dark(#1a4fd6, #7ea6ff);
  --info-bg: light-dark(#eef4ff, #1d2a44);
  --info-line: light-dark(#c7d8ff, #2f4675);
  --sidebar: light-dark(#eeeef1, #1b1c21);
  --sidebar-hover: light-dark(#e2e2e7, #26272e);
  --sidebar-active: light-dark(#d9d9e0, #30313a);
  --shadow-color: light-dark(rgba(20, 20, 30, .14), rgba(0, 0, 0, .5));
  --title-font: var(--sans);
}
/* section labels in lowercase instead of small caps */
h2 { font-variant-caps: normal; letter-spacing: 0; text-transform: lowercase; }
```

Two limits keep your data private. The file cannot load anything: `@import`
and `url()` pointing at another file or website are blocked by the app, and
`hermitcrm doctor` and Settings name the line. Colours and fonts already on
your computer work; `data:` URLs work too. Keep text contrast readable, at
least 4.5:1 against the background.

## Fields

Fields of your own, on top of the ones Hermit CRM has: a key, a label, a type
(text, number, date or select) and where they show up. Add them one at a time,
or edit `fields.toml` whole in the box below the form -- that box is the file
itself, so what you save is what you are reading. Their values live in the
front matter of the record they belong to, like every other field.

Removing a field stops Hermit CRM showing it and leaves every value where it
is; describing it again brings them back. See [the data format](/help/data-format).

## BCC capture, per mail provider

Pick your **mail provider** and the IMAP server fills itself in, with a note on
where that provider hides its app password. Every one of them wants an app
password rather than your normal one, and that is the step people get stuck on.

- **Gmail / Google Workspace**: `imap.gmail.com`. Turn on 2-step verification
  first; the app password page does not appear until you do.
- **iCloud Mail**: `imap.mail.me.com`, an app-specific password from your Apple
  account.
- **Fastmail**: `imap.fastmail.com`, an app password with IMAP access.
- **Outlook.com / Microsoft 365**: Microsoft has switched off password sign-in
  for IMAP on most accounts, so this usually fails however the password is
  made. What works is forwarding or BCC'ing to a Gmail or Fastmail address kept
  for the purpose, and pointing Hermit CRM at that one.

## AI: Enrich and Ask the Hermit

`enrich_provider` (`auto`, `claude`, `codex`, `gemini`, `grok` or `custom`),
`enrich_command` and `enrich_timeout`.

**Account** (`enrich_account`) says how that CLI is signed in: `subscription`
(a ChatGPT, Claude or Gemini plan, the default) or `api` (an API key). It
matters because a plan is not entitled to the same model ids as an API key,
and asking for one it does not have fails outright rather than quietly
choosing something else: a Codex CLI signed in with a ChatGPT account answers
`The 'gpt-5-mini' model is not supported`. On a subscription Hermit CRM asks
for no particular model where that is known to matter, and the CLI answers on
whatever the plan gets. A model you type into the fields below is always used,
whatever the account type.

**Model** switches between the medium
tier (default; Claude: Sonnet) and the strong tier (Claude: Fable) for Enrich
and [Ask the Hermit](/help/ask); `ai_tier` in `config.toml`. Answers and proposals
made on the medium tier offer "Retry with" the strong model. The two model
fields (`enrich_model`, `enrich_model_strong`) override the provider defaults; a
third, `enrich_model_light` (`config.toml` only), is the cheaper model the
outreach bot's scrape research and critic use. The section shows which
CLI is in use, or why none is. Under launchd or systemd the process starts
with a bare PATH, so the CLI must be in `/usr/local/bin`, `/opt/homebrew/bin`
or `~/.local/bin`, or the command must be a full path. See [Enrich](/help/enrich).

**Make it yours hands requests to** (`adjust_agent`): the agent that builds what
you describe on the [Make it yours](/help/adjust) page. Claude Code and Cursor
open with one click, Codex and Gemini CLI get a command to paste in a terminal,
and *none* gives you the prompt to paste into any agent. Left on *the tool
above*, it follows the tool Enrich uses when that is Claude Code, Codex or
Gemini CLI. The General tab's first card, **Make it yours with your AI**, opens
the same page, and each section of the Your CRM tab has an *or describe it*
link that starts it with a matching request.

## Autopilot

Autopilot prepares the morning's routine work right after the daily sync
(`hermitcrm sync --apply`, the job under **Schedule**), so it is waiting when you
open the app. It is the same work as [routines](/help/adjust-routines), built in:
you switch each part on once, here, with no `routines.toml` to write. Every
switch is **off** until you turn it on, and turning one on is your consent to
what it sends to your AI tool:

| Switch | What goes to your AI tool, and when |
|---|---|
| Reply drafts | After the sync, for each person who wrote to you and is still waiting: the company's record (as `hermitcrm show` prints it) and your playbook, with the tool's tools off. One draft each. |
| Follow-up drafts | The same, for each thread where you wrote last and nothing came back within the follow-up days in Settings. |
| Morning brief | Nothing: today's meetings, tasks due and replies owed, made on this computer. |
| Next-step proposals | For each open company with no next step and a conversation in the last 14 days: its record, on the light model, tools off. It proposes a next step and a date. |

What it prepares waits for you on Today, under **Prepared for you**. Drafts
also show on Home under *Drafts from routines*, where you edit one, send it
yourself and click *I sent it*, or *Discard* it. A next-step proposal has
**Approve** (it becomes a task on the company, one commit), **Edit** (change
the text or the date first) and **Discard** (the same conversation is not
proposed again until something new is logged on it). **Nothing is ever sent, scheduled or marked ready for
you.** A person who already has a draft waiting (from your own routines too)
gets no second one, and a thread that was drafted once is not drafted again
until something new is logged on it.

**At most this many prepared items a day** (`autopilot_daily_cap`, default 15)
stops a runaway: once that many drafts and proposals were made today, the rest
wait for tomorrow. The morning brief does not count.

When a run cannot work (no AI tool found, a tool that cannot run with its
tools off, or every AI call failing, say after a lapsed login), a row under
Prepared for you on Today says
*Autopilot could not run* with the reason, and so does this section, until a
run works. The sync and its imports go on regardless.

In `config.toml`:

```toml
autopilot = { reply_drafts = true, follow_up_drafts = false, meeting_briefs = true, next_steps = false }
autopilot_daily_cap = 15
```

The drafts are committed like a routine's (`autopilot: <n> drafts`). The
daily count, the last run, today's brief and the open proposals live in
`.git/hermitcrm-autopilot.json`, which is never committed: a proposal is not on
the record until you approve it.

## After-contact suggestions

Right after you log something, Hermit suggests what follows from it. The
switch is **off** until you turn it on here, and turning it on is your consent
to what it sends. With it off, logging makes no AI call at all.

When it is on, each interaction you log (on the company or contact page, by
BCC, from the calendar, from a LinkedIn conversation, or by filing one from
the review queue) goes to your AI tool **on the light model, with its tools
off**, together with the three interactions before it at that company and the
company's fields (stage, value, country, website, tags, your own fields and
open tasks). One call per interaction, in the background: the page does not
wait for it. The answer can hold:

- **a next step** with a due date (it becomes a task when you accept it);
- **a stage move**, only to a stage you configured that the stage rules allow,
  with one sentence of why;
- up to **five facts**: the monthly value, one of your own company fields marked
  `enrich = true` in `fields.toml` ([Fields](/help/settings#fields)), or a note.

Each suggestion quotes the sentence of the interaction it comes from. One whose
sentence is not in the interaction word for word is thrown away before you see
it, and so is one the record would refuse (an unknown stage, a value that is
not a number). Something logged with only a few words in it is not sent at all.

What is left shows as **Suggested from your last contact** on the company page
(and on the contact's page, for that person), and on Today under **Prepared for
you**. **Accept** writes it with the normal change (one commit, so
[undo](/help/backups) takes it back); **Edit** changes the text or date first;
**Dismiss** drops it. A newer suggestion replaces an older one of the same kind
(the next step, the stage, one field). The interaction itself is never changed.

One import asks about at most **ten** interactions, the newest; its summary
line names how many more it skipped. For a thread logged at once (a LinkedIn
conversation, a run of mails with one person) only the newest message is
asked about: the earlier ones are its context. When the AI tool is missing or
fails, this section says why until a run works. A single interaction you log
by hand shows its job in the top bar until the suggestions are ready.

In `config.toml`:

```toml
after_contact = true
```

The suggestions live with autopilot's, in `.git/hermitcrm-autopilot.json`,
never committed: nothing is on the record until you accept it.

## Client folders

Settings > Your CRM > **Client folders**: one folder on this computer that holds
a folder per company, named after it (`~/Clients/Example Labs BV`). The company
and contact pages then list what is in it and open files in their own apps; see
[Client folders](/help/companies#client-folders). The folder must be outside the
data folder, so those files never end up in git. Leave it empty to keep it off.
`hermitcrm doctor` has a line for it once it is set.

## Deal stages

The steps a deal goes through, in order: the Pipeline columns, the stage
filters and the funnel follow this list. Each stage has a name (lowercase
letters, digits and hyphens, at most 30 characters) and a **role** that tells
Hermit what it means:

| Role | Meaning |
|---|---|
| open | A column on the board. The first one is where new companies start and where a requalified company returns. |
| won | A deal won. Counts for the win rate. |
| lost | A deal lost. A reason is required. |
| closed | Any other end, such as disqualified. |
| parked | Out of the pipeline for now, with a date to come back. |

A **valued** open stage shows the monthly value in its `PIPELINE.md` heading.
Up and Down reorder, Delete removes a stage, and the blank row adds one.
Renaming a stage renames it on every company and in every stage history, in a
commit together with the new list, so one Undo takes it all back. Deleting a stage
that still has companies asks where they go
(and for a reason, when that stage is a lost one). A stage can only become a lost
stage when every company in it already has a reason. Without any setting the
defaults apply: prospect, engaged, discovery (valued), offer (valued), won,
lost, disqualified, temp-disqualified. Dashboards and routines that still name
an old stage are listed after the save, not rewritten.
The same changes are `hermitcrm stages` for an agent (`hermitcrm help adjust-stages`).

**Stage rules.** By default a company can be moved to any stage. Under **can
move to**, tick **only these** for a stage and choose where a company in it may
go next (an offer may go to won, lost or back to discovery, but not straight to
prospect). The **Stage rules** box under the table says what happens to a move
the list does not allow: **off** (the default) ignores the lists, **warn** makes
the move and tells you, **enforce** refuses it. Enforcing covers every way a stage
changes: the board and the company page, `hermitcrm set`, your AI agent
and the imports. The message names the moves that are allowed. **Move anyway**
(or `--force` on the command line) overrides one move; the commit says so and
nothing else records it. Two moves are never refused: a parked company returning to
the first stage, and a stage you delete sending its companies to the stage you
chose. A new company may start in any stage. If the first message you log
would move a company on from the first stage and the rules forbid that, the message
is logged and the company stays where it is. `hermitcrm check` warns about recorded
moves today's rules would forbid; the history itself is never rewritten.

## Outcomes

The outcome choices for interactions, one per line, in order: the first is
what a detected reply counts as, the last what silence past the message
window counts as. Also here: `message_window_days` (default 14) and
`silent_days` (default 14, the Calendar's silent list and `PIPELINE.md`).
Keep in touch on Home reads `keep_in_touch_days` (default 180), set in
`config.toml` only.
Duplicates and an empty list are refused. The default is `successful`,
`interested`, `unsuccessful`: `interested` marks a reply that shows interest
(the Outreach page's Replies to interest). A folder that set its own list
before `interested` existed is offered it here, placed before the last
outcome so replies and silence count as before; nothing changes until you
press **Add interested**.

## Calling

Your own phone numbers, and how the **Call** button on a contact dials.
Hermit never places a call and never checks or rings a number you enter: it
hands the number you click to your own phone, so the person you call sees your
own number.

- **Your numbers** (`my_numbers`): one per line, each with its country code
  (`+49 30 23125 111`, or `0049 ...`), a label after it if you like
  (`+49 30 23125 111 mobile`). A number without a country code is refused here,
  because it would mean something else in another country. The Call menu shows
  them as **Call from**; with more than one, you pick the one in use there
  (`call_from`, empty means the first), and the subject of the call you log
  names it.
- **How the Call button dials** (`call_device`): **This device** (`device`, a
  `tel:` link; on a Mac it calls through your iPhone, which needs [setting up
  once](/help/contacts#iphone-calls-not-available-on-a-mac)), **My phone (QR
  code)** (`qr`, a code to scan) or **Another app** (`link`).
- **Link for another app** (`call_link`): for Another app, the link your calling
  app opens, with `{number}` (+ and digits) or `{digits}` (digits only) where the
  number goes, for example `sip:{number}`.

Changing any of these never touches calls already logged. How the Call menu
works is in [Contacts](/help/contacts#call).

## Calls

The call outcomes (`call_outcomes`) and call types (`call_types`) an outbound
call can record, one per line; an empty list and duplicates are refused.
Renaming or removing a name does not change calls already logged: they keep
the old name. What each default means is in [Interactions](/help/interactions#calls).

## Schedule

Read-only status of the daily job (`hermitcrm sync --apply`: BCC, then calendar)
installed by `hermitcrm schedule install [--at HH:MM] [--serve]` through launchd
(macOS) or systemd user units (Linux); on Windows the `schtasks` commands are
printed for you to run. The install command to copy is on the page.

A Mac that is asleep at the scheduled time runs the job when it wakes, which can be
before the network is back. The job then retries a failed connection after 10, 30, 60
and 120 seconds (mail and calendar each) before it gives up and reports it; a wrong
password or calendar URL is reported at once.

## Access

Read-only: the two other ways into the same folder, both started from a
terminal.

**From your phone.** The web app binds to `host` in `config.toml`, `127.0.0.1`
by default, which only this machine can reach. `hermitcrm serve --host 0.0.0.0`
binds every interface and prints the LAN address to open on the phone; setting
`host = "0.0.0.0"` in `config.toml` makes it permanent. Hermit CRM has no
password, so anyone who can reach the port can read and write the CRM: use a
network you trust, or a private one (Tailscale, WireGuard), not public Wi-Fi.

**From an AI client (MCP).** `hermitcrm mcp` speaks the Model Context Protocol
on stdin and stdout, so a desktop AI client -- Claude Desktop, ChatGPT desktop,
Cursor -- can read and write the CRM with no terminal. You do not run it
yourself; the page shows the JSON to paste into the client's MCP config, which
starts it. Because it is a local process talking over a pipe, the client has to
run on this machine: a phone app cannot reach it, and the phone route is the
web app above. Ten read tools and seven writes, each write one commit you can
undo. [AI agents](/help/ai-agents) has the tool list.

**Connect your AI.** The same tab has the line or block for Claude Code, Claude
Desktop and Cursor, filled in with this folder's path and the full path of the
`hermitcrm` command, each with a copy button; Hermit writes nothing into the AI
app. See [AI agents](/help/ai-agents#connect-your-ai).

## Support Hermit

Hermit CRM is free and open source. The Support Hermit link in Settings and at
the bottom of the sidebar opens its
[Ko-fi page](https://ko-fi.com/gijsbos) in your browser, where you can leave
a tip. It is a plain link: the app loads nothing from Ko-fi and sends it
nothing, and nothing in the app changes whether you give or not.

## About

Version and the update check, the data folder, its format version, and
`hermitcrm doctor`, which checks the whole installation line by line.

The update check asks once a day, sends no identifiers, and says what it found:
a newer version, "the latest", "no release published yet" when nothing is
published where it asks, or "could not reach ..." when it could not ask at all.
Those last two are not the same as being up to date, and it will not say they
are. It asks PyPI unless `update_url` in `config.toml` points somewhere else;
any URL answering `{"version": "1.2.3"}` works, so a static file on a download
page is enough. Turn it off with `update_check = false`.

When a newer version exists, the About row and the sidebar show an **Upgrade**
button. One click installs it (with `uv tool install hermitcrm@latest`, `pipx
install --force hermitcrm` or `pip install --upgrade hermitcrm`, whichever
installed Hermit CRM, also from a download), checks that the new files start,
restarts the app and asks you to **Reload**. It takes about a minute. Your data
is not touched; if the new version changes the data format, the folder is
migrated when the app starts, in one git commit (see [Data format](/help/data-format)).

If the install fails, or the new version does not start, nothing is restarted
and the panel says what happened, with the command that goes back to the
version you had.

The button is there only when it can work. Hermit CRM has no password, so an app
that listens on the network (`host` in `config.toml`) shows the command to type
instead, and so does one on Windows, one whose `update_url` is not PyPI, and one
started some other way than `hermitcrm serve`. Run the command, then restart the
app: `launchctl kickstart -k gui/$(id -u)/io.hermitcrm.serve` on a Mac,
`systemctl --user restart hermitcrm-serve` on Linux.

**Restart needed.** If Hermit CRM was upgraded behind the app's back (a terminal,
an assistant) the app is still running the old version while the files are the
new one, and pages can fail in odd ways. The sidebar and About then say **Restart
needed** with a **Restart now** button, and an error page in that state says the
same.

## Feedback

`feedback_email` is where the [Feedback](/help/feedback) form's mail links point:
the maker's address unless you set another, and `feedback_email = ""` leaves only
**Copy text**. `feedback_prompt = false` hides the occasional question on Home;
the Feedback link at the foot of every page stays. Neither has a switch on this
page: they are lines in `config.toml`.

Related: [Interactions](/help/interactions), [Enrich](/help/enrich), [Sending](/help/sending), [CLI](/help/cli), [Data format](/help/data-format)
