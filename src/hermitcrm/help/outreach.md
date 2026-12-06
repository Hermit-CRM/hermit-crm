# Outreach bot

Picks a batch of contacts, reads what their websites say, drafts a first message per person and checks it, answers replies that show interest and follows up on messages nobody answered; you review and approve each one. Nothing is sent that you did not approve, and until you turn on [sending](/help/sending) nothing is sent for you at all: you send and log it yourself.

The outreach bot works from your [playbook](/help/playbook) (`MESSAGING.md`):
what you sell, to whom, and how you write. It will not build anything until at
least one approach in it is filled in (`hermitcrm playbook` says what is
missing). It runs on the **Outreach** page (in the menu, next to Messages)
and from the command line; both do the same steps and write the same files.

## On the Outreach page

- **Who**, **Draft type**, **Channel**, **Batch size**, **Approach**: the filter (conditions
  separated by `;`, for example `stage=prospect; country=DE`), a first touch or a
  follow-up, email or LinkedIn, how many, and which playbook approach to use. Left on "the best fit per
  company" it picks one per company, as the command line does without
  `--approach`.
  **Preview** shows who would get a draft and why not the others; no AI runs
  and nothing is written. **Build queue** researches and drafts the whole batch
  in the background, one person after the other: a progress page says "2 of 3"
  and who it is on, and you can keep working meanwhile (the badge at the top of
  every page shows how far it is). Each draft is saved as it is done, so a
  restart halfway keeps what was built; the progress page then says
  "interrupted". One person whose draft fails is a line in the summary and the
  batch goes on with the next. One batch runs at a time.
- **Tabs**: Replies to interest (first: that is where deals leak), Follow-ups,
  Drafts (first touches to review), Ready (to send), Sent, Skipped.
