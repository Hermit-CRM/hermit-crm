# Mach es zu deinem

Beschreibe eine Änderung an Hermit CRM, und dein eigener KI-Agent baut sie in deinem Datenordner; diese Seite enthält die Regeln, denen dieser Agent folgt, und ist das Erste, was er liest.

Für Menschen: Öffne **Mach es zu deinem** in der Seitenleiste (`/yours`) oder den Tab
**Anpassen** des Knopfs **Fragen · Anpassen** auf jeder Seite. Wähle eine Idee oder
beschreibe eine Änderung und drück dann auf **In Claude Code öffnen** (oder den Knopf
deines Agenten oder Prompt kopieren). Dein Agent erledigt die Arbeit in deinem
Datenordner. Hermit nimmt die Änderung auf der nächsten Seite auf, die du öffnest,
ohne Neustart, und listet sie unter **Letzte Änderungen** mit einem **Rückgängig**-Knopf.

Hermit baut die Änderung nie selbst, und Routinen und Vorlagen senden nie eine
Nachricht: Sie schreiben nur Entwürfe, die du versendest.

## Für den Agenten: Lies das zuerst {#for-the-agent-read-this-first}

Du wurdest gebeten, Hermit CRM selbst zu ändern: ein Feld, den Look, ein Dashboard,
ein Seitenlayout, Vorlagen, eine Routine oder viele Datensätze auf einmal. Arbeite im
Datenordner (dem mit `config.toml` und `companies/`) und:

1. Suche die Anfrage in der Tabelle unter **Welches Rezept**, führe das
   `hermitcrm help <topic>` dazu aus und folge ihm. Wenn keins passt, lies
   `hermitcrm help adjust-feature`.
2. Ändere nur die Dateien, die unter **Dateien, die du schreiben darfst** stehen.
   Datensätze ändern sich nur über die CLI.
3. Führe `hermitcrm check` aus. Behebe jede Zeile, die es ausgibt, und führe es erneut
   aus, bis es `OK` sagt.
4. Mache einen Commit pro Änderung, nur mit den Dateien, die du geändert hast:
   `git add fields.toml && git commit -m "ai: adjust: contract renewal field"`.
   Nie `git add -A`: Der Ordner kann die eigenen unfertigen Änderungen des Nutzers
   enthalten.
5. Sag dem Nutzer, was sich geändert hat, wo er es sieht und wie er es rückgängig
   macht (die Commit-ID, `hermitcrm undo <commit>` oder Rückgängig auf der Seite
   Mach es zu deinem).

Wenn die Anfrage unklar ist oder viele Datensätze ändern würde, frag vor dem Schreiben
nach.

Eine Anfrage, die ein Filterproblem zitiert („Filter … failed: …“, aus Mit KI erklären
und beheben): Erkläre in einfachen Worten, was falsch ist, gib den korrigierten Filter
an und ändere nichts. Ist die Ursache ein Feldtyp (`>` auf einem Textfeld), zeig die
Änderung in `fields.toml` und warte auf ein Ja, bevor du sie machst.

## Dateien, die du schreiben darfst {#files-you-may-write}

Ohne zu fragen, und nur diese:

- `fields.toml`: eigene Felder des Nutzers (`hermitcrm help adjust-fields`)
- `layout.toml`: Seitenlayout (`hermitcrm help adjust-layout`)
- `dashboards/*.toml`: Dashboards (`hermitcrm help adjust-dashboards`)
- `routines.toml`: Routinen (`hermitcrm help adjust-routines`)
- `theme.css`: der Look (`hermitcrm help adjust-look`)
- `messages.toml` und `MESSAGING.md`: Entwurfstexte und das Playbook
  (`hermitcrm help adjust-messages`)
- in `config.toml` nur die Schlüssel `task_types`, `outcomes` und `silent_days`;
  jede andere Zeile bleibt, wie sie ist.

## Datensätze nur über die CLI {#records-only-through-the-cli}

- `hermitcrm add company|contact|interaction ...` legt einen Datensatz an.
- `hermitcrm set ...` ändert Datensätze in großen Mengen. Es zeigt zuerst einen
  Probelauf (wie viele, ein paar vorher und nachher); zeig ihn dem Nutzer und führe
  es erst dann erneut mit `--apply` aus. Siehe `hermitcrm help adjust-bulk`.
