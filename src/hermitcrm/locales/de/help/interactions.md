# Interaktionen

Eine Interaktion ist ein Kontaktpunkt mit einer Person: eine E-Mail, eine LinkedIn-Nachricht, ein Anruf, eine WhatsApp-Nachricht oder ein Meeting, rein oder raus, mit dem Text wortwörtlich erhalten. Eine **Notiz** ist auch eine Interaktion: ein Merkzettel über die Person, ohne Richtung, der in ihrer Zeitleiste erscheint, aber nie als Kontakt gilt (er verschiebt weder den letzten Kontaktpunkt noch die Stufe eines Interessenten, Wiedervorlagen, Ergebnisse oder Berichte).

## Interaktion erfassen {#logging-one}

Notizen können auch die ganze Firma betreffen: wähle **ganze Firma** im Kontakt-Auswahlfeld, oder nutze **Firmennotiz hinzufügen** (auf der Firmenseite und auf jeder Kontaktseite). Nur eine Notiz kann ohne Kontakt bleiben. Eine Firmennotiz erscheint in der Aktivität der Firmenseite und bei jedem Kontakt, markiert mit **Firma**; auf einer Kontaktseite erweitert **Alle bei** der Firma auch die Notizen zu den anderen Personen der Firma, sodass nichts, was ein Kollege weiß, vor dir verborgen bleibt.

Das Firmenformular hat kein Notizfeld: Firmen-Text sind Firmennotizen, datiert wie jede Notiz, und Akquise-Entwürfe zitieren sie wie jede andere Notiz.

