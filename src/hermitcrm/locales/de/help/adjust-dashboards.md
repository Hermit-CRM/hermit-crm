# Mach es zu deinem: Dashboards

Eigene Seiten unter `/d/<name>`: Listen, Zähler, Balken, Verläufe über die Zeit und Berichtsabschnitte, geschrieben als `dashboards/<name>.toml` von dir oder deinem KI-Agenten, und in der Seitenleiste angeheftet, wenn du magst.

Diese Seite ist das Rezept, dem ein KI-Agent folgt, wenn jemand um ein Dashboard bittet. Sie ist vollständig: Du kannst jedes Dashboard daraus schreiben, ohne Hermits Code zu lesen.

## Wonach Leute fragen {#what-people-ask-for}

- „Mach ein Dashboard namens Montags-Überblick mit den Interessenten, die ich anschreiben sollte, dem, was diese Woche fällig ist, und den Abschlüssen nach Stufe. Häng es an.“
- „Zeig mir meine Partner: wie viele, die stillsten zuerst, und wo sie sind.“
- „Eine Seite mit jeder Nachricht, die ich im letzten Monat auf LinkedIn gesendet habe und die keine Antwort bekam.“
- „Zähl die Firmen, die mit priority getaggt sind, pro Stufe.“
- „Nachrichten, die ich dieses Quartal pro Woche gesendet habe.“

Ein Dashboard liest nur. Es ändert nie einen Datensatz, du kannst es also gefahrlos ausprobieren.

## Die Datei {#the-file}

Eine Datei pro Dashboard: `dashboards/<name>.toml` im Datenordner. Der Name ist die Adresse der Seite, nutz also Kleinbuchstaben, Ziffern und Bindestriche: `dashboards/monday-review.toml` ist `/d/monday-review`. Hermit nimmt eine neue oder geänderte Datei beim nächsten Laden der Seite auf; kein Neustart.

Schlüssel auf oberster Ebene:

| Schlüssel | Pflicht | Was |
|---|---|---|
| `title` | ja | der Titel der Seite und ihr Name in der Seitenleiste |
| `pin` | nein | `true` zeigt sie in der Seitenleiste, direkt über Einstellungen (Standard `false`) |
| `description` | nein | eine Zeile unter dem Titel |
| `widget` | ja | eine `[[widget]]`-Tabelle pro Widget, in der Reihenfolge, in der sie erscheinen |

## Widgets {#widgets}

Jedes Widget hat einen `type` und einen optionalen `title` (ein sinnvoller Titel wird erfunden, wenn du ihn weglässt). Jedes ist eine gespeicherte Ansicht einer Listenseite, alles, was es zeigt, verlinkt also auf diese Seite mit denselben Filtern, und du landest genau bei den Datensätzen, die du gezählt hast.

| Typ | Schlüssel | Zeigt |
|---|---|---|
| `list` | `scope`, `filters`, `columns`, `sort`, `limit`, `when` | Zeilen einer Listenseite; die erste Spalte verlinkt auf den Datensatz |
| `count` | `scope`, `filters`, `when` | eine Zahl, die auf diese Datensätze verlinkt |
| `group` | `scope`, `by`, `filters`, `limit`, `when` | wie viele Zeilen pro Wert von `by`, als Balken; jeder Balken verlinkt auf seine Zeilen |
| `trend` | `scope`, `by`, `every`, `period`, `filters`, `when` | wie viele Zeilen pro Woche oder Monat der Datumsspalte `by`, als Balken, älteste zuerst |
| `report` | `section`, `period` | einen Abschnitt der Seite Berichte; jede Zahl verlinkt auf die Zeilen dahinter |

- `scope`: welche Listenseite: `companies`, `contacts`, `messages` oder `tasks`.
- `filters`: eine Tabelle aus Spaltenschlüssel zu Filter, z. B.
  `filters = { stage = "prospect", fit_score = ">70" }`. Alle müssen
  passen (AND).
- `columns` (nur list): die Spaltenschlüssel, die gezeigt werden, in Reihenfolge. Lass es weg für
  die Standardwerte: companies `name, stage, country, next_step, next_step_due`;
  contacts `name, company_name, title, last_touch`; messages
  `date, company_name, contact, channel, status`; tasks
  `text, due, who, company_name`.
