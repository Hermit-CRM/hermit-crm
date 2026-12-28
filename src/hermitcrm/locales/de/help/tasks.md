# Aufgaben

`/tasks`: jede Aufgabe jeder Firma und ihrer Personen in einer Tabelle.

## Der nächste Schritt {#the-next-step}

Der **nächste Schritt** einer Firma ist ihre erste fällige offene Aufgabe; Aufgaben
ohne Datum kommen nach den datierten. Er trägt das Tag `next step`, und **Nur nächste
Schritte** (neben den Datumsschaltflächen) zeigt nur diese. Nichts zum Aussuchen
oder Anpinnen: Um zu ändern, was als Nächstes ansteht, änderst du ein Fälligkeitsdatum
oder hakst die Aufgabe ab.

## Aufgabenarten {#task-types}

Gib Aufgaben deine eigenen Bezeichnungen, etwa *Pipeline-Nachfassen*, *Akquise* oder
*verlorene Abschlüsse*, in **Einstellungen → Aufgabenarten**, jede mit einer Farbe.
Dann wählst du eine Art, wenn du eine Aufgabe anlegst, oder änderst sie über das
Auswahlfeld in der Zeile der Aufgabe. Die Spalte **Art** filtert danach; `(none)`
findet die Aufgaben ohne eine. Eine Art ist nur eine Bezeichnung: Sie ändert keine
Daten. Eine Art in den Einstellungen umzubenennen benennt sie auf jeder Aufgabe um.
Eine gelöschte Art bleibt auf ihren Aufgaben, in Grau. Die Art des nächsten Schritts
erscheint auch in der Firmenliste, auf dem Board und in PIPELINE.md.

## Datumsschaltflächen {#date-buttons}

Über der Tabelle: **Alle Daten**, **Überfällig**, **Heute**, **Nächste 7 Tage**,
**Später** und **Ohne Datum**, jede mit einer Anzahl. Klicke mehrere an, um sie zu
kombinieren (Überfällig plus Heute ist das, was früher „Top priority“ war); klicke
eine erneut, um sie abzuschalten. Dieselben überfälligen und heutigen Aufgaben stehen
auf Starts [Heute-Liste](/help#today) (`/today`), mit offenen Antworten und Entwürfen.

Aufgaben jeder Firma werden aufgeführt, auch die geschlossener Firmen (gewonnen,
verloren, ausgeschlossen), damit ein „im März nochmal ansehen“ bei einem verlorenen
Abschluss nicht vergessen wird. Um geschlossene Firmen außen vor zu lassen, nutze den
Filter für die Stufe.

## Filter und Sortierung {#filters-and-sorting}

Ein Feld pro Spalte, wie auf der Firmenseite: fällig, was, Art (sobald du
Aufgabenarten hast), für (die Firma oder Person, für die die Aufgabe ist), Firma,
Stufe, Status und erledigt am. Die
Seite zeigt offene Aufgaben, bis du einen Status wählst; wähle `done` (oder beide), um
erledigte mit dem Tag zu sehen, an dem sie erledigt wurden. Filter,
Datumsschaltflächen und Sortierung bleiben in der URL, so lässt sich eine Ansicht als
Lesezeichen merken, und **Erledigt** bringt dich zur selben Ansicht zurück.

## Eine Aufgabe hinzufügen {#adding-a-task}

**Aufgabe anlegen** unten nimmt eine Firma (per Name), wahlweise eine Person (Vorname,
Nachname oder voller Name) und ein Fälligkeitsdatum. Auf einer Firmenseite tut
**Aufgabe hinzufügen** dasselbe mit einer Liste ihrer Personen.

## Eine Aufgabe ändern {#changing-a-task}

**Bearbeiten** in der Zeile einer Aufgabe öffnet ihren Text und ihr Fälligkeitsdatum;
ändere eines von beiden und **Speichern**. Das Datum zu leeren lässt die Aufgabe
undatiert. Ein Datum zu ändern kann ändern, welche Aufgabe der nächste Schritt ist.
Erledigte Aufgaben haben keine Bearbeiten-Schaltfläche: Öffne sie zuerst wieder.
Um zu ändern, für wen eine Aufgabe ist, lösche sie und lege sie neu an.

## Ohne Neuladen der Seite {#without-a-page-reload}

**Erledigt**, **Wieder öffnen**, **Bearbeiten**, **Löschen**, eine neue Art und
**Aufgabe hinzufügen** ändern die Liste an Ort und Stelle: Die Seite lädt nicht neu,
sie bleibt, wo du hingescrollt hast, und eine kurze Meldung in der unteren rechten
Ecke sagt, was passiert ist. Sie verschwindet nach ein paar Sekunden; geh mit der Maus
darüber oder mit Tab hin, um sie länger zu behalten, oder drücke **×**. Mit
ausgeschaltetem JavaScript funktionieren dieselben Schaltflächen, indem die Seite neu
lädt.

Siehe auch: [Firmen](/help/companies), [Kalender](/help/calendar)
