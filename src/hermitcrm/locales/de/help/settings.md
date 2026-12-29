# Einstellungen

`/settings`: wer du bist, E-Mail- und Kalendererfassung, Sicherung, Erscheinungsbild, deine eigenen Felder, KI (Anreichern und Ask the Hermit), Ergebnisse, der tägliche Zeitplan, Zugriff von einem Telefon oder einem KI-Client, Hermit unterstützen und Über.

Die Seite hat fünf Tabs: **Allgemein** (Du, KI, Autopilot, Vorschläge nach Kontakt,
Erscheinungsbild, Hermit unterstützen, Über), **E-Mail & Kalender** (BCC-Erfassung,
Kalender), **Dein CRM** (Felder, Entwürfe, Aufgabenarten, Abschlussstufen,
Ergebnisse), **Sicherung** und **Erweitert** (Zeitplan, Zugriff von einem Telefon
oder einer KI-App, die Installation prüfen). Ein Bereich, der eingerichtet ist,
führt mit seinem Status, etwa dem letzten Import; sein Formular öffnet sich unter
**Ändern …**, und **So funktioniert es** verlinkt auf seine Überschrift auf
dieser Seite.

Jeder Bereich schreibt `config.toml` im Datenordner und behält dessen Kommentare;
Geheimnisse (das App-Passwort für Mail, die Kalender-URL) gehen in `.secrets.toml`
(Modus 600) oder den Geheimnisspeicher des Systems, nie in `config.toml`. Hermit CRM
sucht jedes Geheimnis in dieser Reihenfolge: die Umgebung (`HERMITCRM_BCC_PASSWORD`,
`HERMITCRM_CALENDAR_ICS_URL`), dann `.secrets.toml`, dann den Geheimnisspeicher. Der
Geheimnisspeicher ist der Schlüsselbund auf macOS und der Secret Service unter Linux
(GNOME Keyring, KWallet oder KeePassXC, erreicht über `secret-tool` aus
`libsecret-tools`); Einstellungen bietet ihn nur an, wenn er antwortet. Ohne einen
werden Geheimnisse im Klartext in `.secrets.toml` gespeichert, nur von deinem
Benutzerkonto lesbar und nie in git committet. Die Verschlüsselung der ganzen
Festplatte schützt sie, wenn der Rechner aus ist. Ein Linux-Schlüsselbund ist gesperrt,
während du abgemeldet bist: Läuft der tägliche Import dann (systemd lingering), behalte
das App-Passwort in `.secrets.toml`. Wenn die Web-App zum ersten Mal ohne
Eigentümer-E-Mail startet, öffnet sie diese Seite einmal; „Vorerst überspringen“ geht
zum Board. Dieselben Fragen laufen im Terminal als `hermitcrm setup`.

## Du {#you}

Dein Name (sein erstes Wort unterschreibt die Entwürfe) und die Adressen, von denen du
Mail sendest, kommagetrennt. Mail von diesen Adressen zählt als ausgehend; ihre
Nicht-Freemail-Domains werden zu `bcc_ignore_domains`, damit Kollegen nie als Kontakte
protokolliert werden.

## BCC-Erfassung {#bcc-capture}

Setze eine Tracking-Adresse in BCC oder leite Mail an eine solche weiter (für Gmail
wird `you+crm@gmail.com` vorgeschlagen), und Hermit CRM liest sie über IMAP mit einem
App-Passwort. Gmail braucht die Bestätigung in zwei Schritten und ein App-Passwort;
die Seite zeigt den Gmail-Filter, den du hinzufügen sollst, damit die Kopien deinen
Posteingang überspringen. **Verbindung testen** führt einen Probelauf-Import aus.
Pro Mail: Ein exakter Treffer bei der E-Mail eines Kontakts protokolliert dort; eine
neue Person bei einer Firma, deren Website oder Kontakt-Domain passt, wird ein
Kontakt. Eine Domain, die keine Firma hat, wird eine neue Firma, benannt nach der
Domain (`acme-labs.de` wird „Acme-labs“, benenne sie jederzeit um), mit dem Kontakt
und der Interaktion im selben Commit -- aber nur für Mail, die du selbst gesendet oder
weitergeleitet hast, nie für einen No-Reply-Absender, und nicht, wenn eine Firma mit
diesem Namen schon besteht. Setze `bcc_create_companies = false` in `config.toml`, um
die stattdessen in die Prüfung zu schicken. Alles andere (private Adressen, eine
Domain, die zu mehreren Firmen passt) geht in die Prüfung, die auf Start **Ablegen**
ist. Dorthin geht auch eine Mail, deren Absender dein Mailserver nicht bestätigen
konnte, denn er kann gefälscht sein. Eine Weiterleitung wird nur aus einer
Weiterleitung (`Fwd:`, `WG:`) gelesen, nie aus dem zitierten Text einer Antwort.
Dedupliziert wird über die Message-ID. Eine Mail, die sich nicht lesen lässt, wird in
der Zusammenfassung gezählt und bleibt im Postfach ungelesen; die anderen werden
importiert. Unter dem Formular: der letzte Import
(Zeit und Zusammenfassung, oder der Fehler) und **Jetzt importieren**, das den Import
sofort ausführt.

