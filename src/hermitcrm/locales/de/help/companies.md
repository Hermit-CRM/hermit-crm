# Firmen

`/companies` listet jede Firma; `/companies/<slug>` ist die Kontoseite mit ihren Feldern, Kontakten, Entwürfen, Zusammenführen und Zeitleiste.

## Die Tabelle {#the-table}

Spalten: Name, Land, Stufe, Quelle, jedes eigene Feld, das für diese Tabelle angefordert wurde, Tags, letzter Kontaktpunkt, nächster Schritt, fällig, dazu Website- und LinkedIn-Links. Das Suchfeld in der oberen Leiste durchsucht alles (siehe [Suche](/help/search)); ein Link auf `/companies?q=...` verengt diese Tabelle noch auf die Firmen, deren Name, Tags, Kontaktnamen oder Kontakt-E-Mails passen. Jede Spalte hat ein Filter-Bedienelement (die Syntax steht hinter dem `?` neben Filter) und Sortierpfeile. Geparkte Firmen (standardmäßig die vorübergehend ausgeschlossenen) sind verborgen, bis du auf „Vorübergehend ausgeschlossene anzeigen (N)“ klickst oder auf diese Stufe filterst; der Link trägt den Namen deiner geparkten Stufe. Eine Firma in einer Stufe, die Einstellungen nicht mehr aufführt, erscheint grau.

Neue Firmen kommen aus `/companies/new` (der Name ist Pflicht; Website, LinkedIn, Land, Quelle, Stufe, Wert, nächster Schritt und Tags sind optional; eine erste Notiz, wenn du eine schreibst, wird eine Firmennotiz), aus [Import](/help/import), oder aus den BCC- und Kalender-Importen auf der Seite Einstellungen.

## Das Beispielkonto {#the-sample-account}

Ein neuer Ordner kann eine ausgedachte Firma zum Ansehen laden: **Beispielkonto ansehen** auf der leeren Startseite oder unter Erste Schritte, oder `hermitcrm sample add`. Es ist Northwind Robotics, mit zwei Personen, einer Nachricht und ihrer Antwort, einem Meeting, einem Abschluss bei Angebot mit seinem Stufenverlauf, einem nächsten Schritt und Aufgaben. Seine `company.md` trägt `sample: true`, und eine Leiste oben auf jeder Seite sagt, dass es da ist. Die Schritte unter Erste Schritte zählen es nicht.

Es kommt mit zwei Dingen aus [Mach es zu deinem](/help/adjust), damit du siehst, was du bauen kannst, bevor du etwas verlangst: dem Dashboard **Monday review**, angepinnt in der Seitenleiste (`dashboards/monday-review.toml`), und der Routine **Nudge quiet threads** in `routines.toml`, pausiert, sodass sie nichts tut, bis du sie einschaltest. Keine der beiden ersetzt eine Datei oder eine Routine gleichen Namens, die du schon hast. `hermitcrm init --demo` schreibt dieselben zwei.

**Entfernen** in dieser Leiste (oder `hermitcrm sample remove`) listet auf, was geht, und löscht es in einem Commit, Dashboard und Routine eingeschlossen. Was du geändert hast, bleibt: ein Dashboard, das du bearbeitet hast, die Routine, sobald du sie bearbeitet oder eingeschaltet hast, und deine eigenen Routinen daneben. Nur Firmen mit `sample: true` lassen sich so entfernen; lösche diese Zeile von Hand, und die Firma gehört dir. Hermit CRM hat keinen anderen Weg, eine Firma zu löschen: du schließt sie stattdessen aus.

## Die Firmenseite {#the-company-page}

Die Seite hat drei Spalten: links, wer die Firma ist, in der Mitte, was passiert ist und was geplant ist, rechts ihre Personen und der Abschluss. Die Seitenspalten scrollen mit der Seite. Auf einem schmalen Bildschirm rutscht die rechte Spalte unter die linke, und auf einem Telefon folgen die drei aufeinander.

**Links: Details.**

- Die Kopfkarte: Name, Einzeiler, die Stufe mit Tagen in der Stufe, letzter Kontaktpunkt, und **Ausschließen** und **Vorübergehend ausschließen** (mit einem Grund und, bei vorübergehend, einem „bis“-Datum); **Erneut prüfen** holt eine ausgeschlossene Firma zurück zur Stufe prospect. Das Menü bietet jede Stufe, deren Rolle geschlossen oder geparkt ist, bei eigenen Stufen tragen die Knöpfe also deren Namen. Hat die Firma offene Akquise-Entwürfe, fügt das Menü „N offene Akquise-Entwürfe: überspringen“ hinzu, angehakt: lass es angehakt und sie werden beim Verschieben übersprungen (siehe [Akquise](/help/outreach)); hake es ab, um sie zu behalten. Erneut prüfen belebt nichts wieder.
- **Über** und **Profil**: die Felder, schreibgeschützt. Profil listet den Wert pro Monat und die eigenen Felder, die gefüllt sind, und sagt, wie viele leer sind. **Bearbeiten** öffnet jedes Feld in einem Formular. Es gibt kein Notizfeld: Firmen-Text sind datierte Firmennotizen im Aktivitäts-Feed. Die Stufe auf lost zu setzen braucht einen Grund; das Verlassen von lost, disqualified oder temp-disqualified löscht ihn.
- **Anreichern** (wenn eine KI-CLI verfügbar ist) und **Von URL holen**.
- **Stufenverlauf**, zugeklappt, und **Mehr**: eine andere Firma in diese zusammenführen, dann Slug, erstellt, aktualisiert und Stufe geändert.

