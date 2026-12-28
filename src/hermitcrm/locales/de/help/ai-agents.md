# KI-Agenten

Wie eine KI-Sitzung (Claude Code, Codex oder ein beliebiger Agent) einen Datenordner von Hermit CRM lesen und schreiben sollte; dieselben Regeln stehen in der `CLAUDE.md` und der `AGENTS.md` des Ordners.

Der Datenordner sind einfache Dateien in Git, ein Agent arbeitet darin also wie ein
Mensch: lesen, was nötig ist, Frontmatter bearbeiten, committen. Führe
`hermitcrm`-Befehle aus dem Ordner aus, oder ergänze `--data <folder>`.

Ein Agent mit einer Shell im Ordner sollte die Befehle unten benutzen. Ein
KI-Client ohne Shell -- Claude Desktop, ChatGPT, Cursor -- verbindet sich
stattdessen über MCP; siehe **Verbindung über MCP** am Ende.

## Lesen, am billigsten zuerst {#reading-cheapest-first}

1. Lies zuerst `PIPELINE.md`. Für einen Blick auf die Pipeline reicht sie meist:
   eine Zeile pro Firma, etwa 30 Tokens je Zeile.
2. Für einen einzelnen Account führe `hermitcrm show <slug>` aus, statt seine
   Dateien zu öffnen.
3. Für „was ist kürzlich passiert“ führe `hermitcrm digest --days 7` aus.
4. Für Zahlen (Aktivität, Funnel, Ergebnisse, Nachrichten) führe
   `hermitcrm report --days 30 --md` aus.
5. Öffne Interaktionsdateien direkt nur, wenn der genaue Wortlaut zählt (eine
   Antwort entwerfen, den Ton beurteilen). Lies nie alle Interaktionen.
6. Bearbeite `PIPELINE.md` nie von Hand; sie wird generiert.
7. Für den Wortlaut der Akquise lies `MESSAGING.md` (das Playbook) und
   `messages.toml` (falls vorhanden), bevor du etwas entwirfst. Ihr Frontmatter
   und ihre Überschriften sind in `hermitcrm help playbook` beschrieben; zitiere
   nur den Nachweis, der dort steht.
8. Für die Funktionsweise eines Features führe `hermitcrm help <topic>` aus
   (`hermitcrm help` listet die Themen auf).

## Einen Datensatz anlegen {#creating-a-record}

Drei Befehle decken jede Art von Datensatz ab, ein Agent muss also nie YAML von
Hand schreiben:

```bash
hermitcrm add company "Acme BV" --country NL --website acme.example.com
hermitcrm add contact acme "Jane Roe" --title CTO --email jane@example.com
hermitcrm add interaction acme --channel email --direction out \
    --contact jane-roe --subject "Intro" --body -
```

- `add` schreibt die Datei, erzeugt `PIPELINE.md` neu und committet, in dieser
  Reihenfolge. Es hat kein `--apply` und keinen Probelauf: Es schreibt immer,
  genau wie ein Klick auf Speichern in der Web-App.
- Jeder Befehl gibt den von ihm vergebenen Slug auf einer Zeile aus, mit dem
  Pfad, den er geschrieben hat. Benutze diesen Slug im nächsten Befehl; rate nie
  einen.
- `--body -` liest die Nachricht von stdin, ein mehrzeiliger Text bleibt also
  unversehrt.
- Für jedes Feld, das die Flags nicht abdecken, `--set field=value`
  (wiederholbar). Ein falscher Feldname listet die auf, die es gibt.
- Das Protokollieren einer Interaktion befördert einen Interessenten zu engaged,
  im selben Commit. Das ist so gewollt.

Weist der Store einen Wert zurück, gibt er `could not create: field: why` aus und
endet mit 2; nichts wird geschrieben und nichts committed.

## Schreiben {#writing}

- Ziehe `hermitcrm add` handgeschriebenem YAML vor und die Web-App oder eine
  Handbearbeitung des Frontmatters Ad-hoc-Skripten.
