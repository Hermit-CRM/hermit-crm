# Akquise-Bot

Wählt einen Stapel Kontakte aus, liest, was ihre Websites sagen, entwirft pro Person eine erste Nachricht und prüft sie, beantwortet Antworten mit Interesse und fasst Nachrichten nach, die niemand beantwortet hat; jeden Eintrag prüfst und gibst du frei. Nichts wird gesendet, was du nicht freigegeben hast, und bis du [Senden](/help/sending) einschaltest, wird für dich gar nichts gesendet: du sendest und protokollierst selbst.

Der Akquise-Bot arbeitet mit deinem [Playbook](/help/playbook) (`MESSAGING.md`):
was du verkaufst, an wen, und wie du schreibst. Er baut nichts, solange nicht
mindestens ein Ansatz darin ausgefüllt ist (`hermitcrm playbook` sagt, was
fehlt). Er läuft auf der Seite **Akquise** (im Menü, neben Nachrichten)
und über die Kommandozeile; beide machen dieselben Schritte und schreiben dieselben Dateien.

## Auf der Seite Akquise {#on-the-outreach-page}

- **Wer**, **Entwurfstyp**, **Kanal**, **Stapelgröße**, **Ansatz**: der Filter (Bedingungen
  getrennt durch `;`, zum Beispiel `stage=prospect; country=DE`), ein Erstkontakt oder ein
  Follow-up, E-Mail oder LinkedIn, wie viele, und welcher Playbook-Ansatz verwendet wird. Bleibt es auf „der beste je
  Firma“, nimmt er einen pro Firma, wie es die Kommandozeile ohne
  `--approach` tut.
  **Vorschau** zeigt, wer einen Entwurf bekommt und warum die anderen nicht; es läuft keine KI
  und nichts wird geschrieben. **Warteschlange bauen** recherchiert und entwirft den ganzen Stapel
  im Hintergrund, eine Person nach der anderen: eine Fortschrittsseite sagt „2 von 3“
  und bei wem er gerade ist, und du kannst in der Zwischenzeit weiterarbeiten (das Abzeichen oben auf
  jeder Seite zeigt, wie weit er ist). Jeder Entwurf wird gespeichert, sobald er fertig ist, sodass ein
  Neustart mittendrin behält, was gebaut wurde; die Fortschrittsseite sagt dann
  „unterbrochen“. Eine Person, deren Entwurf scheitert, ist eine Zeile in der Zusammenfassung und der
  Stapel macht mit der nächsten weiter. Es läuft ein Stapel zur Zeit.
- **Tabs**: Antworten mit Interesse (zuerst: dort gehen Abschlüsse verloren), Follow-ups,
  Entwürfe (Erstkontakte zum Prüfen), Bereit (zum Senden), Gesendet, Übersprungen.
- **Eine Karte**: die Person und die Firma mit ihren Links, Passung, Hinweise, was
  die Recherche gefunden hat (mit Quelle und einem Sicherheitspunkt), der Entwurf und seine Prüfungen.
  - **Neu prüfen** speichert deine Bearbeitung und lässt die Prüfungen darauf laufen. Eine
    Prüfung, die scheitert, blockiert dich nie.
  - **Freigeben** gibt den Text so frei, wie er im Feld steht (deine Bearbeitung und die
    Freigabe sind eine Änderung). Eine scheiternde Prüfung bleibt als Warnung auf der Karte.
  - **Was war an diesem Entwurf nicht gut?** ist ein optionales Feld (höchstens 500 Zeichen)
    unter dem Text, für welchen Knopf du als Nächstes drückst. Bei **Neu prüfen** oder **Freigeben** ist es die Erklärung deiner Bearbeitung. Der Entwurf
    der KI wird nie überschrieben: er bleibt unter **KI-Original**, und jedes Speichern
    oder Freigeben, das den Text ändert, fügt eine **nachverfolgte Bearbeitung** mit deiner
    Erklärung hinzu, dargestellt als entfernte und hinzugefügte Wörter. (Wenn sich der Text nicht
    geändert hat, wird der Grund nicht behalten.) Bei **Neu entwerfen** ist es der Grund, warum der
    alte Entwurf ersetzt wurde. So oder so ist es das, woraus du später lernen kannst,
    zusammen mit den Nachrichten, die eine positive Antwort bekommen haben (`hermitcrm outreach
    edits --positive`). Wenn du viel Text änderst, erscheint zusätzlich eine Reihe von **Schnellgründen**.
  - **Neu entwerfen** schreibt einen neuen Entwurf aus den Notizen des Kontakts, wie sie jetzt sind,
    wahlweise mit dem stärkeren Modell. Der alte Entwurf und seine Bearbeitungen werden behalten (unter „neu entworfen
    und ersetzt“), mit dem Grund, wenn du einen oben ins Feld getippt hast. Änderungen im
    Textfeld, die du nicht gespeichert hast, werden nicht behalten.
    **Notiz hinzufügen** zuerst, um ihn zu lenken (siehe Notizen, unten); eine Notiz, die du schreibst,
    zählt als bekannte Tatsache.
  - **Überspringen** mit einem Grund; **Kopieren** kopiert die Nachricht.
  - **Im Datensatz speichern** erscheint, wenn die Recherche eine Website, eine LinkedIn-URL oder
    ein Land für ein Feld gefunden hat, das leer ist; es schreibt genau diesen einen Wert und nichts sonst.
  - Auf einer Bereit-Karte: **Kopieren**, deine Mail oder LinkedIn öffnen, **Protokollieren** (das Protokollieren
    der Nachricht markiert den Eintrag als gesendet), oder **Als gesendet markieren** ohne Protokoll. Mit
    eingeschaltetem [Senden](/help/sending) hat eine E-Mail-Karte auch **Jetzt senden** und
    **Zeitplan**, und der Tab **Eingeplant** zeigt die Warteschlange.
