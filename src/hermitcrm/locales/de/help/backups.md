# Sicherungen und Rückgängig

Eine zweite Kopie des Verlaufs des Ordners, außerhalb des Ordners, die nur wachsen kann; alle paar Minuten, und jede Version lässt sich zurückholen. Claude Code wird an den Git-Befehlen gehindert, die Verlauf zerstören.

Jede Änderung in Hermit CRM ist schon ein Git-Commit, eine misslungene Bearbeitung wird also aus dem Verlauf zurückgenommen. Was der Verlauf nicht schützen kann, ist *er selbst*: ein `git reset --hard`, ein geänderter oder neu grundgelegter Commit, ein gelöschter `.git`-Ordner oder ein Force-Push zerstört ihn. Alles mit einer Shell im Ordner kann das tun -- du, ein Skript oder ein KI-Agent, der es gut meinte. Die Sicherung deckt diesen Fall ab.

## Eine Änderung rückgängig machen {#undo-a-change}

Gleich nachdem du etwas in der Web-App geändert hast (eine Stufe verschoben, eine Aufgabe abgehakt, eine Interaktion gelöscht, ein Formular gespeichert), trägt die Meldung, die sagt, was passiert ist, einen Knopf **Rückgängig**. Mit eingeschaltetem JavaScript sitzt er in der kleinen Meldung unten rechts; ohne JavaScript unter der Meldungszeile oben auf der Seite.

- Rückgängig macht einen neuen Commit, der die Änderung umkehrt, es wird also nichts gelöscht: Die Änderung und ihr Rückgängig sind beide im Verlauf, und **Rückgängig** in der Meldung „Rückgängig gemacht“ holt die Änderung zurück.
- Der Knopf bleibt zwei Minuten lang, während du die Seite neu lädst. Danach, oder sobald eine spätere Änderung gemacht wurde, nimm die Änderung stattdessen über die Liste der Änderungen zurück (der Verlauf des Datensatzes, unten), oder frag deinen Agenten.
- Wenn eine spätere Änderung dieselben Zeilen berührt hat oder eine Datei Bearbeitungen hat, die noch nicht committet sind, wird nichts rückgängig gemacht, und die Meldung sagt, warum.
- Eine gelöschte Interaktion kommt genau so zurück, wie sie war, Text und Dateien eingeschlossen.

## Verlauf eines Datensatzes {#history-of-a-record}

Jede Firmen- und Kontaktseite hat einen Link **Verlauf** am Ende ihrer Zeile „Slug, erstellt, aktualisiert“. Er listet jede Änderung an diesem Datensatz, neueste zuerst, 50 pro Seite:

- wann es geschah und was in klaren Worten („Stufe prospect → engaged“, „Kontakt ines-vega geändert“, „Interaktion gelöscht“);
- eine Markierung **Agent**, wenn ein KI-Agent sie gemacht hat (seine Commit-Nachricht beginnt mit `ai:`);
- Feld für Feld der Wert vorher und nachher. Bei einer Liste (Stufenverlauf, Aufgaben) werden nur die Einträge gezeigt, die kamen oder gingen;
- bei einer Firma die Kontakte, Interaktionen und Dateien, die sich mit ihr geändert haben;
- einen Knopf **Rückgängig**, der wie oben funktioniert und dich zurück in den Verlauf bringt. Eine Änderung, die schon rückgängig gemacht wurde, sagt „rückgängig gemacht“; der erste Commit des Ordners und Merges lassen sich von hier nicht rückgängig machen.

Dafür wird nichts zusätzlich gespeichert: Der Verlauf wird jedes Mal aus Git gelesen.

## Gefährliche Git-Befehle sind blockiert {#dangerous-git-commands-are-blocked}

Jeder Datenordner hat eine `.claude/settings.json`, die Claude Code daran hindert, die Befehle auszuführen, die Verlauf zerstören, und zwar in jedem Berechtigungsmodus (auch Bypass). Ein Agent, der einen davon versucht, bekommt eine Ablehnung statt eines Ergebnisses:

| Blockiert | Warum |
|---|---|
| `git reset --hard`, `git commit --amend`, `git rebase` | `main` zurückbewegen oder Commits ersetzen |
| `git push --force` / `-f` / `--force-with-lease` | die Kopie auf deinem Remote überschreiben |
| `git filter-branch`, `git filter-repo` | jeden Commit neu schreiben |
| `git update-ref -d`, `git reflog expire`, `git gc --prune` | Refs löschen oder die Objekte, die ein Reset zurückgelassen hat |
| `git clean -f` / `-fd` / `-fdx` | Dateien löschen, die Git nicht verfolgt |
| dasselbe mit `git -C <dir> ...` | `git -C` würde an einem einfachen Präfixvergleich vorbeischlüpfen |
| `rm -rf .git`, `rm -rf companies`, `rm -rf ~/.hermitcrm` | den Verlauf, die Daten oder die Sicherung löschen |
| `~/.hermitcrm/**` oder `.claude/settings.json` bearbeiten | die Sicherung und diese Liste selbst |

