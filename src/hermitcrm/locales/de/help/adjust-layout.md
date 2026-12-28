# Mach es zu deinem: Seitenlayout

Ein Rezept für deinen KI-Agenten: die Abschnitte der Firmen-, Kontakt- und Startseite in eine andere Reihenfolge bringen oder ausblenden, Felder ausblenden und die Spalten der Listen Firmen und Kontakte wählen, alles in einer Datei, `layout.toml`.

## Was du verlangen kannst {#what-you-can-ask-for}

- „Zeig auf Firmenseiten zuerst die Zeitleiste und blende den Abschnitt Zusammenführen aus.“
- „Blende das Feld Wert pro Monat überall aus.“
- „Stell auf Start ‚Wie es läuft‘ über die Heute-Liste.“
- „Zeig in der Liste Firmen nur Name, Stufe, Passung, Land und den nächsten Schritt.“
- „Füg mein Feld seniority als Spalte in die Kontaktliste ein.“

Was ein Layout nicht kann: eine Beschriftung umbenennen, eine neue Art von Abschnitt hinzufügen oder
das HTML ändern. Für ein neues Feld siehe `fields.toml` in [Datenformat](/help/data-format);
für alles andere sagt `hermitcrm help adjust`, welches Rezept passt.

## Die eine Datei, die du schreibst {#the-one-file-you-write}

`layout.toml` im Datenordner. Sonst nichts: keine Vorlagen, kein CSS, keine
Datensatzdateien. Die Datei ist optional, und jede Tabelle und jeder Schlüssel darin auch. Wenn
sie fehlt, ist jede Seite genau wie mitgeliefert. Die App liest sie beim
nächsten Seitenaufruf neu; nichts muss neu gestartet werden.

Wenn die Datei existiert, lies sie zuerst und ändere sie; behalte die Tabellen, nach denen
nicht gefragt wurde.

```toml
[company]                     # the company page
sections = ["timeline", "details", "contacts"]   # these first, in this order
hide_sections = ["merge"]     # never shown
hide_fields = ["value_eur_month", "requalify_on"]

[contact]                     # the contact page: the same three keys
hide_fields = ["phone"]

[home]                        # Home: sections and hide_sections only
sections = ["to-file"]

[companies]                   # the Companies list
columns = ["name", "stage", "fit_score", "country", "next_step"]

[contacts]                    # the Contacts list
columns = ["name", "company_name", "title", "email", "last_touch"]
```

Jeder Wert ist eine Liste von Namen in Anführungszeichen.

## Abschnitte {#sections}

`sections` stellt die Abschnitte, die du nennst, zuerst, in dieser Reihenfolge. **Abschnitte, die du
nicht nennst, werden nicht ausgeblendet**: sie folgen in ihrer Standardreihenfolge. Nur
`hide_sections` blendet einen Abschnitt aus. So erscheint ein Abschnitt, den ein späteres Hermit CRM hinzufügt,
immer.

Die Firmen- und Kontaktseiten haben drei Spalten, und jeder Abschnitt hat seine
Spalte: die Reihenfolge, die du angibst, gilt innerhalb jeder Spalte, sodass `sections =
["timeline"]` den Aktivitäts-Feed oben in die mittlere Spalte setzt und die linke und rechte Spalte lässt,
wie sie waren. Ein Abschnitt wechselt nie in eine andere
Spalte. Die Kopfkarte links (der Name, die Zeile darunter, die Stufe,
Ausschließen, Anrufen) bleibt immer oben und ist kein Abschnitt.

