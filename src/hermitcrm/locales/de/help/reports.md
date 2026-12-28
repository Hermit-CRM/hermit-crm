# Berichte

`/reports`: Zahlen für einen Zeitraum, jede mit der Veränderung gegenüber dem vorigen Zeitraum gleicher Länge.

## Zeitraum {#period}

`7d`, `30d` (Standard), `90d`, `quarter`, `ytd` oder `custom` mit Von- und Bis-Datum. Die CLI druckt denselben Bericht: `hermitcrm report --days 30`, oder `--from D --to D`, `--md` für Markdown-Tabellen.

## Abschnitte {#sections}

- **Aktivität**: Interaktionen pro ISO-Woche, nach Kanal und Richtung; berührte
  Firmen; neue Firmen und Kontakte.
- **Funnel**: Eintritte pro Stufe aus `stage_history`, Konversion zwischen
  Interessent, im Gespräch, Bedarfsanalyse, Angebot und gewonnen (deine eigenen
  offenen Stufen, dann die erste gewonnene Stufe), Median-Tage pro Stufe und die
  aktuelle Pipeline mit ihrem Monatswert.
- **Ergebnisse**: gewonnen, verloren und ausgeschlossen im Zeitraum (nach dem
  Abschlussdatum aus dem Stufenverlauf, sonst `stage_changed`), Erfolgsquote
  (gewonnene Stufen durch gewonnene plus verlorene Stufen, nach Rolle), die
  häufigsten 10 Verlustgründe.
- **Nachrichten**: gesendet, und die Ergebnisse nach Sprache, nach Kanal und für
  die fünf am häufigsten wiederverwendeten Texte.
- **Quellen**: angelegte und gewonnene Firmen pro Quelle.
- **Hygiene**: überfällige nächste Schritte, Konten ohne Kontakt, Kontakte ohne
  E-Mail.
- **Sequenzen**: pro Sequenz, pro Schritt und pro Postfach (siehe unten), sobald
  eine Sequenz eine Aufnahme hat.

Tabellen mit CSS-Balken, keine Diagrammbibliothek. Firmen ohne `stage_history`
(angelegt, bevor es sie gab) können eine aus git bekommen mit
`hermitcrm backfill-history --apply`.

## Sequenzen {#sequences}

Der Abschnitt erscheint, sobald eine [Sequenz](/help/sequences) eine Aufnahme hat,
auf der Seite und in `hermitcrm report`. Auf der Seite verlinkt jede Zahl auf ihre
Zeilen.

- **Pro Sequenz**: die im Zeitraum freigegebenen Aufnahmen und alles, was ihnen
  seitdem widerfahren ist, auch nach Ende des Zeitraums: aufgenommen, geantwortet,
  positiv, unzustellbar, abgemeldet, ohne Antwort beendet. Geantwortet heißt, die
  Sequenz hat auf eine Antwort hin gestoppt, vom Kontakt oder von jemandem bei
  seiner Firma; positiv, dass die Antwort oder eine spätere das Ergebnis
  interessiert oder erfolgreich hat, oder du es als interessiert bestätigt hast.
- **Pro Schritt**: erledigt (ein übersprungener Schritt wird nicht gezählt),
  geantwortet, positiv. Eine Antwort wird dem letzten davor erledigten Schritt
  zugerechnet, sonst Schritt 1.
- **Pro Postfach**: jede im Zeitraum gesendete und an ihrer Firma protokollierte
  Akquise-Mail, in einer Sequenz oder nicht, nach dem Postfach, aus dem sie ging;
  wie viele davon unzustellbar waren; und der heutige Stand gegen das Tageslimit
  des Postfachs. Ohne Postfach-Liste gibt es eine Zeile; vor der Liste gesendete
  Post hat eine eigene Zeile.

Verwandt: [Pipeline](/help/pipeline), [Nachrichten](/help/messages), [Sequenzen](/help/sequences), [CLI](/help/cli)