- **Auf der Seite eines Kontakts**: **Akquise erzeugen** öffnet diese Seite mit einem Panel
  für diese Person (`/outreach?contact=<company>/<contact>`). Nichts läuft, bis
  du **Entwerfen** drückst. Das Panel hat den Kanal und den Entwurfstyp (aus dem
  Verlauf: wer mit Interesse geantwortet hat, bekommt eine Antwort auf Interesse, wessen
  Nachricht unbeantwortet blieb, ein Follow-up, alle anderen einen Erstkontakt), den
  **Ansatz** (bleibt es auf „der beste für sie“, nimmt er den, zu dem diese Person am besten passt;
  wähle einen, um diesen Ansatz und seinen Standard-Leitfaden zu verwenden. Ein Ansatz, zu dem ihre
  Firma nicht passt, wird mit dem Grund abgelehnt, und das Panel bietet dann
  **Trotzdem entwerfen** an: es baut den Entwurf mit einer Warnung auf seiner Karte, und du
  entscheidest, ob er rausgeht. Derselbe Knopf erscheint, wenn eine Ablehnung nur eine
  Einschätzung ist (kürzlich angeschrieben, kürzlich übersprungen, schon früher angeschrieben, als bad-fit
  übersprungen). Nicht kontaktieren, die Sperrliste und Ausschluss-Tags haben keinen
  Knopf), die
  Recherchestufe, das **Signal**, das du aus LinkedIn-Einblicken abliest, und eine
  **Sprache** für diese Karte und ihre Neu-Entwürfe (Standard ist die Entwurfssprache des Kontakts, sonst die des Landes der Firma). Unter der Liste der Notizen, die der Entwurf
  verwenden wird, ist ein Feld zum Hinzufügen einer Notiz, etwa einer Sache von ihrer Website oder ihrem Team.
  **Notiz hinzufügen** (oder Enter) speichert sie; **Entwerfen** speichert auch, was im Feld steht,
  sodass nichts, was du getippt hast, verloren ist. Das Signal wird auch zuerst als Notiz gespeichert. Es sagt, warum, wenn die Person ausgelassen wird. Solange ein Eintrag offen ist, sagt der
  Knopf auf ihrer Seite **Akquise-Entwurf öffnen** und geht zu seiner Karte.

## Notizen {#notes}

Was der Bot über eine Person weiß, sind ihre **Notizen**: dieselben Notizen, die du auf
ihrer Seite, auf ihrer Zeitleiste und auf der der Firma hinzufügst. Eine Erkenntnis ist eine Notiz.

- Die Recherche speichert, was sie findet, als Notizen am Kontakt, eine pro Erkenntnis, mit
  ihrer Quelle, Art, Datum und Sicherheit in einer letzten Zeile
  (`Source: https://example.com/news (trigger, 2026-09, high)`). Erkenntnisse mit
  geringer Sicherheit werden nicht gespeichert; die Karte sagt, wie viele ausgelassen wurden.
- Das **Notizen**-Panel der Karte listet die Notizen des Kontakts, neueste zuerst, markiert die,
  die der Entwurf verwendet hat, verlinkt jede zu ihrem Platz auf der Zeitleiste und hat ein Feld, um
  eine hinzuzufügen. Bearbeite oder lösche eine Notiz dort, wo sie lebt, auf der Zeitleiste. Firmennotizen erscheinen dort auch,
  markiert mit `company`; du bearbeitest oder löschst sie auf der Firmenseite.
- Der Entwurf wird aus den neuesten 20 Notizen der Person und der Firma geschrieben (und höchstens 4.000 Zeichen:
  darüber gehen die längsten zuerst). Firmennotizen zählen wie die der Person: zitiert wie jede Notiz, nicht als Hintergrund. Eine
  Notiz, die du geschrieben hast, zählt als bekannte Tatsache und veraltet nie; eine Recherchenotiz
  behält ihr Datum, und eine, die älter als etwa 90 Tage ist, eröffnet nie eine Nachricht.
- Notizen, die nach einem Entwurf hinzugefügt oder geändert wurden, sind nicht darin: die Karte sagt „N Notizen
  seit diesem Entwurf hinzugefügt“ und **Neu entwerfen** liest sie erneut.
- Die Web-Recherche-KI sieht deine Notizen nie; nur die Entwurfs- und Kritiker-Schritte
  tun das, und sie haben keine Werkzeuge.
