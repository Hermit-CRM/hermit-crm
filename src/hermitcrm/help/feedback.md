# Feedback

`/help/feedback`: tell the person who built Hermit CRM what would make it better
for you, without leaving the app. The **Feedback** link at the foot of every page
opens it.

Hermit CRM is early, and the things most worth hearing about are the small ones:
a label you read twice, a button you looked for and could not find, a wish you
had halfway through a task. Those are the notes that never get written, because
writing them means leaving what you were doing and composing an email from nothing.

## What it does

Write a line or two in the box and press **Save this report**. That is the only
required part: the first line becomes the report's title, and the choice of kind
(an idea, something broken, something confusing, something missing, something that
worked) is optional. Hermit CRM writes a Markdown file into your data folder under
`feedback/` and commits it, the same way it commits a company or an interaction.

**Nothing is sent anywhere.** There is no server behind Hermit CRM to post to, and
adding one would undo the point of a CRM that is a folder on your own disk. Sending
the report is your move. The next page offers three ways, to
feedback@hermitcrm.io unless your `config.toml` says otherwise:

- **Mail app** opens your mail program with the address, a subject and the text
  filled in.
- **Gmail** opens Gmail's compose window in a new browser tab, filled in the same
  way.
- **Copy text** puts the whole report on the clipboard, for any other mail service.
  The address has its own **copy** button.

The mail goes out from your own address, so a reply can reach you. In the mail,
what you wrote comes first and the facts about your install come after it. A very
long report does not fit in a mail link: the page says so, the two links carry the
first part, and **Copy text** carries all of it.

Because the file is in your folder, the report is also just a note to yourself. You
can write one and send it a week later, or never.

## The question on Home

Now and then, Home shows one card in the page: a single question from the person
who built Hermit CRM, with **Tell me** (opens this form) and **Ask me later**. It
never pops up, and never appears on any other page. It shows only when:

- the folder holds at least 10 interactions (the sample account does not count),
  and its first commit is at least 14 days old;
- Getting started is not on Home: one ask at a time;
- you have not answered it lately. **Ask me later** quiets it for 30 days, a report
  saved through the form for 90 days, and a card left alone for a week counts as
  "later".

Those dates live in `.git/hermitcrm-feedback.json` in your data folder: two dates,
never committed, never sent anywhere. Deleting the file costs nothing but, at
worst, one extra ask. To switch the card off for good, set `feedback_prompt = false`
in `config.toml` (see [Settings](/help/settings#feedback)); the footer link stays.

## What goes in it

What you typed, plus a short block of facts about this install that make a bug
reproducible:

- the Hermit CRM version, your Python version and your platform
- how many companies, contacts and interactions you have, and the data format
- which optional features are switched on: BCC import, calendar import, enrichment

Deliberately **not** included: any company name, contact name or email address from
your CRM, and the path to your data folder (which usually contains your own name).
The whole report is shown to you before you send it, so you can check.

The **From** box is yours to fill in or leave empty. It is prefilled from
`owner_name` and `owner_email` in your config.

## Somewhere else to send it

`feedback_email` in `config.toml` decides where the links point. Whoever packaged
Hermit CRM for you can set their own address there; `feedback_email = ""` removes
the links and leaves **Copy text**.

## Sending it without the form

A report is an ordinary file. `feedback/2026-09-18-1432-sorting-looked-wrong.md` can
be attached, pasted or read out loud. Equally, an email written by hand is fine: the
form exists to lower the cost, not to be the only route.

Related: [Settings](/help/settings), [Data format](/help/data-format)