Eine Interaktion ist immer mit einer Person, deshalb sitzt das Formular **Interaktion erfassen** auf jeder Kontaktseite (der Link „erfassen“ in der Kontaktliste einer Firma führt dorthin) und separat unter `/companies/<slug>/interactions/new`, wo du den Kontakt wählst (die Links „Interaktion erfassen“ im Kalender öffnen es). Felder: Kanal (ein Auswahlfeld: `email`, `linkedin`, `call`, `whatsapp`, `meeting`, `note`, Standard linkedin), Richtung (`out` oder `in`, Standard out; ausgeblendet für eine Notiz), Datum und Uhrzeit (Standard jetzt, änderbar), Betreff, Ergebnis, Anrufergebnis und Anruftyp (nur ein ausgehender Anruf, siehe [Anrufe](/help/interactions#calls)) und der Text. Der Text ist die eingefügte Nachricht oder die Anrufnotizen; er wird Byte für Byte gespeichert und nie umgeschrieben.

Das Erfassen einer Interaktion (von Hand oder aus den BCC- und Kalender-Importen) bei einer Firma in **prospect** verschiebt sie im selben Commit nach **engaged**, eine Notiz nicht. Andere Stufen bleiben unberührt.

Speichern auf der Seite eines Kontakts fügt den Eintrag in die Zeitleiste ein, ohne die Seite neu zu laden, leert das Formular für den nächsten und sagt in einer kurzen Meldung unten rechts, was passiert ist. Ohne JavaScript (und unter `/companies/<slug>/interactions/new`) leitet Speichern auf die Seite des Kontakts um, mit der Zeitleiste beim neuen Eintrag. Jeder Eintrag hat einen Bearbeiten-Link (`/companies/<slug>/interactions/<id>/edit`), in dem sich jedes Feld einschließlich des Datums ändern lässt; eine Datumsänderung benennt die Datei um.

## Dateien {#files}

Eine Interaktion kann Dateien tragen: ein Angebot, das du geschickt hast, ein Screenshot ihrer Preisseite, das PDF, das sie angehängt hat.

- **Im Formular**: unter dem Text öffnet **Dateien** die Dateiauswahl. Zieh Dateien auf das Formular oder füge einen Screenshot hinein (ein eingefügtes Bild heißt `pasted-<date>.png`), und sie werden mit einem Entfernen-Knopf aufgelistet, bevor du speicherst. Speichern hält die Notiz und ihre Dateien in einem Commit.
- **Bei einem bestehenden Eintrag**: zieh eine Datei darauf in der Zeitleiste, oder nutze die Auswahl auf seiner Bearbeiten-Seite, die die Dateien ebenfalls mit **Entfernen** auflistet.
- **Auf einer Seite**: zieh Dateien irgendwohin auf eine Firmen- oder Kontaktseite, oder nutze den Kasten **Dateien** unten; sie werden eine neue Notiz (der Betreff sind die Dateinamen; auf einer Kontaktseite betrifft die Notiz diese Person). Der Abschnitt **Dateien** listet jede Datei einmal, neueste zuerst, jede mit Link zurück zu ihrer Notiz.

Eine Datei wird in `companies/<slug>/attachments/` unter einem Namen gespeichert, der mit zwölf Zeichen ihres Inhalts-Hashes beginnt, sodass dieselbe zweimal angehängte Datei einmal bleibt und Umbenennen oder Umdatieren einer Notiz sie nie verliert. Das Limit ist `attachment_max_mb` in `config.toml` (Standard 25, höchstens 90): Git-Hosts lehnen größere Dateien ab.

Bilder, PDFs und reiner Text öffnen im Browser; jeder andere Typ (auch `.svg` und `.html`) wird heruntergeladen. **Entfernen** einer Datei, oder Löschen der Notiz, die sie zuletzt nutzte, löscht sie aus dem Ordner, aber Git behält die alte Kopie: Hermit CRM schreibt nie Geschichte um, eine große Datei, die du versehentlich angehängt hast, bleibt also in der Historie des Repositories. Bewahre sehr große Dateien anderswo auf und verlinke sie in einer Notiz.

Von der Kommandozeile: `hermitcrm attach COMPANY FILE... [--contact SLUG] [--to INTERACTION_ID] [--note TEXT]` hält Dateien an einer neuen Notiz (oder an einer bestehenden Interaktion) und `hermitcrm attachments [COMPANY]` listet sie. `hermitcrm check` meldet eine Notiz, deren Datei fehlt, als Fehler, und eine Datei, die keine Notiz nutzt, eine Datei mit geändertem Inhalt oder eine über dem Limit als Warnung.

## Ergebnis {#outcome}

`outcome` ist eine Zeile: was daraus geworden ist. Die Auswahl stellst du auf der Seite Einstellungen ein (`outcomes` in `config.toml`, Standard `successful`, `interested` und `unsuccessful`). Setz `interested` bei einer Antwort, die Interesse zeigt: die Seite Akquise listet sie unter Antworten mit Interesse. Bei einer gesendeten Nachricht entscheidet das Ergebnis über ihren Status im Reiter Nachrichten: ein ausdrücklich gesetztes Ergebnis gewinnt; sonst zählt eine spätere eingehende Interaktion desselben Kontakts (oder eine auf Firmenebene) als das **erste** konfigurierte Ergebnis; sonst, sobald die Nachricht älter als `message_window_days` ist (Standard 14), als das **letzte**; bis dahin ist sie unbekannt. Dateien vor Format 3 trugen einen eigenen Schlüssel `result`; Migration 3 hat ihn in `outcome` gefaltet.

## Anrufe {#calls}

Ein Anruf wird wie jede Interaktion erfasst, mit Kanal `call`. Seine **Richtung** sagt, wer angerufen hat: **out** (ausgehend), wenn du angerufen hast, **in** (eingehend), wenn man dich angerufen hat. Der Knopf **Anrufen** auf einer Kontaktseite wählt über dein eigenes Telefon und richtet dieses Formular für den Anruf ein: siehe [Kontakte](/help/contacts#call).

Ein **ausgehender** Anruf hat zwei weitere Felder, die das Formular nur zeigt, wenn der Kanal `call` und die Richtung `out` ist. Beide sind optional. Du kannst beide Listen in den [Einstellungen](/settings#calls) ändern. Das sind die Standardwerte:

**Anrufergebnis**: was in der Leitung passiert ist.

- **connected**: du hast die Person erreicht, die du angerufen hast, aber es gab kein echtes Gespräch: es war gerade ungelegen, sie hat um Rückruf gebeten, oder sie hat aufgelegt.
- **conversation**: du hast die Person erreicht und mit ihr über den Grund deines Anrufs gesprochen.
- **message to other human**: jemand anderes hat abgenommen (eine Kollegin, ein Assistent, die Rezeption) und du hast eine Nachricht bei ihr gelassen.
- **voicemail message**: du hast eine Nachricht auf ihrer Mailbox gelassen.
- **no answer**: es klingelte durch und du hast keine Nachricht gelassen.
- **busy**: die Leitung war besetzt, oder das Gespräch brach ab, bevor es klingelte.
- **rejected by automated call screening**: eine automatische Prüfung auf ihrem Telefon hat abgenommen, gefragt, wer du bist, und dich nicht durchgestellt.
- **wrong number**: die Nummer gehört nicht zu dieser Person. Korrigiere oder entferne sie beim Kontakt.

**Anruftyp**: wofür der Anruf war.

- **prospecting**: ein Gespräch mit jemandem beginnen, der noch keine echte Chance in deiner Pipeline ist.
- **pipeline development**: eine bestehende Chance voranbringen: ein Follow-up, ein Bedarfsklärungsgespräch, oder nächste Schritte mit einem Konto in deiner Pipeline vereinbaren.

Das Anrufergebnis ist etwas anderes als das **Ergebnis** oben. Das Ergebnis ist, was aus einer Interaktion wurde, und steuert den Reiter Nachrichten. Das Anrufergebnis ist nur, was in der Leitung passiert ist. Eine Mailbox kann trotzdem zu einer Antwort führen.

In der Datei heißen sie `call_outcome` und `call_type`, werden leer weggelassen und als der Name aus deiner Liste gespeichert. In `config.toml` sind die Listen `call_outcomes` und `call_types`. Einen Namen in den Einstellungen umzubenennen oder zu entfernen ändert bereits erfasste Anrufe nicht: sie behalten den alten Namen, und ihr Bearbeiten-Formular bietet ihn weiter an. Änderst du Kanal oder Richtung eines Anrufs, sodass er nicht mehr ausgehend ist, werden beide geleert. Von der Kommandozeile: `hermitcrm add interaction COMPANY --channel call --direction out --call-outcome "voicemail message" --call-type prospecting`.

## Woher Interaktionen kommen {#where-interactions-come-from}

- **manual**: das Formular.
- **bcc-import**: Mail, die du an die Tracking-Adresse in BCC gesetzt oder dorthin weitergeleitet hast, erfasst beim Kontakt mit dieser E-Mail-Adresse; der zitierte Verlauf wird beim Import einmal abgeschnitten.
- **calendar-import**: vergangene Meetings aus dem Kalender-Feed, eine `meeting`-Interaktion pro externem Teilnehmer, Betreff aus dem Termintitel, Text aus dessen Beschreibung.

Importe tragen eine `message_id`, damit ein erneuter Lauf dieselbe Mail oder dasselbe Meeting nie zweimal erfasst. Mails und Meetings, die zu keiner Firma passen, warten auf Start unter **Ablegen**.

## Ablegen (die Prüfliste) {#to-file-the-review-queue}

Start zeigt unter *Was jetzt zu tun ist* eine Liste **Ablegen (N)**, wann immer die Importe etwas hinterlassen haben, das sie nicht einordnen konnten (solange der Rundgang noch deine Startseite ist, erscheint sie dort). Jeder Eintrag hat Datum, Art, Richtung, Person und Betreff, den Grund (private Adresse, unbekannte Domain, mehrere passende Firmen), den eingeklappten Text und ein Formular für **Bei Firma erfassen** (ein Firmen-Slug oder -Name, Rechtsformen wie GmbH ignoriert, sonst die Firma mit der Domain der Mail; ein Name, der beides nicht findet, legt eine neue Firma an, mit der Domain der Mail als Website, außer es ist eine private Adresse; der Kontakt wird über die E-Mail gefunden, sonst bekommt ein gleichnamiger Kontakt die E-Mail, sonst wird er angelegt) oder **Verwerfen** (gemerkt in `inbox/discarded.tsv`). Die Zahl steht auf Start in der Navigation. Der Importstatus und die Knöpfe **Jetzt importieren** stehen unter Einstellungen, BCC-Erfassung und Kalender; das rote `!` bei Einstellungen bedeutet, dass der letzte Import fehlgeschlagen oder zwei Tage alt ist, und springt zu dem, der den Fehler hat.

## Dateien und IDs {#files-and-ids}

`companies/<slug>/interactions/<id>.md` mit der ID `YYYY-MM-DDTHHMM-<channel>-<direction>-<contact-slug or company>` (eine Kollision bekommt `-2`, `-3`). Der Commit ist `interaction: <company> <channel> <direction> <contact> <date>`.

Verwandt: [Nachrichten](/help/messages), [Firmen](/help/companies), [Kontakte](/help/contacts), [Einstellungen](/help/settings), [Datenformat](/help/data-format)
