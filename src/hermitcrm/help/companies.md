# Companies

`/companies` lists every company; `/companies/<slug>` is the account page with its fields, contacts, drafts, merge and timeline.

## The table

Columns: name, country, stage, source, any field of your own that asked for
this table, tags, last touch, next step, due, plus website and LinkedIn links. The search box in the
top bar searches everything (see [Search](/help/search)); a link to
`/companies?q=...` still narrows this table to the companies whose name, tags,
contact names or contact emails match. Each column
has a filter control (see the `?` next to Filter for the syntax) and sort
arrows. Parked companies (by default the temp-disqualified ones) are hidden
until you click "Show temp disqualified (N)" or filter on that stage; the link
carries the name of your parked stage. A company in a stage that Settings no
longer lists shows in grey.

New companies come from `/companies/new` (name is required; website, LinkedIn,
country, source, stage, value, next step and tags are optional; a first note, if you write one, becomes a company note), from
[Import](/help/import), or from the BCC and calendar imports on the Settings
page.

## The sample account

A new folder can load one made-up company to look at: **Look at a sample
account** on the empty home page or on Getting started, or `hermitcrm sample
add`. It is Northwind Robotics, with two people, a message and its reply, a
meeting, a deal at offer with its stage history, a next step and tasks. Its
`company.md` carries `sample: true`, and a bar at the top of every page says
it is there. The Getting started steps do not count it.

It comes with two things from [Make it yours](/help/adjust), so you see what
you can build before you ask for anything: the dashboard **Monday review**,
pinned in the sidebar (`dashboards/monday-review.toml`), and the routine
**Nudge quiet threads** in `routines.toml`, paused, so it does nothing until
you turn it on. Neither replaces a file or a routine of the same name you
already have. `hermitcrm init --demo` writes the same two.

**Remove it** in that bar (or `hermitcrm sample remove`) lists what goes and
deletes it in one commit, the dashboard and the routine included. Whatever
you changed stays: a dashboard you edited, the routine once you edited or
turned it on, and your own routines next to it. Only companies with
`sample: true` can be removed this way; delete that line by hand and the
company is yours to keep. Hermit CRM has no other way to delete a company:
you disqualify it instead.

## The company page

- The header, two lines: one-liner, website and LinkedIn links, stage with days
  in stage, last touch, and any field of your own; then **Enrich** (when an AI
  CLI is available) and **Fetch from URL**. Country is in the edit form below,
  not the header.
- **Disqualify** and **Temp disqualify** (with a reason and, for temp, an
  "until" date); **Requalify** brings a disqualified company back to prospect.
  The menu offers every stage whose role is closed or parked, so with stages
  of your own the buttons carry their names. When the company has open outreach
  drafts the menu adds "N open outreach drafts: skip them", ticked: leave it
  ticked and they are skipped with the move (see [Outreach](/help/outreach));
  untick it to keep them. Requalifying revives nothing.
- The next step (the open task due first) with its status tag, **Done** /
  **Reopen**, the Google Calendar link and a link down to all tasks.
- **Company**: every field in an edit form. There is no notes box: company text is dated company notes, listed under **Company notes** below. Setting the stage to lost needs a
  reason; leaving lost, disqualified or temp-disqualified clears it. Below the
  form: slug, created, updated, stage changed, and the stage history collapsed.
- **Contacts** with title, role, email and LinkedIn, a **log** link to each
  person's Log an interaction form (an interaction is always with a person, so
  the company page has no form of its own), and a New contact link. Under the
  list, **Company notes**: dated notes about the company as a whole, with an **Add
  company note** link; each contact row shows how many notes that person has.
- **Tasks**: one list for the company and its people, open ones by due date
  (the first is labelled **next step**), then the done ones with the day they
  were done. **Done** / **Reopen** / **Delete** on each, and **Add task** with a
  "for" list: the company or one of its people.