Jede Gruppe klappt mit einem Klick auf ihre Überschrift auf oder zu, und der Browser merkt sich für jede Firma, welche du zugeklappt hast.

**Mitte: Aktivität.**

- **Notiz hinzufügen**, **Interaktion erfassen** und **Aufgabe hinzufügen**. Das Erfassen-Formular bleibt geschlossen, bis du es aufrufst; es kommt auf diese Seite zurück.
- **Anstehend**: die offenen Aufgaben der Firma und ihrer Personen, fälligste zuerst, mit einer Antwort, die du schuldest, ganz oben (aus den Interaktionen berechnet, nie gespeichert; sie verschwindet, wenn du deine Antwort erfasst). **Bearbeiten**, **Erledigt** und **Löschen** bei jeder, der Google-Kalender-Link bei der ersten mit Datum, und **Aufgabe hinzufügen** mit einer „für“-Liste: die Firma oder eine ihrer Personen.
- **Aktivität**: jede Interaktion über alle Kontakte und jede Aufgabe, die du abgehakt hast, neueste zuerst, unter einer Überschrift pro Monat. Ein Chip pro Art (Notizen, E-Mails, Anrufe, Meetings, LinkedIn, WhatsApp, Aufgaben) ist ein Filter: er zeigt nur diese Art, und die Adresse behält ihn (`?show=note`), sodass ein Link oder ein Neuladen dasselbe zeigt. **Alle** zeigt wieder alles.

**Rechts: Personen und der Abschluss.**