- `sort` (nur list): ein Spaltenschlüssel, A bis Z (klein zu groß, alt zu neu);
  setz `-` davor für Z bis A: `sort = "-fit_score"`. Leere Werte stehen am Ende.
  Ohne es kommen die Zeilen in der eigenen Reihenfolge der Listenseite.
- `limit`: wie viele Zeilen eine Liste zeigt (Standard 20; der Rest ist einen Klick
  entfernt), oder wie viele Balken eine group zeichnet (Standard 20). Höchstens 50.
- `by` (group): die Spalte, die pro Wert gezählt wird. Ein Listenwert wie
  `tags` zählt einmal pro Tag.
- `by` (trend): eine **Datums**spalte des Bereichs (die Spalten der Art date in
  den Tabellen unten und eigene Datumsfelder, die die Liste zeigt):
  companies `last_touch`, `next_step_due`; contacts `last_touch`; messages
  `date`; tasks `due`, `done_on`. Zeilen mit leerem Datum bleiben außen vor.
- `every` (nur trend): `week` (der Standard; Wochen beginnen am Montag) oder
  `month`.
- `period` (trend und report): `7d`, `30d`, `90d`, `quarter`, `ytd` oder `all`,
  dieselben Zeiträume wie in Berichte (siehe unten). Der Standard eines trend ist `90d`, der
  eines report `30d`. Jeder Zeitraum endet heute, ein trend zählt also, was schon
  passiert ist: Daten in der Zukunft (eine Aufgabe, die nächste Woche fällig ist) sind nicht dabei. Der
  erste Balken ist eine ganze Woche oder ein ganzer Monat, er kann also ein paar Tage vor dem
  Zeitraum beginnen. Ein trend zeichnet höchstens 50 Balken: Mit `all` pro Woche zeigen sich nur
  die neuesten 50 Wochen, und das Widget sagt, wie viele es weggelassen hat.
- `when` (nur tasks): die Datumsknöpfe der Seite Aufgaben, einer oder eine Liste aus
  `overdue`, `today`, `week` (die nächsten 7 Tage), `later` und `none` (kein Datum).
  Diese folgen dem Kalender, anders als ein festes Datum in einem Filter.

## Bereiche: Filterschlüssel und Spalten {#scopes-filter-keys-and-columns}

Die Schlüssel sind die Spalten der Listenseite, dieselben, die ihre Filterfelder
verwenden. Felder, die du selbst in `fields.toml` definiert hast, funktionieren auch, unter ihrem
`key`, aber nur auf einer Liste, deren Seite sie zeigt: Ein Feld braucht diese Liste in
seinem `show_in` (`companies` für ein Firmenfeld, `contacts` für ein Kontaktfeld,
`messages` für ein Interaktionsfeld).

**`companies`** (die Seite Firmen). Vorübergehend ausgeschlossene Firmen bleiben
außen vor, außer der `stage`-Filter verlangt die geparkte Stufe (`temp-disqualified`
standardmäßig), so wie auf der Seite.

| Schlüssel | Art | Was |
|---|---|---|
| `name` | text | der Name der Firma |
| `country` | feste Werte | ISO-Code, z. B. `DE`, `NL`, `GB` |
| `stage` | feste Werte | die Stufen in `config.toml`; standardmäßig `prospect`, `engaged`, `discovery`, `offer`, `won`, `lost`, `disqualified`, `temp-disqualified` (`hermitcrm stages` listet deine) |
| `source` | feste Werte | `linkedin-search`, `referral`, `inbound`, `event`, `list`, `network`, `other` |
| `tags` | text | jeder Tag, als `a, b` |
| `last_touch` | date | die letzte Interaktion; leer heißt noch nie angeschrieben |
| `next_step` | text | die erste fällige offene Aufgabe |
| `next_type` | feste Werte | der Typ dieser Aufgabe; erst sobald es Aufgabentypen gibt (`none` = kein Typ) |
| `next_step_due` | date | das Fälligkeitsdatum dieser Aufgabe |

**`contacts`** (die Seite Kontakte), A bis Z nach Namen.

| Schlüssel | Art | Was |
|---|---|---|
| `name` | text | der Name der Person |
| `company_name` | text | ihre Firma |
| `title` | text | die Position |
| `email` | text | |
| `phone` | text | das Telefonfeld so, wie es geschrieben steht |
| `linkedin` | text | Profil-URL |
| `last_touch` | date | die letzte Interaktion mit ihnen |
| `interaction_count` | number | wie viele Interaktionen sie nennen |