- Karten, die entstanden sind, bevor Notizen geteilt wurden, speichern die Erkenntnisse, die sie zeigten, als Notizen,
  das erste Mal, wenn du sie neu entwirfst oder freigibst. Gesendete und übersprungene Karten
  bleiben, wie sie sind.

## Antworten mit Interesse {#replies-to-interest}

Jemand hat geantwortet und will mehr wissen. Der Tab listet jede Antwort, die du noch schuldest
(das „du schuldest eine Antwort“ des Wiedervorlage-Radars, pro Person, ab dem Tag, an dem sie
einging), auch eine, die der Send-Job aus dem Sendepostfach gelesen hat (siehe
[Senden](/help/sending), „Antworten und Abwesenheitsmails“), und was darüber bekannt ist:

- **Mit dem Ergebnis `interested` protokolliert**: so aufgeführt, wie es ist, keine KI nötig.
  Setze das Ergebnis, wenn du die Antwort protokollierst (Einstellungen > Ergebnisse bietet den
  Wert einem Ordner an, der seine eigene Liste gesetzt hat, bevor es ihn gab).
- **Sonst fragt Antworten prüfen** deine KI-CLI, ohne Werkzeuge und ohne Web,
  einmal pro Antwort: interessiert, nicht interessiert oder unklar. Die Antwort wird in
  `outreach/replies.json` behalten (ein Commit) und ändert nie die Interaktion. Ein
  „interessiert“ der KI wartet auf dich: **Bestätigen: interessiert** oder **Nicht
  interessiert**. Du kannst auch jede Antwort selbst markieren.
- **Antwort entwerfen** bei einer interessierten Antwort baut einen Entwurf für eine Antwort auf Interesse:
  keine Recherche, ihre Antwort ist der Kontext. Er sagt die Angebotszeile des Ansatzes,
  eine Belegzeile, das **Angebot für den ersten Schritt** des Playbooks (`first_step_offer`,
  leer ausgelassen: nicht jeder bietet einen kostenlosen ersten Anruf an) und stellt eine
  Frage. Kein Zeitfenster, Buchungslink, Link oder Preis: ein Treffen kommt erst, nachdem
  sie antworten. Die Textvorlage pro Sprache ist
  `[outreach.reply_to_interest.<lang>]` in `messages.toml`.

Die Karte zeigt ihre Antwort über dem Entwurf; Neu entwerfen, Überspringen, Freigeben und
der Rest funktionieren wie bei einem Erstkontakt. Sobald du deine Antwort sendest und protokollierst,
verlässt die Antwort die Liste.

## Follow-ups {#follow-ups}

Eine Nachricht von dir, die niemand beantwortet hat. Sie ist fällig nach der Regel des Wiedervorlage-Radars:
deine letzte Nachricht an diese Person ist `followup_nudge_days` (5,
Einstellungen) ohne Antwort verstrichen und für die Firma ist nichts geplant. Der Bot und
das Radar lesen dieselbe Einstellung, deshalb widersprechen sie sich nie.

- Der Tab **Follow-ups** listet, wer fällig ist (älteste zuerst), mit **Follow-up entwerfen**;
  ein Stapel davon wird aus der Leiste gebaut (**Entwurfstyp**: Follow-up) oder mit
  `hermitcrm outreach build --kind follow-up`. Das Entwerfen-Panel bei einem Kontakt
  wählt Follow-up vor, wenn eines fällig ist.
- Keine Recherche: der Thread ist der Kontext, und deine frühere Nachricht geht als Daten an die
  KI. Der Entwurf ist kurz, hat keine Kalendereinladung, keinen Link, kein Zeitfenster und keinen
  Preis, stellt eine Frage und bietet einen einfachen Ausweg („ein kurzes ‚jetzt nicht‘ ist
  in Ordnung, dann schließe ich ab“). Die Textvorlage ist
  `[outreach.follow_up.<lang>]` in `messages.toml`; `{offer_line}` ist eine
  optionale Zeile, die sie standardmäßig auslässt.
- **Wen ein Stapel auslässt**: jemanden, dessen unbeantwortete Nachricht auf einem anderen
  Kanal war als der des Stapels (oder bei einem Anruf oder in einem Treffen: die schreibst du
  selbst); jemanden, mit dem du schon einmal nachgefasst hast (zwei Nachrichten von dir,
  seit sie zuletzt geschrieben haben: abschließen); die üblichen: nicht kontaktieren, geschlossene Stufe
  und offener Eintrag. Die 30-Tage-Abklingzeit gilt nicht für ein Follow-up: es ist
  nach 5 fällig.
- **Wenn du die Person selbst wählst** (das Entwerfen-Panel, **Follow-up entwerfen** oder
  `--contact`), sind die ersten beiden eine Warnung auf dem Entwurf statt einer Ablehnung:
  wechsle den Kanal, wenn sie dich auf einem ignorieren, und entwirf eine weitere Nachricht,
  egal wie viele unbeantwortet blieben. Die Warnung ist für dich; die KI sieht sie nicht.
  Ein Anruf oder ein Treffen bleibt dir überlassen.
- Eine kalte Follow-up-E-Mail bekommt die Abmeldezeile des Playbooks, wie ein Erstkontakt es auch bekommt.
  Ein LinkedIn-Follow-up ist eine Nachricht im Gespräch, klappt also nur, wenn sie
  deine Kontaktanfrage angenommen haben; der Bot kann das nicht wissen.
