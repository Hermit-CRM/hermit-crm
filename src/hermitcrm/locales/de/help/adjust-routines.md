# Mach es zu deinem: Routinen

Kleine Jobs in `routines.toml`, die jeden Morgen nach dem täglichen Abgleich laufen: ein Morgen-Briefing oder ein KI-Entwurf pro stillem Thread. Entwürfe warten auf Start; eine Routine sendet nie etwas.

Diese Seite ist ein Rezept für einen KI-Agenten (Claude Code, Codex, Cursor, Gemini CLI), der gebeten wird, eine Routine einzurichten oder zu ändern, und die Referenz für die Datei. Lies zuerst `hermitcrm help adjust`, falls noch nicht geschehen: Dort stehen die Regeln für jede Änderung.

## Wonach der Nutzer fragen kann {#what-the-user-can-ask-for}

- „Zeig mir jeden Morgen ein kurzes Briefing: heutige Termine, fällige Aufgaben, Antworten, die ich schuldig bin.“
- „Entwirf jeden Morgen für Leute, die ich vor 7 Tagen auf LinkedIn angeschrieben habe und die nicht geantwortet haben, eine kurze Nachfrage. Sendet nie etwas.“
- „Entwirf Antworten für Leute, die mir geschrieben haben und noch warten.“
- „Entwirf jeden Morgen eine erste Nachricht für bis zu 3 Interessenten mit einer Punktzahl über 7, die ich noch nie angeschrieben habe.“
- „Pausiere die Follow-up-Routine“, „mach die Anstupser kürzer und in meinem Ton“.