| Seite | Spalte | Namen der Abschnitte, in ihrer Standardreihenfolge |
|---|---|---|
| `[company]` | links | `details` (Über und Profil, mit dem Bearbeiten-Formular), `enrich` (die Knöpfe Anreichern und Von URL holen), `stage-history`, `merge` (in der zugeklappten Mehr-Gruppe unten) |
| | Mitte | `quick-add` (Notiz hinzufügen, Interaktion erfassen, Aufgabe hinzufügen), `tasks` (Anstehend), `timeline` (der Aktivitäts-Feed) |
| | rechts | `contacts`, `deal` (Stufe, Wert, Tage in der Stufe), `files` (der Kundenordner und die Dateien, die an Notizen hängen) |
| `[contact]` | links | `details` (die Felder, mit einem Bearbeiten-Knopf), `merge` (nur gezeigt, wenn die Firma zwei oder mehr Personen hat), `delete`. Zusammenführen und Löschen sitzen immer in der zugeklappten Mehr-Box unten; ihre Reihenfolge gilt darin. |
| | Mitte | `quick-add`, `tasks` (Anstehend: die dieser Person), `timeline` (ihre Aktivität) |
| | rechts | `company` (die Firmenkarte), `deal`, `people` (die anderen bei der Firma, und Neuer Kontakt), `files` |
| `[home]` | | `next` (Was jetzt zu tun ist: [die Heute-Liste](/help#today)), `to-file` (Ablegen und Entwürfe aus Routinen, nur solange etwas darin ist), `going` (Wie es läuft) |

Ein paar Abschnittsnamen in einer älteren Datei werden ignoriert, und nichts wird gemeldet: `drafts` (das
Kästchen Nachrichtenentwürfe ist weg; die Akquise hat es ersetzt), Starts `doing`, `owed` und `keep-in-touch` (Was zu tun ist, Offene Antworten und Kontakt halten sind jetzt eine Heute-Liste, `next`), und `next-step` der Firmenseite, das kein Abschnitt mehr ist (die offenen Aufgaben stehen in Anstehend, `tasks`).

Auf Start gilt das Layout, sobald der Ordner Firmen hat. Die Startkarten für den leeren
Ordner und der Block Erste Schritte bewegen sich nicht.

## Felder {#fields}

`hide_fields` blendet ein Feld auf der Seite dieses Datensatzes aus: die Kopfzeile, das
Bearbeiten-Formular und das Neu-Formular. Es verlässt auch die Liste: ausgeblendete Firmenfelder verlassen
die Liste Firmen und die Pipeline-Filter, ausgeblendete Kontaktfelder die
Liste Kontakte. Ein ausgeblendetes Land oder ein ausgeblendeter Monatswert verlässt die Pipeline-Karten,
und ein ausgeblendeter Wert oder Einzeiler das Meeting-Briefing im Kalender. Berichte,
`PIPELINE.md`, die CLI und Ask sehen weiterhin jedes Feld.

| Tabelle | Eingebaute Felder, die du ausblenden kannst |
|---|---|
| `[company]` | `website`, `linkedin`, `country`, `source`, `lost_reason`, `requalify_on`, `value_eur_month`, `product_oneliner`, `next_step`, `next_step_due`, `next_step_status`, `next_step_type`, `tags` |
| `[contact]` | `title`, `role`, `language` (Entwurfssprache), `email`, `phone`, `linkedin` |

`notes` ist kein Firmenfeld mehr (Firmen-Text sind Firmennotizen), daher wird ein Layout, das es noch ausblendet, gelesen und ignoriert.

Deine eigenen Felder aus `fields.toml` gehen auch: nutze ihren `key`, in der Tabelle für
das, worauf sie sich beziehen (`company` oder `contact`). Der Name und die Stufe einer
Firma sowie Vor- und Nachname eines Kontakts können nicht ausgeblendet werden.

**Ausblenden verliert nie Daten.** Der Wert bleibt in der Datei. Ein Formular lässt ein
ausgeblendetes Feld ganz weg, und beim Speichern eines Formulars bleibt jeder Wert erhalten, den es nicht
mitführte. Ein ausgeblendetes Feld mit einem Fehler (zum Beispiel der Grund, wenn die
Stufe auf verloren gesetzt wird) erscheint wieder, damit es ausgefüllt werden kann.

## Spalten {#columns}

`columns` wählt, welche Spalten eine Liste zeigt und in welcher Reihenfolge. Lass es weg
für die Standardspalten.

| Tabelle | Eingebaute Spaltenschlüssel, in ihrer Standardreihenfolge |
|---|---|
| `[companies]` | `name`, `country`, `stage`, `source`, `tags`, `last_touch`, `next_step`, `next_type` (nur wenn Aufgabenarten eingerichtet sind), `next_step_due` (fällig), `links` (Website und LinkedIn) |
| `[contacts]` | `name`, `company_name` (Firma), `title`, `email`, `phone`, `linkedin`, `last_touch`, `interaction_count` |

Jedes deiner eigenen Felder dieses Datensatztyps kann eine Spalte sein, nach seinem `key`. Wenn
`columns` gesetzt ist, gewinnt es für diese Liste über das `show_in` des Feldes: ein Feld, das du
nennst, erscheint auch ohne `companies` (oder `contacts`) in seinem `show_in`, und ein
Feld, das du weglässt, erscheint nicht. Ohne `columns` entscheidet `show_in`, wie
bisher. Jede gezeigte Spalte lässt sich filtern und sortieren, und ein Filter auf einer
Spalte, die nicht gezeigt wird, funktioniert in einem gespeicherten Link weiter.

## Beispiel: die Firmenseite {#example-the-company-page}

Der Nutzer fragt: „Zeig auf Firmenseiten zuerst die Zeitleiste und blende den Abschnitt Zusammenführen
aus. Blende das Feld Wert pro Monat überall aus.“

```toml
[company]
sections = ["timeline"]
hide_sections = ["merge"]
hide_fields = ["value_eur_month"]
```

Die mittlere Spalte der Firmenseite zeigt jetzt zuerst den Aktivitäts-Feed, dann das
Erfassungsformular und Anstehend; die linke und rechte Spalte behalten ihre Standardreihenfolge,
ohne Zusammenführen. Der Wert pro Monat ist aus dem Formular, den Pipeline-Karten und dem
Meeting-Briefing verschwunden, und er bleibt in jeder Firmendatei.

## Beispiel: die Listen {#example-the-lists}

Der Nutzer fragt: „Die Liste Firmen soll nur Name, Stufe, Passung, Land und
nächster Schritt zeigen. Füg in der Kontaktliste mein Feld seniority nach dem Titel ein.“

`fields.toml` hat ein Firmenfeld `fit_score` und ein Kontaktfeld
`seniority`, also:

```toml
[companies]
columns = ["name", "stage", "fit_score", "country", "next_step"]

[contacts]
columns = ["name", "company_name", "title", "seniority", "email", "last_touch"]
```

## Prüfen, dann committen {#check-then-commit}

1. Führe `hermitcrm check` aus. Es liest `layout.toml` mit `fields.toml` und nennt
   jedes Problem mit seiner Stelle und, bei einem Beinahe-Treffer, den Namen, den du gemeint hast:
   `layout.toml: [company] sections: unknown section timline (did you mean timeline?)`.
   Repariere, was es sagt, bis es OK ausgibt.
2. Öffne die Seite (oder bitte den Nutzer darum), um das Ergebnis zu sehen.
3. Committe nur diese Datei, einen Commit pro Änderung:
   `git add layout.toml && git commit -m "ai: adjust: layout timeline first on company pages"`.

Ein Fehler bricht nie eine Seite: ein Syntaxfehler bedeutet das Standardlayout, und ein
falscher Name wird übersprungen, während der Rest gilt. Repariere ihn trotzdem: `check` scheitert,
bis du es tust. Um zurückzugehen, nimm den Commit zurück oder lösche die Datei.

## Regeln {#rules}

- Schreib `layout.toml` und sonst nichts für eine Layout-Anfrage.
- Bearbeite nie die Vorlagen oder das Paket: ein Update würde es rückgängig machen.
- Schreib nie die Historie neu; mach rückgängig mit einem neuen Commit (`git revert`).

Verwandt: [Datenformat](/help/data-format), [Firmen](/help/companies), [Kontakte](/help/contacts), [KI-Agenten](/help/ai-agents)
