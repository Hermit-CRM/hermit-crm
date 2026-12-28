# Sequenzen

Mehrere Schritte an eine Person über Arbeitstage hinweg (E-Mails, Anrufe, LinkedIn- und WhatsApp-Nachrichten, Aufgaben): Du liest und gibst jeden Text einmal frei, danach läuft jeder Schritt an seinem Tag, und eine Antwort stoppt sie.

## Was eine Sequenz ist {#what-a-sequence-is}

Eine Sequenz ist eine Liste von Schritten: eine E-Mail, ein Anruf, eine LinkedIn-Einladungsnotiz oder -Nachricht,
eine WhatsApp-Nachricht oder eine Aufgabe, jeweils mit einer Wartezeit in Arbeitstagen nach dem Schritt
davor. Eine Aufnahme ist ein Kontakt, der sie durchläuft. Du gibst alle Texte einer
Aufnahme einmal im Voraus frei; danach wird jeder Schritt von selbst fällig.
Automatische E-Mails gehen an ihrem Tag raus; jeder andere Schritt ist deiner, und
erscheint auf Heute.

Ein Schritt kann übersprungen werden: ein LinkedIn-Schritt für jemanden ohne Profil, ein
WhatsApp-Schritt ohne Telefonnummer mit Ländervorwahl, jeder Schritt, den du von Hand
überspringst, oder einer, der über sein `skip_after_days` hinaus unerledigt bleibt. Kein Text darf darauf bauen, dass ein
anderer Schritt passiert ist: ein Kontakt überspringt vielleicht einen Anruf oder sieht eine E-Mail nie, deshalb
steht jeder Text für sich. Schreib nicht „wie am Telefon gesagt“. Die einzige Ausnahme
ist eine E-Mail mit `thread = "reply"`: sie geht nur raus, wenn eine frühere E-Mail der
Aufnahme es auch tat.

**Sequenzen** im Menü (`/sequences`) hat sechs Tabs:

- **Fällig**: die Schritte, die heute dir gehören, wie auf Heute.
- **Prüfung**: die Aufnahmen, die darauf warten, dass du ihre Texte liest und freigibst,
  und die, deren KI-Texte noch geschrieben werden.
- **Laufend**: was läuft, mit *Pausieren* und *Stoppen*.
- **Braucht dich**: pausierte Aufnahmen und Texte, die sich geändert haben, nachdem du sie
  freigegeben hast (**Erneut lesen und freigeben**).
- **Beendet**: alle Schritte hinter sich oder gestoppt, mit dem Grund.
- **Bibliothek**: deine Sequenzen, zum Anlegen, Bearbeiten und Entfernen.

*Alle pausieren* stoppt alles, was rausgeht, bis du *Alle fortsetzen* wählst.

## Aufnehmen {#enrolling}

*In eine Sequenz aufnehmen* auf der Seite eines Kontakts oder einer Firma, oder *Diese in eine
Sequenz aufnehmen* über der Kontakttabelle (es übernimmt Suche und Filter der Tabelle,
bis zu 200 Personen), öffnet eine Vorschau. Es wird noch nichts geschrieben. Sie listet auf, wer
aufgenommen würde, mit dem frühesten Tag jedes Schritts und den Schritten, die für
sie übersprungen werden (kein LinkedIn-Profil, keine Telefonnummer mit Ländervorwahl), und wer
ausgelassen wird und warum: schon in einer Sequenz (oder ihre Firma), eine Firma in
einer geschlossenen oder geparkten Stufe, ein zweiter Kontakt einer Firma im Stapel, ein
Vorlagenfeld, das für sie leer ist. Wo eine Regel eine Einschätzung ist (jemand,
dem du kürzlich geschrieben hast, ein fehlender Ansatz), nimmt *Trotzdem aufnehmen* sie mit auf; eine
Tatsache wie „Nicht kontaktieren“, die Sperrliste oder eine geschlossene Firma lässt sich nie
aufheben. *N aufnehmen* nimmt die gelisteten Personen auf.

**KI-Schritte.** Ein Schritt mit `text = "ai"` (eine E-Mail oder eine LinkedIn-Einladungsnotiz oder
-Nachricht) wird nach deiner Aufnahme von deinem KI-Werkzeug geschrieben: es liest einmal ihre Website,
dann entwirft es jeden KI-Schritt der Reihe nach, und jeder Entwurf sieht die Schritte
davor, damit er etwas Neues sagt. Das läuft im Hintergrund; die Vorschau
sagt, wie viele Entwürfe es kostet. Wenn die KI nicht verfügbar ist, warten sie unter
Prüfung als „nicht vorbereitet“: *Neu vorbereiten* dort, sobald sie wieder da ist. Ein WhatsApp-Text ist
immer eine Vorlage.

