# Mach es zu deinem: Felder

Ein Rezept für deinen KI-Agenten: eigene Felder hinzufügen oder ändern, wo sie erscheinen, sowie deine Aufgabenarten, Ergebnisse und die Stille-Schwelle.

Lies zuerst `hermitcrm help adjust`; seine Regeln gelten auch hier.

## Was der Nutzer fragen kann {#what-the-user-can-ask-for}

- Ein neues Feld an Firmen, Kontakten oder Interaktionen: Text, Zahl, Datum oder eine
  Auswahl aus einer Liste („Füge den Firmen ein Datumsfeld contract renewal hinzu“).
- Ein Feld, das an mehr Stellen erscheint: in der Firmen- oder Kontaktliste, auf den
  Pipeline-Karten, in der Nachrichtentabelle (jeweils eine sortierbare, filterbare
  Spalte).
- Ein Feld, das Anreichern angeboten wird (`enrich = true`), oder aus den
  Entwurfsvorlagen herausgehalten wird (`messaging = false`).
- Aufgabenarten und ihre Farben, Nachrichtenergebnisse und nach wie vielen Tagen ein
  Konto als ohne Kontakt gilt.
- „Eine neue Art von Datensatz“ (Abschlüsse, Partner, Projekte): Hermit hat nur Firmen,
  Kontakte und Interaktionen. Antworte ehrlich mit einem Feld plus einem Dashboard,
  zum Beispiel Partner als Firmen mit einem Feld `type` auf `partner` und einem
  angepinnten Dashboard „Partner“; sag, dass das der Weg ist.

## Dateien, die du schreiben darfst {#files-you-may-write}

- `fields.toml` im Datenordner (fehlt sie, gibt es keine eigenen Felder).
- In `config.toml`: nur `task_types`, `outcomes`, `silent_days`. Ändere die eine Zeile,
  lass die Kommentare und jede andere Zeile stehen.

## fields.toml {#fields-toml}

Eine `[[field]]`-Tabelle pro Feld:

| Schlüssel | Erforderlich | Bedeutung |
|---|---|---|
| `key` | ja | der Frontmatter-Schlüssel, klein mit Unterstrichen (`contract_renewal`) |
| `label` | nein | wie die Seiten es nennen (Standard: der Schlüssel mit Leerzeichen) |
| `type` | nein | `text` (Standard), `number`, `date` (JJJJ-MM-TT) oder `select` |
| `applies_to` | nein | `company` (Standard), `contact` oder `interaction` |
| `options` | bei select | die erlaubten Werte, eine Liste von Zeichenketten |
| `show_in` | nein | wo es erscheint: `detail` (die Seite des Datensatzes, der Standard), dazu `board` und `companies` bei einem Firmenfeld, `contacts` bei einem Kontaktfeld, `messages` bei einem Interaktionsfeld |
| `help` | nein | eine Zeile unter dem Eingabefeld |
| `enrich`, `description` | nein | es Anreichern anbieten und was dem Modell gesagt wird, wonach es suchen soll |
| `messaging` | nein | `false` hält es aus den Entwurfsvorlagen heraus (Standard `true`) |

Ein Schlüssel, den ein eingebautes Feld schon nutzt (`stage`, `country`, `tags`, ...),
wird abgelehnt.

## Ausgearbeitetes Beispiel {#worked-example}

„Füge den Firmen ein Datumsfeld contract renewal hinzu, das auf der Firmenseite und in
der Firmenliste erscheint.“ Füge in `fields.toml` hinzu (lege sie an, wenn sie fehlt):

```toml
[[field]]
key = "contract_renewal"
label = "contract renewal"
type = "date"
applies_to = "company"
help = "when their current contract ends"
show_in = ["detail", "companies"]
```

Dann:

```bash
hermitcrm check
git add fields.toml && git commit -m "ai: adjust: contract renewal field on companies"
```

Das Feld erscheint beim nächsten Laden der Seite auf jeder Firmenseite und als Spalte
unter `/companies`. Werte trägst du auf der Firmenseite ein oder in großen Mengen mit
`hermitcrm set` (`hermitcrm help adjust-bulk`).

## Aufgabenarten, Ergebnisse, stille Tage {#task-types-outcomes-silent-days}

In `config.toml`:

```toml
task_types = [{name = "call", colour = "green"}, {name = "demo", colour = "blue"}, {name = "proposal", colour = "amber"}]
outcomes = ["replied", "meeting booked", "no reply"]
silent_days = 21
```

- Farben der Aufgabenarten: green, blue, amber, red, violet oder grey.
- Die Ergebnisse stehen in einer Reihenfolge: Das **erste** zählt für eine erkannte
  Antwort, das **letzte** für Stille nach dem Nachrichtenfenster.
- Ein Aufgabenart- oder Ergebnisname, den du hier umbenennst, wird an bereits
  protokollierten Aufgaben und Nachrichten nicht umbenannt. Einstellungen > Dein CRM
  benennt Aufgabenarten überall um; behalte bei Ergebnissen den alten Namen in der
  Liste oder frag den Nutzer, bevor du protokollierte Nachrichten in großen Mengen
  änderst.

## Prüfung {#check}

`hermitcrm check` liest `fields.toml` und diese `config.toml`-Schlüssel und nennt jedes
Problem, zum Beispiel:

```text
fields.toml: contract_renewal: type must be one of text, number, date, select (did you mean date?)
config.toml: task_types entry 2: colour 'bleu' is not one of green, blue, amber, red, violet, grey (did you mean blue?)
```

## Sicherheit {#safety}

- Ein Feld aus `fields.toml` zu entfernen blendet es aus; jeder Wert bleibt in den
  Datensatzdateien und kommt zurück, wenn das Feld wieder beschrieben wird.
- Den `key` eines Felds zu ändern verschiebt nicht die Werte, die unter dem alten
  Schlüssel gespeichert sind: Frag zuerst den Nutzer und verschieb sie mit
  `hermitcrm set` (erst der Probelauf).
- Bearbeite Datensatzdateien nie von Hand, um ein Feld zu füllen; nutze die Seite oder
  `hermitcrm set`.
- Commit: `ai: adjust: <what>`, ein Commit pro Änderung. Rückgängig:
  `hermitcrm undo <commit>`.

Siehe auch: [Mach es zu deinem](/help/adjust), [Einstellungen](/help/settings), [Datenformat](/help/data-format)