- **Kontakte**, eine Karte pro Person: Titel, Rolle, E-Mail, Telefon (ein [Anruf-Link](/help/contacts#call) pro Nummer), LinkedIn, wie viele Notizen, ein Link **erfassen** und ein Link **Akquise**, der [Akquise](/help/outreach) öffnet, mit dieser Person bereit zum Entwerfen. **Neuer Kontakt** öffnet ein kurzes Formular (Vor- und Nachname, Titel, E-Mail, Telefon, LinkedIn); **Alle Felder** öffnet das vollständige.
- **Abschluss**: bei Hermit ist die Firma der Abschluss. Die Stufe (hierher verschieben), Tage in der Stufe, der Wert pro Monat und der Grund, wenn sie geschlossen ist.
- **Dateien**: der Kundenordner und die Dateien, die an Notizen hängen.

Änderungen außerhalb der App (von Hand oder von einem Agenten) erscheinen beim nächsten Seitenaufruf: der Ordner der Firma wird bei jeder Anfrage neu gelesen.

## Kundenordner {#client-folders}

Bewahre die Arbeitsdateien jedes Kunden (Präsentationen, Tabellen, Markdown-Notizen) in einem normalen Ordner auf deinem Rechner auf und bearbeite sie in ihren eigenen Apps. Hermit verlinkt den Ordner von der Firmenseite; es lädt sie nie hoch, kopiert oder committet sie.

- **Setz den Wurzelordner einmal** in [Einstellungen](/help/settings#client-folders) > Dein CRM > Kundenordner, zum Beispiel `~/Clients` (oder `client_files_root` in `config.toml`). Er muss außerhalb des Datenordners liegen. Leer schaltet es aus.
- **Der Ordner jeder Firma** ist `<root>/<company name>`, für dich ausgerechnet: `~/Clients/Example Labs BV`. Ein Ordner, der nach dem Slug benannt ist (`example-labs`) oder andere Groß- und Kleinschreibung hat, wird auch gefunden.
- Der Abschnitt **Dateien** zeigt den Pfad mit einem Knopf **Kopieren**, **Im Finder zeigen**, und die Dateien im Ordner, neueste zuerst (drei Ebenen tief, die neuesten 300). Klick auf einen Namen, um ihn in seiner eigenen App zu öffnen, wie ein Doppelklick im Finder. Ein Unterordner, eine App oder ein Skript wird stattdessen im Finder gezeigt, nie ausgeführt.
- Noch kein Ordner: **Ordner anlegen** legt ihn an. Nichts wird angelegt, bis du klickst. Um sie für alle deine Kunden auf einmal anzulegen (Firmen in einer gewonnenen Stufe), führe `hermitcrm folders --create` aus; ohne `--create` listet es nur, was fehlt. `--stage offer` oder `--all` deckt andere Firmen ab.
- **Eine Firma umbenennen** benennt ihren Ordner nicht um. Benenne den Ordner auch im Finder um, sonst zeigt die Seite ihn als fehlend.
- Öffnen funktioniert auf dem Rechner, auf dem Hermit läuft. Vom Telefon sind die Namen stattdessen Download-Links.
- Eine über MCP verbundene KI-App kann nach dem Ordner und seinen Dateien fragen (`company_folder`) und sie von dort lesen.

## Aufgaben {#tasks}

Eine Firma hat so viele **Aufgaben**, wie du willst, jede mit optionalem Fälligkeitsdatum. Sie liegen bei der Firma oder bei einem ihrer Kontakte, wenn du die Sache einer Person schuldest. Die Aufgaben eines Kontakts erscheinen auf seiner Seite und in **Anstehend** der Firma mit seinem Namen.

Die Firmen- und Kontaktseiten zeigen keinen separaten nächsten Schritt: offene Aufgaben stehen in **Anstehend**, fälligste zuerst, und eine abgehakte Aufgabe wandert in den Aktivitäts-Feed. Die erste offene Aufgabe der Firma (undatierte kommen nach datierten) ist das, was die Firmenliste, die Board-Karte, PIPELINE.md, Meeting-Briefings und das Wiedervorlage-Radar ihren **nächsten Schritt** nennen. Um zu ändern, was als Nächstes kommt, ändere ein Fälligkeitsdatum oder hake die Aufgabe ab. Eine Aufgabe hinzufügen ersetzt nie eine andere.

Dateien, die vor dieser Regel geschrieben wurden, behalten ihr Feld `next_step`; es wird als eine weitere Aufgabe auf der Liste gelesen, und **Erledigt** und **Löschen** wirken darauf wie auf jede andere.

Eine Aufgabe abzuhaken hält den Tag fest (`done_on`), das Datum, das sie im Aktivitäts-Feed hat, und filterbar auf der Seite [Aufgaben](/help/tasks).

Einen Kontakt zu löschen nimmt seine Aufgaben mit, und sagt vorher, wie viele offen sind. Zwei Datensätze zusammenzuführen behält beide Listen: eine Aufgabe ist Arbeit, die du noch schuldest, also gibt es keine Seite zu wählen.

## Stufen {#stages}

Die Stufen sind eine Einstellung: du benennst sie, ordnest sie und gibst jeder eine Rolle (Einstellungen > Abschlussstufen, oder `hermitcrm help adjust-stages`). Das sind die Standardwerte. `prospect`, `engaged`, `discovery`, `offer` sind offen; `won`, `lost` und `disqualified` sind geschlossen; `temp-disqualified` ist geparkt: nicht auf dem Board und in der Tabelle, am `requalify_on` von selbst zurück zu prospect. Jede Stufenänderung hängt an `stage_history` an und setzt `stage_changed` auf heute. Die erste auf einem Interessenten erfasste Interaktion verschiebt ihn nach engaged (die erste offene Stufe rückt auf die nächste, wenn diese auch offen ist). Vor Format 4 hieß die Stufe engaged `reached-out`; Migration 4 hat sie umbenannt, und `reached-out` wird weiter als Eingabe akzeptiert (Importe, CLI).

## Land und Sprache {#country-and-language}

`country` ist ein ISO-3166-1-Alpha-2-Code (`UK` und `USA` werden akzeptiert und als `GB` und `US` gespeichert). Er wählt auch die Entwurfssprache: Deutsch für DE, AT, CH und LI, Niederländisch für NL, Französisch für FR, LU und MC, sonst Englisch.

Für **BE** entscheidet der Datensatz zwischen Niederländisch und Französisch. Belege, stärkste zuerst: frühere Mails und Nachrichten (ihre Antworten wiegen am meisten, dann deine), eine `/nl/`- oder `/fr/`-Website (oder Subdomain `nl.`/`fr.`), eine Postleitzahl außerhalb Brüssels (Flandern: Niederländisch; Wallonien: Französisch; Brüssel 1000–1299 zählt für keine von beiden), dann die Sprache von Kontakttiteln, Notizen, Firmennotizen und der Produktzeile. Eine Seite braucht mindestens doppelt so viel Gewicht wie die andere; sonst sind die Entwürfe Englisch. Um eine Sprache zu erzwingen, füge eine `/nl/`- oder `/fr/`-Website hinzu oder eine Notiz mit der Adresse.

Verwandt: [Pipeline](/help/pipeline), [Kontakte](/help/contacts), [Interaktionen](/help/interactions), [Zusammenführen](/help/merge), [Anreichern](/help/enrich), [Datenformat](/help/data-format)
