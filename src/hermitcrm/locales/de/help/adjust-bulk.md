# Mach es zu deinem: Massenänderungen

Rezept für einen KI-Agenten: viele Datensätze auf einmal mit `hermitcrm set` ändern, immer erst als Probelauf, dann ein Commit, der rückgängig gemacht werden kann.

Nutze dieses Rezept, wenn der Nutzer dieselbe Änderung an vielen Firmen, Kontakten oder Nachrichten will: eine Gruppe taggen, eine Liste bewerten, eine Charge in eine Stufe verschieben, alten Nachrichten ein Ergebnis geben. Der Nutzer muss keine Syntax kennen. Du schreibst den Befehl.

## Die Regeln {#the-rules}

1. **Nutze `hermitcrm set`. Bearbeite nie viele Dateien von Hand und schreib nie ein Skript.** Der Befehl prüft jeden Wert so wie die Formulare, schreibt die Dateien auf die Standardweise (Schlüssel, die Hermit nicht kennt, bleiben erhalten), prüft sie und macht einen Commit. Ein Skript oder eine Handänderung kann den halben Ordner geändert zurücklassen.
2. **Erst der Probelauf.** Ohne `--apply` wird nichts geschrieben. Er druckt, wie viele Datensätze passen, wie viele sich ändern würden und ein paar Zeilen vorher und nachher.
3. **Zeig dem Nutzer den Probelauf und warte auf ein Ja.** Zitiere die Zahl und die Beispielzeilen in deiner Antwort. Führ `--apply` erst aus, nachdem der Nutzer genau dieser Änderung zugestimmt hat. Ein Ja zu einem früheren, anderen Befehl ist kein Ja.
4. **Dann führ denselben Befehl erneut aus, mit `--apply`.** Er druckt den Commit, zum Beispiel `23 companies changed in one commit a1b2c3d. Undo: hermitcrm undo a1b2c3d`. Sag dem Nutzer diese Zeile.
5. **Mach dafür keinen weiteren Commit.** `hermitcrm set --apply` hat den Commit gemacht, mit dem Betreff `bulk: <summary>`. Übergib `--message "..."`, um die Zusammenfassung selbst zu formulieren (Hermit setzt `bulk: ` davor).
6. **Führ danach `hermitcrm check` aus** und sag dem Nutzer, wenn es etwas meldet.

## Was es ändern kann {#what-it-can-change}

```text
hermitcrm set <companies|contacts|interactions> [--where KEY=VALUE ...] [--all]
    [--set FIELD=VALUE ...] [--unset FIELD ...]
    [--add-tag TAG ...] [--remove-tag TAG ...] [--stage STAGE]
    [--apply] [--message TEXT]
```

| Bereich | Datensätze | Felder, die du setzen oder leeren kannst |
|---|---|---|
| `companies` | die Firmenliste | `website`, `linkedin`, `country`, `source`, `lost_reason`, `requalify_on`, `value_eur_month`, `product_oneliner`, `next_step`, `next_step_due`, `next_step_status`, `next_step_type`, `tags` und deine eigenen Felder |
| `contacts` | die Kontaktliste | `title`, `linkedin`, `email`, `phone`, `role`, `language` und deine eigenen Felder |
| `interactions` | die Zeilen der Seite Nachrichten (Nachrichten, die du gesendet hast) | `outcome`, `subject`, `framework`, `approach` und deine eigenen Felder |

- `--set FIELD=VALUE` setzt ein Feld. Ein leerer Wert (`--set next_step=`) leert es, und `--unset FIELD` ebenso. Werte werden so gelesen wie die Formulare sie lesen: Zahlen, Daten als `YYYY-MM-DD`, die Auswahlmöglichkeiten eines `select`-Feldes, Ländercodes wie `DE`.
- `--add-tag` und `--remove-tag` bearbeiten die Tags einer Firma (nur Firmen). Tags werden ohne Rücksicht auf Groß-/Kleinschreibung verglichen, und ein Tag, der schon da ist, wird nicht noch einmal hinzugefügt.
- `--stage` verschiebt Firmen so wie die Stufenknöpfe: Es geht in den Stufenverlauf ein und die Stufenregeln gelten. `--stage lost` braucht `--set lost_reason="..."` im selben Befehl. Eine Firma aus einer geparkten oder geschlossenen Stufe herauszubewegen löscht den Grund und das Datum zum erneuten Prüfen, und der Probelauf zeigt das. Eine Firma aus einer offenen Stufe in eine geschlossene, geparkte, gewonnene oder verlorene zu verschieben überspringt im selben Commit auch ihre offenen Akquise-Entwürfe (Grund `company-closed`); der Probelauf sagt, wie viele („Warning: acme: 2 open outreach drafts skipped“). Füg `--keep-drafts` hinzu, um sie zu lassen.
- Deine eigenen Felder (aus `fields.toml`) funktionieren wie eingebaute. Ein Feld, das es nicht gibt, wird mit einem Hinweis abgelehnt. Füg es zuerst zu `fields.toml` hinzu, siehe `hermitcrm help adjust-fields`.