Anhänge kommen mit der Mail: Ein PDF oder Dokument wird mit der Interaktion gespeichert,
die es protokolliert (siehe [Interaktionen](/help/interactions)), und eine Mail, die
unter **Ablegen** wartet, behält ihre Dateien, bis du sie protokollierst. Setze
`bcc_attachments` in `config.toml` auf `documents` (der Standard: echte Anhänge, kein
Logo in einer Signatur, keine Kalendereinladung und keine Signaturdatei), `all` (auch
Bilder, die in der Mail gezeigt werden, 20 KB oder größer) oder `off`. Eine Datei über
`attachment_max_mb` wird übersprungen und die Import-Zusammenfassung zählt sie; die
Mail selbst wird trotzdem protokolliert.

## Versand {#sending}

Sende freigegebene Akquise-Mails von der Akquise-Seite, aus einem eigenen Postfach.
Der Anbieter (Gmail und Google Workspace sind getestet), die Absenderadresse, ein
App-Passwort (Schlüsselbund oder `.secrets.toml`), das Zeitfenster und die Tage, das
Tageslimit (50; über 150 wird bei 150 gehalten, nach zwei Tagen in Folge), die Rampe
für ein neues Postfach (10 pro Tag in Woche 1), die Abstände und Länder, die nie
angeschrieben werden. **Test an mich senden** meldet sich über SMTP und IMAP an und
zeigt bei einem Fehler die genaue Antwort des Servers; **Geplanten Versand
einschalten** installiert den Worker-Job. [So funktioniert es](/help/sending).

## Kalender {#calendar}

Die geheime ICS-Adresse deines Kalenders (Google: Einstellungen, dein Kalender,
Kalender integrieren, geheime Adresse im iCal-Format; `webcal://` ist in Ordnung).
In Outlook oder Microsoft 365: Einstellungen, Kalender, Freigegebene Kalender,
Kalender veröffentlichen, dann den ICS-Link kopieren. In iCloud: Gib den Kalender als
öffentlichen Kalender frei. Behandle die Adresse wie ein Passwort.
Sie wird mit einem Probelauf getestet und nie wieder gezeigt. Vergangene Termine mit
einer externen teilnehmenden Person werden `meeting`-Interaktionen; nicht zugeordnete
warten auf Start unter **Ablegen**; Ereignisse der nächsten 7 Tage erscheinen auf der
Kalenderseite. Eine Einladung, die du abgelehnt hast, wird übersprungen, und eine, die
du nie beantwortet hast, wartet unter **Ablegen**, wenn die einladende Person kein
Kontakt ist: Einen Termin in deinen Kalender setzen kann jeder. Unter dem Formular:
der letzte Terminimport und **Termine jetzt importieren**.

## Sicherung {#backup}

**Auf diesem Rechner.** Alle 5 Minuten wird der Ordner in ein lokales Repository
gesichert, das nur wachsen kann, sodass ein Reset, eine gelöschte `.git` oder ein
Force-Push nichts verliert. **Lokale Sicherungen starten** macht die erste und plant
die restlichen ein (nur den Sicherungs-Job; der tägliche Abgleich bleibt, wie er ist);
`hermitcrm schedule install` tut dasselbe und mehr. Der Bereich ist *erledigt*, sobald
eine Sicherung gelaufen ist. Sie liegt in `~/.hermitcrm/backups/`, außerhalb des
Ordners; setze `backup_dir` in `config.toml`, um sie woanders zu halten, etwa auf
einer anderen Festplatte. Ein Rechner hat einen Sicherungs-Job: Sichert er schon einen
anderen Ordner, sagt die Schaltfläche das und lässt ihn in Ruhe.

**Online-Kopie (optional).** Ein Git-Remote (muss **privat** sein: Der Ordner enthält
deine Kontakte und Mail). Speichern setzt oder aktualisiert das Remote, versucht einen
Push und schaltet `push_enabled` ein, wenn er geklappt hat. Pushes laufen dann im
Hintergrund nach jedem Commit und blockieren nie. Das Remote ist die Kopie außerhalb
dieses Rechners; die lokale Sicherung ist die, die nichts umschreiben kann. Siehe
[Sicherungen und Rückgängig](/help/backups).

## Erscheinungsbild {#appearance}

Nachtmodus: aus (`theme = "light"`), an (`"dark"`) oder dem Betriebssystem folgen
(`"system"`).

Datumsformat: ein Format für jedes Datum, das die Seiten zeigen, und jedes Datumsfeld,
das sie annehmen (Listen, Formulare, Berichte, der Kalender). Wähle `YYYY-MM-DD`
(`date_format = "iso"`, der Standard), `DD-MM-YYYY` (`"dmy-dash"`), `DD/MM/YYYY`
(`"dmy"`) oder `MM/DD/YYYY` (`"mdy"`). Datumsfelder sind Textfelder in diesem Format,
mit einer Kalender-Schaltfläche; `YYYY-MM-DD` wird immer auch akzeptiert. Deine
Dateien, Exporte und das, was dein KI-Werkzeug liest, bleiben `YYYY-MM-DD`, was immer
du wählst.