- **A card**: the person and company with their links, fit, flags, what
  research found (with source and a confidence dot), the draft and its checks.
  - **Re-check** saves your edit and runs the checks on it. A check
    that fails never blocks you.
  - **Mark ready** approves the text as it is in the box (your edit and the
    approval are one change). A failing check stays on the card as a warning.
  - **What was wrong with this draft?** is one optional box (500 characters
    at most) under the text, for whichever button you press next. With **Re-check** or **Mark ready** it is the explainer of your edit. The AI's
    draft is never overwritten: it stays under **AI original**, and each save
    or Mark ready that changes the text adds one **tracked edit** with your
    explainer, shown as the words removed and added. (If the text did not
    change, the reason is not kept.) With **Regenerate** it is the reason the
    old draft was replaced. Either way it is what you can later learn from,
    together with which messages got a positive answer (`hermitcrm outreach
    edits --positive`). When you change a lot of text, a row of **quick
    reasons** appears as well.
  - **Regenerate** writes a new draft from the contact's notes as they are now,
    optionally with the stronger model. The old draft and its edits are kept (under "regenerated
    away"), with the reason if you typed one in the box above. Changes in the
    text box that you have not saved are not kept.
    **Add a note** first to steer it (see Notes, below); a note you write
    counts as a known fact.
  - **Skip** with a reason; **Copy** copies the message.
  - **Save to the record** shows when research found a website, LinkedIn URL or
    country for a field that is empty; it writes that one value and nothing else.
  - On a ready card: **Copy**, open your mail or LinkedIn, **Log it** (logging
    the message marks the item sent), or **Mark sent** without logging. With
    [sending](/help/sending) on, an email card also has **Send now** and
    **Schedule**, and the **Scheduled** tab shows the queue.
- **On a contact's page**: **Generate outreach** opens this page with a panel
  for that person (`/outreach?contact=<company>/<contact>`). Nothing runs until
  you press **Generate**. The panel has the channel and the draft type (from the
  history: someone who replied with interest gets a reply to interest, someone
  whose message went unanswered a follow-up, everyone else a first touch), the
  **approach** (left on "the best fit for them" it picks the one this person fits
  best; pick one to use that approach and its default framework. An approach their
  company does not fit is refused with the reason, and the panel then offers
  **Generate anyway**: it builds the draft with a warning on its card, and you
  decide whether it goes out. The same button appears when a refusal is only a
  judgement (messaged recently, skipped recently, already messaged before, skipped
  as bad-fit). Do-not-contact, the suppression list and disqualifier tags have no
  button), the
  research level, the **signal** you read off LinkedIn insights, and a
  **language** for this card and its regenerates (the default is the contact's
  draft language, else the company's country's). Under the list of notes the draft
  will use is one box to add a note, such as one thing from their site or team.
  **Add note** (or Enter) saves it; pressing **Generate** saves what is in the box
  too, so nothing you typed is lost. The signal is saved as a note first as well. It says why when the person is left out. While an item is open, the
  button on their page says **Open outreach draft** and goes to its card.

## Notes

What the bot knows about a person is their **notes**: the same notes you add on
their page, on their timeline and on the company's. A finding is a note.

- Research saves what it finds as notes on the contact, one per finding, with
  its source, kind, date and confidence on a last line
  (`Source: https://example.com/news (trigger, 2026-09, high)`). Findings with
  low confidence are not saved; the card says how many were left out.
- The card's **Notes** panel lists the contact's notes, newest first, marks the
  ones the draft used, links each to its place on the timeline, and has a box to
  add one. Edit or delete a note where it lives, on the timeline. Company notes show there too,
  marked `company`; you edit or delete them on the company page.
- The draft is written from the newest 20 notes of the person and the company (and at most 4,000 characters:
  over that, the longest go first). Company notes count like the person's: cited like any note, not background. A
  note you wrote counts as a known fact and never goes stale; a research note
  keeps its date, and one older than about 90 days never opens a message.
- Notes added or changed after a draft are not in it: the card says "N notes
  added since this draft was written" and **Regenerate** reads them again.
- The web-research AI never sees your notes; only the drafting and critic steps
  do, and they have no tools.
- Cards made before notes were shared save the findings they showed as notes
  the first time you regenerate or mark them ready. Sent and skipped cards are
  left as they are.

## Replies to interest

Someone answered and wants to know more. The tab lists every reply you owe an
answer (the follow-up radar's "you owe a reply", per person, from the day it
came in), also one the send job read from the sending mailbox (see
[Sending](/help/sending), "Replies and out-of-office mail"), and what is known
about it:

- **Logged with the outcome `interested`**: listed as it is, no AI needed.
  Set the outcome when you log the reply (Settings > Outcomes offers the
  value to a folder that set its own list before it existed).
- **Otherwise, Check replies** asks your AI CLI, with no tools and no web,
  once per reply: interested, not interested or unclear. The answer is kept in
  `outreach/replies.json` (one commit) and never changes the interaction. An
  "interested" from the AI waits for you: **Confirm: interested** or **Not
  interested**. You can also mark any reply yourself.
- **Draft a reply** on an interested reply builds a reply-to-interest draft:
  no research, their reply is the context. It says the approach's offer line,
  one proof line, the playbook's **first step offer** (`first_step_offer`,
  left out when empty: not everyone offers a free first call) and asks one
  question. No time slot, booking link, link or price: a meeting comes after
  they answer. The wording template per language is
  `[outreach.reply_to_interest.<lang>]` in `messages.toml`.

The card shows their reply above the draft; Regenerate, Skip, Mark ready and
the rest work as on a first touch. Once you send and log your answer, the
reply leaves the list.

## Follow-ups

A message of yours that nobody answered. It is due on the follow-up radar's
rule: your latest message to that person has gone `followup_nudge_days` (5,
Settings) without an answer and nothing is planned for the company. The bot and
the radar read the same setting, so they never disagree.

- The **Follow-ups** tab lists who is due (oldest first) with **Draft follow-up**;
  a batch of them builds from the bar (**Draft type**: follow-up) or with
  `hermitcrm outreach build --kind follow-up`. The Generate panel on a contact
  preselects follow-up when one is due.
