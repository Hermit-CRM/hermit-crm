# Kontakte

`/contacts` listet jede Person über alle Firmen; eine Kontaktseite enthält die Felder, die Interaktionen dieser Person, Notizen und einen Knopf, der Akquise für sie öffnet.

## Die Tabelle {#the-table}

Spalten: Name, Firma, Titel, E-Mail (ein mailto-Link), Telefon (ein [Anruf-Link](/help/contacts#call) pro Nummer), LinkedIn, letzter Kontaktpunkt und Anzahl Interaktionen, mit einem Filter-Bedienelement pro Spalte und Sortierpfeilen. Das Suchfeld findet Name, E-Mail, Titel und Firma.

## Die Kontaktseite {#the-contact-page}

`/companies/<slug>/contacts/<contact-slug>` hat drei Spalten, wie die [Firmenseite](/help/companies#the-company-page): links die Person, in der Mitte, was passiert ist und was geplant ist, rechts ihre Firma.

**Links: die Person.**

- Die Kopfkarte: Name, Titel bei der Firma, die Stufe- und Rollen-Abzeichen, dann **Anrufen** (unten), **Aufs Handy speichern** (unten), **Akquise erzeugen** (unten), LinkedIn und **Anreichern**, wenn eine KI-CLI verfügbar ist.
- **Details**, schreibgeschützt: Titel, Rolle (`champion`, `decision-maker`, `influencer`, `gatekeeper` oder keine), E-Mail (klein geschrieben gespeichert, mit Kopieren-Knopf), Telefon, LinkedIn, Entwurfssprache und deine eigenen Felder. **Bearbeiten** öffnet sie in einem Formular; Vor- oder Nachname ist Pflicht. Es gibt kein Notizfeld: was du über eine Person weißt, ist eine **Notiz** in ihrer Aktivität.
- **Mehr**, zugeklappt, am Fuß: **Abgemeldet**, **Zusammenführen** eines anderen Kontakts derselben Firma in diesen (nur wenn die Firma mehr als einen Kontakt hat), **Kontakt löschen** (fragt zuerst; seine Interaktionen bleiben bei der Firma mit geleertem Kontakt, und Git behält die Historie der Datei), dann Slug und Daten.

**Mitte: Aktivität.**

- Drei Fakten oben: der letzte Kontaktpunkt, wer auf wen wartet, und der Verlauf in Zahlen.
- **Notiz hinzufügen**, **Interaktion erfassen** (die Person ist fest), **Aufgabe hinzufügen**, und **Firmennotiz hinzufügen** für eine Notiz über die Firma als Ganzes.
- **Anstehend**: nur die offenen Aufgaben dieser Person, fälligste zuerst, mit einer Antwort, die du ihr schuldest, ganz oben. Die Firmenseite hat alle.
- **Aktivität**: die Interaktionen und erledigten Aufgaben dieser Person, plus die Notizen über die ganze Firma (markiert mit **Firma**), neueste zuerst unter einer Überschrift pro Monat, mit einem Filter pro Art wie auf der Firmenseite. **Alle bei** der Firma erweitert sie auf die Aktivität der ganzen Firma; Einträge über jemand anderen nennen diese Person. Der Chip mit dem Vornamen der Person verengt sie wieder.

**Rechts: die Firma.**

- **Firma**: ihr Name (ein Link), Stufe, Einzeiler, Website, LinkedIn, Land und letzter Kontaktpunkt.
- **Abschluss**: die Stufe (hierher verschieben; du bleibst auf dieser Seite), Tage in der Stufe und der Wert pro Monat.
- **Personen bei** der Firma: die anderen, mit ihren Titeln, und **Neuer Kontakt**.
- **Dateien**: der Kundenordner der Firma (siehe [Kundenordner](/help/companies#client-folders)), dann die Dateien, die an den Notizen dieser Person hängen.

Neue Kontakte kommen vom Link Neuer Kontakt auf der Firmenseite (`/companies/<slug>/contacts/new`), aus Import im Kontaktmodus, und aus den BCC- und Kalender-Importen (eine neue Person bei einer Firma, deren Domain bekannt ist).

## Anrufen {#call}

Drück **Anrufen** auf einer Kontaktseite, und ein Menü öffnet sich mit jeder Telefonnummer, die für diese Person hinterlegt ist, und für ihre Firma, wenn sie eine hat. Klick auf eine Nummer, um sie anzurufen.

Hermit stellt den Anruf nicht her: dein eigenes Telefon tut es. Die Person, die du anrufst, sieht deine eigene Nummer, kann dich darauf zurückrufen, und der Anruf kostet, was dein Telefontarif sagt. Nichts läuft über Hermit oder jemand anderen, und es gibt kein Konto einzurichten.

**Wie die Nummer zu deinem Telefon kommt.** Wähle eines unter **Gerät** im Menü, oder in den [Einstellungen](/settings#calling):

- **Dieses Gerät**: die Nummer ist ein `tel:`-Link. Auf einem Mac öffnet er FaceTime, das über dein iPhone anruft, sobald beide dafür eingerichtet sind (siehe [unten](/help/contacts#iphone-calls-not-available-on-a-mac)). Jede andere Telefon-App, die Anruf-Links versteht, funktioniert auch. Auf einem Telefon öffnet er die Wählapp; sonst ist nichts nötig. Der Browser fragt zuerst, ob er die App öffnen darf.
- **Mein Telefon (QR-Code)**: jede Nummer klappt einen Code auf. Richte die Kamera deines Telefons darauf und tippe die Nummer an, die es anbietet. Jedes Telefon mit Kamera funktioniert, und es muss Hermit nicht erreichen können.
- **Eine andere App**: ein Link, den deine Anruf-App dokumentiert, mit `{number}` oder `{digits}` an der Stelle der Nummer (zum Beispiel `sip:{number}`), eingestellt unter Einstellungen > Anrufen.

**Mehrere Nummern.** Ein Telefonfeld kann mehr als eine Nummer enthalten. Setz ein Komma, ein Semikolon, `|` oder einen Zeilenumbruch dazwischen, und eine Bezeichnung vor die Nummer mit einem Doppelpunkt oder nach ihr in Klammern: `mobile: +49 30 23125 111; office: +49 30 23125 222` oder `+44 20 7946 0123 (direct)`. Jede Nummer bekommt ihre eigene Zeile im Menü, und der Abschnitt Details zeigt jede als Link.

**Kein Ländercode.** Eine Nummer ohne Ländercode (`030 23125 222`) wird so gewählt, wie sie geschrieben ist, und ihre Zeile sagt, dass dein Telefon sie als lokale Nummer wählt: das erreicht nur die richtige Person, wenn du im selben Land bist. Um es zu beheben, bearbeite den Kontakt und schreib die Nummer mit ihrem Ländercode (`+49 30 23125 222`). Hermit errät nie einen.

**Firmennummern.** Eine Firma hat kein eigenes Telefonfeld. Leg ein Firmenfeld mit dem Schlüssel `phone` in den [Einstellungen](/settings#fields) an, und ihre Nummern erscheinen im Menü unter dem Namen der Firma.

**Nach dem Klick** schaltet das Formular Interaktion erfassen auf der Seite auf einen ausgehenden Anruf um, mit ausgefülltem Betreff („Called +44 20 7946 0123“) und sichtbarem Anrufergebnis und Anruftyp, und der Cursor springt in die Notizen. Tippe, während du sprichst, wähl das Ergebnis, wenn du auflegst, und drück Speichern. Erfasst wird nichts, bevor du das tust. Mit dem QR-Code nutze **Diesen Anruf erfassen** neben der Nummer; **Anruf ohne Wählen erfassen** öffnet dasselbe Formular.

**Aus einer Liste.** Die Telefonspalte der Kontakttabelle und der Kontakte auf einer Firmenseite enthält dieselben Nummern als Links: ein Klick ruft an, so wie du es unter Gerät eingestellt hast. Mit dem QR-Code öffnet der Klick die Seite der Person mit bereits geöffnetem Anruf-Menü, da eine Tabellenzeile keinen Platz für einen Code hat. Ein Anruf, den du aus einer Liste startest, wird auf der Seite der Person erfasst, wie jeder andere.

**Anruf von.** Hinterlege deine eigenen Nummern in den [Einstellungen](/settings#calling), und das Menü zeigt, von welcher du anrufst. Bei mehr als einer wähl die, die du gerade nutzt; der Betreff des Anrufs, den du erfasst, sagt dann, welche Leitung es war („Called ... from mobile“). Hermit setzt die Rufnummer nicht: das ist das Telefon, mit dem du wählst.

### „iPhone Calls Not Available“ auf einem Mac {#iphone-calls-not-available-on-a-mac}

Wenn FaceTime sich öffnet und macOS **iPhone Calls Not Available** sagt: „Your iPhone is not configured to allow calls using this Mac“, dann hat der Anruf-Link funktioniert. Die Meldung kommt von macOS, nicht von Hermit: FaceTime konnte dein iPhone nicht für den Anruf nutzen. So behebst du es:

1. **Auf dem iPhone**: öffne Einstellungen > Apps > Telefon > Anrufe auf anderen Geräten, schalte **Allow Calls on Other Devices** ein und aktiviere diesen Mac in der Liste darunter. Der Wortlaut kann zwischen iOS-Versionen etwas abweichen; bei älteren steht es unter Einstellungen > Telefon.
2. **Auf dem Mac**: öffne FaceTime > Einstellungen und hake **Anrufe vom iPhone** an.

Es funktioniert überhaupt nur, wenn:

- das iPhone und der Mac am selben Apple Account angemeldet sind;
- beide im selben WLAN sind (der Mac darf in diesem Netz per Ethernet verbunden sein);
- das iPhone in der Nähe ist (Apple sagt etwa 10 Meter) und einen aktiven Mobilfunktarif hat;
- ein Mac ohne eingebautes Mikrofon ein Headset oder Mikrofon angeschlossen hat.

Apples eigene Schritte stehen auf [seiner Support-Seite zu Telefonanrufen auf einem Mac](https://support.apple.com/en-us/102405).

Der Ausweg: schalte **Gerät** im Anruf-Menü auf **Mein Telefon (QR-Code)** um. Dein Telefon scannt den Code und ruft von dort an, und nichts davon ist nötig.

## Aufs Handy speichern {#save-to-phone}

Drück **Aufs Handy speichern** auf einer Kontaktseite und richte die Kamera deines Telefons auf den Code. Tippe an, was das Telefon anbietet, und speichere den neuen Kontakt. Dein Telefon muss Hermit nicht erreichen, und nichts wird irgendwohin gesendet: der Kontakt steckt im Code auf deinem Bildschirm.

- Der Code enthält Namen, Firma, Titel, Telefonnummer, E-Mail und LinkedIn-Adresse des Kontakts, soweit hinterlegt. Notizen, Aufgaben, Interaktionen und deine eigenen Felder kommen nie hinein.
- Ein Kontakt ohne Telefonnummer lässt sich trotzdem speichern; das Panel bietet an, die Nummer zuerst hinzuzufügen.
- Das Telefon behält seine eigene Kopie: eine Änderung, die du später in Hermit machst, erreicht es nicht. Um es zu aktualisieren, scanne den Code erneut und füge die Angaben, wenn dein Telefon es anbietet, dem Kontakt hinzu, den du schon hast.
- Sehr lange Angaben (mehr als ein paar Tausend Zeichen) passen nicht in einen Code; das Panel sagt es.

## Kontakt halten {#keep-in-touch}

Das Wiedervorlage-Radar und die Liste der Firmen ohne Kontakt handeln von Abschlüssen. **Kontakt halten**, die letzte Gruppe der [Heute-Liste](/help#today) auf Start, handelt von allen anderen: Personen, mit denen du seit `keep_in_touch_days` Tagen nicht gesprochen hast (Standard 180, etwa sechs Monate), die nicht in einem offenen Abschluss sind. Am längsten Funkstille zuerst, eine Zeile pro Firma mit ihren Personen; **Alle anzeigen** auf Start listet jede Zeile, und `hermitcrm keep-in-touch` (und das Werkzeug `keep_in_touch` für einen KI-Client) gibt sie ebenfalls aus.

- **Letzter Kontaktpunkt** ist die letzte für diese Person erfasste Interaktion, in beide Richtungen: eine E-Mail, eine Nachricht, ein Anruf oder ein Meeting. Notizen zählen nicht, und auch keine Interaktion, die für die Firma ohne Person erfasst wurde.
- **Ausgelassen**: Personen bei einer Firma in einer offenen Stufe (prospect, engaged, discovery, offer, oder was deine offenen Stufen sind), sodass die Liste Kunden, verlorene und ausgeschlossene Abschlüsse und geparkte Firmen enthält; alle mit dem Tag `do-not-contact`, bei der Firma oder bei der Person; Personen, mit denen du nie eine Interaktion hattest; und das Beispielkonto.
- Erfasst du etwas mit einer Person, fällt sie von der Liste.
- Ändere die Schwelle in `config.toml` (`keep_in_touch_days = 90`), verschiebe oder verstecke den Abschnitt mit `layout.toml` (`keep-in-touch`, siehe [Mach es zu deinem: Layout](/help/adjust-layout)).

## Aufgaben {#tasks}

**Anstehend** auf der Kontaktseite listet die Aufgaben, die du dieser Person schuldest, mit **Bearbeiten**, **Erledigt**, **Löschen** und einem Formular zum Hinzufügen. Eine abgehakte Aufgabe wandert in ihre Aktivität. Ihre Aufgaben erscheinen auch bei Anstehend der Firma, und wenn eine davon die zuerst fällige Aufgabe der Firma ist, nennen die Firmenliste und das Board sie den nächsten Schritt der Firma.

## Akquise erzeugen {#generate-outreach}

Der Knopf **Akquise erzeugen** in der Aktionszeile öffnet [Akquise](/help/outreach) mit dieser Person bereit zum Entwerfen: Kanal, Entwurfstyp, Signal, eine Sprache, ein Feld für eine Notiz, und die Notizen, aus denen der Entwurf geschrieben wird. Nichts läuft, bis du **Entwerfen** drückst. Hat die Person schon einen offenen Entwurf, heißt der Knopf **Akquise-Entwurf öffnen** und geht zu dessen Karte.

Der Kasten **Nachrichtenentwürfe** ohne KI, der früher hier stand, ist weg; sein Signal, seine Sprachwahl und sein Notizfeld sind in dieses Panel gewandert, und was du dort schreibst, bleibt als Notizen erhalten. Die **Entwurfssprache** des Kontakts (am Kontakt eingestellt, etwa für jemand Deutschsprachiges bei einer niederländischen Firma) ist der Start des Panels, sonst die Sprache des Landes der Firma. Der Wortlaut der Antwort- und Follow-up-Vorlagen steht in `default_messages.toml` des Pakets; ein `messages.toml` im Datenordner überschreibt jeden Teil davon, und `MESSAGING.md` dort ist dein Playbook.

Verwandt: [Firmen](/help/companies), [Interaktionen](/help/interactions), [Nachrichten](/help/messages), [Zusammenführen](/help/merge)