**`messages`** (die Seite Nachrichten): jede ausgehende E-Mail, LinkedIn-Nachricht
oder jeder Anruf mit Text, neueste zuerst.

| Schlüssel | Art | Was |
|---|---|---|
| `date` | date | wann sie gesendet wurde |
| `company_name` | text | |
| `contact` | text | der Name der Person |
| `channel` | feste Werte | `email`, `linkedin`, `call` |
| `framework` | text | die Id des Leitfadens, mit dem sie gebaut wurde, oder leer |
| `country` | feste Werte | das Land der Firma |
| `stage` | feste Werte | die Stufe der Firma |
| `status` | feste Werte | das Ergebnis: deine Ergebnisse (Einstellungen), oder `unknown`, solange du wartest |
| `uses` | number | wie oft genau dieser Text gesendet wurde |
| `body` | text | die Nachricht selbst |

**`tasks`** (die Seite Aufgaben). Nur offene Aufgaben, außer du filterst auf `status`.

| Schlüssel | Art | Was |
|---|---|---|
| `text` | text | die Aufgabe |
| `due` | date | |
| `type` | feste Werte | der Aufgabentyp; erst sobald es Aufgabentypen gibt (`none` = kein Typ) |
| `who` | text | die Person, oder die Firma bei einer Firmenaufgabe |
| `company_name` | text | |
| `stage` | feste Werte | die Stufe der Firma |
| `status` | feste Werte | `open` oder `done` |
| `done_on` | date | wann sie abgehakt wurde |

## Filter {#filters}

Dieselbe kleine Syntax wie die Filterfelder auf den Listenseiten. Schreib den Filter immer in
Anführungszeichen.

| Filter | bedeutet |
|---|---|
| `"foo"` | enthält foo (Groß-/Kleinschreibung egal) |
| `"!foo"` | enthält foo nicht |
| `"=foo"` | ist genau foo (Groß-/Kleinschreibung egal) |
| `">5"`, `"<5"` | größer / kleiner: Zahlen, Daten als `2026-09-01`, sonst A-bis-Z-Ordnung |
| `"-"` | leer |
| `"*"` | nicht leer |

Es gibt kein `>=` oder `<=`: Für „5 oder mehr“ schreib `">4"`. Eine Spalte mit
**festen Werten** nimmt einen Wert oder eine Liste von Werten und keine Operatoren:
`stage = "prospect"` oder `stage = ["prospect", "engaged"]` (eines von beiden).
Für `tags` nutz enthält (`tags = "partner"`), denn `=` müsste auf
alle Tags auf einmal passen.

## Berichtsabschnitte und Zeiträume {#report-sections-and-periods}

Ein `report`-Widget zeigt einen Abschnitt der Seite Berichte, genau so, wie Berichte
ihn zeichnet: `activity`, `funnel` (mit der Pipeline und ihrem monatlichen Wert),
`outcomes`, `messages`, `sources` oder `hygiene` (überfällige nächste Schritte, Firmen
ohne Kontakt, Kontakte ohne E-Mail). `period` ist `7d`, `30d` (der Standard),
`90d`, `quarter`, `ytd` oder `all` (ab dem ersten Tag in deinen Daten).

## Beispiel: Montags-Überblick {#example-monday-review}

Die Anfrage: „Mach ein Dashboard namens Montags-Überblick mit: Interessenten mit einer Passung
über 70, die ich noch nicht angeschrieben habe, den Antworten, die ich schuldig bin, und den Abschlüssen nach
Stufe mit ihrem Wert. Häng es an die Seitenleiste an.“ Hier ist `fit_score` ein Feld
des Nutzers (eine Zahl in `fields.toml` mit `companies` in seinem
`show_in`).

```toml
title = "Monday review"
pin = true
description = "What to work on this week."

[[widget]]
type = "list"
title = "High-fit prospects, never contacted"
scope = "companies"
filters = { stage = "prospect", fit_score = ">70", last_touch = "-" }
columns = ["name", "fit_score", "country", "next_step"]
sort = "-fit_score"
limit = 20

[[widget]]
type = "list"
title = "Due this week"
scope = "tasks"
when = ["overdue", "today", "week"]
columns = ["text", "due", "who", "company_name"]

[[widget]]
type = "group"
title = "Deals by stage"
scope = "companies"
by = "stage"
filters = { stage = ["prospect", "engaged", "discovery", "offer"] }

[[widget]]
type = "report"
title = "Pipeline and its value"
section = "funnel"
period = "30d"
```