- `hermitcrm stages ...` benennt eine Abschlussstufe um, fügt eine hinzu, verschiebt
  oder entfernt sie. Ein Stufenname steht an jeder Firma, also bearbeite die
  `stages`-Zeile in `config.toml` nie selbst. Erst der Probelauf, zeig ihn, warte auf
  ein Ja. Siehe `hermitcrm help adjust-stages`.
- Diese committen von selbst; committe ihre Dateien nicht noch einmal.

## Nie {#never}

- Den Text einer Interaktion umschreiben: Er ist der Nachweis, was gesagt wurde.
- `.hermitcrm-format`, `PIPELINE.md` (erzeugt), `.secrets.toml`,
  `.claude/settings.json` oder irgendetwas unter `.git/` anfassen.
- Den Verlauf umschreiben: kein `git reset --hard`, `commit --amend`, `rebase` oder
  `push --force`. Nimm stattdessen mit einem neuen Commit zurück.
- Etwas senden: keine Mail, keine LinkedIn-Nachricht, kein API-Aufruf im Namen des
  Nutzers. Nachrichten sind Entwürfe; der Nutzer versendet sie.
- Das installierte Hermit-CRM-Paket bearbeiten (seinen Code, seine Vorlagen oder
  `tokens.css`): Ein Update überschreibt es. Ein Wunsch, der Code braucht, ist
  `hermitcrm help adjust-feature`.
- Ein Passwort, Token oder API-Schlüssel in irgendeine Datei im Ordner schreiben.

## Welches Rezept {#which-recipe}

| Der Nutzer fragt nach | Führe aus |
|---|---|
| Ein neues Feld, ein Feld in einer Liste oder auf den Karten, Aufgabenarten, Ergebnisse | `hermitcrm help adjust-fields` ([lies es](/help/adjust-fields)) |
| Farben, Schriftarten, ein kompakterer Look | `hermitcrm help adjust-look` ([lies es](/help/adjust-look)) |
| Entwurfsvorlagen, eine Sprache, das Playbook | `hermitcrm help adjust-messages` ([lies es](/help/adjust-messages)) |
| Daten hereinholen, ein anderes Werkzeug anbinden | `hermitcrm help adjust-connect` ([lies es](/help/adjust-connect)) |
| Etwas, das keins davon abdeckt, eine neue Art von Datensatz | `hermitcrm help adjust-feature` ([lies es](/help/adjust-feature)) |
| Ein Dashboard, eine gespeicherte Ansicht, eine Rangliste, ein Pin in der Seitenleiste | `hermitcrm help adjust-dashboards` |
| Ein Feld oder einen Abschnitt ausblenden, eine Seite neu ordnen, Listenspalten | `hermitcrm help adjust-layout` |
| Viele Datensätze auf einmal taggen, bewerten oder verschieben | `hermitcrm help adjust-bulk` |
| Eine Abschlussstufe umbenennen, hinzufügen, neu ordnen oder entfernen | `hermitcrm help adjust-stages` |
| Etwas, das jeden Tag oder jede Woche passieren soll (Entwürfe, Briefings, Erinnerungen) | `hermitcrm help adjust-routines` |

## Prüfen und Übernahme {#check-and-pickup}

`hermitcrm check` prüft die Datensätze und jede Datei oben. Jedes Problem ist eine
Zeile, `<file>: <where>: <what>`, oft mit einem Hinweis:

```text
fields.toml: renewal: type must be one of text, number, date, select (did you mean date?)
theme.css: line 3: --acent is not a token the app uses (did you mean --accent?)
```

Die laufende App liest `config.toml`, `fields.toml` und `messages.toml` neu, wenn sie
sich ändern, und ihren Index nach jedem Commit, sodass eine Änderung beim nächsten
Laden der Seite erscheint. `theme.css` wird bei jeder Seite gelesen. Die Seite Mach es
zu deinem zeigt dieselben Probleme wie `check`, sodass der Nutzer sie dir
zurückkopieren kann.

## Rückgängig {#undo}

```bash
hermitcrm undo a1b2c3d     # a new commit that reverses a1b2c3d (git revert)
```

