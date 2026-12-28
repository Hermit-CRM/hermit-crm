# Schnellerfassung

Tippe in einem Satz, was passiert ist; Hermit zeigt, was es ablegen würde (die Interaktion, die Aufgaben, einen Stufenwechsel) und speichert es, wenn du bestätigst.

Siehe auch: [Interaktionen](/help/interactions), [Aufgaben](/help/tasks), [Suche und die Tastatur](/help/search), [Ask the Hermit](/help/ask)

## So nutzt du sie {#how-to-use-it}

1. Öffne die **Schnellerfassung** (`/quick-capture`), oder tippe den Satz in das
   Suchfeld (⌘ K oder `/`) und wähle **Erfassung: ...**. Das öffnet das Feld mit
   deinem Text darin; nichts läuft, bis du auf **Einlesen** drückst.
2. Schreib, was passiert ist, zum Beispiel: *Mit Jane bei Acme telefoniert: Sie will bis
   Freitag ein Angebot und nächste Woche eine Demo.*
3. Hermit liest es im Hintergrund (das Abzeichen oben zeigt, dass es arbeitet;
   du kannst die Seite verlassen). Ein kurzer Aufruf geht an das KI-Werkzeug, das
   du unter [Einstellungen](/help/settings) eingerichtet hast, in seinem leichten
   Modell und ohne Werkzeuge. Es bekommt deinen Text und die Liste deiner Firmen
   und Kontakte, nichts sonst.
4. Die **Vorschau** zeigt, was es gefunden hat: die Firma und die Person, den Kanal,
   die Richtung, das Datum, den Betreff und das Ergebnis der Interaktion, jede Aufgabe
   mit ihrem Fälligkeitsdatum und einen Stufenwechsel, wenn der Text sagt, dass der
   Abschluss weiter ist. Jeder Teil hat ein Kontrollkästchen und jeder Wert lässt sich
   ändern.
5. **Ablegen** speichert alles Angehakte als **eine Änderung** (einen Commit), die
   [Rückgängig](/help/backups) mit einem Klick zurücknimmt.

Nichts wird geschrieben, bevor du auf **Ablegen** drückst. Dieselbe Vorschau zweimal
abzulegen speichert sie einmal.

## Was genau erhalten bleibt {#what-it-keeps-exactly}

Der Text der Interaktion ist **das, was du getippt hast**, Byte für Byte (nur
Zeilenenden werden dieselben gemacht, wie jedes andere Formular sie macht). Die
Lesart der KI füllt die Felder drumherum (Betreff, Kanal, Datum); sie schreibt deine
Worte nie um.

## Namen {#names}

- Eine Firma oder Person, die schon in deinem CRM ist, wird für dich gewählt. Die
  falsche? Wähle eine andere aus der Liste darunter (*nicht diese*). Wählst du eine
  andere Firma, folgt die Liste der Personen ihr beim Ablegen: Hermit fragt noch
  einmal, wenn die Person nicht bei dieser Firma ist.
- Ein Name, der nicht in deinem CRM ist, wird als **neue Firma anlegen** oder
  **neuen Kontakt anlegen** angeboten. Angelegt wird er nur, wenn du das ausgewählt
  lässt und ablegst; nie von selbst.

## Daten {#dates}

Die KI übernimmt Daten so, wie du sie geschrieben hast („Freitag“, „nächste Woche“,
„3. Oktober“), und Hermit rechnet das tatsächliche Datum selbst aus, von heute an,
damit derselbe Satz dieselben Daten ergibt. Die Vorschau zeigt beides: das Datum, das
es errechnet hat, und das, was du geschrieben hast.

- Für eine Aufgabe: „Freitag“ ist der nächste Freitag (nie heute), „diesen Freitag“
  der Freitag dieser Woche, „nächsten Freitag“ der Freitag der nächsten Woche,
  „nächste Woche“ ihr Montag, „Ende der Woche“ dieser Freitag, „in 3 Tagen“,
  „nächsten Monat“ (der 1.), „3. Oktober“ (nächstes Jahr, sobald dieses Datum
  vorbei ist).
- Für den Zeitpunkt, an dem es passiert ist: „gestern“, „am Montag“ (der letzte
  Montag), „vor 2 Tagen“, „letzte Woche“. Kein Datum im Text heißt jetzt.

Ein Datum, das Hermit nicht lesen kann, bleibt leer, und die Vorschau sagt es.

## Kein KI-Werkzeug {#no-ai-tool}

Die Schnellerfassung braucht ein KI-Werkzeug (Claude Code, Codex, Gemini oder ein
anderes, unter [Einstellungen](/help/settings)). Ohne eines sagt die Seite das und
verweist auf die normalen Formulare: eine Interaktion protokollieren oder auf der
Firmenseite eine Aufgabe hinzufügen.
