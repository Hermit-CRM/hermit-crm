# Mach es zu deinem: Nachrichten

Ein Rezept für deinen KI-Agenten: die Akquise-Entwürfe in der Stimme des Nutzers neu schreiben, eine Sprache hinzufügen und das Playbook pflegen.

Lies zuerst `hermitcrm help adjust`; seine Regeln gelten auch hier. Nachrichten sind
immer Entwürfe: Nichts in Hermit sendet sie, und du auch nicht.

## Was der Nutzer fragen kann {#what-the-user-can-ask-for}

- Den Wortlaut der Akquise-Entwürfe (die Seite Akquise) in eigenen Worten
  („kürzer“, „weniger verkäuferisch“, „mit Best, Alex unterschreiben“).
- Eine andere Sprache für die Entwürfe.
- Eine Vorlage, die der eingebaute Wortlaut nicht abdeckt (eine Kontaktnotiz, eine
  Nachfrage, eine Antwort auf ein Nein): Sie gehört ins Playbook, `MESSAGING.md`, wo
  sie und du sie beim Entwerfen finden.

## Dateien, die du schreiben darfst {#files-you-may-write}

- `messages.toml`: der Entwurfswortlaut. Sie wird Schlüssel für Schlüssel über die
  Standardwerte gelegt, die mit Hermit kommen, schreib also nur die Schlüssel, die
  sich ändern.
- `MESSAGING.md`: das Playbook, die eigenen Notizen des Nutzers. Füge etwas hinzu und
  bearbeite den Teil, nach dem du gefragt wurdest; lösche nie, was der Nutzer
  geschrieben hat.

Lies beide, bevor du etwas schreibst. Der mitgelieferte Wortlaut ist
`default_messages.toml` im installierten Hermit-CRM-Paket: Lies ihn dort, wenn du den
aktuellen Text eines Schlüssels brauchst, ändere ihn nie.

## Wie die Entwürfe gebaut werden {#how-the-drafts-are-built}

Die Seite Nachrichten listet die Nachrichten, die du gesendet und entworfen hast, mit
ihren Ergebnissen; sie hat keinen eigenen Entwurfskasten. Akquise-Entwürfe werden auf
der Seite Akquise aus dem Playbook (`MESSAGING.md`) geschrieben, und ihr Wortlaut steht
in `messages.toml`, pro Sprache unter `[languages.<code>]` (zum Beispiel `greeting` und
`signoff`), mit den Antwort- und Nachfrage-Vorlagen unter
`[outreach.reply_to_interest.<lang>]` und `[outreach.follow_up.<lang>]`. Prüf die
Schlüsselnamen in `default_messages.toml`, bevor du einen änderst.

Platzhalter in `{braces}`: `{first}` `{company}` `{growth}` `{size}` `{hurdle}`
`{team}` `{observation}` `{fte}` `{ae}` `{site}` `{owner_first_name}`, dazu einer
pro eigenem Feld des Nutzers, nach seinem Schlüssel (`{segment}`). Text in `[square
brackets]` ist zum Ausfüllen durch den Nutzer vor dem Senden. Eine geschweifte
Klammer als Zeichen ist `{{` oder `}}`.

## Ausgearbeitetes Beispiel {#worked-example}

„Mach die Entwürfe kürzer und unterschreib sie mit Best, Alex.“ Schreib `messages.toml`:

```toml
[languages.en]
signoff = "Best,\n{owner_first_name}"
```

Dann:

```bash
hermitcrm check
git add messages.toml && git commit -m "ai: adjust: shorter English drafts"
```

„Schreib eine Vorlage für eine LinkedIn-Kontaktnotiz für Operations-Leads, auf Englisch
und Deutsch.“ Das ist nicht Teil des eingebauten Wortlauts, also füge sie in
`MESSAGING.md` unter einer eigenen Überschrift hinzu, einen Block pro Sprache, mit
`[square brackets]` für das, was der Nutzer ausfüllt, und committe
`ai: adjust: connection note in the playbook`.

## Eine neue Sprache {#a-new-language}

Füge eine vollständige Tabelle `[languages.<code>]` hinzu (jeder Schlüssel oben, mit
`name = "Swedish"`) dazu ihre Tabellen `growth`, `size` und `team`. Entwürfe nutzen sie
für einen Kontakt, dessen Sprache auf seiner Seite auf diesen Code gesetzt ist, oder
wenn sie über den Entwürfen gewählt wird; Länder werden nur auf Englisch, Deutsch,
Niederländisch und Französisch abgebildet.

## Prüfung {#check}

`hermitcrm check` liest `messages.toml` und schreibt damit einen Entwurf in jeder
Sprache, sodass ein Tippfehler auffällt, bevor eine Seite kaputtgeht:

```text
messages.toml: languages.en: {segmnt} is not a slot or a missing key (did you mean segment?)
messages.toml: line 7: Expected '=' after a key in a key/value pair
```

## Sicherheit {#safety}

- Nur Entwürfe. Sende nie etwas, protokolliere nie eine Nachricht als gesendet für den
  Nutzer.
- Bewahre die Stimme des Nutzers: Lies `MESSAGING.md` (was funktioniert hat), bevor du
  neu schreibst.
- Commit: `ai: adjust: <what>`. Rückgängig: `hermitcrm undo <commit>`; Löschen von
  `messages.toml` bringt den mitgelieferten Wortlaut zurück.

Siehe auch: [Mach es zu deinem](/help/adjust), [Nachrichten](/help/messages), [Kontakte](/help/contacts)