## Prüfen und freigeben {#review-and-approve}

Jede aufgenommene Person wartet unter *Prüfung*, bis du sie freigibst; vorher wird nichts gesendet.
Eine Karte zeigt jeden Schritt der Reihe nach mit seinem Text und Tag. Bearbeite einen
Text und drücke *Speichern* (*Freigeben* speichert auch, was du getippt hast, und gibt dann das frei);
*Neu entwerfen* schreibt einen KI-Schritt noch einmal (der alte Text wird unter Frühere
Versionen behalten). Eine Karte listet ihre Probleme: eine Prüfung, die scheitert (eine Lücke zum Füllen, ein
zu langer Betreff) oder ein späterer Text, der einen früheren wiederholt. *Freigeben* ist aus,
bis sie behoben sind. *Ablehnen* nimmt sie mit einem Grund heraus. *Die N
ohne Probleme freigeben* zeigt zuerst die Liste, und eine Aufnahme, deren Texte sich
ändern, bevor du bestätigst, bleibt in Prüfung.

Freigeben ist Senden: Die automatischen E-Mails der Aufnahme gehen dann an ihren
Tagen ohne weitere Rückfrage raus.

**Nach der Freigabe.** Einen Text, der noch nicht gesendet ist, kannst du weiterhin bearbeiten: er muss
die Prüfungen bestehen, und er bleibt freigegeben, weil du ihn geschrieben hast. Ein Text, der sich
auf einem anderen Weg geändert hat (die Datei von Hand bearbeitet, eine neue E-Mail-Adresse oder Telefonnummer),
wird zurückgehalten und erscheint unter *Braucht dich* als **Erneut lesen und freigeben**, mit genau
dem, was rausgehen würde und wohin; nichts davon wird gesendet, bis du es erneut freigibst.
Die Seite eines Kontakts oder einer Firma zeigt die Sequenz, in der sie sind („In Sequenz Trial:
Schritt 2 von 4, als Nächstes: Anruf am Di 20. Okt“), mit Pausieren und Stoppen.

## Schritte, die deine sind {#steps-that-are-yours}

Eine Sequenz sendet ihre automatischen E-Mails von selbst. Jeder andere Schritt ist deiner
und erscheint auf Heute unter **Fällige Sequenzschritte** und unter *Fällig*, an dem Tag,
an dem er fällig ist:

- **Ein Anruf**: *Anrufen* öffnet das Anrufmenü des Kontakts. Protokolliere den Anruf wie üblich: das
  erledigt den Schritt. Ein als Gespräch protokollierter Anruf (die `call_stops` der
  Sequenz) beendet die Sequenz; keine Antwort oder ein Anrufbeantworter nicht.
- **Eine Aufgabe**: *Erledigt*, sobald du sie gemacht hast.
- **WhatsApp**: *WhatsApp öffnen* öffnet die Nachricht, geschrieben und freigegeben, in
  WhatsApp (in einem neuen Tab). Sende sie dort, dann klicke *Gesendet*: der genaue Text wird
  auf ihrer Seite protokolliert. Es braucht eine Telefonnummer mit Ländervorwahl (+44 ...).