- No research: the thread is the context, and your earlier message goes to the
  AI as data. The draft is short, has no calendar invite, link, time slot or
  price, asks one question and gives an easy way out ("a short 'not now' is
  fine, then I'll close the loop"). The wording template is
  `[outreach.follow_up.<lang>]` in `messages.toml`; `{offer_line}` is an
  optional line it leaves out by default.
- **Who a batch leaves out**: someone whose unanswered message was on another
  channel than the batch's (or on a call or in a meeting: write that one
  yourself); someone you already followed up with once (two messages of yours
  since they last wrote: close the loop); the usual do-not-contact, closed stage
  and open item. The 30-day cooldown does not apply to a follow-up: it is due
  after 5.
- **When you pick the person** (the Generate panel, **Draft follow-up**, or
  `--contact`), the first two are a warning on the draft instead of a refusal:
  switch the channel when they ignore you on one, and draft another message
  however many went unanswered. The warning is for you; the AI does not see it.
  A call or a meeting is still left to you.
- A cold follow-up email gets the playbook's opt-out line, as a first touch does.
  A LinkedIn follow-up is a message in the conversation, so it only works if they
  accepted your connection; the bot cannot know that.
- **Mark done** on a row is for a follow-up you made somewhere else (a LinkedIn
  message, a call) or decided to drop. The row leaves the tab, the batch, the home
  page and `hermitcrm followups`; nothing is logged and the message is not
  changed. It holds for that silence only: if you write to them again and they
  go quiet again, they are due again. The **Done** box under the list shows what
  you marked, each with **Reopen**. From the command line:
  `hermitcrm outreach followup-done COMPANY/CONTACT [--undo]`. The marks are in
  `outreach/followups.json`, one commit each, so they are in your backups.

## Add what you see on their LinkedIn profile

LinkedIn blocks anonymous reads, so the bot gets little about a person from it. You
can add it yourself: on their profile, logged in, click the Hermit CRM
bookmarklet ([Extension](/help/extension)). For someone already in the CRM whose card
is drafted, it opens **Add to research** with the top card, About and their own
recent posts and comments; trim what you like, press the button, and what the AI
finds is saved as notes on the contact, sourced to the profile. The page text itself is not stored.

## The steps

1. **Preview**: who a batch would go to, and why not the others. No AI, nothing
   written.

   ```text
   hermitcrm outreach preview --where 'stage=prospect' --channel email --limit 10
   ```

2. **Build**: for each contact in the batch, research, then a draft, then the
   checks. Each item is a file in `outreach/`; each step is one commit, so
   `hermitcrm undo` takes any of it back.

   ```text
   hermitcrm outreach build --where 'stage=prospect' --channel email --limit 10
   ```

3. **Review**: `hermitcrm outreach list`, then `hermitcrm outreach show <id>`
   for the card: the contact and company links, what research found and where,
   the flags, the culture norms used, the checks, and the draft. Edit the draft
   in the file if you want: the text below the second `---` is the message.

4. **Ready or skip**: `hermitcrm outreach ready <id>` approves it. The checks
   run again on your edited text; one that still fails is a warning, kept on
   the item, and the choice is yours. The research is already on the contact as
   notes. `hermitcrm outreach skip <id> --reason R [--note
   "..."]` drops it, R one of `bad-fit`, `wrong-person`, `bad-timing`,
   `bad-draft`, `already-in-contact`, `other`. A skipped person comes back in
   batches after the cooldown; `bad-fit` keeps their company out. On the Outreach
   page the skip form offers **Also disqualify** the company (off by default; only
   `bad-fit` acts on it), and `--disqualify` does the same on the command line:
   the company moves to your disqualified stage and its other open drafts are
   skipped too. Nothing is offered for a company that is not open.

5. **Send and log** it yourself, as you always do (by hand, BCC or the
   extension). The bot does neither. Logging the message on the item's channel
   after you marked it ready marks the item **sent**; `hermitcrm outreach sent <id>` does the same
   without logging anything.

## Who gets picked

- **The filter** is the Companies page's (`stage=prospect`, `country=DE,NL`,
  `fit_score=>60`, `tags=saas`). A contact key works too (`contact.title=CEO`).
  Or name people outright: `--contact acme/jane-doe`.
  The comparison goes inside the value, after the `=`: `fte_estimate=>24`, not
  `fte_estimate >24`. `>` and `<` compare numbers only on a number field; on a text
  field they compare letter by letter (100 counts as smaller than 24), and the preview
  says so. A filter that does not work shows what to type instead and an
  **Explain and fix with AI** link that opens Ask · Adjust with the problem filled in.