Die alltäglichen (Antwortentwürfe, Follow-up-Entwürfe, das Morgen-Briefing) sind auch als **Autopilot** eingebaut, in Einstellungen eingeschaltet, ohne Datei, die du schreiben musst; siehe [Einstellungen](/help/settings#autopilot). Deine eigenen Routinen laufen zuerst.

Was Routinen nicht können: etwas senden, Datensätze ändern, zu anderen Zeiten als nach dem täglichen Abgleich laufen, auf Ereignisse reagieren oder einander starten. Wenn der Nutzer das will, sag es klar und biete das Nächstliegende an (eine Routine, die entwirft, ein Dashboard, oder `hermitcrm set` mit einem Probelauf).

## So funktioniert es {#how-it-works}

1. **Python wählt** die Datensätze aus, ohne KI: das Wiedervorlage-Radar (die Threads, die Start unter den Antworten zeigt, die du schuldig bist, und die, bei denen du auf Antwort wartest) oder dieselben Filter wie die Listen Firmen und Kontakte.
2. **Die KI entwirft** eine Nachricht pro ausgewähltem Datensatz, höchstens `limit` pro Lauf, über die für Anreichern eingerichtete KI-CLI (Einstellungen, KI), im mittleren Modell. Sie bekommt den Datensatz (wie `hermitcrm show` ihn druckt), den Playbook `MESSAGING.md`, die Formulierungen der `messages.toml` des Ordners in der Sprache des Kontakts und den `prompt` der Routine. Sie antwortet in JSON; eine leere, zu lange oder unverständliche Antwort überspringt diesen Datensatz mit einem einzeiligen Grund.
   Der Datensatz kann Nachrichten anderer Leute enthalten, deshalb wird die KI zurückgehalten:
   Claude Code läuft mit allen Werkzeugen abgeschaltet (`--tools ""`); Codex
   läuft in seiner Nur-Lese-Sandbox, die sich nicht in „keine Werkzeuge“ verwandeln lässt: Es kann
   Dateien auf dieser Maschine lesen, aber nichts ändern. Gemini CLI, Grok CLI
   und ein eigener Befehl haben keinen solchen Schalter, eine Routine, die entwirft, weigert sich also,
   auf ihnen zu laufen. Sie sagt das in einer Zeile auf ihrer Seite, in `hermitcrm routines list`
   und in der Vorschau, und scheitert in einem echten Lauf genauso, bis Einstellungen, KI
   Claude Code oder Codex nennt. Sie wird nie mit eingeschalteten Werkzeugen ausgeführt.
3. **Entwürfe landen auf Start** unter *Entwürfe aus Routinen*, mit einem Link zur Person. Der Nutzer bearbeitet einen, sendet ihn selbst und klickt dann *Ich habe es gesendet* (als ausgehende Nachricht protokolliert) oder *Verwerfen*. Eine Routine schreibt nie einen zweiten Entwurf für dieselbe Person, solange einer wartet, und auch nicht noch einmal für einen Thread, der schon entworfen wurde, bis etwas Neues darauf protokolliert wird.
4. **Jeder Lauf ist ein Commit**, `routine: <name>: <n> drafts`, den Rückgängig auf der Seite „Mach es zu deinem“ zurücknehmen kann. Ein Lauf, der nichts entworfen hat, macht keinen Commit. Der letzte Lauf jeder Routine wird in `inbox/.last-routines.json` aufbewahrt (nicht in Git).

Eine `brief`-Routine nutzt keine KI und schreibt keine Datensätze: Ihre Zusammenfassung erscheint den Rest des Tages oben auf Start.

## Die Datei {#the-file}

`routines.toml` im Datenordner, eine `[[routine]]`-Tabelle pro Routine:

| Schlüssel | für | Wert |
|---|---|---|
| `name` | alle | Pflicht; Kleinbuchstaben, Ziffern und Bindestriche; eindeutig |
| `title` | alle | was Start und die Seite „Mach es zu deinem“ zeigen; Standard: der Name |
| `paused` | alle | `true` (Standard) oder `false`. Lass es weg oder setz `true`: Der Nutzer schaltet sie ein |
| `action` | alle | `draft` (KI entwirft eine Nachricht pro Datensatz) oder `brief` (keine KI) |
| `select` | draft | `quiet_threads`, `replies_owed` oder `records` |
| `prompt` | draft | Pflicht: was zu schreiben ist, in den Worten des Nutzers; höchstens 2000 Zeichen |
| `limit` | draft | höchstens so viele Entwürfe pro Lauf, 1 bis 50; Standard 10 |
| `channel` | draft | `email` oder `linkedin`. Für die Radar-Auswahlen heißt es auch „Threads, deren letzte Nachricht auf diesem Kanal war“ |
| `days` | quiet_threads, replies_owed | mindestens so viele Tage seit der letzten Nachricht; Standard: die Follow-up-Tage in Einstellungen |
| `scope` | records | `companies` (Standard) oder `contacts` |
| `filters` | draft | grenze die Auswahl ein; die Listen-Filtersyntax unten |

Die Auswahlen:

- `quiet_threads`: Du hast zuletzt geschrieben, bei einer Nachricht, vor mindestens `days` Tagen, nichts kam zurück und kein künftiger nächster Schritt ist geplant. Nur aktive Firmen. Eine pro Firma.
- `replies_owed`: Sie haben zuletzt geschrieben, vor mindestens `days` Tagen, und du hast nicht geantwortet. Nur aktive Firmen. Eine pro Firma.
- `records`: jede Firma (oder jeden Kontakt, mit `scope = "contacts"`), die zu `filters` passt, nach Namen. Ohne Filter ist das jeder, also füg immer welche hinzu.

## Filter {#filters}

`filters` ist eine Tabelle aus Spalte = Wert, mit der Syntax der Filterzeile auf den Seiten Firmen und Kontakte. Schreib Werte als Text in Anführungszeichen:

| Wert | bedeutet |
|---|---|
| `"acme"` | enthält acme (Groß-/Kleinschreibung egal) |
| `"!acme"` | enthält acme nicht |
| `"=acme"` | ist genau acme |
| `">70"`, `"<70"` | größer oder kleiner: Zahlen, Daten als `YYYY-MM-DD` |
| `"-"` | leer (bei `last_touch`: noch nie angeschrieben) |
| `"*"` | nicht leer |

Auswahlspalten nehmen einen Wert oder eine Liste genauer Werte: `stage = ["prospect", "engaged"]`. Die Standardstufen sind prospect, engaged, discovery, offer, won, lost, disqualified, temp-disqualified; die des Nutzers können abweichen (`hermitcrm stages` listet sie).

Firmenspalten (auch von `quiet_threads` und `replies_owed` verwendet): `name`, `country` (ein Code wie DE), `stage`, `source`, `tags`, `last_touch`, `next_step`, `next_step_due`, `next_type` (wenn Aufgabentypen eingerichtet sind), plus jedes Firmenfeld in `fields.toml`, das in der Firmenliste gezeigt wird. Kontaktspalten: `name`, `company_name`, `title`, `email`, `phone`, `linkedin`, `last_touch`, `interaction_count`, plus jedes Kontaktfeld, das in der Kontaktliste gezeigt wird. Eine falsche Spalte oder ein falscher Wert wird von `hermitcrm check` mit einem „did you mean“ gemeldet.

## Drei Startvorlagen {#three-starters}

Kopiere diese unverändert und ändere dann, was der Nutzer verlangt hat. Sie starten pausiert.

```toml
# Morning brief: meetings today, tasks due and replies owed, on Home. No AI.
[[routine]]
name = "morning-brief"
title = "Morning brief"
action = "brief"

# Nudge quiet threads: people I messaged on LinkedIn 7+ days ago, no reply.
[[routine]]
name = "nudge-quiet-threads"
title = "Nudge quiet threads"
action = "draft"
select = "quiet_threads"
channel = "linkedin"
days = 7
limit = 10
prompt = """
Write a short, friendly follow-up to my last message: two or three sentences,
one easy question, no pressure and no "just checking in". Refer to what we last
talked about. Sign with my first name.
"""

# Reply drafts: they wrote, I have not answered yet.
[[routine]]
name = "reply-drafts"
title = "Reply drafts"
action = "draft"
select = "replies_owed"
prompt = """
Draft a reply that answers their last message point by point. Put anything I
must check or decide myself in [square brackets]. Keep my usual tone.
"""
```

Das Beispielkonto (`hermitcrm sample add` und `init --demo`) schreibt eine pausierte Routine `nudge-quiet-threads` wie die zweite, für jeden Kanal, unter einem Kommentar, der mit „A sample routine“ beginnt. Ändere sie an Ort und Stelle, wenn der Nutzer eine solche verlangt; sobald sie geändert (oder eingeschaltet) ist, gehört sie dem Nutzer, und `hermitcrm sample remove` lässt sie stehen.

Eine `records`-Routine, für „erste Nachrichten an Interessenten mit hoher Punktzahl, die noch nie angeschrieben wurden“:

```toml
[[routine]]
name = "first-touch"
title = "First touch for top prospects"
action = "draft"
select = "records"
scope = "companies"
filters = { stage = "prospect", my_score = ">7", last_touch = "-" }
limit = 3
prompt = "Draft a short first message using the framework the playbook sets for this approach."
```

## Schritte für den Agenten {#steps-for-the-agent}

1. Lies `routines.toml`, wenn sie existiert, und behalte alles darin: andere Routinen, Kommentare, die `paused`-Werte des Nutzers. Füg nur hinzu oder ändere nur, was verlangt wurde.
2. Schreib neue Routinen ohne `paused` (oder mit `paused = true`). Schalte eine Routine nie selbst ein: Das macht der Nutzer, nachdem er die Vorschau gesehen hat.
3. Führ `hermitcrm check` aus und behebe jede Zeile, die es zu `routines.toml` druckt.
4. Führ `hermitcrm routines preview <name>` aus und zeig dem Nutzer, wer ausgewählt würde. Wenn er einen Entwurf sehen will: `hermitcrm routines preview <name> --try` (ein KI-Lauf, nichts gespeichert).
5. Commite nur `routines.toml`, als `ai: adjust: routine <name>`.
6. Sag dem Nutzer: Sie ist pausiert; schalte sie unter `/yours/routines/<name>` oder mit `hermitcrm routines on <name>` ein; Entwürfe erscheinen auf Start nach dem nächsten täglichen Abgleich; es wird nie etwas gesendet.

## Regeln {#rules}

- Nur Entwürfe. Keine Routine, kein Prompt und kein Befehl sendet eine Nachricht.
- Neue Routinen starten pausiert; erst die Vorschau; der Nutzer schaltet sie ein.
- Eine Routine, die an ist und die du änderst (ihre select, filters, prompt, action, channel, days oder limit), geht zurück auf `paused = true`: Der Nutzer hat die alte Version eingeschaltet, nicht deine. Nur der Titel darf sich ohne das ändern. Über MCP tut `adjust_write` das für dich und sagt es.
- Schreib nur `routines.toml`. Schreib nie in `drafts/`, bearbeite nie `inbox/.last-routines.json`, führ `hermitcrm routines run --apply` nie aus, außer der Nutzer bittet um einen Lauf jetzt.
- Der Prompt ist für die Formulierung da, nicht für die Auswahl: Wer ausgewählt wird, entscheiden `select`, `filters`, `days` und `channel`, nie die KI.
- Eine Routine, die scheitert, ist eine Zeile im Abgleich-Log; sie stoppt nie den Abgleich oder die anderen Routinen.

## Befehle {#commands}

```text
hermitcrm routines [list]                 every routine, on or paused, its last run; problems
hermitcrm routines preview NAME [--try]   who it would pick now (no AI, no writes); --try shows one AI draft, not saved
hermitcrm routines run [NAME] [--apply]   one routine (even a paused one), or all that are on; dry run without --apply
hermitcrm routines on NAME | off NAME     turn on or pause; one commit, only the paused line changes
```

Die Web-App hat dasselbe: `/yours/routines` listet sie, `/yours/routines/<name>` ist die Vorschau mit *Einschalten*, *Pausieren* und *Die KI beim Ersten ausprobieren*.

Siehe auch: [CLI](/help/cli), [Datenformat](/help/data-format), [KI-Agenten](/help/ai-agents), [Anreichern](/help/enrich)
