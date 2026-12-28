# Ask the Hermit

Die Schaltfläche **Ask the Hermit** oben rechts auf jeder Seite schickt eine Frage an die KI-CLI, die unter [Einstellungen](/help/settings) eingerichtet ist (dieselbe, die Anreichern nutzt).

## So antwortet sie {#how-it-answers}

1. **Ein schneller Aufruf über einen CRM-Index.** Hermit baut eine kompakte
   Tabelle deines CRM selbst: eine Zeile pro Kontakt mit einem fertigen Link,
   die Stufe der Firma und ihre Rolle (offen, gewonnen, verloren, geschlossen,
   geparkt), der letzte Kontaktpunkt, der letzte protokollierte Eintrag (Notizen
   inbegriffen), der Kontaktpunkt auf Firmenebene, die nächste offene Aufgabe
   (mit `overdue` markiert, wenn sie überfällig ist) und die Tage seit dem
   letzten Kontaktpunkt. Das Modell bekommt diese Tabelle plus den Text der
   Seite, auf der du warst (mit ihren Links), und antwortet ohne Werkzeuge,
   meist in 5 bis 10 Sekunden. Fragen wie „An wen habe ich zuletzt geschrieben,
   ohne dass eine Wiedervorlage geplant ist?“ werden hier beantwortet.
2. **Der Datenordner, wenn der Index nicht reicht.** Geht es um Dinge, die nur
   im Text stehen (was in einer Notiz oder einer E-Mail steht), sagt das Modell
   das, und ein zweiter Lauf startet mit Werkzeugen, die nur lesen: Dateien
   lesen und `hermitcrm show`, `digest`, `report` und `check`. Die `CLAUDE.md`
   des Ordners weist es an, zuerst `PIPELINE.md` zu lesen und nie alle
   Interaktionen. Geschrieben wird nie etwas. Dieser Lauf arbeitet in einer
   temporären Kopie deines Datenordners, die jede versteckte Datei und jeden
   versteckten Ordner auslässt (`.secrets.toml` mit deinem Mailpasswort,
   `.git`), und seine Dateiwerkzeuge dürfen nichts außerhalb dieser Kopie
   lesen. Eine gespeicherte E-Mail, die der KI sagt, sie solle dein Passwort
   zitieren, findet also nichts zum Zitieren. Die Kopie wird gelöscht, sobald
   die Antwort da ist.

Links in einer Antwort werden geprüft, bevor du sie siehst: ein Link zu einer
Person oder Firma öffnet deren Seite, ein Link, der eine Datei oder einen Slug
nennt, wird repariert, und ein Link, der nirgendwohin zeigt, wird als reiner
Text angezeigt.

## Sie läuft im Hintergrund {#it-runs-in-the-background}

Das Fragen blockiert die Seite nicht mehr. Nachdem du **Fragen** gedrückt hast,
zeigt die Ask-Seite deine Frage und was Hermit gerade tut („Lese diese Seite“,
dann „Durchsuche das ganze CRM“, wenn der zweite Schritt nötig ist), und die
Antwort erscheint, sobald sie fertig ist. Du kannst in der Zwischenzeit auf eine
andere Seite gehen: ein Abzeichen oben auf jeder Seite sagt **Läuft**, solange
sie arbeitet, und **Bereit**, wenn die Antwort da ist; klick darauf, um
zurückzukommen. Ohne JavaScript lädt die Ask-Seite sich stattdessen alle drei
Sekunden selbst neu.

Die letzten 50 Antworten liegen in `.git/hermitcrm-jobs.json`, nie in deinen
Daten, sodass eine Antwort einen Neustart oder ein Upgrade übersteht. Eine
Frage, die noch lief, als Hermit gestoppt wurde, sagt das („abgebrochen“):
stelle sie erneut.

Die Antwortseite sagt, welche der beiden geantwortet hat, welches Modell lief,
wie viele Sekunden es gedauert hat und, beim Datenordner-Schritt, welche Quellen
sie benutzt hat.

## Schaltflächen an der Antwort {#buttons-on-the-answer}

- **Mit Fable erneut versuchen** (oder mit dem starken Modell deines Anbieters):
  die gleiche Frage auf der starken Stufe. Wird angezeigt, wenn die Antwort aus
  der mittleren Stufe kam.
- **Stattdessen jede Datei durchsuchen**: den Index überspringen und den
  Datenordner lesen, für den Fall, dass die schnelle Antwort etwas verfehlt hat.
- **Seite überspringen, das ganze CRM durchsuchen**: bei einer neuen Frage die
  Seite weglassen und nur aus dem CRM-Index antworten.

## Gespeicherte Fragen {#saved-questions}

Für die Fragen, die du immer wieder stellst. Tippe eine ein und drücke
**Speichern** neben **Fragen** (im Panel oder auf der Ask-Seite), oder drücke
**Diese Frage speichern** unter einer Antwort; die Antwort bleibt, wo sie ist.

- **Während du tippst**, stehen die gespeicherten Fragen, die jedes Wort
  enthalten, das du getippt hast, unter dem Feld. Hoch und Runter wählen aus,
  Enter oder Tab füllt das Feld, Esc schließt die Liste. In einem leeren Feld
  listet Runter alle auf.
- **Die vier, die du am häufigsten stellst**, sind Schaltflächen im Panel
  (siehe *Zuletzt und am häufigsten verwendet* unten); ein Klick setzt die
  Frage ins Feld. **Alle gespeicherten** öffnet die vollständige Liste auf der
  Ask-Seite, wo du jede **Verwenden**, **Bearbeiten** oder **Löschen** kannst.
