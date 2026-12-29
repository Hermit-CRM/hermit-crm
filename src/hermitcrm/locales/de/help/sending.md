# Senden

Sendet die E-Mail, die du auf der Seite Akquise freigegeben hast, jetzt oder über den Arbeitstag verteilt, aus einem eigenen Postfach; LinkedIn ist eine getaktete Sitzung, in der du selbst auf Senden klickst. Du gibst jede Nachricht frei.

Bisher hat der Akquise-Bot nur geschrieben und geprüft: du hast jede Nachricht in
dein Mailprogramm oder LinkedIn kopiert, und sie danach zu protokollieren
markierte den Eintrag als gesendet. Das reicht bei fünf am Tag und bricht bei
fünfzig. Der Versand fügt zwei Dinge hinzu, beide aus, bis du sie einschaltest,
und keines davon schreibt etwas, das du nicht freigegeben hast.

## Einrichten (etwa 30 Minuten, einmal) {#set-it-up-about-30-minutes-once}

1. **Ein separates Postfach.** Nutze ein Postfach auf einer eigenen Domain (zum
   Beispiel `sam@try-example.com`, nicht deine Hauptadresse). Cold Email kann den
   Ruf der Domain schädigen, von der sie gesendet wird; eine eigene hält deine
   Hauptdomain sicher. Gib der neuen Domain SPF, DKIM und DMARC (ein DMARC-Eintrag
   mit `p=none` reicht bei diesem Volumen).
