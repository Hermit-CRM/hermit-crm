# Import und Export

`/import` (und `hermitcrm import FILE`): Firmen oder Kontakte aus einer Tabelle, mit Vorschau, bevor etwas geschrieben wird. Der Export, unten, holt alles wieder heraus.

## Eingabe {#input}

Füge eine tabulatorgetrennte Tabelle ein (aus einer Tabellenkalkulation kopiert) oder
lade eine `.tsv`-, `.csv`- oder `.xlsx`-Datei hoch (erstes Arbeitsblatt; Daten bleiben
als Seriennummern). Die erste Zeile ist der Kopf. Eine Datei darf bis zu 15 MB groß
sein, eine `.xlsx` bis zu 20 MB entpackt; eine größere wird mit einer Meldung
abgelehnt, importiere sie also in Teilen oder speichere das Blatt als CSV.

## Modi {#modes}

- **companies**: braucht eine Spalte `name`. Andere erkannte Spalten füllen die
  Firmenfelder; Kontaktspalten mit Präfix `founder_` oder `contact_` (Name,
  Titel, E-Mail, LinkedIn) legen einen Kontakt an.
- **contacts**: braucht eine Spalte mit einem Personennamen; die Firma kommt aus
  einer Firmenspalte oder aus einer Nicht-Freemail-E-Mail-Domain. Firmen werden über
  Slug oder Website-Domain abgeglichen, Kontakte über die E-Mail, sonst über den Namen.

Der Modus wird aus dem Kopf erkannt (contacts, wenn es eine Personen- oder
E-Mail-Spalte plus eine Firmenspalte und keine reine Firmenspalte gibt) und lässt
sich erzwingen. Aliase der Spaltenköpfe aus Exporten von HubSpot, Apollo, LinkedIn, Pipedrive und
Attio werden erkannt; die vollständige Liste steht auf der Seite. Unbekannte Spalten
bleiben als `column: value`-Zeilen in einer Firmennotiz, unter einer Zeile
`Imported fields (<date>):`. Für eine Firmenzeile werden der Notiztext und dieser
Block zu einer Firmennotiz, und ein erneuter Import fügt nur Zeilen hinzu, die noch
keine Firmennotiz oder alter Notiztext hat.

## Vorschau und Anwenden {#preview-and-apply}

Die Vorschau listet jede Zeile mit ihrer geplanten Aktion (**create**, **update**
nur leerer Felder, **keep**, **skip**) und Warnungen wie ein nicht zugeordnetes Land
oder eine nicht numerische Bewertung. Jede Spalte lässt sich auf ein Feld, auf `notes`
oder auf `ignore` umhängen. Anwenden schreibt alles in einem Commit:
`import: <n> companies created, <m> updated, <k> contacts created`.

In der CLI: `hermitcrm import FILE [--mode companies|contacts] [--map "Header=field" ...]`
gibt den Plan aus; `--apply` schreibt ihn.

## Export {#export}

Einstellungen > Daten > Alles exportieren (oder `hermitcrm export`) gibt dir eine ZIP-Datei
mit fünf CSV-Dateien: `companies.csv`, `contacts.csv`, `interactions.csv`,
`tasks.csv` und `stage_history.csv`. Exportieren liest nur: In deinem Ordner ändert
sich nichts und nichts wird committet.

- **Spaltennamen.** `generic` nutzt Hermit CRMs eigene Namen; `hubspot` und
  `pipedrive` benennen die Firmen- und Kontaktspalten so um, wie diese CRMs sie
  nennen. Deine eigenen Felder und jeder Schlüssel, den die App nicht kennt, kommen
  nach den bekannten Spalten, damit nichts wegfällt.
- **Für Excel** (`--excel`) beginnt jede Datei mit einem UTF-8-Byte-Order-Mark, damit
  Excel Akzente richtig zeigt.
- **Formeln.** Eine Zelle, die mit `=`, `+`, `-` oder `@` beginnt, bekommt einen
  Apostroph davor, damit eine Tabellenkalkulation sie nicht ausführt. Importierst du
  die Datei zurück, wird der Apostroph wieder entfernt.
- **JSON.** `hermitcrm export --format json` schreibt eine Datei mit jeder Firma und
  ihren Kontakten, Interaktionen, Aufgaben und ihrem Stufenverlauf.

Die CLI schreibt `hermitcrm-export-DATE.zip` in den aktuellen Ordner, oder wohin
`--output` sagt (`-` für stdout). Sie lehnt einen Pfad innerhalb des Datenordners ab,
wo der Export in git landen würde.

Jede Spalte des Exports ist eine, die der Import erkennt: Importiere zuerst
`companies.csv`, dann `contacts.csv`.

Siehe auch: [Firmen](/help/companies), [Kontakte](/help/contacts), [CLI](/help/cli)