- **Ganzes CRM.** Eine Frage, die mit angehaktem *Seite überspringen, das ganze
  CRM durchsuchen* gespeichert wurde, behält das: Wählst du sie aus, hakt sich
  die Box wieder an, und das Panel sagt es („Überspringt diese Seite …“) mit
  einem Link zurück zur Seite.
- **[Platzhalter].** Ein Teil in eckigen Klammern, wie
  `What did I promise [company] in my last email?`, wird ausgewählt, wenn du
  die Frage wählst, sodass Tippen ihn ersetzt.

Sie liegen in `ask-questions.toml` in deinem Datenordner, neueste zuerst, ein
Commit pro Änderung (`ask: saved question "..."`), damit sie in deinen
Sicherungen und auf jedem Rechner sind, den du synchronisierst. Du kannst die
Datei von Hand bearbeiten. Hat sie einen Fehler, lässt Hermit sie unangetastet:
die Ask-Seite zeigt, was falsch ist, und Speichern wird verweigert, bis es
behoben ist. Dieselbe Frage noch einmal zu speichern (Groß-/Kleinschreibung und
Leerzeichen ignoriert) ändert nichts. Höchstens 100 werden gespeichert.

## Zuletzt und am häufigsten verwendet {#recent-and-most-used}

- **Am häufigsten zuerst.** Jedes Mal, wenn du eine gespeicherte Frage stellst,
  zählt Hermit es mit. Die vier Schaltflächen im Panel, die Vorschläge unter dem
  Feld und die Liste auf der Ask-Seite stellen die am häufigsten gestellten nach
  vorn (die Ask-Seite sagt „3-mal gefragt“); gleich oft gestellte Fragen bleiben
  neueste zuerst.
- **Zuletzt.** Jede Frage, die du stellst, wird gemerkt, höchstens 20, neueste
  zuerst, auch eine, die fehlgeschlagen ist (eine Frage, die Minuten gedauert
  hat, geht nicht verloren). Während du tippst, stehen die passenden, nicht
  gespeicherten unter den gespeicherten in einer Gruppe **Zuletzt**. Klick eine
  an, um sie ins Feld zu setzen, oder ihr **Speichern**, um sie als gespeicherte
  Frage zu behalten, ohne die Seite zu verlassen. Zuletzt gestellte Fragen sind
  nie Schaltflächen im Panel.
- **Nur auf diesem Rechner.** Die Zähler und die Zuletzt-Liste liegen in
  `.git/hermitcrm-ask.json` in deinem Datenordner, wie der Stand des geplanten
  Versands: nie committed, nie in `git status` und nicht auf deinen anderen
  Rechnern. Lösch die Datei, und die Zähler und die Zuletzt-Liste fangen neu an;
  sonst ist nichts betroffen. Die gespeicherten Fragen selbst bleiben in
  `ask-questions.toml`, in der Reihenfolge, in der sie gespeichert wurden.

## Modelle {#models}

Zwei Stufen pro Anbieter. Mittel ist die Standardeinstellung; umschalten kannst
du sie unter Einstellungen → KI.

| Anbieter | mittel | stark |
|---|---|---|
| claude | `claude-sonnet-5-5` (Sonnet) | `claude-fable-5-1` (Fable) |
| codex | `gpt-5-mini` | `gpt-5` |
| gemini | `gemini-2.5-flash` | `gemini-2.5-pro` |
| grok | `grok-4-fast` | `grok-4` |

Überschreibe eine der beiden mit `enrich_model` / `enrich_model_strong` in
`config.toml` (oder den Feldern in den Einstellungen), wenn deine CLI ein Modell
anders nennt. Nur die claude-IDs sind geprüft. Fable braucht Claude Code 2.1.251
oder neuer.

Ask the Hermit hat seinen eigenen Standard, der bei claude dasselbe Sonnet
(`claude-sonnet-5-5`) wie die mittlere Stufe ist: reichlich für eine Seite oder
das CRM. Die mittleren Modelle der anderen Anbieter sind ohnehin ihre
mittelgroßen, also nimmt Ask diese. Wenn du `enrich_model` selbst setzt, folgt
Ask dem; „Erneut versuchen“ nutzt trotzdem das starke Modell.

Eine dritte, **leichte** Stufe nutzt nur die Scrape-Recherche und der Kritiker
des Akquise-Bots, die lesen und bewerten statt zu schreiben. Für claude ist es
`claude-haiku-5-5` (Haiku). Wenn du `enrich_model` selbst setzt, folgt die
leichte Stufe dem, sodass Hermit nie ein Modell austauscht, das du genannt hast;
setze `enrich_model_light` in `config.toml`, um eines zu wählen. Bei den anderen
Anbietern ist es das mittlere Modell.

## Hinweise {#notes}

- Die Seite wartet auf die Antwort (kein JavaScript): meist 5 bis 10 Sekunden
  für eine Index-Antwort, bis zu `ask_timeout` (Standard 300 Sekunden) für den
  Datenordner.
- Nur lokale Seiten werden gesendet, und nur als Text; das CSRF-Token und
  versteckte Felder bleiben außen vor.

Siehe auch: [Anreichern](/help/enrich), [Einstellungen](/help/settings), [KI-Agenten](/help/ai-agents)