2. **Ein App-Passwort.** Mit Gmail oder Google Workspace: schalte die
   2-Faktor-Authentifizierung ein und erstelle dann ein App-Passwort namens
   „Hermit CRM“ (<https://myaccount.google.com/apppasswords>). Ein
   Workspace-Admin kann App-Passwörter abschalten, und ein geändertes Kontopasswort
   macht sie ungültig. Nur Gmail und Google Workspace sind getestet; iCloud und
   Fastmail sollten funktionieren; Microsoft hat die Passwort-Anmeldung
   abgeschaltet, also Outlook.com und Microsoft 365 nicht.
3. **Einstellungen > E-Mail & Kalender > Versand.** Wähle den Anbieter, die
   Sendeanschrift und das App-Passwort (im Schlüsselbund oder `.secrets.toml`
   aufbewahrt, nie in `config.toml`), setze das Häkchen bei **Versand ist an**, drücke **Test an
   mich senden** (ein falsches Passwort zeigt die genaue Antwort des Servers), dann
   **Geplanten Versand einschalten**. Ein App-Passwort deckt den Versand und die
   Antwortprüfung ab. (Ein leerer IMAP-Server schaltet die Antwortprüfung, die
   Gesendet-Prüfung und den Bounce-Scan aus: dann lässt sich ein Versand, der
   mittendrin aufhörte, nicht in Gesendet nachschlagen, also nutze das nur, wenn
   dein Anbieter kein IMAP hat.)
4. **Ein Abmeldehinweis** (wahlfrei). Wenn dein Playbook `opt_out:` in
   `MESSAGING.md` setzt, einen Satz oder einen pro Sprache, trägt ein kalter
   Erstkontakt ihn, und eine eingeplante Mail wird zurückgehalten, wenn er
   herausbearbeitet wurde. Ohne ihn wird nichts hinzugefügt und nichts geprüft.
   Die Taste **Abgemeldet** und die Sperrliste funktionieren in beiden Fällen.
5. **Energieeinstellungen.** Der Mac darf während des Fensters nicht am Strom
   schlafen: launchd läuft nicht, während er schläft. `hermitcrm doctor` liest die
   Einstellung und warnt; es ändert sie nie.

## Was er tut {#what-it-does}

Auf dem Tab Bereit hat jede E-Mail-Karte **Jetzt senden** und **Zeitplan**, und
**Alle freigegebenen E-Mails einplanen** zeigt die vorgeschlagenen Zeiten zuerst
und bittet dich um Bestätigung. Eine eingereihte Karte sagt, wann sie rausgeht („geht
raus Di 20. Okt, 09:47“); der Tab **Geplant** listet sie mit **Ausplanen**, **Jetzt
senden** und **Nach vorn**. Die Leiste oben auf der Seite zeigt den heutigen Stand
gegen die Grenze, den nächsten Versand und **Pausieren**, den Not-Aus: ein Klick,
wirksam ab dem nächsten Takt.

Ein Job (`hermitcrm send due`, alle 3 Minuten) sendet **eine** eingereihte E-Mail pro
Lauf. Vor jedem Versand prüft er noch einmal:

- der Versand ist an, nicht pausiert, innerhalb des Fensters, unter der heutigen
  Grenze, und der letzte Versand war mindestens den Mindestabstand her;
- der Text ist noch genau der, den du freigegeben hast (eine Änderung auf der Seite
  oder von Hand in der Datei setzt ihn auf Bereit zurück). Eine Datei, die von Hand
  oder von einem Agenten auf `queued` gesetzt wurde, ohne **Zeitplan** zu drücken,
  wird genauso zurückgehalten und geht auf Bereit zurück („sie wurde in der App nie
  eingeplant“); **Jetzt senden** sendet sie trotzdem;
- der Kontakt hat eine E-Mail-Adresse, die nicht auf der Sperrliste steht, und die
  Firma ist noch offen und nicht „Nicht kontaktieren“;
- **niemand dort hat dir geschrieben**, seit du sie freigegeben hast: im CRM und im
  Sendepostfach selbst (eine IMAP-Suche, nur wenn ein Eintrag gerade rausgehen
  soll). Wenn doch, geht sie mit „sie haben dir am 16. Okt geschrieben“ auf Bereit
  zurück. Eine Abwesenheitsnotiz zählt nicht. Bei der Post einer Sequenz zählt auch
  eine Antwort von irgendwem im Thread ihrer früheren Mails;
- die Prüfungen bestehen noch, und wenn dein Playbook einen Abmeldehinweis hat,
  trägt ein kalter Erstkontakt ihn noch.

Nichts wird stillschweigend verworfen: was einen Eintrag zurückhält, setzt ihn mit
dem Grund auf den Tab Bereit zurück.

### Der Takt {#the-spacing}

Wie viele am Tag, und wann:

| Einstellung | Standard | Bedeutung |
|---|---|---|
| `send_window`, `send_days` | `08:30-17:30`, Mo-Fr | wann Post rausgehen darf, in deiner Zeitzone |
| `send_daily_cap` | 50 | höchstens so viele pro Tag, nach der Rampe |
| `send_ramp` | `[10, 20, 30, 40]` | die Grenze für Woche 1, 2, 3..., gezählt ab dem ersten Versand |
| `send_min_gap_minutes` | 3 | die kürzeste Zeit zwischen zwei Sendungen |
| `send_company_gap_hours` | 24 | zwei Kontakte bei einer Firma (oder einer E-Mail-Domain) gehen einen Tag auseinander raus |
| `send_grace_minutes` | 10 | der früheste Platz nach Zeitplan, damit ein Fehler rückgängig gemacht werden kann |
| `send_overdue_minutes` | 20 | später als das wird ein Eintrag neu geplant, nie in einem Schwall gesendet |
| `send_attachment_max_mb` | 10 | alle Dateien einer E-Mail zusammen, in MB (1 bis 25); siehe „Dateien“ unten |
| `send_email_block_countries` | keine | Länder, an die nie gemailt wird (siehe unten) |
| `send_reply_scan_minutes` | 10 | wie oft das Postfach auf Antworten gelesen wird (siehe „Antworten und Abwesenheitsmails“); 0 schaltet es aus |
| `sequence_ooo_days` | 7 | wie lange eine Sequenz nach einer Abwesenheitsnotiz ohne Rückkehrdatum pausiert |

Der Abstand zwischen zwei Sendungen ist das Fenster geteilt durch die Tagesgrenze,
mal einem Faktor zwischen 0,6 und 1,4, der nur vom Eintrag abhängt (damit Seite und
Worker übereinstimmen), nie unter dem Mindestabstand: bei 50 am Tag etwa 11 Minuten,
bei 10 etwa
54. Nachfassen und Antworten auf Interesse gehen zuerst, dann
Erstkontakte in der Reihenfolge, in der sie eingereiht wurden. Ein Eintrag behält
die Zeit, die die Seite zeigte, außer er ist überfällig. Ein Mac, der zwei Stunden
geschlafen hat, plant neu, was überfällig ist, und sendet eines nach dem anderen;
er holt nie in einem Schwall auf.

**Wie viel zu viel ist.** 50 am Tag ist der Plan, erreicht von 10 am Tag in der
ersten Woche, 20 in der zweiten, 30 und 40 danach. Erhöhe `send_daily_cap` (und die
Rampe) in Schritten, nur solange Antworten halten und Bounces niedrig bleiben. Mehr
als 150 am Tag für mehr als einen oder zwei Tage hintereinander ist dringend abzuraten
(ein Postfach, das das macht, landet im Spam), also wird nach zwei Sendetagen über
150 der dritte bei 150 gehalten, egal was die Einstellung sagt. Die Einstellungen
sagen dasselbe neben dem Feld. Der Ruf, nicht die Grenze des Anbieters (Gmail
erlaubt 2.000 am Tag), ist die Decke, und eine ganz neue Domain verdient einen
langsameren Start als die Standardrampe: senke `send_ramp`, wenn du unsicher bist.

**Jetzt senden** ignoriert das Fenster und den Abstand (eine Antwort auf Interesse
sollte nicht auf einen Platz warten), zählt aber auf die heutige Grenze, läuft
durch dieselben Prüfungen und wird abgelehnt, solange der Versand pausiert ist. Es
ist für Antworten und Einzelfälle gedacht.

### Wenn es schiefgeht {#when-it-goes-wrong}

| Was passiert ist | Was es tut |
|---|---|
| Die Anmeldung wird abgelehnt (ein widerrufenes App-Passwort) | Pausiert alles (mit [mehreren Postfächern](/help/sending#several-mailboxes) nur dieses Postfach); ein rotes Banner auf jeder Seite zeigt die Worte des Servers selbst; nichts wird erneut versucht, bis ein neues **Test an mich senden** besteht |
| Das Zertifikat des Mailservers lässt sich nicht prüfen (selbstsigniert, abgelaufen oder auf einen anderen Hostnamen) | Pausiert alles mit demselben Banner, das sagt, was falsch ist; korrigiere den Hostnamen oder den Server, dann hebt ein bestehender **Test an mich senden** es auf |
| Das Tageskontingent ist überschritten | Pausiert (nur dieses Postfach, bei mehreren) bis zum nächsten Fenster, dann plant es neu |
| Ein vorübergehender Fehler (421, 450, ein Timeout, kein Netz) | Versucht es nach 15 Minuten erneut, bis zu 3 Mal, dann ist der Eintrag gescheitert. Ohne eingehenden Mailserver wird der neue Versuch stattdessen auf Bereit zurückgehalten (siehe unten) |
| Die Adresse gibt es nicht | Der Eintrag ist gescheitert und die Adresse kommt auf die Sperrliste |
| Der Server lehnt die eine Nachricht ab: zu groß (Code 552 oder „message size exceeds“), oder ein Dateityp, den er blockt | Dieser Eintrag ist mit den Worten des Servers gescheitert. Der Versand wird **nicht** pausiert und die Adresse **nicht** gesperrt: hänge weniger oder kleinere Dateien an oder sende einen Link, dann **Erneut versuchen** |
| Der Prozess endete zwischen Senden und Protokollieren | Der nächste Lauf sucht die Message-ID in Gesendet: gefunden, protokolliert er sie; nicht gefunden, sendet er mit derselben Message-ID erneut. Nie zweimal |
| Ein früherer Versuch könnte rausgegangen sein und **kein eingehender Mailserver** ist gesetzt, sodass Gesendet nicht geprüft werden kann | Der geplante Sender sendet sie nicht erneut. Der Eintrag geht mit dem Hinweis „möglicherweise rausgegangen ... schau in Gesendet“ auf Bereit zurück. Schau in deiner Mail-App in Gesendet: ist die Mail da, ist sie rausgegangen (überspringe den Eintrag); wenn nicht, drücke **Jetzt senden** |
| Hermit hielt an, nachdem es zu senden begann (Protokollieren schlug fehl, etwa eine volle Platte) | Der Eintrag geht mit „er ist möglicherweise rausgegangen. Schau in Gesendet ..., bevor du ihn erneut sendest“ auf Bereit zurück, nicht mit „konnte nicht senden“ |
| Zu viele Bounces (mehr als 3 der letzten 50, oder über 5 %) | Pausiert mit einem Banner: ein Problem der Listenqualität, prüfe, woher die Adressen kamen |

Jede Nachricht bekommt eine `Message-ID` auf deiner Sendedomain, auf den Eintrag
geschrieben und committed **bevor** sie rausgeht; ein Nachfassen oder eine Antwort
trägt `In-Reply-To` und `References`, sodass es unter der Mail, der es folgt, im
Thread liegt. Standardmäßig ist die Mail reiner Text, UTF-8, genau wie freigegeben:
kein HTML, keine Links in einem Erstkontakt (es sei denn, sein Leitfaden erlaubt
einen), kein Tracking-Pixel, kein BCC und kein List-Unsubscribe-Header (eine
Eins-zu-eins-Mail, die wie ein Newsletter aussieht, bestrafen die Filter). Nur die
[Öffnungsmessung](/help/sending#open-tracking), die aus ist, bis du sie
einschaltest, fügt eine HTML-Fassung hinzu. Sie wird einmal protokolliert, als ausgehende E-Mail mit `source: outreach`; ein späterer
BCC-Import derselben Mail fügt nichts hinzu.

### Dateien {#files}

Eine E-Mail kann Dateien tragen: auf der Akquise-Karte hat ein Entwurf oder eine
freigegebene E-Mail ein Feld **Dateien**. Wähle Dateien, zieh sie auf das Feld, füge
einen Screenshot ein, oder wähle **erneut anhängen** für eine Datei, die schon an
dieser Firma hängt (das Deck, das du letztes Mal geschickt hast). Die Dateien zu
ändern braucht einen Entwurf oder einen freigegebenen Eintrag; ein eingeplanter muss
zuerst ausgeplant werden, weil der Text, den du freigegeben hast, und die Dateien
zusammengehören: der Hash, der beim Einplanen genommen wird, deckt beide, also hält
eine später hinzugefügte, entfernte oder geänderte Datei den Eintrag mit einem
Hinweis zurück, statt etwas zu senden, was du nicht freigegeben hast. Eine Datei,
die aus dem Ordner verschwunden ist, hält ihn ebenfalls zurück. Der Hash deckt auch
die E-Mail-Adresse des Kontakts: änderst du sie nach dem Einplanen, kommt die Mail
zurück auf freigegeben und wird für die neue Adresse neu eingeplant.

Alle Dateien einer E-Mail zusammen dürfen `send_attachment_max_mb` nicht
überschreiten (Standard 10, höchstens 25), weil Mails auf dem Weg um etwa ein
Drittel wachsen und die meisten Server über 25 MB ablehnen. Die Mail hat dann den
freigegebenen Text zuerst und jede Datei danach, und die protokollierte E-Mail trägt
dieselben Dateien (keine Kopien). LinkedIn-Nachrichten können keine Dateien tragen.

Die Karte warnt, ohne dich zu stoppen, wenn der Text „attached“, „anbei“, „im
Anhang“, „in bijlage“, „ci-joint“ oder „pièce jointe“ sagt und keine Datei angehängt
ist, und wenn eine kalte **erste** E-Mail eine Datei trägt: unerwartete Anhänge sind
eines der Dinge, nach denen Spamfilter suchen, also funktioniert ein Link oder die
Datei nach ihrer Antwort zu senden meist besser.

## Bounces und Abmeldungen {#bounces-and-opt-outs}

Alle halbe Stunde, solange etwas eingereiht ist oder in den letzten drei Tagen
rausging, wird das Sendepostfach nach Zustellberichten durchsucht (von
mailer-daemon oder postmaster). Eine Adresse, die gebounced ist, kommt auf die
**Sperrliste** (`outreach/suppressed.toml`: Adresse, Grund, Datum, Eintrag), eine
Notiz kommt auf die Zeitleiste des Kontakts und der Eintrag wird markiert. Der
Planer plant eine gesperrte Adresse nie ein und der Worker sendet nie an eine. Ein
Bericht zählt nur, wenn er eine Mail nennt, die du gesendet hast (ihre Message-ID),
und die Adresse, an die sie ging: Einen Zustellbericht kann jeder schreiben, und ein
erfundener wird ignoriert. Ein Anbieter, der die Message-ID weglässt, wird auch nicht
erkannt; setze so eine Adresse von Hand auf die Liste, mit
`hermitcrm outreach opt-out company/contact`.

**Abgemeldet** (auf einer Antwort unter Antworten auf Interesse, auf der
Kontaktseite, oder `hermitcrm outreach opt-out company/contact`) setzt die Adresse
auf die Liste und überspringt jeden offenen Eintrag für diese Person. Lösche einen
Eintrag aus der Datei, um eine Adresse wieder anzuschreiben.

## Antworten und Abwesenheitsmails {#replies-and-out-of-office-mail}

Solange eine Sequenz offen ist oder eine Mail in den letzten 30 Tagen rausging,
liest der Send-Job die **neue** Post im Sendepostfach, alle
`send_reply_scan_minutes` (Alle Nachrichten, wo der Anbieter das hat, sonst den
Posteingang),
auch bei ausgeschaltetem oder pausiertem Versand. Zuerst werden nur die Kopfzeilen
gelesen. Eine Mail wird nur dann ganz geholt, wenn sie eine der eigenen Mails der
App beantwortet (ihre `In-Reply-To` oder `References`), von einem Kontakt in einer
Sequenz kommt oder in den letzten 30 Tagen angeschrieben wurde, oder ein
Zustellbericht ist. Alles andere wird nie geholt oder behalten. Deine eigene Post
wird übersprungen, ebenso Lesebestätigungen, Newsletter und andere Listenpost, und
eine Antwort im Thread von einer Kollegin auf deiner eigenen E-Mail-Domain.

- **Eine Antwort** wird auf der Zeitleiste des Kontakts als eingehende E-Mail
  protokolliert (Quelle `reply-import`, ohne den zitierten Thread), an dem Kontakt,
  an den die Mail ging, auch wenn jemand anderes bei ihrer Firma geantwortet hat.
  Eine Sequenz stoppt darauf beim nächsten Lauf. Der BCC-Import und der Scan
  protokollieren eine Mail nie zweimal, auch wenn du die Antwort an die BCC-Adresse
  weitergeleitet hast. Eine Antwort, die du von Hand getippt hast, bevor der Scan
  sie las, kann zweimal erscheinen.
- **Eine Abwesenheitsnotiz** wird nie protokolliert. Sie pausiert die aktive Sequenz
  der Person bis zu dem Rückkehrdatum, das sie nennt (auf Englisch, Deutsch,
  Niederländisch oder Französisch), oder für `sequence_ooo_days`, wenn sie keines
  nennt; die Sequenz läuft an dem Tag von selbst weiter. „Nicht mehr bei der Firma“
  pausiert sie ohne Ende: schau nach, dann setze sie fort oder stoppe sie. Dieselbe
  Mail pausiert eine Sequenz nie zweimal, und sie macht nie eine Pause rückgängig,
  die du selbst gemacht hast. Ein Betreff, der mit `Re:` oder `AW:` beginnt, ist ein
  Mensch, keine Abwesenheitsnotiz, es sei denn, die Mail selbst sagt, dass sie eine
  automatische Antwort ist.
- **Ein Absender, der sich nicht bestätigen lässt**, wird mit einer Zeile im Protokoll
  übersprungen, wenn die Mail keine Antwort auf eine von deinen ist: die Prüfung des
  Postfachs (`Authentication-Results`) sagt, dass der Absender gefälscht sein kann.
- **Ein Bounce** wird wie in „Bounces und Abmeldungen“ oben behandelt.

Eine abgelehnte Anmeldung pausiert den Versand, wie ein Versand es tut; jeder andere
Fehler ist eine Zeile im Sendeprotokoll und wartet auf das nächste Intervall; eine
Nachricht, die der Server nicht herausgibt, wird mit einer Zeile übersprungen.
`hermitcrm doctor` sagt, wenn Antworten nicht gelesen werden und warum (kein
IMAP-Server, der Send-Job nicht installiert, eine abgelehnte Anmeldung, der Scan
ausgeschaltet), warnt, wenn die Abrufe eine Weile gescheitert sind, und warnt, wenn
dem Postfach der Ordner Alle Nachrichten fehlt: eine Antwort, die du vor dem Scan
aus dem Posteingang verschiebst, bleibt dann ungesehen.
`send_reply_scan_minutes = 0` schaltet den Scan aus; die Prüfung kurz vor jedem
Versand sucht trotzdem nach Post von diesem Kontakt, und eine Antwort stoppt eine
Sequenz dann, sobald sie protokolliert ist (von Hand oder durch den BCC-Import).

## Sequenzen {#sequences}

Eine Sequenz sendet mehrere Schritte an eine Person über Arbeitstage: E-Mails,
Anrufe, LinkedIn- und WhatsApp-Nachrichten und Aufgaben. Ihre automatischen E-Mails
gehen über den hier beschriebenen Versand raus, nachdem du ihre Texte freigegeben
hast. Wie man eine schreibt, aufnimmt, prüft und stoppt, steht auf
[Sequenzen](/help/sequences).

## Sequenzschritte, die deine sind {#sequence-steps-that-are-yours}

Die Schritte, die eine Sequenz dir überlässt (ein Anruf, eine Aufgabe, eine
WhatsApp-Nachricht, ein LinkedIn-Schritt, eine manuelle E-Mail), erscheinen auf
Heute unter **Fällige Sequenzschritte**. Was jede Zeile anbietet, steht auf
[Sequenzen](/help/sequences#steps-that-are-yours).

## Mehrere Postfächer {#several-mailboxes}

Ein Postfach sendet etwa 50 am Tag, bevor es anfängt, wie ein Massenversender
auszusehen. Um mehr zu senden, sende aus mehreren: **Einstellungen > Versand >
Postfächer** ([/settings/mailboxes](/settings/mailboxes)). Ohne Liste ändert sich
nichts: Post geht aus den Versand-Einstellungen raus, wie bisher. Mit Liste hat
jedes Postfach seine eigene Adresse, also wird `send_from` nicht gebraucht.

**Ein Postfach** ist eine Adresse, von der Post rausgehen kann, mit ihrem eigenen
App-Passwort (ein Gmail- oder Google-Workspace-Postfach, am besten auf einer eigenen
Domain), ihrer eigenen Tagesgrenze und Rampe, und ihrem eigenen **Pausieren**. Das
Fenster, die Tage, die Abstände zwischen Sendungen und die Länder, an die du nie
mailschickst, sind die Versand-Einstellungen, für alle zusammen. Jedes Postfach wird
auf Antworten und Bounces gelesen, wie ein einziges Postfach es wurde.

**Eines hinzufügen.** *Postfach hinzufügen*: eine ID (ein kurzer Name wie `kim`),
die Adresse, das App-Passwort und die Server, wenn sie nicht die von Gmail sind.
Drücke **Testen** in seiner Zeile: es meldet sich an und sendet dir eine Zeile von
dieser Adresse. Das erste Postfach startet aus deinen Versand-Einstellungen, sodass
die Adresse, von der du heute sendest, Postfach eins wird. Jede Adresse muss eine
deiner Adressen sein (die Einstellungen fügen sie hinzu). Das Passwort wird im
Schlüsselbund oder in `.secrets.toml` aufbewahrt, eines pro Postfach, nie in
`config.toml`.

**Der Erbe.** Das erste Postfach ist als *Erbe* markiert. Post, die kein Postfach
nennt, geht aus ihm raus: eine einzelne E-Mail von der Akquise-Seite, Post, die du
vor der Liste freigegeben hast. Um ein anderes zum Erben zu machen, hake *Dies zum
Erben machen* an ihm an; das wird abgelehnt, solange Post wartet, die kein Postfach
nennt, weil sie dann aus dem neuen Erben ginge.

**Vor der Liste gesendete Post** ging aus dem Konto der Versand-Einstellungen. Das
Postfach auf diesem Konto (dieselbe Anmeldung und derselbe SMTP-Server) behält
seinen Zähler und seine Rampe, sodass eine Liste zu einem Ordner hinzuzufügen, der
schon sendet, die Rampe nicht neu startet, und es wird nach Antworten darauf
gefragt. Ein neues Postfach startet seine eigene Rampe in Woche 1. Wenn kein
Postfach dieses Konto ist, zählt die alte Post für keines Postfachs Grenze oder
Rampe, aber sie hält Post an dieselbe Firma immer noch auseinander, und ein
Nachfassen darauf geht vom Erben als neuer Thread raus.

**Der Pool.** Postfächer gehören zu einem Pool, `main`, wenn du keinen anderen
nennst. Eine Sequenz sendet aus den Postfächern ihres Pools (`pool = "..."` in
`sequences.toml`, standardmäßig `main`), sodass eine Sequenz für einen Markt ihre
eigenen Postfächer nutzen kann.

**Eine Firma, ein Postfach.** Wenn du eine Aufnahme freigibst, wird sie an ein
Postfach gebunden, und alle ihre E-Mails gehen aus dieser Adresse:

- das Postfach der anderen laufenden (aktiven oder pausierten) Aufnahme der Firma,
  sonst das Postfach, das zuletzt an die Firma geschrieben hat, wenn es senden darf;
- sonst das Postfach des Pools mit der wenigsten Post, die für die nächsten sieben
  Tage geplant ist, für seine Grenze.

Ein Postfach, das nicht senden kann (pausiert, eine abgelehnte Anmeldung), wird
übergangen. Wenn keines des Pools senden kann, wird die Aufnahme trotzdem gebunden
und wartet unter *Braucht dich*; nur ein Pool ganz ohne Postfach lehnt die Freigabe
ab.

Wo es entschieden wird, sagt die Seite es, bevor die Mail rausgeht: „Von
kim@example.com (Postfach b)“ auf der Akquise-Karte einer eingereihten oder
freigegebenen E-Mail mit einem Postfach, auf der Seite der Aufnahme, und in
`hermitcrm sequence reapprove`. Eine Aufnahme, die auf Prüfung wartet, sagt „Von:
gewählt, wenn du freigibst (Pool main)“.

Ein Nachfassen geht aus dem Postfach, das die Mail gesendet hat, der es folgt, auch
außerhalb einer Sequenz; eine Antwort auf ihre Antwort geht aus dem Postfach, das
zuletzt an diese Person geschrieben hat (sonst an ihre Firma, sonst der Erbe). Post
geht nie von sich aus aus einer anderen Adresse raus: kann ihr Postfach nicht senden,
wartet sie.

**Vor der Liste freigegebene Post.** Bei ihrem ersten Lauf nach dem Hinzufügen der
Liste bindet der Send-Job jede E-Mail, die freigegeben, aber nicht gesendet ist, an
das Postfach, aus dem sie ginge (der Erbe, oder das Postfach ihres Threads), und die
Aufnahmen mit ihr, in einem Commit („send: pinned 3 queued mails to their
mailbox“). Eine Sequenz, die lief, läuft aus der Adresse weiter, die sie gestartet
hat.

**Wenn ein Postfach stoppt.** Eine abgelehnte Anmeldung oder ein volles
Tageskontingent pausiert nur dieses Postfach; die anderen senden weiter. Das rote
Banner nennt das Postfach und die Worte seines Servers, die Akquise-Leiste hat ein
*Fortsetzen* dafür, und ein bestehender **Test** hebt eine Anmeldepause auf. Seine
Aufnahmen erscheinen unter *Braucht dich* („wartet auf Postfach kim: ...“) mit
**Verschieben**. Ein Problem in der Liste selbst (zwei Postfächer mit einer
Anmeldung, kein Erbe, eine Adresse, die nicht deine ist) stoppt den ganzen Versand
mit einer schlichten Zeile, bis es behoben ist; Antworten werden weiter gelesen.

**Verschieben.** *Verschieben* auf der Karte einer laufenden oder pausierten
Aufnahme (oder `hermitcrm sequence move ID --mailbox M`) bindet sie an ein anderes
Postfach ihres Pools. Ihre nächste E-Mail startet dann einen neuen Thread aus der
neuen Adresse, also lies und gib ihre Texte erneut frei. Wenn ein Versand aus dem
alten Postfach auf halbem Weg rausgegangen sein könnte, schaut Verschieben zuerst in
den Ordner Gesendet dieses Postfachs; wenn es das nicht kann, hake *Ich habe geprüft*
auf der Seite an, nachdem du selbst nachgesehen hast (auf der Kommandozeile
`--checked`, gefolgt vom Code, den sie ausgibt).

**Pausieren und Entfernen.** *Pausieren* lässt die Post eines Postfachs warten; es
wird weiter auf Antworten gelesen. *Entfernen* wird abgelehnt, solange eine Aufnahme
daran gebunden ist oder seine Post noch nicht gesendet ist (verschiebe die
Aufnahmen, oder warte, bis die Post gesendet ist, oder überspringe sie), für den
Erben, solange es andere gibt, und 30 Tage nach seinem letzten Versand, damit
Antworten darauf noch gelesen werden: pausiere es stattdessen. Das letzte Postfach zu
entfernen entfernt die Liste: Post geht wieder aus den Versand-Einstellungen raus.

**Was doctor zeigt.** `hermitcrm doctor` hat eine Zeile pro Postfach: seine Adresse,
den heutigen Stand gegen seine Grenze, seine Rampenwoche, und ok oder warum es
pausiert ist; dann, ob sein Passwort gespeichert ist und, solange eine Sequenz offen
ist, ob Antworten daraus gelesen werden. Mit `--online` meldet es sich bei jedem an
und schlägt die SPF-, DMARC- und DKIM-Einträge jeder Sendedomain nach (es braucht
`dig`; DKIM nur für Googles Selector, und `gmail.com` wird übersprungen).

**Grenzen.**

- Ein Postfach, das du von Hand aus `config.toml` nimmst, wird nicht mehr auf
  Antworten gelesen. Entferne es auf der Seite, die wartet, bis seine Antworten da
  sind.
- Ein leerer SMTP- oder IMAP-Server auf der Seite bedeutet den aus dem Versand. Um
  ein Postfach vom Lesen abzuhalten, bearbeite `config.toml` (`imap_host = ""`). Ein
  Postfach, das nicht gelesen wird, wird nicht nach Antworten gefragt, bevor ein
  anderes Postfach an dieselbe Person schreibt; eines, dessen Anmeldung pausiert
  ist, schon, damit die Post wartet, bis sie gelesen werden kann.
- Eine Tagesgrenze oder eine Rampe gleich dem Versand-Wert wird nicht für das
  Postfach geschrieben, also folgt es dem Versand-Wert, wenn der sich ändert. Schreib
  eine andere Zahl, um es festzulegen.
- Die Seite weigert sich, die Adresse, die Anmeldung oder die Server eines Postfachs
  zu ändern, solange es Post unterwegs hat (füge stattdessen ein neues Postfach hinzu
  und verschiebe). Die E-Mail einer Sequenz ist mit der Von-Adresse ihres Postfachs
  freigegeben, also wird sie nach einer Änderung von `from` in `config.toml` von Hand
  zurückgehalten, bis du sie erneut freigibst. Nicht abgedeckt: Post, die eine frühere
  Version freigegeben hat (bis sie erneut freigegeben ist), der Anzeigename, die
  Anmeldung und die Server, Post außerhalb einer Sequenz, und `send_from` ohne
  Postfach-Liste.
- `hermitcrm sequence move --checked` braucht den Code, den es ausgibt, damit eine
  Prüfung nicht versehentlich übersprungen werden kann.

## LinkedIn {#linkedin}

LinkedIns Nutzervereinbarung (8.2) verbietet automatisches Senden, und ein
eingeschränktes Konto ist für immer verloren, also sendet Hermit nie auf LinkedIn.
Die **LinkedIn-Sitzung** auf der Akquise-Seite stellt dir jeweils einen freigegebenen
Kontaktpunkt hin:

1. **Sitzung starten.** Zähler oben: Einladungen heute 0/20, die letzten 7 Tage
   0/80, Nachrichten heute 0/40, diese Sitzung 0/10.
2. Eine Karte zeigt die Person und den Text (eine Einladungsnotiz bis 300 Zeichen,
   eine Nachricht bis 600). **Profil öffnen & kopieren** kopiert den Text und öffnet
   ihr Profil in einem neuen Tab. Du klickst Vernetzen, Notiz hinzufügen, einfügen,
   Senden.
3. Zurück auf der Karte: **Gesendet** protokolliert eine ausgehende
   LinkedIn-Nachricht mit dem genauen Text; **Schon vernetzt** macht aus der Karte die
   Nachricht, die auf die Notiz gefolgt wäre; **Konnte nicht senden** fragt nach dem
   Grund (Profil weg, LinkedIns Meldung zum Wochenlimit, etwas anderes). Die Meldung
   zum Wochenlimit pausiert Einladungen, bis der 7-Tage-Zähler sinkt.
4. Die nächste Karte schaltet nach einem Countdown von 45–120 Sekunden frei, der
   variiert. Nach 10 Kontaktpunkten ist die Sitzung fertig und die nächste kann zwei
   Stunden später starten.

Die Warteschlange sind Antworten und Nachfassen an Leute, mit denen du schon redest,
dann Einladungsnotizen, dann Nachrichten an Leute, die angenommen haben. Gesendete
Einladungen warten unter **Wartet auf Annahme**; **Angenommen** bringt die Nachricht
der Person in die Warteschlange. Eine Einladung, die 21 Tage aussteht, bekommt eine
Erinnerung, sie zurückzuziehen: viele ausstehende Einladungen zählen gegen das
Konto.

Der LinkedIn-Schritt einer Sequenz ist an seinem Tag eine Karte hier, älteste zuerst,
gegen dieselben Grenzen gezählt. Ist die Grenze erreicht, wartet er; nach drei
Arbeitstagen überspringt die Sequenz ihn und geht weiter. Bei der Einladungsnotiz
einer Sequenz überspringt **Schon vernetzt (überspringt diesen Schritt)** den
Schritt, wenn danach keine Nachricht zu senden ist; ein späterer
LinkedIn-Nachrichtenschritt geht trotzdem. Die Nachrichtenkarte einer Sequenz hat
**Nicht vernetzt**, was diesen Schritt überspringt. Markiere **Angenommen**, wenn sie
annehmen: ein späterer Nachrichtenschritt braucht das. Für eine pausierte oder
gestoppte Sequenz erscheint nie eine Karte. Realistisches Volumen sind etwa 20
Einladungen und 30-40 Nachrichten an Kontakte am Tag. 50-100 Einladungen am Tag sind
mit keiner Methode verfügbar.

## Länder {#countries}

Deutsches und österreichisches Recht (UWG §7(2) Nr. 2, TKG §174) verlangt vorherige
Einwilligung für Werbe-E-Mail, auch von Firma zu Firma, und ein Abmeldehinweis behebt
das nicht. Das Vereinigte Königreich und die Niederlande sind bei B2B lockerer. Das
ist keine Rechtsberatung. `send_email_block_countries` (Einstellungen > Versand >
Diese Länder nie anschreiben) hält die Firmen eines Landes aus der Warteschlange; die
Karte schlägt dann LinkedIn vor. Standardmäßig ist es leer: jeder Ordner entscheidet.

## Öffnungsmessung {#open-tracking}

Standardmäßig aus, und in den meisten Ordnern sollte sie aus bleiben. Ist sie an,
bekommt die E-Mail einer Sequenz eine zweite Fassung desselben Textes in HTML mit
einem 1x1-Bild darin. Lädt die Mail-App des Empfängers das Bild von deinem Relay,
notiert das Relay die Minute. Hermit fragt das Relay alle 15 Minuten nach diesen
Notizen und zeigt sie als „3-mal geöffnet, zuletzt heute 10:12“ unter der E-Mail auf
der Seite der Aufnahme, bei einem Anruf, der danach fällig ist (solche Anrufe stehen
unter Heute und unter Sequenzen > Fällig zuerst), und als Spalte *geöffnet* in den
Berichten. Eine Öffnung stoppt, startet oder überspringt nie einen Schritt.

**Einwilligung.** In der EU braucht ein solcher Pixel die Einwilligung des Empfängers
(ePrivacy-Richtlinie, Artikel 5 Absatz 3; CNIL, April 2026), und bei Kaltakquise per
E-Mail liegt sie selten vor. Du bist der Absender und entscheidest, wo das erlaubt
ist. Das ist keine Rechtsberatung.

**Unzuverlässig.** Lies die Zahlen als Hinweis, nie als Tatsache:

- Apple Mail lädt oft jedes Bild von selbst, über Apples Proxy, ob die Mail gelesen
  wird oder nicht. Diese Öffnungen zählen nicht.
- Ein Sicherheitsscanner ruft Bilder oft ab, wenn die Mail ankommt. Eine Öffnung
  weniger als volle 3 Minuten nach dem Senden zählt nicht.
- Wenn du die gesendete Kopie in deiner Mail-App ansiehst, und wenn eine Antwort sie
  zitiert, wird das Bild ebenfalls geladen: das zählt als Öffnung.
- Mail-Apps, die Bilder blockieren, zeigen nichts, also sagt „nicht geöffnet“ wenig.

**Was es braucht.** Alle vier Punkte, sonst wird nichts gemessen:

1. Einstellungen > Versand > Öffnungsmessung: „Ich verstehe“ ankreuzen, einschalten
   und je Sendedomain ein Relay angeben (`example.com = https://t.example.com`), dazu
   das Geheimnis des Relays. Das Geheimnis liegt in `.secrets.toml` oder im
   Passwortspeicher deines Systems, nie in `config.toml`.
2. `track_opens = true` bei der Sequenz in `sequences.toml`. Ein Agent darf das
   setzen; es bewirkt nichts, bis du die Messung in den Einstellungen einschaltest.
3. Die Firma des Kontakts hat ein Land, und es steht nicht unter *In diesen Ländern
   nie messen*. Die Standardliste umfasst alle EU- und EWR-Länder sowie die Schweiz
   und das Vereinigte Königreich. Eine Firma ohne Land wird nie gemessen. Die Liste
   nimmt nur ISO-Ländercodes: `EU` oder `EEA` wird abgelehnt, und ein Eintrag in
   `config.toml`, der kein Code ist, stoppt jede Messung, bis er behoben ist (doctor
   nennt ihn).
4. Die E-Mail geht von einer Sendedomain aus, die ein Relay hat.

Eine Mail, die nicht alle vier Punkte erfüllt, geht genau wie ohne Messung raus:
reiner Text, kein Bild, nirgends eine Abfrage. Manuelle E-Mails und deine Antworten an
einen Kontakt werden nie gemessen.

**Das Relay** gehört dir: ein kleiner Cloudflare Worker, dessen Code im Ordner
`relay/` des Quellcodes liegt, mit `PROTOCOL.md` dazu, wie du ihn unter deiner eigenen
Domain einrichtest. Es speichert 90 Tage lang das Token, die Minute und ob der Abruf
vom Bild-Proxy von Apple oder Google kam; keine IP-Adresse und keine Browserkennung.
Das Token ist zufällig und sagt ohne deinen Ordner nichts aus. Cloudflare sieht als
Hoster die IP-Adresse jedes Abrufs.

**Die Einstellungen** sind `tracking_understood`, `tracking_enabled`, `tracking_hosts`
und `tracking_block_countries` in `config.toml`. `tracking_understood` ist eine
Einstellung wie jede andere: mit dem Häkchen sagst du, dass du das Obige gelesen hast.
Jede gemessene E-Mail hält `track_token`, `opens`, `opened` und `open_last` in ihrer
Akquise-Datei fest. Die Freigabe eines Textes umfasst das Bild nicht, also schickt das
Ein- oder Ausschalten der Messung nie einen freigegebenen Text zurück zur Prüfung.
Ist das Relay nicht erreichbar, sagt der Sende-Job das in einer Zeile und macht
weiter; geht seine Uhr um mehr als 2 Minuten falsch, sagt es doctor.

## Von der Kommandozeile {#from-the-command-line}

```
hermitcrm send test [--mailbox ID]   log in over SMTP and IMAP and mail a test to yourself
hermitcrm send status             on/off, today's count against the cap, the queue, why paused
hermitcrm send due [--dry-run]    one tick of the worker
hermitcrm send pause | resume [--mailbox ID]   the kill switch, and lifting a pause
hermitcrm sequence move ID --mailbox M [--checked CODE]   pin an enrolment to another mailbox
hermitcrm outreach schedule ID... | --all-ready [--dry-run]
hermitcrm outreach unschedule ID | front ID | retry ID | send-now ID
hermitcrm outreach opt-out COMPANY/CONTACT
hermitcrm schedule install --send
```

Agenten planen oder senden nie, außer du bittest in diesem Gespräch darum: dafür
gibt es kein MCP-Tool, und die `AGENTS.md` des Ordners sagt das. Die wirkliche
Grenze jedes Schadens sind die Tagesgrenze und das Fenster.

Verwandt: [Akquise-Bot](/help/outreach), [Playbook](/help/playbook), [Einstellungen](/help/settings), [CLI](/help/cli)
