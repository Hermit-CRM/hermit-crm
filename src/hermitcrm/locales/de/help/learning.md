# Lernen

Was deine Änderungen und die Antworten auf deine Nachrichten dem Akquise-Bot beibringen, als kurze Lektionen in `MESSAGING.md`, die du einzeln annimmst.

Jedes Mal, wenn du einen Entwurf vor der Freigabe änderst, und jedes Mal, wenn
eine Nachricht eine Antwort bekommt (oder keine), hält Hermit CRM ein Signal fest.
Nichts wird stillschweigend gelernt: ein Lauf macht aus den Signalen
**Vorschläge**, und ein Vorschlag ändert deine Lektionen nur, wenn du ihn annimmst.

## Die Phasen {#the-phases}

Je mehr du geprüft hast und je mehr Antworten du hast, desto mehr Gewicht geht
auf Ergebnisse statt auf Änderungen. `hermitcrm learn report` öffnet mit einer
Leiste wie „12 geprüfte Entwürfe, 2 Antworten, 1 positiv: Phase 1“. Lege eine
Phase mit `learning_phase_pin` in `config.toml` fest.

## Die Schritte {#the-steps}

1. `hermitcrm learn report` zeigt den Effizienztrend (werden deine Änderungen
   kleiner?), die Muster in deinen Änderungen, die Ergebnisquoten pro Persona,
   Kanal, Sprache und Leitfaden (Zellen unter 10 gesendeten Einträgen sind mit „zu
   wenige“ markiert) und eine Stiltabelle. Es wird keine KI verwendet. Der
   Leitfaden ist der, mit dem ein Erstkontakt gebaut wurde (`outreach build
   --framework`); ältere Einträge, Antworten und Nachfassen haben keinen und
   zählen unter „-“. Eine Karte nennt auch ihren Leitfaden, damit eine Lektion die
   Leitfäden auseinanderhalten kann.
2. `hermitcrm learn status` zeigt, was ein Lauf senden würde: die Karten
   (anonymisierte Belege aus deinen Änderungen), die Prompt-Größe und eine
   Token-Schätzung.
3. `hermitcrm learn run` fragt die KI einmal (starkes Modell) nach Vorschlägen. Mit
   `learning_distill = "handoff"` in `config.toml` schreibt es stattdessen
   `learning/evidence-pack.md`; gib das deinem eigenen Agenten, speichere seine
   Antwort als `learning/proposals.json`, dann `hermitcrm learn import`.
4. `hermitcrm learn accept ID [--text "..."]` oder `reject ID`. Ein abgelehnter
   Vorschlag wird nie wieder vorgeschlagen.
5. `hermitcrm learn retire LESSON_ID` entfernt eine Lektion;
   `hermitcrm learn move LESSON_ID worked|failed|open` verschiebt eine.
6. `hermitcrm learn suggest` listet deterministische Vorschläge (ein niedrigeres
   Wortlimit für E-Mails, Phrasen, die du immer wieder löschst); `hermitcrm learn
   apply ID` wendet einen an.

## Lektionen pro Leitfaden {#lessons-per-framework}

Standardmäßig gilt eine Lektion für jeden Entwurf ihres Ansatzes. Wenn du mehr als
einen Akquise-Leitfaden testest, kann, was für einen funktioniert, für einen
anderen falsch sein. Setze **Lektionen gelten für** in den Einstellungen
(Playbook), oder `learning_lessons` in `config.toml`:

- `approach` (Standard): jeder Entwurf des Ansatzes, wie bisher.
- `framework`: jede Lektion gehört zu dem Leitfaden, aus dessen Karten sie kam.
  Ihre Zeile beginnt mit der Leitfaden-ID, `- [gap-question] Lead with the gap.`,
  und nur Entwürfe, die mit diesem Leitfaden gebaut wurden, sehen sie.
- `both`: pro Leitfaden, plus Lektionen ohne Etikett für Muster, die über
  Leitfäden hinweg gelten.

Eine Zeile ohne Etikett gilt für jeden Leitfaden, sodass deine vorhandenen
Lektionen weiter funktionieren. Antworten und Nachfassen haben keinen Leitfaden und
sehen nur die Zeilen ohne Etikett. Jeder Leitfaden behält sein eigenes Limit von
12 Lektionen. Du kannst eine Zeile in `MESSAGING.md` von Hand mit einem Etikett
versehen oder das Etikett entfernen.

Wie lang dein Playbook auch ist, die Lektionen erreichen den Entwerfer immer: Wenn
das Playbook länger ist, als der Prompt erlaubt, wird der Rest abgeschnitten, nie
die Lektionen.

## Beispiele statt Regeln {#examples-instead-of-rules}

Lektionen sind ein Rat. Beispiele zeigen dem Entwerfer, was du meinst: die
nächstliegenden früheren Fälle, gewählt nach derselben Persona, demselben Kanal
und derselben Sprache und danach, was die Erkenntnisse gemeinsam haben. Es gibt
zwei Arten, und beide werden aus deiner eigenen Geschichte gebaut, mit ersetzten
Namen:

- **Korrekturen**: der Absatz, den die KI geschrieben hat, und die Art, wie du ihn
  geändert hast, mit deinem Grund. Sie kommen aus Entwürfen, die du erklärt oder
  stark geändert hast.
- **Nachrichten, die funktioniert haben**: der Text eines Erstkontakts, der eine
  positive Antwort, einen Abschluss oder einen Erfolg gebracht hat. Neuere und
  höher eingeordnete zählen mehr.

Anfangs führen die Korrekturen; sobald Antworten und Abschlüsse da sind, die, die
funktioniert haben. Ist nichts nah genug, wird nichts gezeigt. Das ist aus, bis du
es in den Einstellungen wählst (Playbook > Beispiele in Entwürfen), oder
`learning_exemplars` in `config.toml` auf `corrections`, `outcomes` oder `both`
setzt. Es fügt jedem Erstkontakt-Entwurf etwa 300 bis 500 Tokens hinzu
(`learning_exemplar_count`, Standard 2, legt die Zahl fest). Eine Karte sagt, an
welchen früheren Nachrichten sich ein Entwurf orientiert hat, und der Abschnitt
Beispiele der Seite Lernen lässt dich ein Beispiel anheften oder eines
ausschließen, das du nicht kopiert haben willst (eine Nachricht, die aus einem
einmaligen Grund funktioniert hat). Den Entwürfen wird gesagt, den Ansatz zu
kopieren, nie die Worte, aber ähnliche Einstiege können sich trotzdem
einschleichen: achte darauf.

`hermitcrm learn exemplars --item ID` zeigt, was der Prompt für einen Eintrag
enthalten würde, mit dem Grund für jedes Beispiel und einer Token-Zahl; es wird
keine KI verwendet.

Füge `--approach NAME` hinzu, wenn du mehr als einen Ansatz hast; Standard ist der
erste. Sag Hermit, warum du einen Entwurf geändert hast, mit `hermitcrm outreach
ready ID --tag too-long` (wiederholbar). Nimm `wrong-form`, wenn du nur die
Anrede korrigiert hast (du, Sie oder je): das ist eine Korrektur, kein
Geschmack, also bleibt eine Änderung ohne anderes Etikett aus den Lektionen, die
Hermit vorschlägt, heraus.

Verwandt: [Akquise-Bot](/help/outreach), [Playbook](/help/playbook), [CLI](/help/cli)
