# CLI

`hermitcrm [--data DIR] <command>`: der Datenordner ist `--data`, dann `$HERMITCRM_DATA`, dann das aktuelle Verzeichnis.

Befehle, die schreiben, nehmen `--apply`; ohne ihn geben sie aus, was sie tun
würden. Jeder Schreibvorgang ist ein Git-Commit. Die Ausgabe ist reiner Text,
gedacht zum Lesen oder zum Einfügen in eine KI-Sitzung.

## Einrichten und starten {#set-up-and-run}

```text
hermitcrm init DIR [--demo] [--no-setup]   new data folder (git repo, config, agent rules, the Claude Code skills); asks the setup questions
hermitcrm sample add|remove                the made-up sample account in this folder, with a dashboard and a paused
                                        routine: load it, or delete it again (what you changed stays)
hermitcrm setup                            the setup questions again (you, BCC, backup, calendar)
hermitcrm serve [--port N]                 the web app on 127.0.0.1 (port from config.toml, default 8765)
hermitcrm doctor [--online]                one ok/warn/fail line per check; exit 1 on a failure
hermitcrm schedule install [--at HH:MM] [--serve] [--send] [--backup-every MIN | --no-backup]
                                        daily sync --apply and a backup every 5 minutes, via launchd
                                        or systemd (schtasks printed on Windows); --send also installs
                                        the worker that sends scheduled email every 3 minutes
hermitcrm schedule remove [--send]         remove the jobs (--send: only the sending worker)
hermitcrm schedule status
hermitcrm migrate [--dry-run]              upgrade the data format (every command does this automatically);
                                        also writes a missing Claude Code skill (.claude/skills/: /hermit and
                                        the five everyday ones), never over one you edited
hermitcrm help [TOPIC]                     these pages; no topic prints the index and the topic list
```

## Lesen {#read}