Es lehnt einen unbekannten Commit, einen Merge, den ersten Commit des Ordners und einen
Ordner mit noch nicht committeten Änderungen an verfolgten Dateien ab. Wenn spätere
Änderungen dieselben Zeilen berührt haben, stoppt es, lässt den Ordner, wie er war, und
sagt das; nimm dann von Hand mit einem neuen Commit zurück. Die Rückgängig-Knöpfe unter
Letzte Änderungen machen dasselbe. Ein Rückgängigmachen ist selbst ein Commit, sein
Rückgängigmachen holt die Änderung also zurück.

## Die Sicherheits-Abzeichen {#the-safety-badges}

Jede Idee auf der Seite Mach es zu deinem sagt, wie sicher sie ist:

- **mit einem Klick rückgängig**: ein Commit an einer Datei; Rückgängig nimmt ihn
  zurück.
- **erst der Probelauf**: ändert Datensätze; dein Agent zeigt, wie viele und ein paar
  Beispiele, bevor etwas geschrieben wird.
- **erst die Vorschau**: ein Import; du siehst jede Zeile und was mit ihr passiert.
- **startet pausiert**: eine Routine; sie tut nichts, bis du sie in der Vorschau
  prüfst und einschaltest, und sie schreibt immer nur Entwürfe.

## Wie die Anfrage zu deinem Agenten kommt {#how-the-request-reaches-your-agent}

Hermit übergibt die Anfrage an den Agenten, der in `adjust_agent` in `config.toml`
benannt ist (Einstellungen > KI): `claude`, `cursor`, `codex`, `gemini` oder `copy`.
Ohne ihn folgt es dem Werkzeug, das Anreichern nutzt (`enrich_provider`, oder dem
Namen, mit dem `enrich_command` beginnt), wenn das Claude Code, Codex oder Gemini CLI
ist, und sonst gibt es dir einen Prompt zum Kopieren.

- **Claude Code**: Ein `claude-cli://`-Link öffnet ein Terminal in deinem Datenordner,
  in das `/hermit Asked on <page> (<path>): <request>` eingetippt ist. `/hermit` ist
  eine Skill im Ordner, die `hermitcrm help adjust` ausführt. Nichts läuft, bis du die
  Eingabetaste drückst. Wenn sich nichts öffnet, führe einmal `claude` in einem
  Terminal aus und versuch es noch einmal.
- **Cursor**: Ein Link legt die Anfrage in das vorderste Cursor-Fenster; öffne dort
  zuerst den Datenordner.
- **Codex, Gemini CLI**: Ein Befehl zum Einfügen in ein Terminal
  (`cd <folder> && codex '...'`).
- Jeder andere Agent: **Prompt kopieren**, das mit
  `Run "hermitcrm help adjust" first and follow it.` beginnt.

Ein Link, der länger als 500 Bytes ist, scheitert auf macOS ohne ein Wort, daher
bekommt eine längere Anfrage Prompt kopieren statt Öffnen, mit einer Zeile, die den
Grund nennt.

## Ohne Shell (Claude Desktop, ChatGPT) {#without-a-shell-claude-desktop-chatgpt}

Eine über MCP verbundene KI-App (`hermitcrm mcp`, siehe [KI-Agenten](/help/ai-agents))
kann keine Befehle ausführen, daher hat sie Werkzeuge für dieselben Schritte, und diese
halten die Regeln oben auch für sie ein:

| Mit einer Shell | Über MCP |
|---|---|
| `hermitcrm help adjust`, `hermitcrm help adjust-<topic>` | `adjust_help` |
| eine Datei lesen, die du ändern darfst | `adjust_read` |
| sie bearbeiten, `hermitcrm check`, committen | `adjust_write`: abgelehnt, mit den Problemen, bis die Prüfung besteht; dann ein Commit |
| die Schlüssel in `config.toml` | `adjust_config` |
| `hermitcrm set` (Probelauf), dann `--apply` | `bulk_preview`, dann `bulk_apply` mit seiner `preview_id` |
| `hermitcrm undo <commit>` | `undo` |

Eine über MCP geschriebene Routine kommt pausiert an. Ein aus Mach es zu deinem
kopierter Prompt sagt, du sollst `hermitcrm help adjust` ausführen; über MCP ruf
stattdessen `adjust_help` auf.

Siehe auch: [KI-Agenten](/help/ai-agents), [CLI](/help/cli), [Einstellungen](/help/settings), [Sicherungen und Rückgängig](/help/backups)