- **phone** on each row of the contacts table is a [call link](/help/contacts#call) per number.
- **outreach** on each row of the contacts table opens [Outreach](/help/outreach) with that person ready to generate (see [Contacts](/help/contacts)).
- **Merge**: pick another company to compare and merge into this one.
- **Timeline**: every interaction across all contacts, newest first, bodies
  collapsed (a note shows its text).

Edits made outside the app (by hand or by an agent) show up on the next page
view: the company's folder is re-read for every request.

## Client folders

Keep each client's working files (decks, spreadsheets, Markdown notes) in a
normal folder on your computer and edit them in their own apps. Hermit links to
the folder from the company page; it never uploads, copies or commits them.

- **Set the root once** in [Settings](/help/settings#client-folders) > Your CRM >
  Client folders, for example `~/Clients` (or `client_files_root` in
  `config.toml`). It must be outside the data folder. Empty turns it off.
- **Each company's folder** is `<root>/<company name>`, worked out for you:
  `~/Clients/Example Labs BV`. A folder named after the slug
  (`example-labs`) or with other capitals is found too.
- The **Files** section shows the path with a **copy** button, **Show in
  Finder**, and the files in the folder, newest first (three levels deep, the
  newest 300). Click a name to open it in its own app, as a double-click in
  Finder would. A subfolder, an app or a script is shown in Finder instead,
  never run.
- No folder yet: **Create folder** makes it. Nothing is made until you click.
  To make them for all your customers at once (companies in a won stage), run
  `hermitcrm folders --create`; without `--create` it only lists what is missing.
  `--stage offer` or `--all` covers other companies.
- **Renaming a company** does not rename its folder. Rename the folder in
  Finder too, or the page shows it as missing.
- Opening works on the computer Hermit runs on. From your phone the names are
  download links instead.
- An AI app connected over MCP can ask for the folder and its files
  (`company_folder`) and read them from there.

## Tasks and the next step

A company has as many **tasks** as you like, each with an optional due date.
They live on the company, or on one of its contacts when the thing you owe is
owed to a person. A contact's tasks show on their own page and in the company's
list with their name.

The **next step** is not a separate thing you pick: it is the company's open
task due first (undated tasks come after dated ones). That is what the board
card, the Companies table, PIPELINE.md, meeting briefs and the follow-up radar
show. To change what is next, change a due date or tick the task off. Adding a
task never replaces another one.

Files written before this rule keep their `next_step` field; it is read as one
more task on the list, and **Done** and **Delete** work on it like any other.

Ticking a task off records the day (`done_on`), shown on the company page and
filterable on the [Tasks](/help/tasks) page.

Deleting a contact takes their tasks with them, and says how many are open
before it does. Merging two records keeps both lists: a task is work you still
owe, so there is no side to pick.

## Stages

The stages are a setting: you name them, order them and give each a role
(Settings > Deal stages, or `hermitcrm help adjust-stages`). These are the
defaults. `prospect`, `engaged`, `discovery`, `offer` are open; `won`, `lost`
and `disqualified` are closed; `temp-disqualified` is parked: off the board and
the table, back to prospect by itself on `requalify_on`. Every stage change
appends to `stage_history` and sets `stage_changed` to today. The first
interaction logged on a prospect moves it to engaged (the first open stage
moves to the next one, when that is open too). Before format 4 the
engaged stage was called `reached-out`; migration 4 renamed it, and
`reached-out` is still accepted as input (imports, CLI).

## Country and language

`country` is an ISO 3166-1 alpha-2 code (`UK` and `USA` are accepted and
stored as `GB` and `US`). It also picks the draft language: German for DE, AT,
CH and LI, Dutch for NL, French for FR, LU and MC, English otherwise.

For **BE** the record decides between Dutch and French. Evidence, strongest
first: previous mails and messages (their replies weigh most, then yours), a
`/nl/` or `/fr/` website (or `nl.`/`fr.` subdomain), a postcode outside
Brussels (Flanders: Dutch; Wallonia: French; Brussels 1000-1299 counts for
neither), then the language of contact titles, notes, company notes and the product line.
One side needs at least twice the weight of the other; otherwise the drafts
are English. To force a language, add a `/nl/` or `/fr/` website or a note
with the address.

Related: [Pipeline](/help/pipeline), [Contacts](/help/contacts), [Interactions](/help/interactions), [Merge](/help/merge), [Enrich](/help/enrich), [Data format](/help/data-format)