- **LinkedIn**: *LinkedIn-Sitzung* bringt dich zur Sitzung, wo der Schritt
  eine Karte wie jede andere ist ([LinkedIn](/help/sending#linkedin)).
- **Eine manuelle E-Mail**: *Jetzt senden*, solange Senden an ist; bei ausgeschaltetem Senden
  *In Mail öffnen* und *Protokollieren*, sobald du sie aus deinem eigenen Mailprogramm gesendet hast.

Jede Zeile hat außerdem *Überspringen*, das den Schritt überspringt und die Sequenz weiterführt. Ein
Schritt mit `skip_after_days` in seiner Sequenz wird von selbst übersprungen, wenn er so viele
Arbeitstage später noch unerledigt ist (ein LinkedIn-Schritt nach drei).

Eine Zeile bietet ihren WhatsApp-, Mail- oder LinkedIn-Link nur an, wenn die Nachricht jetzt
rausgehen darf: die Sequenz läuft noch und steht bei diesem Schritt, die Person hat nicht
geantwortet oder ein Meeting gebucht (vor einer Minute protokolliert zählt), und der Text und die
Nummer oder Adresse sind die, die du freigegeben hast. Sonst sagt die Zeile warum und
bietet allein *Überspringen*; ein geänderter Text wird auf der Seite seiner Sequenz erneut
freigegeben (Erneut lesen und freigeben). Wenn du trotzdem eine Nachricht gesendet hast, protokolliere sie auf ihrer Seite.

## Wenn eine Sequenz stoppt {#when-a-sequence-stops}

Jeder Lauf prüft diese zuerst, gezählt ab dem Tag, an dem die Aufnahme angelegt wurde,
sodass eine Antwort, die während des Wartens in Prüfung kam, auch zählt:

- **Eine Antwort** stoppt sie: eine eingehende E-Mail, ein Anruf, eine Nachricht oder eine andere Interaktion
  vom Kontakt oder von jemandem bei seiner Firma (ein Meeting zählt als Meeting).
  Der Send-Job liest das Sendepostfach auf Antworten
  ([Antworten und Abwesenheitsmails](/help/sending#replies-and-out-of-office-mail))
  und prüft es noch einmal kurz vor jedem Versand.
- **Ein Meeting**, protokolliert oder in den nächsten sieben Tagen des Kalender-Imports, stoppt sie.
- **Ein Anruf**, protokolliert mit einem Ergebnis in den `call_stops` der Sequenz, stoppt sie.
- **Ein Bounce**, eine **Abmeldung** oder ein Tag **Nicht kontaktieren** stoppt sie.
- **Eine geschlossene Firma**: die Firma in eine geschlossene oder geparkte Stufe zu verschieben stoppt
  sie. Wenn du auf dem Formular Ausschließen das Kästchen, das ihre offenen Entwürfe
  überspringt, nicht anhakst, pausiert sie stattdessen.
- **Eine Abwesenheitsnotiz** pausiert sie bis zum Rückkehrdatum in der Mail, sonst für
  `sequence_ooo_days`; sie läuft von selbst weiter.
- Ein Kontakt oder eine Firma, die nicht mehr im CRM ist, oder eine Mail, die beim Senden
  zurückgehalten wird, pausiert sie; sie erscheint unter *Braucht dich*.

Stoppen überspringt jeden offenen Text der Aufnahme. Eine gestoppte Aufnahme startet nie
wieder; die Person erneut aufzunehmen ist eine neue Aufnahme. Nach dem letzten
Schritt ist sie beendet.

## Postfächer {#mailboxes}

Eine freigegebene Aufnahme ist an ein Postfach aus dem Pool ihrer Sequenz gebunden, und alle
ihre E-Mails gehen von dieser Adresse raus. Wie Postfächer gewählt, pausiert und verschoben werden, steht
auf Senden: [Mehrere Postfächer](/help/sending#several-mailboxes).

## Die Bibliothek und `sequences.toml` {#the-library-and-sequences-toml}

Du schreibst Sequenzen unter *Sequenzen > Bibliothek* oder von Hand in `sequences.toml`
in deinem Datenordner; beides ist dieselbe Datei. *Neue Sequenz* und *Bearbeiten* öffnen eine
Sequenz als Formular: ihre Schritte der Reihe nach, jeder mit seinem Typ, seiner Wartezeit in
Arbeitstagen und seinen Texten (einer für jede Sprache, oder einer pro Sprache). *Schritt
hinzufügen*, *Nach oben* und *Schritt entfernen* ändern nur das Formular; *Speichern* schreibt es in
`sequences.toml` und prüft es so, wie die App es liest. Speichern schreibt den Teil dieser
Sequenz in der Datei neu und lässt jede andere Zeile, wie sie ist; eine Datei, deren
Aufbau die Bibliothek nicht sicher ändern kann, bleibt unangetastet, und du bearbeitest sie
von Hand. Eine Datei, die sich geändert hat, seit du das Formular geöffnet hast (von Hand oder in einem anderen
Fenster), wird nicht überschrieben: öffne sie erneut. Eine mitgelieferte Sequenz, die du bearbeitest, wird
deine eigene Kopie (*Zurück zur mitgelieferten Version* nimmt das zurück). Eine Sequenz mit
offenen Aufnahmen umzubenennen verlangt, dass du *Trotzdem umbenennen* anhakst; sie laufen unter
der alten ID weiter. *Entfernen* nimmt eine Sequenz aus der Datei; mit offenen Aufnahmen
verlangt es, dass du *Trotzdem entfernen* anhakst.

Hermit CRM kommt mit drei Sequenzen, *Cold email: four emails*, *Cold, several
channels* und *LinkedIn first*, mit Texten auf Englisch, Deutsch, Niederländisch und Französisch.
Sie nennen kein Produkt, mach sie dir also in der Bibliothek zu deinen, bevor du sie verwendest.
Ihre E-Mails sind Cold Email, und Cold Email braucht in manchen Ländern die Zustimmung des Empfängers
(in Deutschland zum Beispiel): siehe
[Cold Email und Zustimmung](/help/sequences#cold-email-and-consent). `send_email_block_countries`
hält die Firmen eines Landes aus E-Mails heraus.

Eine Änderung gilt für neue Aufnahmen. Laufende Aufnahmen behalten ihre eigene Kopie
der Schritte, und Aufnahmen, die in Prüfung warten, behalten die Texte, die sie bekommen haben. Eine,
deren KI-Texte gerade geschrieben werden, blockiert die Änderung, bis sie in Prüfung ist; eine,
deren Vorbereitung gescheitert ist, blockiert sie, bis du sie neu vorbereitest oder ablehnst.

In der Datei ist eine Sequenz eine `[[sequence]]`-Tabelle mit ihren Schritten darunter:

```
[[sequence]]
id = "trial"                      # lower case, digits, hyphens
name = "Trial: email, call, email"
pool = "main"                     # the mailboxes its emails go from
call_stops = ["conversation"]     # call outcomes that end it
track_opens = false               # true: open tracking, only if on in Settings

  [[sequence.step]]
  type = "email"                  # email | call | linkedin | whatsapp | task
  wait_days = 0                   # working days after the step before
  mode = "auto"                   # email: auto | manual (yours to send)
  text = "template"               # template | ai
  subject = "A question about {company}"
  body = "Hi {first},\n\nHow does {company} handle onboarding today?\n\n{owner_first_name}\n"

  [[sequence.step]]
  type = "call"
  wait_days = 2
  skip_after_days = 2             # skipped when not done by then
  brief = "Ask who owns onboarding."

  [[sequence.step]]
  type = "email"
  wait_days = 3
  thread = "reply"                # Re: the first email
  body = { en = "Hi {first}, ...", de = "Hallo {first}, ..." }
```

Eine Vorlage kann `{first}`, `{last}`, `{company}`, `{title}`,
`{owner_first_name}`, `{owner_name}` und deine eigenen Firmenfelder nutzen, die für
Nachrichten markiert sind. Ein Kontakt, bei dem ein Feld leer ist, oder dessen Sprache keinen Text hat,
wird beim Aufnehmen ausgelassen. Eine Sequenz hat 1 bis 12 Schritte.
`hermitcrm sequence validate` prüft die Datei, und `hermitcrm check` nennt eine
Sequenz mit einem Problem; so eine Sequenz bleibt aus der Liste der Bibliothek heraus, bis
sie repariert ist. Die Befehle stehen auf [CLI](/help/cli).

## Berichte {#reports}

Berichte hat einen Abschnitt **Sequenzen**, sobald du eine Aufnahme hast: pro Sequenz,
pro Schritt und pro Postfach. Siehe [Berichte](/help/reports#sequences).

## Agenten und MCP {#agents-and-mcp}

Über MCP kann ein Agent Sequenzen und Aufnahmen lesen (`list_sequences`,
`list_enrolments`, `show_enrolment`; die Texte mit `show_outreach`). Kein Werkzeug
nimmt auf, gibt frei, verschiebt, bearbeitet eine Sequenz oder sendet, und `undo` lehnt die
Commits einer Sequenz ab, die Änderungen aus der Bibliothek eingeschlossen. Ein Agent mit einer Shell
nimmt eine Sequenz nur auf, pausiert sie, setzt sie fort, stoppt sie oder führt sie aus, wenn du es ihm in diesem
Gespräch sagst, und darf `sequences.toml` auf Anfrage bearbeiten: Freigeben und
erneutes Freigeben sind Sache der Person; siehe die Agentenregeln in `CLAUDE.md`
und `AGENTS.md` des Ordners und [KI-Agenten](/help/ai-agents#what-an-agent-cannot-do-over-mcp).

## Cold Email und Zustimmung {#cold-email-and-consent}

Wenn Senden an ist, sendet Hermit aus deinem eigenen Postfach. Cold Email braucht die
Zustimmung des Empfängers in manchen Ländern (in Deutschland zum Beispiel); du bist
der Absender und der Verantwortliche, und du entscheidest, wem du schreibst. Hermit prüft nicht
das Recht deines Landes. `send_email_block_countries` hält die Firmen eines Landes ganz aus E-Mails heraus
([Länder](/help/sending#countries)), und
der [Haftungsausschluss](/help/disclaimer#sending-email) sagt dasselbe.

Verwandt: [Senden](/help/sending), [Akquise-Bot](/help/outreach), [Berichte](/help/reports), [KI-Agenten](/help/ai-agents)