Neue Ordner bekommen sie von `hermitcrm init`; bestehende Ordner mit dem Upgrade (Datenformat 6), zusammengeführt mit jeder settings-Datei, die schon da ist. Deine eigenen Regeln in dieser Datei bleiben erhalten. `hermitcrm doctor` warnt, wenn eine Regel fehlt, und `hermitcrm backup guard` setzt sie zurück.

Dieselbe Datei lässt Claude Code bei dir nachfragen, bevor es einen Befehl ausführt, der Mails freigibt, einplant oder versendet (`outreach schedule`, `outreach send-now`, `send due`, `send resume`, `sequence approve`, `sequence reapprove`, `sequence move`). Ein Ordner, der vor dieser Version angelegt wurde, bekommt diese Regeln mit `hermitcrm backup guard`.

Zwei Grenzen, klar gesagt:

- **Es gilt nur für Claude Code.** Codex, Gemini und andere Agenten haben keine solche Datei; sie bekommen dieselben Regeln als Text in `AGENTS.md`.
- **Es vergleicht Befehlsmuster; es ist ein Sicherheitsgurt, kein Schloss.** Ein Skript, `bash -c "..."` oder ein anders geschriebener Befehl kommt trotzdem durch. Dafür ist die Sicherung unten da: Was auch durchkommt, die Versionen, die es zerstört hat, sind noch in der Sicherung.

Du bist nicht blockiert: Diese Regeln gelten für Claude Code, nicht für dein eigenes Terminal. Damit ein Agent einen davon trotzdem ausführen darf, entferne die Zeile vorübergehend aus der Datei (`doctor` erinnert dich daran, sie wieder einzufügen).

## Was es ist {#what-it-is}

Ein Bare-Git-Repository unter `~/.hermitcrm/backups/<folder>-<hash>.git` (oder `backup_dir` in `config.toml`; es muss außerhalb des Datenordners liegen). Es ist so eingerichtet, dass nichts darin je verloren geht:

- Ein Push kann Commits und Refs hinzufügen, aber nie eine Ref zurücksetzen oder löschen (`receive.denyNonFastForwards`, `receive.denyDeletes`);
- alte Versionen werden nie aufgeräumt (Reflogs und unerreichbare Objekte verfallen nie);
- Hermit CRM setzt diese Einstellungen bei jedem Lauf zurück, falls etwas sie geändert hat.

## Was jeder Lauf tut {#what-each-run-does}

Um es zu starten, klick **Lokale Sicherungen starten** in Einstellungen, Sicherung, oder führ `hermitcrm schedule install` aus.

`hermitcrm backup` (der geplante Job führt es alle 5 Minuten aus):

1. **Nicht committete Bearbeitungen.** Wenn eine Datei sich vom letzten Commit unterscheidet -- eine Handänderung, ein Agent, der das Committen vergessen hat --, wird dieser Zustand als `refs/snapshots/<time>` gespeichert. Dein Ordner wird nicht angefasst: kein Commit, kein Staging, dein Branch bleibt, wo er ist. Derselbe Zustand wird einmal gespeichert, nicht bei jedem Lauf.
2. **Der Branch.** Neue Commits werden dem `main` der Sicherung hinzugefügt.
3. **Neu geschriebener Verlauf.** Wenn `main` im Ordner nicht mehr enthält, was die Sicherung hat (ein Reset, ein Amend, ein Rebase), behält die Sicherung ihr altes `main` unverändert und speichert die neue Linie als `refs/rewritten/<time>/main`. Der Lauf warnt einmal (Exit 1, eine `WARNING:`-Zeile im Log, eine Warnung in `hermitcrm doctor`); spätere Läufe folgen der neuen Linie.
4. **Dein Git-Remote.** Wenn du eines unter Einstellungen, Sicherung eingerichtet hast, werden Commits, die es noch nicht hat, auch dorthin gepusht, nie gezwungen. Ein scheiternder Push ist eine Warnung; die lokale Sicherung ist schon passiert.

Dateien in `.gitignore` werden nie gesichert, `.secrets.toml` bleibt also nur auf dieser Maschine.

## Größe {#size}

Git speichert jede Version einer Datei einmal und komprimiert die Unterschiede zwischen Versionen. Ein Lauf, der nichts Neues findet, schreibt nichts: Ein untätiger Ordner kostet nichts, so oft der Job auch läuft. Die Sicherung wächst mit deinen echten Bearbeitungen, typischerweise ein paar MB für Jahre eines CRM. `hermitcrm backup status` druckt ihre Größe.