```text
hermitcrm show SLUG [--bodies N | --all]   one company: fields, an old notes text while one is left, contacts, interactions, the last 3 bodies
hermitcrm digest [--days 7]                recent interactions oldest first, 150 characters of body each
hermitcrm followups [--reply-after N] [--nudge-after N]
                                        threads you owe a reply, then ones you are waiting on
hermitcrm keep-in-touch [--after N]        people outside an open deal you have not spoken to in N days
                                        (default keep_in_touch_days, 180), longest first
hermitcrm brief [--days 7]                 each upcoming meeting with its stage, next step, contacts and last 3 interactions
hermitcrm mcp                              serve this folder to AI clients over MCP (stdio); see the AI agents topic
hermitcrm report [--days N | --from D --to D] [--md]
                                        the Reports page as text tables (Markdown with --md)
hermitcrm check                            validate every file (records, fields.toml, layout.toml, dashboards/,
                                        routines.toml, theme.css, messages.toml, config.toml, the front
                                        matter of MESSAGING.md); exit 1 and one "file: where: what" line
                                        per problem
hermitcrm playbook [status]                per approach: what the playbook has and what the outreach bot
                                        still needs (exit 1 while no approach is ready); see
                                        `hermitcrm help playbook`
hermitcrm playbook upgrade [--dry-run]     add the front matter and missing headings to MESSAGING.md,
                                        keeping every line; one commit, and a second run changes nothing
hermitcrm outreach preview [--where K=V ...] [--contact CO/PERSON] [--channel email|linkedin]
                         [--limit N] [--approach NAME] [--kind first-touch|reply-to-interest|follow-up]
                         [--include-closed CO/PERSON ...] [--override]
                                        who an outreach batch would go to, and why not the rest; no AI,
                                        nothing written. People at a closed, parked, won or lost company
                                        are listed apart with the flag that brings one in
                                        (--include-closed); one --contact is drafted anyway, with a warning;
                                        --override (exactly one --contact) also lifts a judgement refusal
                                        (the approach's ideal customer, cooldowns), with a warning; a
                                        refusal it can lift says so in the preview
hermitcrm outreach build (same flags) [--research scrape] [--strong] [--framework ID]
                                        research, draft and check each contact: one item per contact in
                                        outreach/, one commit per step; refused until the playbook is ready;
                                        --framework writes the first touches with that framework (default:
                                        the approach's, else house); see `hermitcrm help outreach`
hermitcrm outreach list [--state S]        every item, newest first
hermitcrm outreach show ID                 one item in full: links, findings, flags, checks, the draft
hermitcrm outreach edits [--positive] [--noted]
                                        your tracked edits as Markdown: the AI's original, each change
                                        with your explainer, and how the message was answered
hermitcrm outreach ready ID [--tag T ...]  approve a draft (the checks run again on your text; a failing
                                        one is a warning); never sent; --tag says why you changed it
                                        (too-long, wrong-tone, wrong-pain, bad-finding, wrong-fact, cliche, wrong-form, other)
hermitcrm outreach sent ID                 you sent it (logging the message does this too); logs nothing
hermitcrm outreach followup-done COMPANY/CONTACT [--undo]
                                        a follow-up you did elsewhere or dropped: off the Follow-ups tab,
                                        the batch and `followups` until a newer message goes unanswered
hermitcrm outreach skip ID --reason R [--note TEXT] [--disqualify]
                                        drop an item: bad-fit, wrong-person, bad-timing, bad-draft,
                                        already-in-contact or other; --disqualify (with bad-fit)
                                        also moves the company to disqualified, skipping its other
                                        open drafts
hermitcrm outreach schedule ID... | --all-ready [--dry-run]
                                        queue approved email to go out over the working day, spaced
                                        and capped; --dry-run shows the times and writes nothing
hermitcrm outreach unschedule ID           take a queued item out of the queue (back to ready)
hermitcrm outreach front ID                make a queued item the next to go out
hermitcrm outreach retry ID                a failed item back to ready
hermitcrm outreach send-now ID             send one approved email now (same checks, counts toward the cap)
hermitcrm outreach opt-out COMPANY/CONTACT
                                        they asked not to be written to: suppress the address and skip
                                        their open items
hermitcrm send test [--to ADDRESS] [--mailbox ID]
                                        log in over SMTP and IMAP and mail a test to yourself (one
                                        mailbox of a mailboxes list; by default the heir)
hermitcrm send status                      on/off, today's count against the cap, the queue, why paused
hermitcrm send due [--dry-run]             one tick of the worker (at most one email per mailbox per run)
hermitcrm send pause | resume [--mailbox ID]
                                        the kill switch, and lifting any pause (or one mailbox's own)
hermitcrm sequence list | validate         the sequences you can use; check sequences.toml
hermitcrm sequence enrol SEQ --contact C/S [--anyway C/S] [--dry-run]
                                        enrol people (they wait in review)
hermitcrm sequence review [ID]             what waits for you, or one enrolment's texts
hermitcrm sequence approve ID...           approve: its emails go out on their days
hermitcrm sequence reapprove ID [--yes]    texts changed outside the app: read, then --yes
hermitcrm sequence decline ID --reason R   not this contact after all
hermitcrm sequence pause|resume ID|--all   hold or carry on (--all: every enrolment)
hermitcrm sequence stop ID                 end it; its open items are skipped
hermitcrm sequence move ID --mailbox M [--checked [CODE]]
                                        another mailbox of its pool: a new thread, approve its
                                        texts again (--checked: you looked in the old Sent;
                                        shows the tries, then --checked CODE puts them back)
hermitcrm sequence done|skip ID            done: the current call or task; skip: any step but an automatic email
hermitcrm sequence status | show ID        the open enrolments; one in full
hermitcrm sequence run [--dry-run]         advance the sequences now (the send job does it too)
```

Wie das funktioniert, steht unter [Versand](/help/sending).

## Lernen {#learning}