- **Order**: highest fit first, by the company field `outreach_fit_field`
  (default `fit_score`, 0 to 100). A company without one comes last, with "no
  fit score" on its card; the bot never makes one up. Within a company, someone
  the playbook has a persona for goes first.
- **Left out**, with the reason in the preview: a company in a closed, parked,
  won or lost stage (see below); anything tagged `do-not-contact`; an address on
  the suppression list; a company an approach's disqualifier
  hits or that misses every approach's ideal customer; a contact the channel
  cannot reach (email needs an address, LinkedIn a profile URL); a contact with
  an open item (researching, drafted or ready); a contact you messaged or
  skipped in the last `outreach_cooldown_days` (30); a company skipped as
  `bad-fit`; for a first touch, anyone you messaged before. A reply to
  interest needs an interested reply owed, and skips the cooldown and the fit
  test: they asked (the approach is the one the conversation started with).
- **Companies that are not open.** A batch never drafts for a company in a
  closed, parked, won or lost stage. The preview lists such people apart, as
  **Left out: their company is not open**, with their stage and a box each to
  **include anyway** (off by default; the choice carries through the whole
  batch). On the command line they are listed with the flag that brings one
  back: `--include-closed company/contact` (repeatable), so an unattended run can
  never include them by accident. Name **one** person (the Generate panel, or one
  `--contact`) and the draft is made without asking, with a warning on the card
  and on the panel; you decide whether it goes out, and Sending lets that draft
  through although the company is not open. Everything else still applies:
  do-not-contact, the suppression list and the approaches' disqualifiers are
  never lifted, by a batch or by a single draft, and Sending checks them again.
  A **reply to interest** is always allowed (they wrote to you); a first touch
  or follow-up is not.
- **Disqualifying a company skips its open drafts.** Moving a company out of an
  open stage into a closed, parked, won or lost one (the company page, `hermitcrm
  set`, an import, an agent) skips its drafts that are researching, drafted,
  ready, queued or failed, in the same commit, with the reason `company-closed`.
  The Disqualify form asks first ("3 open outreach drafts: skip them", ticked);
  `hermitcrm set --stage ... --keep-drafts` and the unticked box keep them. The
  skip is not a verdict on the draft: it sets no cooldown, does not count as
  `bad-fit` and is left out of the learning, so a company that comes back (the
  end of a temp disqualify, or you requalify it) is eligible again at once. Old
  drafts are not revived.
- **One item per company**, likely duplicates included: the same website
  domain, or names that are the same once `-ai`, `-hq`, `GmbH` and the like are
  dropped. The preview lists such pairs; merge them on the company page.
- **Flags, not exclusions**: no country (English and the default culture are
  used), no headcount, no number of salespeople. The card says what was not
  checked.
- **Which approach**: the one the company fits best (see the playbook). A tie
  takes the first one in the playbook and says so; `--approach NAME` picks.

## Research

Three levels, `outreach_research` in `config.toml` (default `scrape`), or the
**Research** select on the Outreach page and `--research` on the command line.

**`scrape`** (free): the company website, its LinkedIn page and the person's
LinkedIn page are read (LinkedIn usually refuses anonymous requests; the card
says so), then one small AI call with no tools lists the facts on them. Every
finding has its source; one without is dropped. A finding older than about 90
days is marked stale and never opens a message. Nothing found: the draft uses
the approach's parts from the playbook and marks gaps `[like this]`. A website, LinkedIn URL or
country found for an empty field is proposed on the card (a **Save to the
record** button), never written without it.

