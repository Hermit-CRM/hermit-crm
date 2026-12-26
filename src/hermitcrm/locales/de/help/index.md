# Hermit CRM Hilfe

Kurze Seiten dazu, wie jeder Teil von Hermit CRM funktioniert, für Menschen und für KI-Agenten.

Hermit CRM ist ein CRM, das ein Ordner aus Markdown-Dateien in Git ist. Die Web-App (`hermitcrm serve`, http://127.0.0.1:8765) und die CLI lesen und schreiben dieselben Dateien, und jede Änderung ist ein Commit. Der Link Hilfe in der Navigation öffnet die Seite für den Bildschirm, auf dem du bist; `hermitcrm help <topic>` gibt denselben Text aus.

## Themen {#topics}

- **[Erste Schritte](/welcome)**: dreizehn Schritte, jeder abgehakt, sobald er tatsächlich passiert ist, und ein Rundgang, der auf jeden Teil des Bildschirms zeigt.
- **[Mach es zu deinem](/help/adjust)**: beschreibe eine Änderung und dein eigener KI-Agent baut sie
  in deinem Datenordner: Felder, das Aussehen, Dashboards, Seitenlayouts, Routinen, Massenänderungen.
  Jede Änderung lässt sich mit einem Klick rückgängig machen. Die Rezepte, denen dein Agent folgt:
  [Felder](/help/adjust-fields), [Dashboards](/help/adjust-dashboards),
  [Seitenlayout](/help/adjust-layout), [Massenänderungen](/help/adjust-bulk),
  [Abschlussstufen](/help/adjust-stages), [Routinen](/help/adjust-routines),
  [Nachrichten](/help/adjust-messages), [das Aussehen](/help/adjust-look), [Daten
  hereinbringen](/help/adjust-connect), [etwas, das Hermit noch nicht kann](/help/adjust-feature).
- **Die Startseite** (`/`, das Logo): Erste Schritte, bis jeder Schritt abgehakt ist oder du auf *Beim Start nicht öffnen* klickst. Danach: [Was jetzt zu tun ist](#today), eine Liste dessen, was auf dich wartet, dann Ablegen und die Zahlen des letzten Monats.
- [Pipeline](/help/pipeline): das Board, Stufen, Filter und die geschlossenen Listen.
- [Kalender](/help/calendar): das Monatsraster, Meetings dieser Woche, Firmen ohne Kontakt.
- [Aufgaben](/help/tasks): jede Aufgabe in einer Liste, mit Datumsknöpfen und Filtern.
- [Firmen](/help/companies): die Tabelle, die Firmenseite, Stufen, nächste Schritte, ausschließen und erneut prüfen.
- [Kontakte](/help/contacts): die Tabelle, die Kontaktseite, Rollen, Akquise erzeugen.
- [Interaktionen](/help/interactions): E-Mail, LinkedIn, Anruf, WhatsApp und Meetings als Kontaktpunkte erfassen; Ergebnisse; Ablegen.
- [Schnellerfassung](/help/quick-capture): tippe in einem Satz, was passiert ist; prüfe, was Hermit ablegen würde (Interaktion, Aufgaben, Stufe) und speichere es als eine Änderung.
- [Nachrichten](/help/messages): jede gesendete Nachricht mit ihrem Ergebnis.
- [Playbook](/help/playbook): was du verkaufst und an wen (`MESSAGING.md`), für die Entwürfe und den Akquise-Bot.
- [Akquise-Bot](/help/outreach): ein Stapel recherchierter, geprüfter erster Nachrichten zum Durchsehen, Senden und Erfassen (`hermitcrm outreach`).
- [Senden](/help/sending): freigegebene E-Mail aus der App senden, jetzt oder über den Arbeitstag verteilt, aus einem eigenen Postfach; eine getaktete LinkedIn-Sitzung, in der du auf Senden klickst; Bounces, Abmeldungen und der Not-Aus.
- [Sequenzen](/help/sequences): E-Mails, Anrufe, LinkedIn- und WhatsApp-Nachrichten an eine Person über Tage; aus einer Vorschau aufnehmen, jeden Text prüfen und freigeben, und jeder Schritt läuft an seinem Tag.
- [Lernen](/help/learning): was deine Änderungen und Ergebnisse dem Akquise-Bot beibringen, als Lektionen, die du annimmst (`hermitcrm learn`).
- [Berichte](/help/reports): Aktivität, Funnel, Ergebnisse, Nachrichten, Quellen, Hygiene.
- [Einstellungen](/help/settings): du, BCC-Erfassung, Kalender, Backup, Anreichern, Ergebnisse, Zeitplan, Telefon und MCP-Zugang, Support, Über.
- [Import und Export](/help/import): Massenimport aus CSV, TSV, .xlsx oder einer eingefügten Tabelle; alles als CSV oder JSON exportieren.
- [Erweiterung](/help/extension): mach die Seite, die du gerade ansiehst, per Lesezeichen zu einer Firma.
- [Anreichern](/help/enrich): „Von URL holen“ (keine KI) und Anreichern (eine KI-CLI).
- [Ask the Hermit](/help/ask): stell eine Frage über die Seite, auf der du bist, oder das ganze CRM.
- [Zusammenführen](/help/merge): zwei Firmen oder zwei Kontakte zusammenführen.
- [Suche und die Tastatur](/help/search): das Suchfeld oben, was es findet und wie es ordnet.
- [Backups und Rückgängigmachen](/help/backups): ein Backup alle paar Minuten, das nichts umschreiben kann, und jede Version zurückholen.
- [CLI](/help/cli): jeder `hermitcrm`-Befehl.
- [Datenformat](/help/data-format): die Dateien, ihre Front-Matter-Schlüssel, Stufenverlauf, Migrationen.
- [KI-Agenten](/help/ai-agents): wie eine KI-Sitzung den Ordner lesen und schreiben sollte, und der MCP-Server (`hermitcrm mcp`), mit dem ein Client ohne Shell es tun kann.
- [Feedback](/help/feedback): sag der Person, die Hermit CRM gebaut hat, was es für dich besser machen würde (auch am Fuß jeder Seite).
- [Haftungsausschluss](/help/disclaimer): keine Gewährleistung, deine Backups, deine Integrationen, und wofür der Name nicht lizenziert ist.
- [Änderungsprotokoll](/help/changelog): was sich in jeder Version geändert hat, und wie du aktualisierst.

Verwandt: [Einstellungen](/help/settings), [CLI](/help/cli), [KI-Agenten](/help/ai-agents)

## Heute {#today}

Sobald Erste Schritte fertig ist, öffnet Start auf **Was jetzt zu tun ist**: eine Liste dessen, was auf dich wartet, Dringendstes zuerst. `/today` zeigt dieselbe Liste ohne den Rest von Start.

Die Gruppen, in dieser Reihenfolge:

1. **Antworten, die du schuldest**: jemand hat geschrieben und du hast nicht geantwortet (das [Wiedervorlage-Radar](/help/pipeline#follow-up-radar)).
2. **Überfällige Aufgaben**: offene Aufgaben, deren Datum vorbei ist.
3. **Heute**: die Meetings von heute aus dem Kalender-Import und das Briefing von heute aus einer [Briefing-Routine](/help/adjust-routines).
4. **Fällige Sequenzschritte**: die Schritte einer [Sequenz](/help/sequences#steps-that-are-yours), die heute von dir zu tun sind (ein Anruf, eine Aufgabe, eine WhatsApp-Nachricht, ein LinkedIn-Schritt, eine manuelle E-Mail), die Personen, die auf deine Prüfung warten, und die Sequenzen, die pausiert sind und dich brauchen.
5. **Für dich vorbereitet**: Entwürfe, die deine Routinen und [Autopilot](/help/settings#autopilot)
  geschrieben haben (nichts wird gesendet: *Entwurf prüfen*, ihn selbst senden, dann *Ich habe das
  gesendet* klicken), und die Vorschläge von Autopilot für den nächsten Schritt (*Freigeben* fügt die
  Aufgabe hinzu, *Bearbeiten* lässt dich sie zuerst ändern, *Verwerfen* verwirft sie), und die
  [Vorschläge nach jedem Kontakt](/help/settings#after-contact-suggestions), gemacht aus dem, was du
  gerade erfasst hast (ein nächster Schritt, ein Stufenwechsel, eine Tatsache oder eine Notiz; die
  Firmenseite zeigt dieselben). Konnte Autopilot nicht laufen, sagt eine Zeile hier, warum.
6. **Heute fällig**: offene Aufgaben, die heute fällig sind.
7. **Warten auf sie**: Nachrichten von dir, die niemand beantwortet hat (die Nachfassetipps des Radars).
8. **Kontakt halten**: Personen außerhalb eines offenen Abschlusses, mit denen du seit `keep_in_touch_days` Tagen nicht gesprochen hast (Standard 180).

Innerhalb einer Gruppe steht das Älteste zuerst. Eine Firma erscheint einmal pro Gruppe: drei überfällige Aufgaben bei einer Firma sind eine Zeile mit einem ×3-Vermerk, die älteste Aufgabe darauf und die beiden anderen genannt; hake sie ab, und die nächste tritt an ihre Stelle. Die Zahl neben jeder Überschrift zählt jede Aufgabe und jede Nachricht, passt also zu den Knöpfen **Überfällig** und **Heute** der Seite Aufgaben und zu `hermitcrm followups`.

Jede Zeile sagt wer, was und warum, und trägt ihre Knöpfe: **Erledigt** für eine Aufgabe, **Antwort erfassen** oder **Follow-up erfassen** für eine Nachricht, **Entwurf prüfen** und **Verwerfen** für einen Entwurf. Sie tun dasselbe wie dieselben Knöpfe anderswo in der App. Start zeigt die ersten 25 Zeilen; **Alle anzeigen** öffnet die vollständige Liste auf `/today`.

Wenn nichts wartet, sagt die Liste das und nennt die nächste Aufgabe mit Datum.