- **Als erledigt markieren** an einer Zeile ist für ein Follow-up, das du woanders gemacht hast (eine LinkedIn-Nachricht,
  ein Anruf) oder fallen lassen willst. Die Zeile verlässt den Tab, den Stapel, die Startseite
  und `hermitcrm followups`; nichts wird protokolliert und die Nachricht nicht
  geändert. Es gilt nur für dieses Schweigen: wenn du ihnen wieder schreibst und sie wieder
  still werden, sind sie erneut fällig. Das Feld **Erledigt** unter der Liste zeigt, was
  du markiert hast, jeweils mit **Wieder öffnen**. Von der Kommandozeile:
  `hermitcrm outreach followup-done COMPANY/CONTACT [--undo]`. Die Markierungen sind in
  `outreach/followups.json`, ein Commit jede, sodass sie in deinen Sicherungen sind.

## Hinzufügen, was du in ihrem LinkedIn-Profil siehst {#add-what-you-see-on-their-linkedin-profile}

LinkedIn blockiert anonyme Abrufe, deshalb bekommt der Bot von dort wenig über eine Person. Du
kannst es selbst hinzufügen: auf ihrem Profil, angemeldet, klickst du das
Hermit-CRM-Bookmarklet ([Erweiterung](/help/extension)). Für jemanden, der schon im CRM ist und dessen Karte
entworfen ist, öffnet es **Zur Recherche hinzufügen** mit der obersten Karte, „Über“ und ihren eigenen
neuesten Beiträgen und Kommentaren; kürze, was du willst, drücke den Knopf, und was die KI
findet, wird als Notizen am Kontakt gespeichert, mit Quellenangabe zum Profil. Der Seitentext selbst wird nicht gespeichert.

## Die Schritte {#the-steps}

1. **Vorschau**: an wen ein Stapel gehen würde, und warum nicht an die anderen. Keine KI, nichts
   geschrieben.

   ```text
   hermitcrm outreach preview --where 'stage=prospect' --channel email --limit 10
   ```

2. **Bauen**: für jeden Kontakt im Stapel erst Recherche, dann ein Entwurf, dann die
   Prüfungen. Jeder Eintrag ist eine Datei in `outreach/`; jeder Schritt ist ein Commit, sodass
   `hermitcrm undo` jeden davon zurücknimmt.

   ```text
   hermitcrm outreach build --where 'stage=prospect' --channel email --limit 10
   ```

3. **Prüfen**: `hermitcrm outreach list`, dann `hermitcrm outreach show <id>`
   für die Karte: die Links zu Kontakt und Firma, was die Recherche gefunden hat und wo,
   die Hinweise, die benutzten Kulturnormen, die Prüfungen und der Entwurf. Bearbeite den Entwurf
   in der Datei, wenn du willst: der Text unter dem zweiten `---` ist die Nachricht.

4. **Freigeben oder überspringen**: `hermitcrm outreach ready <id>` gibt ihn frei. Die Prüfungen
   laufen erneut auf deinem bearbeiteten Text; eine, die noch scheitert, ist eine Warnung, bleibt am
   Eintrag, und die Wahl ist deine. Die Recherche ist bereits als Notizen am Kontakt.
   `hermitcrm outreach skip <id> --reason R [--note
   "..."]` lässt ihn fallen, R eines von `bad-fit`, `wrong-person`, `bad-timing`,
   `bad-draft`, `already-in-contact`, `other`. Eine übersprungene Person kommt nach der Abklingzeit in
   Stapeln wieder; `bad-fit` hält ihre Firma draußen. Auf der Seite Akquise
   bietet das Formular zum Überspringen **Auch ausschließen** für die Firma an (standardmäßig aus; nur
   `bad-fit` wirkt darauf), und `--disqualify` tut dasselbe auf der Kommandozeile:
   die Firma wandert in deine ausgeschlossene Stufe und ihre anderen offenen Entwürfe werden
   auch übersprungen. Für eine Firma, die nicht offen ist, wird nichts angeboten.

5. **Senden und protokollieren** tust du selbst, wie immer (von Hand, per BCC oder mit der
   Erweiterung). Der Bot tut keins von beidem. Die Nachricht auf dem Kanal des Eintrags zu protokollieren,
   nachdem du ihn freigegeben hast, markiert den Eintrag als **gesendet**; `hermitcrm outreach sent <id>` tut dasselbe
   ohne etwas zu protokollieren.

## Wer ausgewählt wird {#who-gets-picked}

- **Der Filter** ist der der Seite Firmen (`stage=prospect`, `country=DE,NL`,
  `fit_score=>60`, `tags=saas`). Ein Kontaktschlüssel funktioniert auch (`contact.title=CEO`).
  Oder nenne Personen direkt: `--contact acme/jane-doe`.
  Der Vergleich steht im Wert, nach dem `=`: `fte_estimate=>24`, nicht
  `fte_estimate >24`. `>` und `<` vergleichen Zahlen nur in einem Zahlenfeld; in einem Textfeld
  vergleichen sie Buchstabe für Buchstabe (100 gilt als kleiner als 24), und die Vorschau
  sagt das. Ein Filter, der nicht funktioniert, zeigt, was du stattdessen tippen kannst, und einen
  Link **Mit KI erklären und beheben**, der Fragen · Anpassen mit dem vorausgefüllten Problem öffnet.