- Behalte Frontmatter-Schlüssel, die du nicht kennst; Hermit CRM erhält sie.
- Führe nach Handbearbeitungen `hermitcrm check` aus, dann `hermitcrm rebuild`.
- Commit-Nachrichten für von Agenten gemachte Änderungen beginnen mit `ai:`.
- Überschreibe nie Interaktionstexte; sie sind der Datensatz.
- Lege nie Geheimnisse in `config.toml` und committe nie `.secrets.toml`.

## Skills für Claude Code {#skills-for-claude-code}

Jeder Datenordner hat sechs Claude-Code-Skills in `.claude/skills/`. Tippe den
Namen in Claude Code, oder frag einfach, und Claude wählt den passenden:

| Skill | Was er tut |
| --- | --- |
| `/hermit` | Hermit selbst ändern: Felder, Dashboards, Layout, Routinen, den Look (siehe unten). |
| `/hermit-daily` | Die Morgenprüfung: überfällige und heutige Aufgaben, Antworten, die du schuldest, heutige Termine, wartende Entwürfe. Liest nur. |
| `/hermit-log` | Einen Anruf oder ein Meeting aus deinen Notizen protokollieren, mit seinen Folgeaufgaben; ein Stufenwechsel nur, nachdem du zugestimmt hast. |
| `/hermit-research` | Einen Interessenten recherchieren und die Erkenntnisse mit ihren Quellen als Notiz an der Firma festhalten. |
| `/hermit-weekly` | Die Wochenprüfung: die Woche in Zahlen, Abschlüsse, die still geworden sind, was nächste Woche zählt. Liest nur. |
| `/hermit-import` | Eine CSV-, TSV- oder .xlsx-Liste hereinholen: erst eine Vorschau, der Import erst, nachdem du zugestimmt hast. |

Jeder Skill nennt die der Reihe nach auszuführenden Befehle (und die
MCP-Werkzeuge, für eine App ohne Shell) und hält dieselben Regeln ein: ein
Probelauf vor einer Änderung an vielen Datensätzen, ein Commit pro Änderung und
nie etwas senden.

Ein Ordner, den ein älteres Hermit angelegt hat, bekommt die Skills von
`hermitcrm migrate`, und `hermitcrm doctor` sagt, wenn einer fehlt. Ein Skill, den
du bearbeitet hast, ist deiner: Hermit überschreibt ihn nie. Lösche einen, den du
nicht willst; er bleibt gelöscht, bis du `hermitcrm migrate` erneut ausführst.

## Hermit anpassen {#adjusting-hermit}

Wenn der Nutzer dich bittet, Hermit CRM selbst zu ändern (ein Feld, den Look, ein
Dashboard, ein Seitenlayout, Templates, eine Routine, viele Datensätze auf
einmal), führe zuerst `hermitcrm help adjust` aus und folge ihm. Es listet die
Dateien, die du ohne Nachfrage schreiben darfst, das Rezept für jede Art von
Änderung und die Regeln: Datensätze nur über `hermitcrm add` und
`hermitcrm set` (erst ein Probelauf), `hermitcrm check` nach jeder Änderung, ein
Commit pro Änderung namens `ai: adjust: <what>`, nur Entwürfe und nie etwas
senden. `hermitcrm undo <commit>` nimmt eine Änderung mit einem neuen Commit
zurück. Siehe [Mach es zu deinem](/help/adjust).

## Sicherungen und Rückgängig {#backups-and-undo}

Der Ordner wird alle paar Minuten in ein Repository außerhalb von ihm gesichert,
das nur wächst (`hermitcrm backup status` sagt, wohin; siehe
[Sicherungen und Rückgängig](/help/backups)). Für einen Agenten heißt das:

- Schreibe nie den Verlauf im Ordner um: kein `git reset --hard`,
  `commit --amend`, `rebase`, `filter-branch` oder `push --force`. Nimm mit einem
  neuen Commit zurück (`git revert` oder `hermitcrm backup restore`). Ein
  Umschreiben geht nicht verloren -- die Sicherung behält beide Linien und
  markiert es --, aber es ist laut und sieht wie ein Schaden aus.