## Die Datensätze auswählen: `--where` {#choosing-the-records-where}

`--where KEY=VALUE` bedeutet genau das, was VALUE in das Filterfeld dieser Listenseite zu tippen bedeutet. Wiederhol es; jedes `--where` muss gelten. Setz den Wert in Anführungszeichen, denn die Shell liest `>` und `<`.

| Wert | Passt auf |
|---|---|
| `foo` | der Text enthält foo (Groß-/Kleinschreibung egal) |
| `=foo` | der Text ist genau foo |
| `!foo` | der Text enthält foo nicht |
| `>5`, `<5` | größer oder kleiner: Zahlen bei Zahlenfeldern, Daten (`YYYY-MM-DD`) bei Datumsfeldern, alphabetische Ordnung bei Textfeldern |
| `-` | ist leer |
| `*` | ist nicht leer |

Bei einer Spalte mit festen Auswahlmöglichkeiten (stage, country, source, channel, status, ein `select`-Feld) gib die genaue Auswahl an. Gib mehrere an, um „eines davon“ zu meinen: `--where stage=prospect,engaged` oder `--where stage=prospect --where stage=engaged`. `-`, `*`, `!x` und `=x` funktionieren dort auch.

Die Schlüssel, je Bereich. Eine Spaltenüberschrift der Liste funktioniert auch als Schlüssel, mit einem Unterstrich für ein Leerzeichen (`last touch` ist `last_touch`, und die Überschrift `outcome` auf der Seite Nachrichten ist `status`):

| Bereich | Schlüssel |
|---|---|
| `companies` | `name`, `country`, `stage`, `source`, deine eigenen Felder, `tags`, `last_touch`, `next_step`, `next_type` (wenn du Aufgabentypen hast), `next_step_due` |
| `contacts` | `name`, `company_name`, `title`, `email`, `phone`, `linkedin`, `last_touch`, `interaction_count`, deine eigenen Kontaktfelder |
| `interactions` | `date`, `company_name`, `contact`, `channel`, `framework`, `country`, `stage`, `status` (das Ergebnis, ausdrücklich oder ermittelt), `uses`, deine eigenen Interaktionsfelder, `body` |

Wissenswertes:

- `tags=priority` passt auf eine Firma, deren Tags den Text „priority“ enthalten. `=priority` passt nur auf eine Firma, deren ganze Tag-Liste „priority“ ist. Nutz `!priority` für „kein solcher Tag“.
- `>` und `<` vergleichen Zahlen nur bei einem Zahlenfeld. Ein Feld, das Text wie `~45` enthält, vergleicht alphabetisch, was für Größen falsch ist. Wenn das Größenfeld des Nutzers Text ist, sag es und biete an, es zuerst zu einem Zahlenfeld zu machen (`hermitcrm help adjust-fields`).
- Die Seite Firmen versteckt geparkte Firmen (standardmäßig `temp-disqualified`; die Stufen sind die des Nutzers, siehe `hermitcrm stages`), außer du fragst danach. `hermitcrm set` versteckt sie nicht: `--where country=DE` findet sie auch. Füg `--where stage=!temp-disqualified` hinzu, um sie außen vor zu lassen.
- Ohne jedes `--where` wird der Befehl abgelehnt. Um jeden Datensatz zu ändern, sag es mit `--all` (es lässt sich nicht mit `--where` kombinieren).

## Beispiel 1: eine Gruppe taggen {#worked-example-1-tag-a-group}

Der Nutzer fragt: „Tagge jeden Interessenten in Deutschland mit mehr als 50 FTE als priority.“

```bash
hermitcrm set companies --where stage=prospect --where country=DE \
    --where 'fte_estimate=>50' --add-tag priority
```

Hier ist `fte_estimate` ein Zahlenfeld. Ausgabe (nichts wird geschrieben):

```text
Dry run: add tag priority on companies where stage=prospect, country=DE, fte_estimate=>50
25 companies match. 23 would change; 2 already look like this and are skipped.

  northwind-robotics: tags: robotics, demo → robotics, demo, priority
  ...
  and 18 more.

Nothing changed. Run again with --apply to change 23 companies in one commit.
```

Deine Antwort an den Nutzer: „25 deutsche Interessenten haben mehr als 50 FTE. 2 haben den Tag schon, also würden sich 23 ändern, zum Beispiel northwind-robotics. Soll ich es anwenden?“ Nach einem Ja:

```bash
hermitcrm set companies --where stage=prospect --where country=DE \
    --where 'fte_estimate=>50' --add-tag priority --apply
hermitcrm check
```

## Beispiel 2: eine Charge ausschließen {#worked-example-2-disqualify-a-batch}

Der Nutzer fragt: „Schließ jeden Interessenten aus, dem ich unter 3 Punkte gegeben habe. Grund: schwache Passung.“

```bash
hermitcrm set companies --where stage=prospect --where 'my_score=<3' \
    --stage disqualified --set lost_reason="Weak fit"
```