- **Reihenfolge**: höchste Passung zuerst, nach dem Firmenfeld `outreach_fit_field`
  (Standard `fit_score`, 0 bis 100). Eine Firma ohne eines kommt zuletzt, mit „keine
  Passung“ auf ihrer Karte; der Bot erfindet nie eine. Innerhalb einer Firma geht jemand zuerst,
  für den das Playbook eine Persona hat.
- **Ausgelassen**, mit dem Grund in der Vorschau: eine Firma in einer geschlossenen, geparkten,
  gewonnenen oder verlorenen Stufe (siehe unten); alles mit dem Tag `do-not-contact`; eine Adresse auf
  der Sperrliste; eine Firma, die ein Ausschlusskriterium eines Ansatzes
  trifft oder die jeden idealen Kunden jedes Ansatzes verfehlt; ein Kontakt, den der Kanal
  nicht erreicht (E-Mail braucht eine Adresse, LinkedIn eine Profil-URL); ein Kontakt mit
  einem offenen Eintrag (in Recherche, entworfen oder bereit); ein Kontakt, den du in den letzten `outreach_cooldown_days` (30)
  angeschrieben oder übersprungen hast; eine Firma, die als
  `bad-fit` übersprungen wurde; für einen Erstkontakt jeder, den du früher angeschrieben hast. Eine Antwort auf
  Interesse braucht eine geschuldete interessierte Antwort und überspringt die Abklingzeit und den Passungstest:
  sie haben gefragt (der Ansatz ist der, mit dem das Gespräch begann).
- **Firmen, die nicht offen sind.** Ein Stapel entwirft nie für eine Firma in einer
  geschlossenen, geparkten, gewonnenen oder verlorenen Stufe. Die Vorschau listet solche Leute getrennt auf, als
  **Ausgelassen: ihre Firma ist nicht offen**, mit ihrer Stufe und je einem Feld zum
  **trotzdem aufnehmen** (standardmäßig aus; die Wahl gilt für den ganzen
  Stapel). Auf der Kommandozeile werden sie mit dem Flag gelistet, das einen zurückholt:
  `--include-closed company/contact` (wiederholbar), sodass ein unbeaufsichtigter Lauf sie nie
  versehentlich aufnimmt. Nenne **eine** Person (das Entwerfen-Panel, oder ein
  `--contact`), und der Entwurf wird ohne Nachfrage erstellt, mit einer Warnung auf der Karte
  und im Panel; du entscheidest, ob er rausgeht, und Senden lässt diesen Entwurf
  durch, obwohl die Firma nicht offen ist. Alles andere gilt weiter:
  nicht kontaktieren, die Sperrliste und die Ausschlusskriterien der Ansätze werden
  nie aufgehoben, weder von einem Stapel noch von einem einzelnen Entwurf, und Senden prüft sie erneut.
  Eine **Antwort auf Interesse** ist immer erlaubt (sie haben dir geschrieben); ein Erstkontakt
  oder Follow-up nicht.
- **Eine Firma auszuschließen überspringt ihre offenen Entwürfe.** Eine Firma aus einer
  offenen Stufe in eine geschlossene, geparkte, gewonnene oder verlorene zu verschieben (die Firmenseite, `hermitcrm
  set`, ein Import, ein Agent) überspringt ihre Entwürfe, die in Recherche, entworfen,
  bereit, eingereiht oder gescheitert sind, im selben Commit, mit dem Grund `company-closed`.
  Das Formular Ausschließen fragt vorher („3 offene Akquise-Entwürfe: überspringen“, angehakt);
  `hermitcrm set --stage ... --keep-drafts` und das nicht angehakte Feld behalten sie. Das
  Überspringen ist kein Urteil über den Entwurf: es setzt keine Abklingzeit, zählt nicht als
  `bad-fit` und bleibt aus dem Lernen heraus, sodass eine Firma, die zurückkommt (das
  Ende eines vorübergehenden Ausschlusses, oder du prüfst sie erneut), sofort wieder
  infrage kommt. Alte Entwürfe werden nicht wiederbelebt.
- **Ein Eintrag pro Firma**, wahrscheinliche Dubletten eingeschlossen: dieselbe
  Website-Domain, oder Namen, die gleich sind, sobald `-ai`, `-hq`, `GmbH` und Ähnliches
  weggelassen werden. Die Vorschau listet solche Paare; führe sie auf der Firmenseite zusammen.
- **Hinweise, keine Ausschlüsse**: kein Land (Englisch und die Standardkultur werden
  verwendet), keine Mitarbeiterzahl, keine Zahl von Vertrieblern. Die Karte sagt, was nicht
  geprüft wurde.
- **Welcher Ansatz**: der, zu dem die Firma am besten passt (siehe das Playbook). Bei Gleichstand
  nimmt er den ersten im Playbook und sagt das; `--approach NAME` wählt.

## Recherche {#research}

