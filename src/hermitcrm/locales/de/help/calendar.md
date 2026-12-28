# Kalender

`/calendar`: Termine dieser Woche, deine Aufgaben an ihrem Fälligkeitsdatum und Firmen, die ohne Kontakt werden. Die Liste aller Aufgaben, mit Filtern, steht auf der Seite [Aufgaben](/help/tasks).

## Bereiche, von oben nach unten {#sections-top-to-bottom}

1. Eine Zeile mit der Zahl der Aufgaben, die heute oder früher fällig sind, mit
   einem Link zu ihnen auf der Aufgabenseite.
2. **Termine diese Woche**: Ereignisse der nächsten 7 Tage aus dem Kalenderimport,
   deren Teilnehmende zu einer Firma passen, mit Link zu ihr. Die Schaltfläche
   **Termine jetzt importieren** startet denselben Import wie `hermitcrm calendar --apply`.
3. **Das Monatsraster**: Montag zuerst; jede offene Aufgabe sitzt an ihrem
   Fälligkeitsdatum, vergangene Daten in Rot, der nächste Schritt einer Firma in
   normalem Text und ihre anderen Aufgaben im helleren Stil. Pfeile bewegen einen
   Monat weiter; „dieser Monat“ kommt zurück.
4. **Seit N+ Tagen ohne Kontakt, nicht geschlossen**: aktive Firmen ohne Interaktion
   seit `silent_days` (Standard 14, auf der Seite „Einstellungen“ gesetzt), sortiert
   danach, wie lange sie still sind.

## Aufgaben {#tasks}

Eine Aufgabe als erledigt zu markieren nimmt sie von dieser Seite, von der
Überfällig-Färbung des Boards und aus `PIPELINE.md` und vermerkt den Tag, an dem sie
erledigt wurde. Geparkte (temp-disqualified) Firmen bleiben außerhalb des Boards,
aber ihre Aufgaben erscheinen weiter hier, damit ein „im März nochmal ansehen“ nicht
vergessen wird.

Auf der Firmenseite hat ein nächster Schritt mit Fälligkeitsdatum einen Link **Zum
Google Kalender hinzufügen**: ein ganztägiges Ereignis an diesem Datum mit einem Link
zurück zur Firma. Keine API, keine Kontoverbindung.

Siehe auch: [Aufgaben](/help/tasks), [Pipeline](/help/pipeline), [Firmen](/help/companies), [Einstellungen](/help/settings)