```text
hermitcrm learn report [--approach A]      phase, efficiency trend, patterns, outcome rates, style features; no AI
hermitcrm learn status [--approach A]      what a run would send and cost, pending proposals; no AI
hermitcrm learn run [--approach A]         distill your edits into proposals (one AI call), or write the
                                        evidence pack when learning_distill = "handoff"
hermitcrm learn import [--approach A]      read learning/proposals.json after a handoff run
hermitcrm learn accept ID [--text T]       apply a pending proposal to the Lessons (optionally reworded)
hermitcrm learn reject ID                  reject it for good
hermitcrm learn retire LESSON [--approach A]        remove a lesson
hermitcrm learn move LESSON worked|failed|open [--approach A]   move a lesson
hermitcrm learn exemplars [--approach A] [--item ID]   the examples a draft can be shown; --item previews one prompt block
hermitcrm learn pin|exclude|unmark ID      pin an example, never show it (the way to delete one), or clear that
hermitcrm learn suggest                    list the word-limit and never-write suggestions
hermitcrm learn apply SUGGESTION           apply one; see `hermitcrm help learning`
```

## Sicherungen {#backups}

```text
hermitcrm backup [run] [--quiet]           back up now: new commits, uncommitted edits, a rewrite kept aside
hermitcrm backup status                    where the backup is, its size, the last run; exit 1 on a warning
hermitcrm backup list [PATH] [-n 20]       versions in the backup, newest first, optionally only those touching PATH
hermitcrm backup restore ID [PATH ...] [--apply]
                                        put files back as they were in version ID, as a new commit
hermitcrm backup guard                     block history-rewriting git commands for Claude Code (.claude/settings.json)
```

Siehe [Sicherungen und Rückgängig](/help/backups).

## Schreiben {#write}

```text
hermitcrm add company NAME [--country NL] [--website URL] [--stage S] [--set FIELD=VALUE ...]
                                        create a company; prints its slug. Writes and commits at once (no --apply)
hermitcrm add contact SLUG NAME [--title T] [--email E] [--phone P] [--role R] [--notes N]
                                        create a contact under a company; the name is split into first and last;
                                        --notes is logged as a note interaction on them
hermitcrm add interaction SLUG --channel email|linkedin|call|whatsapp|meeting|note --direction in|out (not for a note)
                                        [--contact CSLUG] [--subject S] [--date D] [--body TEXT|-]
                                        [--call-outcome NAME] [--call-type NAME]
                                        log an interaction; --body - reads it from stdin, and a prospect becomes engaged
                                        (the first open stage moves to the next); --call-outcome and --call-type are for
                                        an outbound call only, one of call_outcomes / call_types in config.toml
hermitcrm attach COMPANY FILE... [--contact CSLUG] [--to INTERACTION_ID] [--note TEXT]
                                        keep files on a new note (subject: the file names, or --note as its text)
                                        or, with --to, on that interaction; writes and commits at once; at most
                                        attachment_max_mb each
hermitcrm attachments [COMPANY]            every stored file: company | stored name | size | the note it came with
hermitcrm folders [--create] [--stage STAGE ...] [--all]
                                        each customer's client folder (won stages by default): found or
                                        missing, with its path; --create makes the missing ones
hermitcrm set companies|contacts|interactions --where KEY=VALUE ... [--all]
        [--set FIELD=VALUE ...] [--unset FIELD ...] [--add-tag T ...] [--remove-tag T ...]
        [--stage S [--keep-drafts]] [--apply] [--message TEXT]
                                        change many records at once. A stage move out of an open stage
                                        skips the company's open outreach drafts in the same commit
                                        (the dry run says how many); --keep-drafts leaves them. A dry run unless --apply (count, five
                                        before -> after samples), then ONE commit `bulk: <summary>` and its
                                        undo command. --where is the list pages' filter syntax; no --where
                                        needs --all. Bodies and names are never touched. See Make it yours: bulk changes
hermitcrm stages [rename OLD NEW | add NAME | move NAME | set NAME [--to A,B | --any] | rules [MODE] | remove NAME] [--apply]
                                        the deal stages and their roles; a dry run unless --apply (rewrites
                                        companies, one `ai: adjust:` commit per step). See Make it yours: deal stages
hermitcrm rebuild                          rebuild the index and PIPELINE.md, commit "pipeline: rebuild"
hermitcrm import FILE [--mode companies|contacts] [--map HEADER=FIELD ...] [--apply]
hermitcrm export [--format csv|json] [--profile generic|hubspot|pipedrive] [--excel] [-o PATH]
                                        everything as a zip of CSVs (or one JSON file); reads only. See Import and export
hermitcrm fetch SLUG [--url URL] [--apply] fields from the website or LinkedIn page (no AI)
hermitcrm enrich SLUG [--contact CSLUG] [--apply]
                                        fields from an AI CLI
hermitcrm bcc [--apply] [--eml FILE ...]   import BCC'd or forwarded mail (or .eml files)
hermitcrm calendar [--apply] [--ics FILE ...]
                                        import past meetings from the ICS feed (or .ics files)
hermitcrm sync [--apply]                   bcc, then calendar, then every routine that is on; what the daily job runs
hermitcrm backfill-history [--apply]       stage_history from git for companies without one
hermitcrm undo COMMIT                      reverse one commit with a new one (git revert); refuses a merge,
                                        an unknown commit or uncommitted changes, and stops on a conflict
```

