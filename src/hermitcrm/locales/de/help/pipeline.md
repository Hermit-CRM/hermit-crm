# Pipeline

Das Board unter `/pipeline`: eine Spalte pro offener Stufe, Karten, die du in eine andere Spalte ziehen oder mit einem Auswahlfeld verschieben kannst, geschlossene Firmen in Listen darunter. Die Stufen kannst du selbst benennen und ordnen (Einstellungen > Abschlussstufen); diese Seite beschreibt die Standardwerte.

## Spalten und Karten {#columns-and-cards}

Die offenen Stufen sind Spalten. Standardmäßig sind es vier: **prospect**, **engaged**, **discovery**, **offer**. Eine Spalte ohne Firmen wird schmal gezeichnet, damit sie auf einen Bildschirm passen. Eine Karte zeigt den Firmennamen (ein Link), Tage in der aktuellen Stufe, das Land, den letzten Kontaktpunkt (`email out 2026-09-14 (jane-doe)`), den nächsten Schritt mit seinem Fälligkeitsdatum (rot, wenn überfällig, durchgestrichen, wenn erledigt) und den Monatswert, wenn gesetzt. Das Stufen-Auswahlfeld auf einer Karte speichert bei Änderung; wählst du **lost**, schickt es dich zuerst auf die Firmenseite, um einen Grund zu nennen.

Um eine Karte mit der Maus zu bewegen, zieh sie auf eine andere Spalte: die Spalte leuchtet auf, und loslassen tut genau das, was die Wahl dieser Stufe im Auswahlfeld der Karte tut. Das Board zeichnet sich an Ort und Stelle neu, ohne die Seite neu zu laden. Eine Verschiebung, die die Stufenregeln nicht zulassen, bringt dich auf die Firmenseite mit dem Grund und einem Knopf **Trotzdem verschieben**, wie es das Auswahlfeld auch tut. Verlorene und geparkte Stufen sind keine Spalten, diese Verschiebungen machst du also mit dem Auswahlfeld. Mit der Tastatur: Tab zum Auswahlfeld und die Stufe wählen.

Karten sind nach Fälligkeit des nächsten Schritts geordnet (früheste zuerst, ohne Datum zuletzt), dann nach letztem Kontaktpunkt (neuester zuerst).

## Wiedervorlage-Radar {#follow-up-radar}

Die Liste **Nachfassen** über der Filterleiste ist kein Teil des Boards. Es sind die Firmen, bei denen ein Gespräch wartet, in zwei Gruppen:

- **Du schuldest eine Antwort**: die letzte Nachricht in der Historie der Firma ist eine, die sie geschickt haben, und sie ist mindestens `followup_reply_days` alt (Standard 1).
- **Warten auf sie**: die letzte ist eine Nachricht, die du geschickt hast, nichts wurde geplant, und sie ist mindestens `followup_nudge_days` alt (Standard 5).

Antworten, die du schuldest, kommen zuerst, dann deine unbeantworteten Nachrichten; innerhalb jeder Gruppe steht das Älteste oben. Beide Schwellen stehen in `config.toml` in deinem Datenordner.

Jede Zeile zeigt den Beleg: Kanal, Richtung und Datum dieser Interaktion (ein Link darauf), und die ersten Worte der Nachricht in Anführungszeichen. Was du geschrieben hast, beginnt mit **du:**, damit deine eigenen Worte nicht wie ihre klingen. Ein eingefügter Mail-Kopf („Name“, „10:12 AM (1 minute ago)“, „to Sam“) wird beim Auswählen der Worte übersprungen.

Was zählt und was nicht:

- Eine **Notiz** ist ein Merkzettel und zählt nie als Kontakt, eine hinzuzufügen löscht also keine Zeile.
- Ein **Meeting** ist keine Nachricht, die du geschickt hast, es erzeugt also nie eine Zeile „Warten auf sie“.
- Eine Aufgabe für später schaltet „Warten auf sie“ für diese Firma stumm, bis sie fällig ist. Es schaltet **nicht** „Du schuldest eine Antwort“ stumm: eine Antwort, die du schuldest, ist geschuldet.
- Geschlossene und geparkte Firmen stehen nicht auf der Liste.

Ist eine Zeile falsch, weil die Nachricht in der falschen Richtung erfasst wurde, drück **Ich habe das gesendet** (oder **Sie haben das gesendet**) an der Zeile. Es dreht die Richtung dieser einen Interaktion um und nichts sonst; der Text bleibt genau wie er war, und **Rückgängig** in der Historie holt es zurück. Eine Karte auf dem Board, deren Firma auf dem Radar steht, trägt ein kleines Abzeichen (**Antwort offen 4d**, **keine Antwort 25d**), das zurück zur Liste springt. Die Reihenfolge des Boards bleibt unverändert.

## Geschlossen und geparkt {#closed-and-parked}

Unter dem Board ist jede andere Stufe eine zugeklappte Liste: standardmäßig **won**, **lost**, **disqualified** und **temp-disqualified**, mit dem Grund und, bei geparkten Firmen, dem Datum, an dem sie zur ersten offenen Stufe zurückkehren (`requalify_on`). Diese Rückkehr geschieht von selbst: bei jedem Seitenaufruf geht eine geparkte Firma, deren Datum gekommen ist, in einem Commit zurück zu prospect.

## Filterleiste {#filter-bar}

Die Leiste über dem Board hat ein Bedienelement pro Spalte: die Liste **Spalten** wählt, welche Stufen erscheinen; die anderen Bedienelemente filtern die Karten. Textfelder verstehen eine kleine Syntax: `text` enthält, `!text` enthält nicht, `=text` ist gleich, `>x` und `<x` größer oder kleiner (Zahlen, `YYYY-MM-DD`-Daten, sonst Textreihenfolge), `-` leer, `*` nicht leer. Filter werden mit AND verknüpft und bleiben in der URL, eine Ansicht lässt sich also als Lesezeichen speichern. Das `?` neben dem Knopf Filter zeigt diese Syntax.

## Leeres Board {#empty-board}

Ohne Firmen bietet das Board drei Anfänge: eine Tabelle importieren, eine Firma von Hand hinzufügen oder BCC-Erfassung einrichten.

## Dieselben Daten als Text {#the-same-data-as-text}

`PIPELINE.md` im Datenordner ist das Board als eine Markdown-Seite, bei jedem Schreiben neu erzeugt: Stufen mit Anzahlen und Monatswert, überfällige nächste Schritte, Firmen ohne Kontakt, geparkte Firmen, geschlossene Firmen der letzten 90 Tage.

Verwandt: [Firmen](/help/companies), [Kalender](/help/calendar), [Datenformat](/help/data-format)