Die Antworten, die du schuldig bist, werden daraus berechnet, wer zuletzt geschrieben hat (Starts
Follow-up-Liste, `hermitcrm followups`), nicht von einer Listenseite, ein Dashboard kann sie also
noch nicht zeigen. Sag es und verweis auf Start.

Das Beispielkonto (`hermitcrm sample add` und `init --demo`) schreibt seine eigene
`dashboards/monday-review.toml`, die mit dem Kommentar „A sample
dashboard“ beginnt. Wenn der Nutzer um einen Montags-Überblick bittet und diese Datei da ist,
ändere sie an Ort und Stelle, statt eine zweite zu schreiben. Sobald sie geändert ist, gehört sie
dem Nutzer, und `hermitcrm sample remove` lässt sie stehen.

## Beispiel: Nachrichten pro Woche {#example-messages-per-week}

„Nachrichten, die ich dieses Quartal pro Woche gesendet habe, und wie viele auf LinkedIn.“

```toml
title = "Outreach"

[[widget]]
type = "trend"
title = "Messages sent per week"
scope = "messages"
by = "date"
every = "week"
period = "quarter"

[[widget]]
type = "trend"
title = "LinkedIn messages per month"
scope = "messages"
by = "date"
every = "month"
period = "ytd"
filters = { channel = "linkedin" }
```

Leere Wochen zeigen sich als null, so bleiben Lücken sichtbar. Jede Zahl verlinkt auf die
Seite Nachrichten mit den Filtern des Widgets ab dieser Woche (eine Listenseite
kann noch nicht nur eine Woche filtern), die Seite kann also mehr Zeilen auflisten als
der Balken zählt.

## Beispiel: Partner {#example-partners}

„Zeig mir meine Partner: wie viele, die stillsten zuerst, und wo sie sind.“
Hermit hat keine eigenen Partner-Datensätze; Partner sind Firmen mit einem Tag
(oder einem eigenen Feld), und ein Dashboard gibt ihnen eine Seite für sich.

```toml
title = "Partners"
pin = true

[[widget]]
type = "count"
title = "Partners"
scope = "companies"
filters = { tags = "partner" }

[[widget]]
type = "list"
title = "Quietest first"
scope = "companies"
filters = { tags = "partner" }
columns = ["name", "country", "last_touch", "next_step"]
sort = "last_touch"

[[widget]]
type = "group"
title = "By country"
scope = "companies"
by = "country"
filters = { tags = "partner" }
```

## Prüfen, dann committen {#check-it-then-commit}

1. Führ `hermitcrm check` aus. Jedes Problem in einem Dashboard ist eine Zeile, etwa
   `dashboards/monday-review.toml: widget 2: unknown column fitscore (did you mean fit_score?)`. Behebe sie alle; die Seite selbst listet dieselben Zeilen und
   zeigt nur die Widgets ohne Problem.
2. Öffne `/d/<name>` und sieh es dir an (die App läuft meist auf
   http://127.0.0.1:8765).
3. Commite nur diese Datei, ein Commit pro Änderung:
   `git add dashboards/monday-review.toml` und
   `git commit -m "ai: adjust: dashboard Monday review"`.

## Regeln {#rules}

- Schreib nur `dashboards/<name>.toml`. Wenn ein eigenes Feld des Nutzers zu einem
  Filter oder einer Spalte werden muss, füg die Liste zu seinem `show_in` in `fields.toml` hinzu;
  das zeigt es auch auf der Listenseite, also sag es.
- Ein Dashboard ändert nie Datensätze. Datensätze ändern sich nur über die
  `hermitcrm`-Befehle, nie durch das Bearbeiten ihrer Dateien für ein Dashboard.
- Fass nie Interaktionstexte, `PIPELINE.md`, `.hermitcrm-format`,
  `.secrets.toml`, `.claude/settings.json` oder den Git-Verlauf an.
- Um ein Dashboard rückgängig zu machen, nimm seinen Commit zurück (`git revert <sha>`) oder lösch die
  Datei in einem neuen Commit.

Siehe auch: [Berichte](/help/reports), [Datenformat](/help/data-format), [KI-Agenten](/help/ai-agents)