Drei Stufen, `outreach_research` in `config.toml` (Standard `scrape`), oder die
Auswahl **Recherche** auf der Seite Akquise und `--research` auf der Kommandozeile.

**`scrape`** (kostenlos): die Firmenwebsite, ihre LinkedIn-Seite und die LinkedIn-Seite der Person werden
gelesen (LinkedIn lehnt anonyme Anfragen meist ab; die Karte
sagt das), dann listet ein kleiner KI-Aufruf ohne Werkzeuge die Fakten darauf auf. Jede
Erkenntnis hat ihre Quelle; eine ohne wird fallen gelassen. Eine Erkenntnis, die älter als etwa 90
Tage ist, wird als veraltet markiert und eröffnet nie eine Nachricht. Nichts gefunden: der Entwurf benutzt
die Teile des Ansatzes aus dem Playbook und markiert Lücken `[like this]`. Eine Website, LinkedIn-URL oder
ein Land, das für ein leeres Feld gefunden wurde, wird auf der Karte vorgeschlagen (ein Knopf **Im Datensatz
speichern**), nie ohne ihn geschrieben.

**`ai-web`** (KI-Tokens): zuerst der scrape, dann ein weiterer KI-Lauf, der im Web suchen
und Seiten lesen darf, für das, was die eigenen Seiten der Firma nicht sagen: aktuelle Neuigkeiten,
eine Neueinstellung, ein Start, etwas, das die Person gesagt hat. Nur Claude Code lässt sich darauf
festlegen (nur Websuche und Abruf, keine Dateien, keine Shell, keine MCP-Server, in einem
leeren temporären Ordner); mit jeder anderen KI-CLI wird die Stufe mit dem
Grund abgelehnt, und du benutzt `scrape`. Was dem Lauf gesagt wird, ist nur öffentlich: der
Firmenname, Website, Land, LinkedIn-Seiten, der Name und die Rolle der Person, und was der
scrape gefunden hat. Nie deine Notizen, Nachrichten, E-Mail-Adressen oder Telefonnummern, denn
eine Seite, die ein Fremder geschrieben hat, könnte versuchen, den Lauf dazu zu bringen, wiederzugeben, was er weiß. Eine
Erkenntnis bleibt nur, wenn sie eine Seite nennt, die der Lauf als gelesen gelistet hat, diese Seite eine
http(s)-Adresse ist und sie wieder gelesen werden kann (LinkedIn gilt als gelistet); der Rest
wird fallen gelassen, nie als Tatsache gezeigt. Wenn der Lauf scheitert, bleiben die scrape-Erkenntnisse stehen und
die Karte sagt, warum.

**`none`** (kostenlos, sofort): keine Seite wird gelesen und keine KI wird gefragt. Der Entwurf wird
aus den Notizen geschrieben, die der Kontakt und seine Firma schon haben, etwa eine Lücke,
die du selbst recherchiert hast, oder eine Notiz, die du geschrieben hast. Benutze es, wenn die Recherche schon
erledigt ist. Die Recherchestufe der Karte ist dann leer, wie bei einer Antwort. Das zählt am meisten
für einen Ansatz, dessen Leitfaden **eine Lücke braucht** (zum Beispiel ein
Mehrwert-Ansatz mit einem Lücken-Leitfaden): die Recherche kann keine Lücke finden, da nur deine eigenen
Rechercheregeln eine erzeugen, also fügt sie nur Notizen neben der hinzu, die du hast. Im
Entwerfen-Panel eines Kontakts setzt das Wählen eines solchen Ansatzes für einen Kontakt, dessen Notizen
eine frische Lücke enthalten, die Recherche für dich auf `none` (ändere es zurück, wenn du den
scrape willst). Wenn keine frische Lücke vorliegt, sagt das Panel das, denn ohne eine fällt der
Entwurf auf den Haus-Leitfaden zurück.

## Der Entwurf und seine Prüfungen {#the-draft-and-its-checks}

Ein Erstkontakt beginnt mit etwas über sie (nie „ich“), sagt das Angebot in
einer Zeile und endet mit genau einer Frage zu ihrer Situation: keine Terminanfrage,
kein Link, kein Zeitfenster. Ein Leitfaden kann zwei davon ändern: er darf bis zu
zwei Fragen stellen (`questions = [2, 2]`, `[1, 2]` oder `[0, 2]`) und er darf einen
Link erlauben (`links = "allowed"`; ein Buchungslink wird trotzdem abgelehnt). Er wird in der Entwurfssprache des Kontakts geschrieben,
sonst in der des Landes der Firma, mit den Kulturnormen aus `[culture.<lang>]`
in `messages.toml` (der deutsche Erstkontakt benutzt `du`); die Stimme deines Playbooks gewinnt
über sie.

Die **Anredeform** eines Kontakts ändert das. Gib Kontakten ein Auswahlfeld mit dem Schlüssel
`address_form` (Optionen `du`, `Sie`, `je`; siehe [Felder](/help/adjust-fields)). Bei einem deutschen Entwurf an einen
Kontakt, der auf `Sie` steht, wechseln die Normen für Förmlichkeit, Begrüßung und Namen auf förmlich: die Begrüßung
ist „Guten Tag Herr/Frau Surname,“ (Herr oder Frau aus dem Vornamen gewählt; Vor- und Nachname,
wenn das Geschlecht nicht klar ist), und eine harte Prüfung lehnt eine Begrüßung mit Vornamen ab
(„Hallo Jana,“). Der Wortlaut ist `[address.de.sie]` in `messages.toml`. `du` und `je` sind die
Standards und ändern nichts; andere Sprachen behalten ihre Normen.