Der Probelauf zeigt `stage: prospect → disqualified` und `lost_reason: (empty) → Weak fit` für jeden Datensatz. Zeig ihn, warte auf das Ja, führ denselben Befehl mit `--apply` aus. Der Stufenverlauf jeder Firma verzeichnet den Wechsel, genau wie bei den Stufenknöpfen. Wenn der Nutzer seine Meinung ändert, macht der Rückgängig-Befehl in der Ausgabe die ganze Charge rückgängig.

## Beispiel 3: Ergebnisse für alte Nachrichten {#worked-example-3-outcomes-on-old-messages}

Der Nutzer fragt: „Jede LinkedIn-Nachricht, die ich vor dem 26. September gesendet habe und die niemand beantwortet hat, zählt als unsuccessful. Ich will nicht auf die 14 Tage warten.“

```bash
hermitcrm set interactions --where channel=linkedin --where status=unknown \
    --where 'date=<2026-09-26' --set outcome=unsuccessful
```

`interactions` sind hier die Zeilen der Seite Nachrichten, `status=unknown` ist also der Filter der Seite Nachrichten: kein ausdrückliches Ergebnis, keine Antwort und noch innerhalb des Nachrichtenfensters (Einstellungen, `message_window_days`). Das Ergebnis muss eines der eingerichteten Ergebnisse des Nutzers sein; alles andere wird mit der Liste der erlaubten abgelehnt. Die Nachrichtentexte werden nie angefasst.

Mehr Einzeiler:

```bash
hermitcrm set contacts --where 'title=CEO' --set role=decision-maker
hermitcrm set companies --where 'last_touch=-' --where stage=prospect --set next_step="Research" \
    --set next_step_due=2026-10-15
hermitcrm set companies --where tags=old-list --remove-tag old-list --add-tag archive
hermitcrm set companies --where stage=lost --where 'tags=!lost' --add-tag lost
```

## Was abgelehnt wird, und warum {#what-is-refused-and-why}

Alles Abgelehnte druckt, warum, und endet mit Exit 2, und nichts wird geschrieben.

| Du hast versucht | Warum nicht |
|---|---|
| kein `--where` und kein `--all` | es würde jeden Datensatz ändern |
| `--set body=...`, `notes`, `message` | Texte sind die Aufzeichnung dessen, was gesagt wurde, und werden in keinem Bereich neu geschrieben |
| `name`, `slug`, `first_name`, `last_name` | sie benennen den Datensatz oder seine Datei; ändere einen Datensatz in der Web-App |
| `date`, `channel`, `direction`, `contact` einer Interaktion | sie sind Teil des Dateinamens |
| `created`, `updated`, `stage_history`, `tasks`, `source` oder `message_id` einer Interaktion | Hermit führt diese selbst |
| `--set stage=...` | nutz `--stage`, damit der Wechsel in den Stufenverlauf eingeht |
| `--add-tag` bei Kontakten oder Interaktionen | nur Firmen haben Tags |
| ein Feld, das es nicht gibt | füg es zuerst zu `fields.toml` hinzu (`hermitcrm help adjust-fields`) |
| ein Wert, den das Formular ablehnen würde | eine schlechte Zahl, ein schlechtes Datum, eine schlechte Auswahl, ein schlechtes Land, ein schlechtes Ergebnis oder `--stage lost` ohne Grund |
| `--unset` bei einem Feld, das nicht leer sein kann | `source`, `next_step_status`: setz stattdessen einen Wert |

Der Befehl ist alles oder nichts. Wenn ein Datensatz die Änderung nicht annehmen kann, wird keiner geschrieben, und die Meldung nennt den Datensatz. Eine Änderung, die auch ein Feld verändern würde, nach dem niemand gefragt hat, wird ebenfalls abgelehnt, als Fehler in Hermit CRM, der zu melden ist.

## Wenn etwas schiefgeht {#if-something-goes-wrong}

- Exit 2: abgelehnt, bevor etwas geschrieben wurde. Lies die Meldung, korrigier den Befehl, führ den Probelauf erneut aus.
- Exit 1: Das Schreiben wurde versucht und **zurückgerollt**. Jede Datei ist genau wie vorher, und nichts wurde committet. Die Meldung sagt, warum (der Ordner hat sich seit dem Probelauf geändert, eine geschriebene Datei hat die Prüfung nicht bestanden, git konnte nicht committen). Führ den Probelauf erneut aus. Umgeh es nicht mit einem Skript.
- Um eine fertige Änderung rückgängig zu machen: `hermitcrm undo <sha>` mit dem sha aus der Ausgabe. Es macht einen neuen Commit, der die Charge umkehrt (`git revert --no-edit <sha>`); der Verlauf wird nie neu geschrieben. Siehe [Sicherungen und Rückgängig](/help/backups).

## Commit-Nachricht {#commit-message}

`hermitcrm set --apply` schreibt sie: `bulk: <summary>`, zum Beispiel `bulk: add tag priority on 23 companies (stage=prospect, country=DE)`. Der Commit enthält nur die geänderten Datensatzdateien und `PIPELINE.md`.

Siehe auch: [CLI](/help/cli), [Sicherungen und Rückgängig](/help/backups), [KI-Agenten](/help/ai-agents), [Firmen](/help/companies), [Nachrichten](/help/messages)