**`ai-web`** (AI tokens): the scrape first, then one more AI run that may search
the web and read pages, for what the company's own pages do not say: recent news,
a hire, a launch, something the person said. Only Claude Code can be held to
that (web search and fetch only, no files, no shell, no MCP servers, run in an
empty temporary folder); with any other AI CLI the level is refused with the
reason, and you use `scrape`. What the run is told is public only: the company
name, website, country, LinkedIn pages, the person's name and title, and what the
scrape found. Never your notes, messages, email addresses or phone numbers, since
a page written by a stranger could try to make the run repeat what it knows. A
finding stays only if it names a page the run listed as read, that page is an
http(s) address, and it can be read again (LinkedIn is taken as listed); the rest
are dropped, never shown as fact. If the run fails, the scrape findings stand and
the card says why.

**`none`** (free, instant): no page is read and no AI is asked. The draft is
written from the notes the contact and its company already have, such as a gap
you researched yourself or a note you wrote. Use it when the research is already
done. The card's research level is then empty, as on a reply. This matters most
for an approach whose framework **needs a gap** (for example a value-added
approach with a gap framework): research cannot find a gap, since only your own
research rules produce one, so it only adds notes next to the one you have. In
a contact's Generate panel, picking such an approach for a contact whose notes
hold a fresh gap sets Research to `none` for you (change it back if you want the
scrape). If no fresh gap is on file, the panel says so, because without one the
draft falls back to the house framework.

## The draft and its checks

A first touch opens with something about them (never "I"), says the offer in
one line, and ends with exactly one question about their situation: no meeting
ask, no link, no time slot. A framework can change two of these: it may ask up to
two questions (`questions = [2, 2]`, `[1, 2]` or `[0, 2]`) and it may allow a
link (`links = "allowed"`; a booking link is still refused). It is written in the contact's draft language,
otherwise the company's country's, with the culture norms of `[culture.<lang>]`
in `messages.toml` (German first contact uses `du`); your playbook's Voice wins
over them.

A contact's **form of address** changes this. Give contacts a select field with the key
`address_form` (options `du`, `Sie`, `je`; see [Fields](/help/adjust-fields)). For a German draft to a
contact set to `Sie`, the formality, greeting and names norms switch to formal: the greeting
is "Guten Tag Herr/Frau Surname," (Herr or Frau chosen from the first name; first and last
name when the gender is not clear), and a hard check refuses a greeting by first name
("Hallo Jana,"). The wording is `[address.de.sie]` in `messages.toml`. `du` and `je` are the
defaults and change nothing; other languages keep their norms.

The checks are rules, not AI: exactly one question, or what the framework allows
(a LinkedIn connection note may ask none, and at most what the framework allows); not opening with I, Ich, Ik or Je; no calendar link or proposed
time; the channel's length (email: subject 60 characters, except in a reply or
follow-up, which keeps their "Re:" subject however long; 120 words; LinkedIn:
a 300-character connection note and a 600-character message for after they
accept); only findings and proof lines that exist; no `[ ]` gap. A draft that
breaks one is written again once; if it still breaks it, it is shown with the
problem marked. Only a fallback draft, written when research found nothing
usable, keeps its gaps: it says "needs hand edits".

A reply to interest is checked for the offer line (it must be there word for
word), one proof line, exactly one question, and no link, time, price or day
rate (`€900`, `2 days a week`); on LinkedIn it is a message of up to 600
characters, not a connection note.

Drafts use the medium model; `build --strong` uses the strong one. The scrape
research and the critic read and score rather than write, so they run on the light
model whichever you pick (Claude: Haiku; `enrich_model_light`, see
[Ask the Hermit](/help/ask)). The `ai-web` search run uses the model of the draft.

**Framework.** A first touch is written with a framework: a recipe for its
parts, its length and what it asks (`hermitcrm help playbook`). `build --framework
ID` writes the whole batch with one; without it each draft uses its approach's
`frameworks: default`, else `house`, today's recipe. An id the library does not
have is refused, and so is `--framework` on a reply or a follow-up, which have
no framework. A framework can need something the research must find: a
premise (something they wrote, said or shared) or a personal connection (a note
you wrote). When it was not found, the draft uses the approach's default if
that needs nothing, else `house`, and the card says so in its flags, for example
"connection-problem-objection needs a personal connection; drafted with house".
Regenerate checks this again against your notes as they are now. The item
records the `framework` it was drafted with, and `outreach show` prints it. Regenerate uses that framework. A build or a Regenerate checks the
AI's answer for its proof line; Mark ready checks the text again for that
framework's length and questions, not for proof. An item from before frameworks
has none and counts as `house`; one whose framework has since left the library
is drafted with `house` and says so in a flag.