Die Prüfungen sind Regeln, keine KI: genau eine Frage, oder was der Leitfaden erlaubt
(eine LinkedIn-Kontaktnachricht darf keine stellen, und höchstens so viele, wie der Leitfaden erlaubt); nicht mit I, Ich, Ik oder Je beginnen; kein Kalenderlink oder vorgeschlagener
Zeitpunkt; die Länge des Kanals (E-Mail: Betreff 60 Zeichen, außer in einer Antwort oder
einem Follow-up, das seinen „Re:“-Betreff behält, egal wie lang; 120 Wörter; LinkedIn:
eine 300-Zeichen-Kontaktnachricht und eine 600-Zeichen-Nachricht für nach dem Annehmen); nur Erkenntnisse und Belegzeilen, die es gibt; keine `[ ]`-Lücke. Ein Entwurf, der
eine verletzt, wird einmal neu geschrieben; verletzt er sie noch, wird er mit
markiertem Problem gezeigt. Nur ein Rückfall-Entwurf, geschrieben, wenn die Recherche nichts
Brauchbares fand, behält seine Lücken: er sagt „braucht Handarbeit“.

Eine Antwort auf Interesse wird geprüft auf: die Angebotszeile (sie muss wörtlich dort
stehen), eine Belegzeile, genau eine Frage und keinen Link, keine Zeit, keinen Preis und keinen
Tagessatz (`€900`, `2 days a week`); auf LinkedIn ist es eine Nachricht von bis zu 600
Zeichen, keine Kontaktnachricht.

Entwürfe benutzen das mittlere Modell; `build --strong` benutzt das starke. Die
scrape-Recherche und der Kritiker lesen und bewerten, statt zu schreiben, deshalb laufen sie auf dem leichten
Modell, egal welches du wählst (Claude: Haiku; `enrich_model_light`, siehe
[Ask the Hermit](/help/ask)). Der `ai-web`-Suchlauf benutzt das Modell des Entwurfs.

**Leitfaden.** Ein Erstkontakt wird mit einem Leitfaden geschrieben: einem Rezept für seine
Teile, seine Länge und was er fragt (`hermitcrm help playbook`). `build --framework
ID` schreibt den ganzen Stapel mit einem; ohne es benutzt jeder Entwurf `frameworks: default` seines Ansatzes,
sonst `house`, das heutige Rezept. Eine id, die die Bibliothek nicht
hat, wird abgelehnt, und ebenso `--framework` bei einer Antwort oder einem Follow-up, die
keinen Leitfaden haben. Ein Leitfaden kann etwas brauchen, das die Recherche finden muss: eine
Prämisse (etwas, das sie geschrieben, gesagt oder geteilt haben) oder eine persönliche Verbindung (eine Notiz,
die du geschrieben hast). Wenn es nicht gefunden wurde, benutzt der Entwurf den Standard des Ansatzes, wenn
der nichts braucht, sonst `house`, und die Karte sagt das in ihren Hinweisen, zum Beispiel
„connection-problem-objection braucht eine persönliche Verbindung; mit house entworfen“.
Neu entwerfen prüft das erneut gegen deine Notizen, wie sie jetzt sind. Der Eintrag
vermerkt den `framework`, mit dem er entworfen wurde, und `outreach show` gibt ihn aus. Neu entwerfen benutzt diesen Leitfaden. Ein Bauen oder ein Neu entwerfen prüft die
Antwort der KI auf ihre Belegzeile; Freigeben prüft den Text erneut auf Länge und Fragen dieses
Leitfadens, nicht auf Belege. Ein Eintrag von vor den Leitfäden
hat keinen und zählt als `house`; einer, dessen Leitfaden die Bibliothek inzwischen verlassen hat,
wird mit `house` entworfen und sagt das in einem Hinweis.

**Abmeldezeile** (optional): setze `opt_out` ins Frontmatter des Playbooks, einen
Satz oder einen pro Sprache (`opt_out: {en: "...", de: "..."}`), und eine kalte
erste E-Mail bekommt sie am Ende hinzugefügt, in der Sprache des Entwurfs. Sie zählt nicht
zu den 120 Wörtern. Ohne sie wird nichts hinzugefügt.

## Der Kritiker {#the-critic}

Die Prüfungen können nicht sagen, ob ein Entwurf etwas taugt, deshalb bewertet nach den Prüfungen ein zweiter
KI-Aufruf (ohne Werkzeuge) den Entwurf von 1 bis 5 in vier Dingen: **Relevanz**
(trifft er das wahrscheinliche Problem dieser Rolle und dein Angebot), **persönlich**
(baut er auf einer echten Erkenntnis über sie auf; bei einer Antwort, beantwortet er, was sie
geschrieben haben; bei einem Follow-up, knüpft er an deine frühere Nachricht an), **Ton** (die
Sprache, Kulturnormen, der Kanal und die Stimme deines Playbooks) und **Ehrlichkeit** (jede
Behauptung von Vertrautheit oder Tatsache ohne etwas dahinter bekommt 1). Die Karte zeigt
die vier Bewertungen, die niedrigste und den Ein-Satz-Grund des Kritikers unter den
Prüfungen. `hermitcrm outreach show` gibt sie auch aus, und `build` fügt die niedrigste
Bewertung seiner Zeile hinzu.