- Fass `~/.hermitcrm/backups/`, `.git/hermitcrm-backup.json` oder
  `.claude/settings.json` nie an.
- Um einen Schaden zurückzunehmen, finde die Version mit
  `hermitcrm backup list <path>`, prüfe mit
  `hermitcrm backup restore <id> <path>` (ein Probelauf) und ergänze dann
  `--apply`. Sag, was du wiederhergestellt hast und aus welcher Version.

**Für Claude Code sind diese Befehle gesperrt, nicht nur unerwünscht.** Jeder
Datenordner hat eine `.claude/settings.json`, deren Ablehnungsliste
`git reset --hard`, `commit --amend`, `rebase`, `push --force`, `filter-branch`,
`git clean -f`, `rm -rf .git` und den Rest zurückweist (auch als
`git -C <dir> ...`), in jedem Berechtigungsmodus, Bypass inklusive. Die
vollständige Liste und ihre Grenzen stehen in
[Sicherungen und Rückgängig](/help/backups), in ihrem ersten Abschnitt. Eine
Ablehnung dort ist die Regel bei der Arbeit: Mache stattdessen einen neuen Commit,
und versuche nicht, sie mit einer anderen Schreibweise, einem Skript oder
`bash -c` zu umgehen.

Andere Agenten (Codex, Gemini, ...) haben keine solche Datei und bekommen diese
Regeln als Text in `AGENTS.md`. Eine Ablehnungsliste gleicht Befehlsmuster ab, sie
ist also ein Sicherheitsgurt, kein Schloss; die Sicherung ist das, was einen
Befehl, der an ihr vorbeikommt, überlebbar macht.

## Was die Web-App mit Handbearbeitungen macht {#what-the-web-app-does-with-hand-edits}

Eine Firmenseite liest den Ordner dieser Firma bei jeder Anfrage neu, eine
Bearbeitung erscheint also ohne Neustart; die Schaltfläche Neu laden (oder
`hermitcrm rebuild`, `POST /reload`) baut den ganzen Index neu.
Validierungsprobleme (eine unbekannte Stufe, ein fehlender Name) lassen die App
nie abstürzen: `hermitcrm check` und `/health` listen sie mit Dateipfaden auf.

### Offene Seiten folgen Commits {#open-pages-follow-commits}

Jeder Schreibvorgang über Hermit (die CLI, MCP, die Web-App, der tägliche
Abgleich) ist ein Git-Commit, und ein eigenes `git commit` eines Agenten ebenso.
Eine im Browser offene Seite fragt alle fünf Sekunden, ob sich der letzte Commit
des Ordners geändert hat (`GET /live/head.json`, das `.git` liest und keinen
Prozess startet), und nur, solange ihr Tab sichtbar ist. Hat er sich geändert und
kam die Änderung nicht aus diesem Tab:

- wenn auf der Seite nichts bearbeitet wird, aktualisiert sich die Seite an Ort
  und Stelle und behält die Scrollposition;
- wenn ein Feld darin geändert wurde oder sie einen Fehler zeigt, sagt sie
  **Diese Seite hat sich inzwischen geändert** mit einer Schaltfläche
  **Aktualisieren** und lässt das Getippte in Ruhe.

Eine Handbearbeitung, die gespeichert, aber nicht committed ist, ändert den
letzten Commit nicht, offene Seiten folgen ihr also nicht: Committe sie, oder
drück Neu laden.

### Was Agenten getan haben {#what-agents-did}

**Mach es zu deinem > Was Agenten getan haben** (`/activity`) listet jeden Commit,
dessen Nachricht mit `ai:` beginnt, neueste zuerst und nach Tagen gruppiert: was
sich geändert hat in einfachen Worten (2 Interaktionen hinzugefügt, 1 Firma
geändert), die Firmen und Personen, die er berührt hat (verlinkt, solange es sie
gibt), und eine Schaltfläche **Rückgängig**. Rückgängig macht einen neuen Commit,
der die Änderung umkehrt, genauso wie `hermitcrm undo <commit>`; das
Rückgängigmachen selbst steht auch in der Liste und lässt sich wiederum rückgängig
machen.