**Opt-out line** (optional): set `opt_out` in the playbook's front matter, one
sentence or one per language (`opt_out: {en: "...", de: "..."}`), and a cold
first email gets it added at the end, in the draft's language. It does not
count towards the 120 words. Without it, nothing is added.

## The critic

The checks cannot tell whether a draft is any good, so after the checks a second
AI call (no tools) scores the draft from 1 to 5 on four things: **relevance**
(does it touch the likely problem of this role, and your offer), **personal**
(is it built on a real finding about them; for a reply, does it answer what they
wrote; for a follow-up, does it pick up your earlier message), **tone** (the
language, culture norms, channel and your playbook's Voice) and **honesty** (any
claim of familiarity or fact with nothing behind it scores 1). The card shows
the four scores, the lowest one, and the critic's one-line reason under the
checks. `hermitcrm outreach show` prints them too, and `build` adds the lowest
score to its line.

The lowest of the four counts, so a draft that invents familiarity is caught even
when the rest is fine. If it is below `outreach_critic_threshold`, the draft is
written once more with the critic's reason as the thing to fix, and **the second
draft is kept**, scored again, whatever it scores: never a third time, and a
low score never blocks you. That is at most four draft calls and two critic calls
per card; `attempts` on the item counts the draft calls.

The threshold starts low, **2**: only a draft that scores 1 somewhere is redone,
because nothing says yet what a 3 is worth on your own folder. Raise it once you have
seen some scores against the drafts you actually liked; `0` turns the critic off.
A critic that fails (the CLI errors, the answer is not four scores) leaves the
draft as it is, and a flag on the card says "critic did not run".

**Re-check** also asks the critic about the text as you edited it (an AI
call; it scores only and never rewrites your text). Without an AI it runs the checks
and says the critic did not run. **Mark ready** does not ask. A score is never a
check: the rules stay in the checks and `clean_answer`.

## About you, about them

Next to the critic's scores the card counts the words that are about you (I, my,
we, our) and the words that are about them (you, your) in the message and the one
after they accept, in the draft's language. English, German, Dutch and French have
word lists; any other language shows no count. The opt-out line is left out. When
there are more about you than about them, the line turns into a warning. It is a
flag, not a check: nothing is blocked or written again, and the offer line is first
person by nature. In German, the formal `Sie` and `Ihr` count as about them only in
capitals; `Sie` not first in a sentence (it may mean "she" or "they" there), the
`Ihr` forms and `Ihnen` anywhere. A word in all capitals, like `US` or `WIR`, never
counts. `hermitcrm outreach show` prints the same line.

## The files

`outreach/<id>.md`, one per item. The front matter holds `state`
(`researching`, `drafted`, `ready`, `sent`, `skipped`, and `planned` for a
sequence's approved mail waiting for its day; `logged` is for later; a skip's
`skip_reason` is one of the six above, `company-closed`, or `sequence-stopped`
when its sequence stopped), the sequence it belongs to (`enrolment`, `step`), the
channel, contact, company, the reply it answers (`reply_to`) or the message it
follows up (`follows`), approach,
findings, check results, the critic's scores (`critic`, `critic_reason`,
`critic_model`), flags,
timestamps, the AI's original text and how much you changed it. The body is
the message, byte for byte. `hermitcrm check` reports a file it cannot read.

Settings in `config.toml`: `outreach_research` (`scrape`, `ai-web` or `none`), `outreach_cooldown_days`,
`outreach_fit_field`, `outreach_high_fit` (65: the preview counts high-fit
companies never contacted), `outreach_batch_size` (10), `outreach_critic_threshold` (2; 0 = no critic).
Channel rules and culture norms: `[outreach.<channel>]`, `[culture.<lang>]` and
`[address.<lang>.<form>]` in `messages.toml`, over the shipped defaults.

Related: [Playbook](/help/playbook), [Messages](/help/messages), [Sending](/help/sending), [CLI](/help/cli)