Die niedrigste der vier zählt, sodass ein Entwurf, der Vertrautheit erfindet, auffliegt, auch
wenn der Rest gut ist. Liegt sie unter `outreach_critic_threshold`, wird der Entwurf noch
einmal geschrieben, mit dem Grund des Kritikers als dem, was zu beheben ist, und **der zweite
Entwurf wird behalten**, erneut bewertet, egal was er bekommt: nie ein drittes Mal, und eine
niedrige Bewertung blockiert dich nie. Das sind höchstens vier Entwurfsaufrufe und zwei Kritikeraufrufe
pro Karte; `attempts` am Eintrag zählt die Entwurfsaufrufe.

Die Schwelle beginnt niedrig, **2**: nur ein Entwurf, der irgendwo 1 bekommt, wird neu gemacht,
denn nichts sagt bisher, was eine 3 in deinem eigenen Ordner wert ist. Erhöhe sie, sobald du einige Bewertungen an den Entwürfen gesehen hast, die dir tatsächlich gefielen; `0` schaltet den Kritiker aus.
Ein Kritiker, der scheitert (die CLI macht einen Fehler, die Antwort sind nicht vier Bewertungen), lässt den
Entwurf, wie er ist, und ein Hinweis auf der Karte sagt „Kritiker lief nicht“.

**Neu prüfen** fragt den Kritiker auch nach dem Text, wie du ihn bearbeitet hast (ein
KI-Aufruf; er bewertet nur und schreibt deinen Text nie um). Ohne KI laufen die Prüfungen
und es sagt, dass der Kritiker nicht lief. **Freigeben** fragt nicht. Eine Bewertung ist nie eine
Prüfung: die Regeln bleiben in den Prüfungen und `clean_answer`.

## Über dich, über sie {#about-you-about-them}

Neben den Bewertungen des Kritikers zählt die Karte die Wörter, die über dich gehen (I, my,
we, our), und die Wörter, die über sie gehen (you, your), in der Nachricht und der einen
nach dem Annehmen, in der Sprache des Entwurfs. Englisch, Deutsch, Niederländisch und Französisch haben
Wortlisten; jede andere Sprache zeigt keine Zählung. Die Abmeldezeile bleibt heraus. Wenn
mehr über dich als über sie da sind, wird die Zeile zur Warnung. Es ist ein
Hinweis, keine Prüfung: nichts wird blockiert oder neu geschrieben, und die Angebotszeile ist von Natur aus in der
ersten Person. Auf Deutsch zählen das förmliche `Sie` und `Ihr` nur in Großschreibung als über sie;
`Sie` nicht am Satzanfang (dort kann es „sie“ (Singular) oder „sie“ (Plural) bedeuten), die
`Ihr`-Formen und `Ihnen` überall. Ein Wort ganz in Großbuchstaben, wie `US` oder `WIR`, zählt nie.
`hermitcrm outreach show` gibt dieselbe Zeile aus.

## Die Dateien {#the-files}

`outreach/<id>.md`, eine pro Eintrag. Das Frontmatter enthält `state`
(`researching`, `drafted`, `ready`, `sent`, `skipped`, und `planned` für die freigegebene Mail einer
Sequenz, die auf ihren Tag wartet; `logged` ist für später; ein `skip_reason` ist eines der sechs oben,
`company-closed`, oder `sequence-stopped`, wenn ihre Sequenz gestoppt wurde), die Sequenz, zu der er gehört (`enrolment`, `step`), den
Kanal, Kontakt, Firma, die Antwort, die er beantwortet (`reply_to`), oder die Nachricht, an die er
anknüpft (`follows`), Ansatz,
Erkenntnisse, Prüfungsergebnisse, die Bewertungen des Kritikers (`critic`, `critic_reason`,
`critic_model`), Hinweise,
Zeitstempel, den Originaltext der KI und wie stark du ihn geändert hast. Der Textkörper ist
die Nachricht, Byte für Byte. `hermitcrm check` meldet eine Datei, die es nicht lesen kann.

Einstellungen in `config.toml`: `outreach_research` (`scrape`, `ai-web` oder `none`), `outreach_cooldown_days`,
`outreach_fit_field`, `outreach_high_fit` (65: die Vorschau zählt Firmen mit hoher Passung, die noch nie angeschrieben wurden), `outreach_batch_size` (10), `outreach_critic_threshold` (2; 0 = kein Kritiker).
Kanalregeln und Kulturnormen: `[outreach.<channel>]`, `[culture.<lang>]` und
`[address.<lang>.<form>]` in `messages.toml`, über den mitgelieferten Standards.

Verwandt: [Playbook](/help/playbook), [Nachrichten](/help/messages), [Senden](/help/sending), [CLI](/help/cli)