Menü auf der linken Seite: aufgeklappt, mit Symbolen und Namen (`sidebar = "expanded"`,
der Standard), oder eingeklappt zu einer schmalen Spalte mit Symbolen (`"collapsed"`).
So startet das Menü. Die Schaltfläche **Menü einklappen** am Fuß des Menüs oder die
Taste **[** wechselt es, und der Browser erinnert sich an diese Wahl, bis du hier
einen anderen Start wählst. Ein eingeklapptes Menü zeigt seine Namen, während du
darauf zeigst oder mit Tab hindurchgehst; ein Punkt an einem Symbol steht für seine
Anzahl oder Warnung. Auf einem Telefon ist das Menü immer eine Zeile, die du wischt.
Eine `theme.css` kann den Start ebenfalls setzen und schlägt diese Einstellung:
`:root { --sidebar-start: collapsed; }`.

### Dein eigener Look: theme.css {#your-own-look-theme-css}

Um Farben oder Schriftarten zu ändern, lege eine Datei namens `theme.css` in deinen
Datenordner. Die App lädt sie nach ihren eigenen Stilen, also gewinnt, was sie setzt,
und sie wird mit dem Rest deiner Daten committet. Lösche die Datei, um zum
Standardaussehen zurückzukehren. Einstellungen > Erscheinungsbild sagt, ob die App sie
nutzt.

Der einfachste Weg ist, dein KI-Werkzeug zu fragen, zum Beispiel „mach mein Hermit CRM
blau“ oder „setz die Titel in dieselbe Schrift wie den Rest“. Verweise es auf diese
Seite (`hermitcrm help settings`). Die meisten Looks brauchen einen `:root`-Block.
Jede Farbe ist `light-dark(light value, dark value)`, sodass eine Zeile sowohl
Nachtmodus aus als auch an abdeckt. Die Farben, bei denen es sich am meisten lohnt,
mit ihren Standardwerten:

```css
/* My look for Hermit CRM. Delete this file to go back to the default. */
:root {
  --accent: light-dark(#166b4a, #6bc49a);      /* links, buttons, focus */
  --bg: light-dark(#f5f1e8, #1c1b18);          /* page background */
  --surface: light-dark(#fbf9f4, #24221e);     /* cards and tables */
  --text: light-dark(#17181a, #ece7dc);        /* body text */
  --muted: light-dark(#5c574e, #a8a193);       /* secondary text */
  --line: light-dark(#d2c8b4, #3f3a33);        /* borders */
  --line-strong: light-dark(#8f8778, #7a7264); /* borders of fields you type in */
  --sidebar: light-dark(#efebe2, #211f1c);     /* the menu on the left */
}
```

Behalte nur die Zeilen, die du änderst. Schriftarten sind auch Tokens: `--sans` ist die
Hauptschrift (die Sans-Serif des Systems), `--title-font` setzt die Seitentitel, den
Namen im Menü und die Zahlen auf Start (`var(--serif)`, die Serif des Systems), und
`--mono` setzt Code und Textfelder. `--title-font: var(--sans);` setzt die Titel in
die Hauptschrift; `--sans: ui-serif, Georgia, serif;` setzt alles in eine Serif. Jedes
Token und sein Standard steht in `static/tokens.css` im Hermit-CRM-Paket; lies es
dort, bearbeite es nicht (ein Update würde es überschreiben, und die Website teilt
es).

Die Datei kann auch gewöhnliche CSS-Regeln enthalten, die die eigenen der App schlagen.
Ein fertiger kühlerer Look, weiß und grau mit blauem Akzent und Sans-Serif-Titeln
(Hermit CRMs Look bis September 2026):

```css
/* A cooler look: white, grey and blue. Delete this file to go back to the default. */
:root {
  --bg: light-dark(#fbfbfc, #16171b);
  --surface: light-dark(#ffffff, #1e1f24);
  --surface-2: light-dark(#f7f7f9, #23242a);
  --subtle: light-dark(#f2f2f5, #2a2b32);
  --text: light-dark(#1b1b1f, #e6e6ea);
  --muted: light-dark(#5c5c66, #a4a4ae);
  --faint: light-dark(#8e8e98, #7c7c86);
  --line: light-dark(#d9d9de, #34353d);
  --line-strong: light-dark(#8e8e98, #7c7c86);
  --accent: light-dark(#1a4fd6, #7ea6ff);
  --info-bg: light-dark(#eef4ff, #1d2a44);
  --info-line: light-dark(#c7d8ff, #2f4675);
  --sidebar: light-dark(#eeeef1, #1b1c21);
  --sidebar-hover: light-dark(#e2e2e7, #26272e);
  --sidebar-active: light-dark(#d9d9e0, #30313a);
  --shadow-color: light-dark(rgba(20, 20, 30, .14), rgba(0, 0, 0, .5));
  --title-font: var(--sans);
}
/* section labels in lowercase instead of small caps */
h2 { font-variant-caps: normal; letter-spacing: 0; text-transform: lowercase; }
```

Zwei Grenzen halten deine Daten privat. Die Datei kann nichts laden: `@import` und
`url()`, die auf eine andere Datei oder Website zeigen, werden von der App blockiert,
und `hermitcrm doctor` und Einstellungen nennen die Zeile. Farben und Schriftarten, die
schon auf deinem Rechner sind, funktionieren; `data:`-URLs auch. Halte den
Textkontrast lesbar, mindestens 4,5:1 gegen den Hintergrund.

## Felder {#fields}

Felder, die dir gehören, zusätzlich zu denen, die Hermit CRM hat: ein Schlüssel, eine
Bezeichnung, ein Typ (Text, Zahl, Datum oder Auswahl) und wo sie erscheinen. Füge sie
einzeln hinzu, oder bearbeite `fields.toml` als Ganzes in dem Feld unter dem Formular
-- dieses Feld ist die Datei selbst, was du speicherst, ist das, was du liest. Ihre
Werte stehen im Front Matter des Datensatzes, zu dem sie gehören, wie jedes andere
Feld.

Ein Feld zu entfernen hört auf, es in Hermit CRM zu zeigen, und lässt jeden Wert, wo er
ist; beschreibst du es erneut, kommen sie zurück. Siehe [das Datenformat](/help/data-format).

## BCC-Erfassung, je Mailanbieter {#bcc-capture-per-mail-provider}

Wähle deinen **Mailanbieter**, und der IMAP-Server füllt sich selbst aus, mit einem
Hinweis, wo dieser Anbieter sein App-Passwort versteckt. Jeder von ihnen will ein
App-Passwort statt deines normalen, und das ist der Schritt, bei dem die Leute hängen
bleiben.

- **Gmail / Google Workspace**: `imap.gmail.com`. Schalte zuerst die Bestätigung in
  zwei Schritten ein; die Seite für App-Passwörter erscheint erst, wenn du das tust.
- **iCloud Mail**: `imap.mail.me.com`, ein App-spezifisches Passwort aus deinem
  Apple Account.
- **Fastmail**: `imap.fastmail.com`, ein App-Passwort mit IMAP-Zugriff.
- **Outlook.com / Microsoft 365**: Microsoft hat die Passwort-Anmeldung für IMAP bei
  den meisten Konten abgeschaltet, das scheitert hier also meist, wie das Passwort
  auch erstellt wurde. Was funktioniert, ist Weiterleiten oder BCC an eine Gmail-
  oder Fastmail-Adresse, die du für den Zweck hältst, und Hermit CRM auf diese
  zeigen zu lassen.

## KI: Anreichern und Ask the Hermit {#ai-enrich-and-ask-the-hermit}

`enrich_provider` (`auto`, `claude`, `codex`, `gemini`, `grok` oder `custom`),
`enrich_command` und `enrich_timeout`.

**Konto** (`enrich_account`) sagt, wie diese CLI angemeldet ist: `subscription`
(ein ChatGPT-, Claude- oder Gemini-Tarif, der Standard) oder `api` (ein API-Schlüssel).
Das zählt, weil ein Tarif nicht dieselben Modell-IDs bekommt wie ein API-Schlüssel,
und eines zu verlangen, das er nicht hat, scheitert glatt, statt still etwas anderes
zu wählen: Eine Codex-CLI, die mit einem ChatGPT-Konto angemeldet ist, antwortet
`The 'gpt-5-mini' model is not supported`. Bei einem Abonnement verlangt Hermit CRM
kein bestimmtes Modell, wo das bekanntermaßen zählt, und die CLI antwortet mit dem,
was der Tarif bekommt. Ein Modell, das du in die Felder unten tippst, wird immer
genutzt, egal welcher Kontotyp.

**Modell** wechselt zwischen der mittleren
Stufe (Standard; Claude: Sonnet) und der starken Stufe (Claude: Fable) für Anreichern
und [Ask the Hermit](/help/ask); `ai_tier` in `config.toml`. Antworten und Vorschläge
aus der mittleren Stufe bieten „Mit … wiederholen“ mit dem starken Modell an. Die zwei
Modellfelder (`enrich_model`, `enrich_model_strong`) überschreiben die Vorgaben des
Anbieters; ein drittes, `enrich_model_light` (nur `config.toml`), ist das günstigere
Modell, das die Scrape-Recherche und der Kritiker des Akquise-Bots nutzen. Der Bereich
zeigt, welche CLI im Einsatz ist, oder warum keine. Unter launchd oder systemd startet
der Prozess mit einem nackten PATH, also muss die CLI in `/usr/local/bin`,
`/opt/homebrew/bin` oder `~/.local/bin` sein, oder der Befehl muss ein voller Pfad
sein. Siehe [Anreichern](/help/enrich).

**Mach es zu deinem übergibt Anfragen an** (`adjust_agent`): der Agent, der baut, was
du auf der Seite [Mach es zu deinem](/help/adjust) beschreibst. Claude Code und Cursor
öffnen mit einem Klick, Codex und Gemini CLI bekommen einen Befehl zum Einfügen in ein
Terminal, und *keiner* gibt dir den Prompt zum Einfügen in einen beliebigen Agenten.
Bleibt es bei *dem Werkzeug oben*, folgt es dem Werkzeug, das Anreichern nutzt, wenn
das Claude Code, Codex oder Gemini CLI ist. Die erste Karte des Tabs „Allgemein“,
**Mach es mit deiner KI zu deinem**, öffnet dieselbe Seite, und jeder Bereich des
Tabs „Dein CRM“ hat einen Link *oder beschreib es*, der sie mit einer passenden
Anfrage startet.

## Autopilot {#autopilot}

Der Autopilot bereitet die Routinearbeit des Morgens direkt nach dem täglichen
Abgleich vor (`hermitcrm sync --apply`, der Job unter **Zeitplan**), sodass sie
wartet, wenn du die App öffnest. Es ist dieselbe Arbeit wie [Routinen](/help/adjust-routines),
eingebaut: Du schaltest jeden Teil einmal hier ein, ohne eine `routines.toml` zu
schreiben. Jeder Schalter ist **aus**, bis du ihn einschaltest, und einen
einzuschalten ist deine Einwilligung dazu, was er an dein KI-Werkzeug schickt:

| Schalter | Was an dein KI-Werkzeug geht, und wann |
|---|---|
| Antwortentwürfe | Nach dem Abgleich, für jede Person, die dir geschrieben hat und noch wartet: der Datensatz der Firma (so wie `hermitcrm show` ihn ausgibt) und dein Playbook, mit ausgeschalteten Werkzeugen. Ein Entwurf pro Person. |
| Follow-up-Entwürfe | Dasselbe, für jeden Thread, in dem du zuletzt geschrieben hast und in den Follow-up-Tagen aus Einstellungen nichts zurückkam. |
| Morgen-Briefing | Nichts: die heutigen Termine, fälligen Aufgaben und geschuldeten Antworten, auf diesem Rechner erstellt. |
| Vorschläge für den nächsten Schritt | Für jede offene Firma ohne nächsten Schritt und mit einem Gespräch in den letzten 14 Tagen: ihr Datensatz, im leichten Modell, Werkzeuge aus. Es schlägt einen nächsten Schritt und ein Datum vor. |

Was er vorbereitet, wartet auf Heute auf dich, unter **Für dich vorbereitet**. Entwürfe
erscheinen auch auf Start unter *Entwürfe aus Routinen*, wo du einen bearbeitest,
selbst sendest und *Ich habe es gesendet* anklickst, oder ihn *verwirfst*. Ein Vorschlag
für den nächsten Schritt hat **Freigeben** (er wird eine Aufgabe bei der Firma, ein
Commit), **Bearbeiten** (ändere zuerst den Text oder das Datum) und **Verwerfen**
(dieselbe Unterhaltung wird nicht erneut vorgeschlagen, bis etwas Neues darauf
protokolliert wird). **Nichts wird je gesendet, geplant oder für dich als bereit
markiert.** Eine Person, die schon einen Entwurf wartend hat (auch aus deinen eigenen
Routinen), bekommt keinen zweiten, und ein Thread, der einmal entworfen wurde, wird
nicht erneut entworfen, bis etwas Neues darauf protokolliert wird.

**Höchstens so viele vorbereitete Elemente pro Tag** (`autopilot_daily_cap`, Standard
15) stoppt einen Amoklauf: Sobald so viele Entwürfe und Vorschläge heute gemacht wurden,
warten die übrigen auf morgen. Das Morgen-Briefing zählt nicht.

Wenn ein Lauf nicht arbeiten kann (kein KI-Werkzeug gefunden, ein Werkzeug, das mit
ausgeschalteten Werkzeugen nicht laufen kann, oder jeder KI-Aufruf scheitert, etwa nach
einer abgelaufenen Anmeldung), sagt eine Zeile unter „Für dich vorbereitet“ auf Heute
*Autopilot konnte nicht laufen* mit dem Grund, und dieser Bereich sagt es auch, bis ein
Lauf klappt. Der Abgleich und seine Importe gehen trotzdem weiter.

In `config.toml`:

```toml
autopilot = { reply_drafts = true, follow_up_drafts = false, meeting_briefs = true, next_steps = false }
autopilot_daily_cap = 15
```

Die Entwürfe werden wie die einer Routine committet (`autopilot: <n> drafts`). Der
Tageszähler, der letzte Lauf, das heutige Briefing und die offenen Vorschläge liegen in
`.git/hermitcrm-autopilot.json`, das nie committet wird: Ein Vorschlag ist nicht im
Datensatz, bis du ihn freigibst.

## Vorschläge nach Kontakt {#after-contact-suggestions}

Direkt nachdem du etwas protokollierst, schlägt Hermit vor, was daraus folgt. Der
Schalter ist **aus**, bis du ihn hier einschaltest, und ihn einzuschalten ist deine
Einwilligung dazu, was er schickt. Ist er aus, macht Protokollieren überhaupt keinen
KI-Aufruf.

Ist er an, geht jede Interaktion, die du protokollierst (auf der Firmen- oder
Kontaktseite, per BCC, aus dem Kalender, aus einer LinkedIn-Unterhaltung, oder indem du
eine aus der Prüfung ablegst), an dein KI-Werkzeug **im leichten Modell, mit
ausgeschalteten Werkzeugen**, zusammen mit den drei Interaktionen davor bei dieser
Firma und den Feldern der Firma (Stufe, Wert, Land, Website, Tags, deine eigenen Felder
und offene Aufgaben). Ein Aufruf pro Interaktion, im Hintergrund: Die Seite wartet
nicht darauf. Die Antwort kann enthalten:

- **einen nächsten Schritt** mit einem Fälligkeitsdatum (er wird eine Aufgabe, wenn du
  ihn annimmst);
- **einen Stufenwechsel**, nur zu einer Stufe, die du eingerichtet hast und die die
  Stufenregeln erlauben, mit einem Satz dazu, warum;
- bis zu **fünf Fakten**: der Monatswert, eines deiner eigenen Firmenfelder mit
  `enrich = true` in `fields.toml` ([Felder](/help/settings#fields)), oder eine
  Notiz.

Jeder Vorschlag zitiert den Satz der Interaktion, aus dem er kommt. Einer, dessen Satz
nicht wörtlich in der Interaktion steht, wird weggeworfen, bevor du ihn siehst, und
ebenso einer, den der Datensatz ablehnen würde (eine unbekannte Stufe, ein Wert, der
keine Zahl ist). Etwas, in das du nur ein paar Wörter geschrieben hast, wird gar nicht
geschickt.

Was übrig bleibt, erscheint als **Vorschläge aus deinem letzten Kontakt** auf der
Firmenseite (und auf der Seite des Kontakts, für diese Person), und auf Heute unter
**Für dich vorbereitet**. **Übernehmen** schreibt es mit der normalen Änderung (ein
Commit, sodass [Rückgängig](/help/backups) es zurücknimmt); **Bearbeiten** ändert
zuerst Text oder Datum; **Verwerfen** lässt es fallen. Ein neuerer Vorschlag ersetzt
einen älteren derselben Art (den nächsten Schritt, die Stufe, ein Feld). Die
Interaktion selbst wird nie geändert.

Ein Import fragt nach höchstens **zehn** Interaktionen, den neuesten; seine
Zusammenfassungszeile nennt, wie viele weitere er übersprungen hat. Bei einem auf
einmal protokollierten Thread (eine LinkedIn-Unterhaltung, eine Reihe Mails mit einer
Person) wird nur die neueste Nachricht gefragt: Die früheren sind ihr Kontext. Fehlt
das KI-Werkzeug oder scheitert es, sagt dieser Bereich warum, bis ein Lauf klappt.
Eine einzelne Interaktion, die du von Hand protokollierst, zeigt ihren Job in der
oberen Leiste, bis die Vorschläge bereit sind.

In `config.toml`:

```toml
after_contact = true
```

Die Vorschläge liegen bei denen des Autopilots, in `.git/hermitcrm-autopilot.json`,
nie committet: nichts ist im Datensatz, bis du es übernimmst.

## Kundenordner {#client-folders}

Einstellungen > Dein CRM > **Kundenordner**: ein Ordner auf diesem Rechner, der pro
Firma einen Ordner hält, benannt nach ihr (`~/Clients/Example Labs BV`). Die Firmen-
und Kontaktseiten listen dann, was darin ist, und öffnen Dateien in ihren eigenen Apps;
siehe [Kundenordner](/help/companies#client-folders). Der Ordner muss außerhalb des
Datenordners sein, damit diese Dateien nie in git landen. Lass ihn leer, um ihn aus zu
lassen. `hermitcrm doctor` hat eine Zeile dafür, sobald er gesetzt ist.

## Abschlussstufen {#deal-stages}

Die Stufen, die ein Abschluss durchläuft, in Reihenfolge: Die Pipeline-Spalten, die
Stufenfilter und der Funnel folgen dieser Liste. Jede Stufe hat einen Namen
(Kleinbuchstaben, Ziffern und Bindestriche, höchstens 30 Zeichen) und eine **Rolle**,
die Hermit sagt, was sie bedeutet:

| Rolle | Bedeutung |
|---|---|
| open | Eine Spalte auf dem Board. Die erste ist, wo neue Firmen starten und wohin eine erneut geprüfte Firma zurückkehrt. |
| won | Ein gewonnener Abschluss. Zählt für die Erfolgsquote. |
| lost | Ein verlorener Abschluss. Ein Grund ist erforderlich. |
| closed | Jedes andere Ende, etwa ausgeschlossen. |
| parked | Vorerst außerhalb der Pipeline, mit einem Datum für die Rückkehr. |

Eine **bewertete** offene Stufe zeigt den Monatswert in ihrer Überschrift in
`PIPELINE.md`. Hoch und Runter sortieren um, Löschen entfernt eine Stufe, und die leere
Zeile fügt eine hinzu. Eine Stufe umzubenennen benennt sie bei jeder Firma und in jedem
Stufenverlauf um, in einem Commit zusammen mit der neuen Liste, sodass ein Rückgängig
alles zurücknimmt. Eine Stufe zu löschen, in der noch Firmen sind, fragt, wohin sie
gehen (und nach einem Grund, wenn diese Stufe eine verlorene ist). Eine Stufe kann nur
dann eine verlorene Stufe werden, wenn jede Firma in ihr schon einen Grund hat. Ohne
jede Einstellung gelten die Standards: prospect, engaged, discovery (bewertet), offer
(bewertet), won, lost, disqualified, temp-disqualified. Dashboards und Routinen, die
noch eine alte Stufe nennen, werden nach dem Speichern aufgelistet, nicht
umgeschrieben.
Dieselben Änderungen sind `hermitcrm stages` für einen Agenten (`hermitcrm help
adjust-stages`).

**Stufenregeln.** Standardmäßig lässt sich eine Firma in jede Stufe verschieben. Unter
**kann wechseln zu** hake für eine Stufe **nur diese** an und wähle, wohin eine Firma in
ihr als Nächstes gehen darf (ein Angebot darf zu won, lost oder zurück zu discovery,
aber nicht direkt zu prospect). Das Kästchen **Stufenregeln** unter der Tabelle sagt,
was mit einem Wechsel geschieht, den die Liste nicht erlaubt: **off** (der Standard)
ignoriert die Listen, **warn** vollzieht den Wechsel und sagt es dir, **enforce**
lehnt ihn ab. Erzwingen deckt jeden Weg ab, auf dem sich eine Stufe ändert: das Board
und die Firmenseite, `hermitcrm set`, dein KI-Agent und die Importe. Die Meldung nennt
die Wechsel, die erlaubt sind. **Trotzdem verschieben** (oder `--force` auf der
Kommandozeile) übergeht einen Wechsel; der Commit sagt es, und sonst hält es nichts
fest. Zwei Wechsel werden nie abgelehnt: eine geparkte Firma, die zur ersten Stufe
zurückkehrt, und eine Stufe, die du löschst und ihre Firmen in die von dir gewählte
Stufe schickt. Eine neue Firma darf in jeder Stufe starten. Würde die erste Nachricht,
die du protokollierst, eine Firma von der ersten Stufe weiterbewegen und die Regeln
verbieten das, wird die Nachricht protokolliert und die Firma bleibt, wo sie ist.
`hermitcrm check` warnt vor protokollierten Wechseln, die die heutigen Regeln verbieten
würden; der Verlauf selbst wird nie umgeschrieben.

## Ergebnisse {#outcomes}

Die Ergebnis-Auswahl für Interaktionen, eines pro Zeile, in Reihenfolge: Das erste ist,
was eine erkannte Antwort zählt, das letzte, was Schweigen über das Nachrichtenfenster
hinaus zählt. Auch hier: `message_window_days` (Standard 14) und `silent_days`
(Standard 14, die Stille-Liste des Kalenders und `PIPELINE.md`).
„Kontakt halten“ auf Start liest `keep_in_touch_days` (Standard 180), nur in
`config.toml` gesetzt.
Duplikate und eine leere Liste werden abgelehnt. Der Standard ist `successful`,
`interested`, `unsuccessful`: `interested` kennzeichnet eine Antwort, die Interesse
zeigt (auf der Akquise-Seite unter „Antworten mit Interesse“). Ein Ordner, der seine
eigene Liste gesetzt hat, bevor es `interested` gab, bekommt es hier angeboten, vor
dem letzten Ergebnis platziert, sodass Antworten und Schweigen zählen wie bisher;
nichts ändert sich, bis du **interested hinzufügen** drückst.

## Telefonie {#calling}

Deine eigenen Telefonnummern, und wie die Schaltfläche **Anrufen** auf einem Kontakt
wählt. Hermit platziert nie einen Anruf und prüft oder klingelt nie eine Nummer, die du
eingibst: Es reicht die Nummer, die du anklickst, an dein eigenes Telefon weiter,
sodass die Person, die du anrufst, deine eigene Nummer sieht.

- **Deine Nummern** (`my_numbers`): eine pro Zeile, jede mit ihrer Ländervorwahl
  (`+49 30 23125 111`, oder `0049 ...`), eine Bezeichnung dahinter, wenn du magst
  (`+49 30 23125 111 mobile`). Eine Nummer ohne Ländervorwahl wird hier abgelehnt,
  weil sie in einem anderen Land etwas anderes bedeuten würde. Das Anruf-Menü zeigt
  sie als **Anruf von**; bei mehr als einer wählst du dort die genutzte (Anruf von,
  `call_from`, leer heißt die erste), und der Betreff des Anrufs, den du protokollierst,
  nennt sie.
- **Wie die Schaltfläche „Anrufen“ wählt** (`call_device`): **Dieses Gerät** (`device`,
  ein `tel:`-Link; auf einem Mac ruft es über dein iPhone an, das [einmal eingerichtet
  werden muss](/help/contacts#iphone-calls-not-available-on-a-mac)), **Mein Telefon
  (QR-Code)** (`qr`, ein zu scannender Code) oder **Andere App** (`link`).
- **Link für eine andere App** (`call_link`): für Andere App der Link, den deine
  Anruf-App öffnet, mit `{number}` (+ und Ziffern) oder `{digits}` (nur Ziffern), wo
  die Nummer hinkommt, zum Beispiel `sip:{number}`.

Irgendetwas davon zu ändern berührt nie schon protokollierte Anrufe. Wie das Anruf-Menü
funktioniert, steht in [Kontakte](/help/contacts#call).

## Anrufe {#calls}

Die Anruf-Ergebnisse (`call_outcomes`) und Anruf-Arten (`call_types`), die ein
ausgehender Anruf aufzeichnen kann, eines pro Zeile; eine leere Liste und Duplikate
werden abgelehnt. Einen Namen umzubenennen oder zu entfernen ändert schon
protokollierte Anrufe nicht: Sie behalten den alten Namen. Was jeder Standard bedeutet,
steht in [Interaktionen](/help/interactions#calls).

## Zeitplan {#schedule}

Schreibgeschützter Status des täglichen Jobs (`hermitcrm sync --apply`: BCC, dann
Kalender),
installiert von `hermitcrm schedule install [--at HH:MM] [--serve]` über launchd (macOS)
oder systemd-Benutzereinheiten (Linux); unter Windows werden die `schtasks`-Befehle
zum Ausführen ausgegeben. Der Kopierbefehl zum Installieren steht auf der Seite.

Ein Mac, der zur geplanten Zeit schläft, führt den Job aus, wenn er aufwacht, was sein
kann, bevor das Netzwerk zurück ist. Der Job versucht dann eine fehlgeschlagene
Verbindung nach 10, 30, 60 und 120 Sekunden erneut (Mail und Kalender jeweils), bevor er
aufgibt und es meldet; ein falsches Passwort oder eine falsche Kalender-URL wird sofort
gemeldet.

## Zugriff {#access}

Schreibgeschützt: die zwei anderen Wege in denselben Ordner, beide aus einem Terminal
gestartet.

**Von deinem Telefon.** Die Web-App bindet an `host` in `config.toml`, standardmäßig
`127.0.0.1`, das nur dieser Rechner erreicht. `hermitcrm serve --host 0.0.0.0` bindet an
jede Schnittstelle und gibt die LAN-Adresse aus, die du auf dem Telefon öffnest;
`host = "0.0.0.0"` in `config.toml` macht es dauerhaft. Hermit CRM hat kein Passwort,
also kann jeder, der den Port erreicht, das CRM lesen und schreiben: Nutze ein Netz,
dem du vertraust, oder ein privates (Tailscale, WireGuard), kein öffentliches WLAN.

**Von einem KI-Client (MCP).** `hermitcrm mcp` spricht das Model Context Protocol über
stdin und stdout, sodass ein Desktop-KI-Client -- Claude Desktop, ChatGPT desktop,
Cursor -- das CRM ohne Terminal lesen und schreiben kann. Du startest es nicht selbst;
die Seite zeigt das JSON zum Einfügen in die MCP-Konfiguration des Clients, das es
startet. Weil es ein lokaler Prozess ist, der über eine Pipe spricht, muss der Client
auf diesem Rechner laufen: Eine Telefon-App erreicht es nicht, und der Telefonweg ist
die Web-App oben. Zehn Lese-Werkzeuge und sieben schreibende, jeder Schreibvorgang ein
Commit, den du rückgängig machen kannst. [KI-Agenten](/help/ai-agents) hat die
Werkzeugliste.

**Verbinde deine KI.** Derselbe Tab hat die Zeile oder den Block für Claude Code,
Claude Desktop und Cursor, ausgefüllt mit dem Pfad dieses Ordners und dem vollen Pfad
des Befehls `hermitcrm`, jeweils mit einer Kopier-Schaltfläche; Hermit schreibt nichts
in die KI-App. Siehe [KI-Agenten](/help/ai-agents#connect-your-ai).

## Hermit unterstützen {#support-hermit}

Hermit CRM ist kostenlos und Open Source. Der Link „Hermit unterstützen“ in den
Einstellungen und unten in der Seitenleiste öffnet seine
[Ko-fi-Seite](https://ko-fi.com/gijsbos) in deinem Browser, wo du ein Trinkgeld lassen
kannst. Es ist ein schlichter Link: Die App lädt nichts von Ko-fi und schickt ihm
nichts, und nichts in der App ändert sich, ob du gibst oder nicht.

## Über {#about}

Version und die Update-Prüfung, der Datenordner, seine Formatversion und
`hermitcrm doctor`, das die ganze Installation Zeile für Zeile prüft.

Die Update-Prüfung fragt einmal am Tag, schickt keine Kennungen und sagt, was sie fand:
eine neuere Version, „die neueste“, „noch keine Version veröffentlicht“, wenn dort, wo
sie fragt, nichts veröffentlicht ist, oder „konnte ... nicht erreichen“, wenn sie gar
nicht fragen konnte. Die letzten beiden sind nicht dasselbe wie aktuell zu sein, und
sie wird nicht sagen, dass sie es sind. Sie fragt PyPI, außer `update_url` in
`config.toml` zeigt woandershin; jede URL, die `{"version": "1.2.3"}` antwortet,
funktioniert, also reicht eine statische Datei auf einer Download-Seite. Schalte sie
mit `update_check = false` aus.

Wenn eine neuere Version existiert, zeigen die Zeile „Über“ und die Seitenleiste eine
Schaltfläche **Aktualisieren**. Ein Klick installiert sie (mit
`uv tool install hermitcrm@latest`, `pipx install --force hermitcrm` oder
`pip install --upgrade hermitcrm`, je nachdem, was Hermit CRM installiert hat, auch aus
einem Download), prüft, dass die neuen Dateien starten, startet die App neu und bittet
dich, **Neu laden** zu drücken. Es dauert etwa eine Minute. Deine Daten werden nicht berührt;
ändert die neue Version das Datenformat, wird der Ordner beim Start der App migriert,
in einem Git-Commit (siehe [Datenformat](/help/data-format)).

Scheitert die Installation oder startet die neue Version nicht, wird nichts neu
gestartet und das Panel sagt, was passiert ist, mit dem Befehl, der zur Version
zurückgeht, die du hattest.

Die Schaltfläche ist nur da, wenn sie arbeiten kann. Hermit CRM hat kein Passwort, also
zeigt eine App, die im Netz lauscht (`host` in `config.toml`), stattdessen den Befehl
zum Eintippen, und so tut es auch eine unter Windows, eine, deren `update_url` nicht
PyPI ist, und eine, die anders als mit `hermitcrm serve` gestartet wurde. Führe den
Befehl aus, dann starte die App neu: `launchctl kickstart -k gui/$(id -u)/io.hermitcrm.serve`
auf einem Mac, `systemctl --user restart hermitcrm-serve` unter Linux.

**Neustart nötig.** Wurde Hermit CRM hinter dem Rücken der App aktualisiert (ein
Terminal, ein Assistent), läuft die App noch in der alten Version, während die Dateien
die neuen sind, und Seiten können auf seltsame Weise scheitern. Die Seitenleiste und
Über sagen dann **Neustart nötig** mit einer Schaltfläche **Jetzt neu starten**, und
eine Fehlerseite in diesem Zustand sagt dasselbe.

## Feedback {#feedback}

`feedback_email` ist, wohin die Mail-Links des [Feedback](/help/feedback)-Formulars
zeigen: die Adresse des Machers, wenn du keine andere setzt, und
`feedback_email = ""` lässt nur **Text kopieren**. `feedback_prompt = false` blendet
die gelegentliche Frage auf Start aus; der Feedback-Link am Fuß jeder Seite bleibt.
Keines von beiden hat einen Schalter auf dieser Seite: Es sind Zeilen in `config.toml`.

Siehe auch: [Interaktionen](/help/interactions), [Anreichern](/help/enrich), [Versand](/help/sending), [CLI](/help/cli), [Datenformat](/help/data-format)