Das deckt ab, was ein Agent selbst committet, wenn er die Regel einhält, seine
Nachrichten mit `ai:` zu beginnen, und Hermits MCP-Werkzeuge für Anpassen und
Massenänderungen. Einen Datensatz, den ein Agent mit den anderen MCP-Werkzeugen
hinzufügt oder bearbeitet, wird mit derselben Nachricht committed, die die
Kommandozeile schreibt (`interaction: acme-labs ...`), er wird also nicht von
deinen unterschieden und steht hier nicht.

Siehe auch: [Datenformat](/help/data-format), [CLI](/help/cli), [Pipeline](/help/pipeline)

## Verbinde deine KI {#connect-your-ai}

**Einstellungen > Erweitert > Verbinde deine KI** zeigt die genaue Zeile oder den
genauen Block für Claude Code, Claude Desktop und Cursor, schon ausgefüllt mit dem
Pfad dieses Ordners und dem vollen Pfad des `hermitcrm`-Befehls, jeweils mit einer
Kopier-Schaltfläche. Hermit zeigt nur den Text: Es ändert nichts in den
Einstellungen der KI-App und nichts außerhalb des Datenordners.

- **Claude Code** braucht keine Einrichtung im Ordner: Öffne es dort
  (`cd <folder> && claude`), und es hat die Regeln und die Skills oben. Um aus
  Claude Code in jedem anderen Ordner auf das CRM zuzugreifen, gibt der Abschnitt
  die einmalige Zeile `claude mcp add --scope user hermitcrm -- ...`.
- **Claude Desktop** und **Cursor** nehmen den JSON-Block unten, in
  `claude_desktop_config.json` oder `~/.cursor/mcp.json`.

Kann Hermit nicht finden, wo `hermitcrm` installiert ist, sagt der Abschnitt das:
Führe `which hermitcrm` aus und benutze den Pfad, den es ausgibt, denn eine
Desktop-App durchsucht nicht den PATH deines Terminals. Der Abschnitt listet auch
die Skills und sagt, wenn einer fehlt (`hermitcrm migrate` ergänzt ihn).

## Verbindung über MCP {#connecting-over-mcp}

`hermitcrm mcp` bedient einen Datenordner für jeden MCP-Client, über stdio. Es
bringt keine Abhängigkeit mit: MCPs stdio-Transport ist JSON-RPC mit
Zeilenumbrüchen als Trennzeichen, und mehr spricht es nicht.

Für Claude Desktop ergänze dies in `claude_desktop_config.json` (Einstellungen →
Entwickler → Konfiguration bearbeiten):

```json
{
  "mcpServers": {
    "hermitcrm": {
      "command": "hermitcrm",
      "args": ["--data", "/Users/you/crm", "mcp"]
    }
  }
}
```

Benutze den vollen Pfad zur `hermitcrm`-Binary, wenn sie nicht im PATH des
Starters ist (`which hermitcrm` gibt ihn aus). Andere Clients nehmen denselben
Befehl und dieselben Argumente. Der Client startet den Prozess und spricht mit
ihm über eine Pipe, er muss also auf dem Rechner laufen, der den Ordner hat. Ein
Handy erreicht das CRM über die Web-App (`hermitcrm serve --host 0.0.0.0`), nicht
darüber.

Wenn du schon eine Shell im Ordner hast, brauchst du nichts davon: Die CLI kann
strikt mehr, weil sie auch grep, eine einzelne Interaktion lesen und Git nutzen
kann. MCP ist für den Client, der keine Shell hat.

Die Werkzeuge, zuerst die lesenden:

| Werkzeug | Was es liefert |
| --- | --- |
| `list_pipeline` | Die ganze Pipeline als eine Seite. Fang hier an. |
| `search_companies` | Mach aus einem Namen einen Slug. |
| `show_company` | Ein Account: Felder, Kontakte, Timeline, letzte Texte. |
| `company_folder` | Der Kundenordner der Firma auf diesem Rechner: sein Pfad und die Dateien darin, neueste zuerst (nur lesend; siehe [Kundenordner](/help/companies#client-folders)). |
| `digest` | Interaktionen der letzten N Tage. |
| `report` | Aktivität, Funnel, Zeit in der Stufe, Ergebnisse, Hygiene. |
| `followups` | Threads, bei denen du eine Antwort schuldest, dann die, auf die du wartest. |
| `keep_in_touch` | Personen außerhalb eines offenen Abschlusses, mit denen du eine Weile nicht gesprochen hast. |
| `brief` | Jedes anstehende Meeting mit dem Datensatz dahinter. |
| `search` | Ein Wort irgendwo: Firmen, Personen, Aufgabentext und Betreff und Text jeder Nachricht. |
| `show_contact` | Eine Person: Felder (auch eigene), ihre Aufgaben, jede Interaktion mit ihr. |
| `list_tasks` | Die To-do-Liste: überfällig, heute, die nächsten 7 Tage, jede offene Aufgabe oder erledigt; für eine Firma oder alle. |
| `list_outreach` | Die Akquise-Entwürfe nach Status (drafted, ready, skipped, sent, ...). |
| `show_outreach` | Ein Entwurf vollständig: für wen er ist, Recherche, Prüfungen, Betreff und Text. |
| `list_sequences` | Die Sequenzen, die du nutzen kannst (deine und die mitgelieferten), wie viele Aufnahmen jede offen hat und die Probleme der Bibliothek. |
| `list_enrolments` | Wer in einer Sequenz ist und wo jede steht: offene, alle oder ein Zustand; für eine Sequenz oder alle. |
| `show_enrolment` | Eine Aufnahme: jeder Schritt mit seinem Zustand und Fälligkeitstag und warum sie gestoppt ist. Die Texte bleiben bei `show_outreach`. |
| `list_routines` | Die Routinen, an oder pausiert, was jede tut und wie ihr letzter Lauf ausging. |
| `add_company` | Eine Firma anlegen; gibt den Slug zurück. `notes` wird als Firmennotiz gespeichert, nicht als Text. |
| `add_contact` | Einen Kontakt unter einer Firma anlegen. |
| `add_interaction` | Eine E-Mail, Nachricht, einen Anruf oder ein Meeting protokollieren. |
| `update_company` | Felder einer Firma ändern (auch eigene), wie es ihr Bearbeiten-Formular tut. |
| `update_contact` | Felder eines Kontakts ändern (auch eigene). |
| `move_stage` | Einen Abschluss in eine andere Stufe verschieben, mit einem Grund und einem Datum zum erneuten Prüfen; die Stufenregeln gelten. |
| `add_task` | Eine Aufgabe zu einer Firma oder einer ihrer Personen hinzufügen. |
| `complete_task` | Eine Aufgabe abhaken (ihre ID kommt aus `list_tasks`). |
| `reopen_task` | Eine erledigte Aufgabe wieder öffnen. |
| `edit_outreach_draft` | Den Text eines Entwurfs ändern; er wird als nachverfolgte Bearbeitung festgehalten und bleibt ein Entwurf. |
| `skip_outreach` | Einen Entwurf mit einem Grund aus der Warteschlange nehmen. |
| `adjust_help` | Ein Rezept aus Mach es zu deinem: `adjust` (die Regeln) oder `adjust-<topic>`. |
| `adjust_read` | Der Text einer Datei, die du ändern darfst, oder welche davon existieren. |
| `adjust_write` | Eine dieser Dateien ersetzen: erst geprüft, dann ein Commit. |
| `adjust_config` | `task_types`, `outcomes` oder `silent_days` ändern; ein Commit. |
| `bulk_preview` | Der Probelauf einer Änderung an vielen Datensätzen, mit einer `preview_id`. |
| `bulk_apply` | Diese Änderung anwenden, nachdem der Nutzer zugestimmt hat; ein Commit. |
| `undo` | Einen Commit mit einem neuen zurücknehmen (`git revert`). |

Dreiunddreißig Werkzeuge: achtzehn, die nur lesen (`adjust_help`, `adjust_read`
und `bulk_preview` mitgezählt), und fünfzehn, die schreiben. Die
Datensatz-Werkzeuge (`add_*`, `update_*`, `move_stage`, die Aufgaben-Werkzeuge)
sind dieselben `store`-Aufrufe, die die Webformulare und `hermitcrm add` machen,
und die beiden Akquise-Werkzeuge dieselben Aufrufe wie die Seite Akquise, sodass
Validierung, Slug-Bildung, die Stufenregeln, der Schritt von prospect zu engaged
und der Git-Commit geteilt statt kopiert werden. Jedes schreibt eine Datei und
macht einen Commit, ruf sie also nur, wenn der Nutzer die Änderung verlangt hat.
Die Antwort jedes Schreibvorgangs nach den ersten drei gibt seine Commit-ID:
`undo(<id>)` nimmt sie zurück.

### Ressourcen und Prompts {#resources-and-prompts}

Neben Werkzeugen bietet der Server drei Dinge zum Lesen ohne Werkzeugaufruf
(Ressourcen) und vier fertige Aufgaben (Prompts). Wie ein Client sie zeigt, liegt
beim Client: Claude Desktop legt beides unter die Schaltfläche **+**.

| Ressource | Was sie ist |
| --- | --- |
| `hermitcrm://pipeline` | `PIPELINE.md`, wie sie jetzt ist. |
| `hermitcrm://playbook` | Dein Messaging-Playbook, `MESSAGING.md`. |
| `hermitcrm://companies/{slug}` | Eine Firma, wie `show_company` sie liefert. |

| Prompt | Was er den Agenten bittet zu tun |
| --- | --- |
| `morning_review` | Überfällige und heutige Aufgaben, Antworten, die du schuldest, heutige Termine, wartende Entwürfe und womit du anfangen solltest. Liest nur. |
| `prep_meeting` | Ein einseitiges Briefing zu einer Firma (gib ihren Namen oder Slug an). Liest nur. |
| `log_call` | Einen Anruf aus deinen Notizen protokollieren, die Folgeaufgabe hinzufügen und einen Stufenwechsel vorschlagen, den er nur macht, nachdem du zugestimmt hast. |
| `weekly_review` | Die Woche in Zahlen, Abschlüsse, die still geworden sind, und was nächste Woche zählt. Liest nur. |

Ein Prompt ist eine kurze Anweisung, die die aufzurufenden Werkzeuge nennt; der
Agent fragt dich trotzdem, bevor er etwas schreibt, wozu er nicht angewiesen
wurde.

### Was ein Agent über MCP nicht kann {#what-an-agent-cannot-do-over-mcp}

Diese sind absichtlich weggelassen, nicht vergessen. Jedes ist die Entscheidung
eines Menschen, in der Web-App getroffen:

- **Einen Entwurf freigeben, planen oder senden.** Ein Agent darf einen Entwurf
  lesen, seinen Text bearbeiten und ihn überspringen. Eine Nachricht freizugeben
  und zu senden ist deine Sache; kein Werkzeugname enthält `send`, `ready` oder
  `schedule`, und ein Test hält das so.
- **Eine Sequenz freigeben.** Eine Aufnahme freizugeben ist Senden: Ihre E-Mails
  gehen dann an ihren Tagen hinaus. Kein Werkzeug gibt eine frei, und `undo` lehnt
  die Commits einer Sequenz ab, die Änderungen der Bibliothek an `sequences.toml`
  und die Abmeldeliste (ein Stopp rückgängig zu machen würde Mail wieder
  hinausgehen lassen).
- **Eine Routine laufen lassen oder einschalten.** Ein Lauf fragt dein
  KI-Werkzeug und schreibt Entwürfe. `list_routines` zeigt sie; `adjust_write`
  kann eine nur pausiert hinzufügen.
- **Etwas löschen.** Kein Werkzeug löscht eine Firma, einen Kontakt, eine
  Interaktion, eine Aufgabe oder einen Entwurf. `undo` nimmt einen Commit mit
  einem neuen zurück, es geht also nichts verloren.
- **Einstellungen ändern** über `task_types`, `outcomes` und `silent_days` hinaus
  (`adjust_config`). Die Stufenregeln, den Versand, die KI und jede andere
  Einstellung bleiben in den Einstellungen.
- **Eine Stufe verschieben, die die Regeln verbieten.** Die Web-App bietet
  „Trotzdem verschieben“; über MCP gibt es keine solche Umgehung: `move_stage`
  nennt die Verschiebungen, die erlaubt sind.

### Mach es zu deinem über MCP {#make-it-yours-over-mcp}

Ein Client ohne Shell (Claude Desktop, ChatGPT) kann Hermit selbst so ändern, wie
es ein Agent mit Shell mit `hermitcrm help adjust` tut, und die Regeln, die jene
Seite einem Agenten abverlangt, werden durchgesetzt statt nur aufgeschrieben:

- `adjust_help` zuerst: die Regeln, dann das Rezept für die Art der Änderung.
- `adjust_write` nimmt nur `fields.toml`, `layout.toml`,
  `dashboards/<name>.toml`, `routines.toml`, `theme.css`, `messages.toml` und
  `MESSAGING.md`, und keinen Pfad außerhalb des Ordners. Es führt zuerst die
  Prüfungen von `hermitcrm check` am neuen Text aus: Ein Problem lässt die Datei
  wie sie war, macht keinen Commit und kommt als zu behebende Zeilen
  `<file>: <where>: <what>` zurück. Eine Datei mit Änderungen, die noch nicht
  committed sind, wird nicht überschrieben.
- Eine so geschriebene Routine kommt pausiert an (`paused = true`, und die
  Antwort sagt es), es sei denn, sie war schon an und du hast gelassen, was sie
  tut: Ändere ihren Selektor, ihre Filter, ihren Prompt, ihre Aktion, ihren Kanal,
  ihre Tage oder ihr Limit, und sie ist wieder pausiert (nur `title` und `paused`
  dürfen sich unterscheiden). Der Nutzer sieht sie in der Vorschau an und
  schaltet sie ein.
- `adjust_config` ändert nur `task_types`, `outcomes` und `silent_days`, über
  denselben Code, mit dem die Einstellungen sie speichern.
- `bulk_apply` lehnt ab, es sei denn, seine `preview_id` kommt aus einem
  `bulk_preview` mit demselben Umfang, denselben Filtern und denselben Änderungen
  an dem Ordner, wie er jetzt ist, der Probelauf kommt also immer zuerst.
  Interaktionstexte werden nie geändert.
- Jeder Schreibvorgang ist ein Commit (`ai: adjust: <summary>` oder
  `bulk: ...`), und die Antwort gibt seine ID für `undo`. Es wird nie etwas
  gesendet: Nachrichten sind Entwürfe.

Jedes Werkzeug trägt einen Titel und die vier Hinweise des Protokolls, sodass ein
Client zeigen kann, welche Werkzeuge nur lesen, und vor denen nachfragen kann, die
schreiben: nur lesend oder nicht, zerstörend (überschreibt etwas) oder nur
hinzufügend, idempotent (ein zweiter Aufruf ändert nichts mehr) oder nicht, und
für alle abgeschlossen (closed-world), weil ein Werkzeug je nur auf diesem
Datenordner arbeitet.

Die sechs neueren Lese-Werkzeuge (`search` bis `list_routines`) antworten neben
dem Text auch mit strukturierten Daten, beschrieben durch das Ausgabe-Schema
jedes Werkzeugs. Die auflistenden nehmen `limit` (Standard 20, höchstens 100)
und, für die Zeilen danach, den `cursor`, den die vorige Antwort als `next_cursor`
geliefert hat.

Jedes Werkzeug liest den Ordner vor der Antwort neu, eine lange laufende
MCP-Sitzung bedient also keinen Stand von dem Zeitpunkt, als der Client sich
verband.

Ein abgelehnter Wert kommt als Werkzeugfehler zurück, den das Modell lesen und
erneut versuchen kann (`could not write: country: unknown country 'ZZZZ'`), nicht
als Protokollfehler, und nichts wird geschrieben.