## Einschalten {#turning-it-on}

```bash
hermitcrm schedule install              # daily sync + backup every 5 minutes
hermitcrm schedule install --backup-every 1
hermitcrm schedule install --no-backup  # sync only
hermitcrm backup status                 # where, how big, last run
hermitcrm doctor                        # includes a backup line
```

Auf macOS ist der Job `io.hermitcrm.backup` (Log `~/Library/Logs/hermitcrm-backup.log`, eine Zeile pro Lauf, der etwas gemacht hat); auf Linux die User-Unit `hermitcrm-backup.timer`; auf Windows eine `schtasks`-Zeile, die du selbst einrichtest.

## Eine Version finden {#finding-a-version}

```bash
hermitcrm backup list                       # the last 20 versions, all lines
hermitcrm backup list companies/acme        # only those that touched Acme
hermitcrm backup list MESSAGING.md -n 50
```

Jede Zeile ist `<id>  <date>  <message>`, mit den Ref-Namen neben denen, die die Spitze einer Linie sind (`main`, `snapshots/...`, `rewritten/...`). `list` führt zuerst eine Sicherung aus, so ist, was seit dem letzten geplanten Lauf passiert ist -- meist genau das, was du gerade untersuchst --, in der Liste und gespeichert.

## Zurückrollen {#rolling-back}

```bash
hermitcrm backup restore <id> companies/acme            # dry run: what would change
hermitcrm backup restore <id> companies/acme --apply    # one company
hermitcrm backup restore <id> companies/acme companies/globex --apply
hermitcrm backup restore <id> --apply                   # the whole folder
hermitcrm backup restore snapshots/20260918-140500Z MESSAGING.md --apply
```

- `<id>` ist jede Id aus `backup list`, ein dort gedruckter Ref-Name oder alles, was Git versteht (`HEAD~3`). Eine Version, die nur die Sicherung noch hat (sie wurde im Ordner weggeresettet), wird aus der Sicherung geholt.
- Ohne `--apply` ändert sich nichts; es druckt, welche Dateien sich ändern würden.
- Mit `--apply` läuft zuerst eine Sicherung, so wird auch der Zustand gespeichert, der ersetzt wird; dann setzt es die Dateien zurück, entfernt Dateien, die es in dieser Version nicht gab (innerhalb der angegebenen Pfade), committet `backup: restore <paths> to <id> (<date>)` und baut den Index und `PIPELINE.md` neu auf.
- Eine Wiederherstellung ist ein neuer Commit obendrauf. Nichts wird aus dem Verlauf genommen, eine Wiederherstellung wird also genauso rückgängig gemacht.

## Wenn der Ordner selbst weg ist {#when-the-folder-itself-is-gone}

Wenn `.git` oder der ganze Ordner gelöscht wurde, klone die Sicherung an denselben Pfad zurück (der Name der Sicherung kommt vom Pfad, so macht der Job dann mit derselben Sicherung weiter):

```bash
ls ~/.hermitcrm/backups/
mv ~/crm ~/crm-damaged                     # if anything is left of it
git clone ~/.hermitcrm/backups/<folder>-<hash>.git ~/crm
cd ~/crm
git remote set-url origin <your private remote>   # or: git remote remove origin
```

Das ergibt das `main` der Sicherung. Zwei Dinge können neuer sein: nicht committete Bearbeitungen (der neueste `snapshots/<time>`) und, wenn der Verlauf neu geschrieben wurde, bevor der Ordner wegging, das neueste `rewritten/<time>/main` (`hermitcrm backup status` listet sie). Hol zurück, was du willst:

```bash
hermitcrm backup list -n 5
hermitcrm backup restore snapshots/<time> --apply
```

## Was es nicht abdeckt {#what-it-does-not-cover}

- **Die Sicherung und der Ordner auf derselben Festplatte.** Eine tote Platte oder ein gestohlenes Laptop nimmt beide. Richte ein privates Git-Remote ein (Einstellungen, Sicherung) und/oder nutz Time Machine oder eine andere Sicherung auf Maschinenebene; `backup_dir` kann auch auf einen Ordner zeigen, den eine andere Platte oder ein Synchronisierungsdienst bereithält.
- **Jemand, der es auf die Sicherung selbst abgesehen hat.** Alles, was als du läuft, kann `~/.hermitcrm/backups` löschen. Hermit CRM merkt es (der nächste Lauf sagt, die Sicherung „war weg“, und `doctor` warnt), kann sie aber nicht zurückholen. Claude Code ist dieser Pfad verwehrt (oben); andere Agenten haben nur die geschriebene Regel.

Siehe auch: [Einstellungen](/help/settings), [CLI](/help/cli), [KI-Agenten](/help/ai-agents)
