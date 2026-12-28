# Nachrichten

`/messages`: jede Nachricht, die du gesendet hast, neueste zuerst, mit dem, was daraus wurde.

## Eigene Felder in einem Entwurf {#fields-of-your-own-in-a-draft}

Jedes [Feld, das du definiert](/help/settings) hast, ist ein Platz, den die Vorlagen
über seinen Schlüssel nutzen können: ein Feld `segment` ist `{segment}`. Ein Feld, das noch keinen Wert hat,
erscheint als sein Name in eckigen Klammern, wie die anderen
Dinge, die nur du ausfüllen kannst, damit ein Entwurf nie stillschweigend leer
bleibt. Ein Feld lässt sich mit `messaging = false` in `fields.toml` ganz aus den
Vorlagen heraushalten, und ein Feld, dessen Schlüssel schon ein Platzname ist
(`company`, `site`, `first`, ...), wird ignoriert, statt ihn zu überdecken.

Zwei Felder können auch die Rollen spielen, die die mitgelieferten Texte kennen:
eine Mitarbeiterzahl, für die Sätze über die Teamgröße, und eine Zahl der
Vertriebsleute. Wähle sie unter Einstellungen -> Entwürfe. Sind keine gesetzt,
nutzen diese Sätze ihre „unbekannt“-Formulierung, die du selbst schreibst;
nichts wird erfunden.

## Was als Nachricht zählt {#what-counts-as-a-message}

Eine ausgehende Interaktion mit einem Text, auf jedem Kanal außer `meeting`. Anrufe
mit Notizen zählen auch; eine protokollierte Interaktion ohne Text nicht.

## Die Tabelle {#the-table}

Gesendet, Firma, Kontakt, Kanal, Land, Stufe, Ergebnis, wie oft genau dieser Text
verwendet wurde (Leerzeichen und Groß-/Kleinschreibung ignoriert), und die
Nachricht selbst, eingeklappt. Jede Spalte hat ein Filterfeld und Sortierpfeile;
das Suchfeld findet Nachrichtentext, Firma und Kontakt. Die Summenzeile oben zählt
jeden Status.

## Ergebnis {#outcome}

Der Status einer Nachricht ist ihr Ergebnis, wenn eines von Hand gesetzt wurde;
sonst wird es abgeleitet: eine spätere eingehende Interaktion vom selben Kontakt
(oder eine auf Firmenebene) macht daraus das erste eingestellte Ergebnis
(Standard `successful`); keine Antwort innerhalb von `message_window_days`
(Standard 14) macht daraus das letzte (Standard `unsuccessful`); davor ist es
`unknown`. Abgeleitete Werte sind mit „(automatisch)“ markiert. Die Tasten in der
letzten Spalte setzen oder leeren das Ergebnis von Hand (Commit
`interaction: <company> <id> outcome <value>`; dasselbe Feld, das das
Interaktionsformular bearbeitet, damit beide Stellen immer übereinstimmen), und
„bearbeiten“ öffnet die Interaktion.

Die Ergebnisliste und das Zeitfenster werden auf der Einstellungsseite gesetzt.
Die Seite Berichte schlüsselt Nachrichtenergebnisse nach Sprache, Kanal und den am
häufigsten wiederverwendeten Texten auf.

Verwandt: [Interaktionen](/help/interactions), [Berichte](/help/reports), [Einstellungen](/help/settings)