`bcc`, `calendar`, `sync`, `set` und `stages` mit `--apply` sagen einer laufenden
Web-App, ihren Index danach neu zu laden.

`set` endet mit 0 bei einem Probelauf, einer abgeschlossenen Änderung und
„nichts passt“; mit 2, wenn es die Bitte ablehnt, bevor irgendetwas geschrieben
wird; mit 1, wenn ein Schreibversuch versucht und zurückgerollt wurde (jede
Datei ist wie zuvor, nichts committed).

## Aufgaben {#tasks}

```text
hermitcrm tasks [list] [--when overdue|today|week|open|done] [--company SLUG]
                                        the to-do list as the Tasks page has it, a company's next step
                                        included: open tasks soonest first (done ones latest first),
                                        one line each ending in the task's id
hermitcrm tasks add SLUG TEXT [--due YYYY-MM-DD] [--contact CSLUG] [--type T]
                                        add a task to a company or one of its people; one commit, and
                                        it prints the new task's id and the undo command
hermitcrm tasks done ID                    tick a task off (the id from tasks list); one commit
```

Die IDs sind dieselben, die die MCP-Werkzeuge `list_tasks`, `complete_task` und
`reopen_task` benutzen, eine ID aus dem einen funktioniert also in beiden. Eine
ID funktioniert nicht mehr, sobald ihre Aufgabe geändert oder gelöscht ist;
führe `tasks list` erneut aus, um die neue zu bekommen.

## Routinen {#routines}

```text
hermitcrm routines [list]                  every routine in routines.toml, on or paused, and its last run
hermitcrm routines preview NAME [--try]    who it would pick now, no AI and no writes; --try shows one AI draft, not saved
hermitcrm routines run [NAME] [--apply]    one routine (even a paused one) or all that are on; one commit per routine
hermitcrm routines on NAME                 turn it on: it runs after each daily sync (commit "routine: NAME: turned on")
hermitcrm routines off NAME                pause it
```

Entwürfe landen auf Start, sie gehen nie hinaus. Siehe
[Routinen](/help/adjust-routines). `undo` ist das, was die
Rückgängig-Schaltflächen auf der Seite Mach es zu deinem ausführen; siehe
[Mach es zu deinem](/help/adjust).

Siehe auch: [Einstellungen](/help/settings), [KI-Agenten](/help/ai-agents), [Datenformat](/help/data-format), [Mach es zu deinem: Massenänderungen](/help/adjust-bulk), [Mach es zu deinem: Abschlussstufen](/help/adjust-stages)
