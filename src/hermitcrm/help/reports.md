# Reports

`/reports`: numbers for a period, each with the change against the previous period of the same length.

## Period

`7d`, `30d` (default), `90d`, `quarter`, `ytd` or `custom` with from and to
dates. The CLI prints the same report: `hermitcrm report --days 30`, or
`--from D --to D`, `--md` for Markdown tables.

## Sections

- **Activity**: interactions per ISO week, by channel and direction; companies
  touched; new companies and contacts.
- **Funnel**: entries per stage from `stage_history`, conversion between
  prospect, engaged, discovery, offer and won (your own open stages, then the
  first won stage), median days in stage, and the current pipeline with its
  monthly value.
- **Outcomes**: won, lost and disqualified in the period (by the closing date
  from the stage history, else `stage_changed`), win rate (won stages over won
  plus lost stages, by role), top 10 lost reasons.
- **Messages**: sent, and the results by language, by channel and for the five
  most reused texts.
- **Sources**: companies created and won per source.
- **Hygiene**: overdue next steps, silent accounts, contacts without email.
- **Sequences**: per sequence, per step and per mailbox (below), once a
  sequence has an enrolment.

Tables with CSS bars, no charts library. Companies without a `stage_history`
(created before it existed) can get one from git with
`hermitcrm backfill-history --apply`.

## Sequences

The section shows once a [sequence](/help/sequences) has an enrolment, on the
page and in `hermitcrm report`. On the page every number links to its rows.

- **Per sequence**: the enrolments approved in the period, and everything that
  happened to them since, also after the period ended: enrolled, replied,
  positive, bounced, opted out, finished without a reply. Replied means the
  sequence stopped on a reply, from the contact or anyone at their company;
  positive, that the reply or a later one has the outcome interested or
  successful, or you confirmed it as interested.
- **Per step**: done (a skipped step is not counted), replied, positive. A
  reply is credited to the last step done before it, else to step 1.
- **Per mailbox**: every outreach email sent in the period and logged on its
  company, in a sequence or not, by the mailbox it went from; how many of
  those bounced; and today's count against the mailbox's daily cap. Without a
  mailboxes list there is one row; mail sent before the list has a row of its
  own.

Related: [Pipeline](/help/pipeline), [Messages](/help/messages), [Sequences](/help/sequences), [CLI](/help/cli)
