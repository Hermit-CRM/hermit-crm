# Haftungsausschluss

Klare Worte, denn das zählt mehr als juristische Formulierungen. Verbindlich ist der
Text der Apache License 2.0, Abschnitte 7 und 8, in der Datei LICENSE, die mit Hermit
CRM kam.

## Was das ist {#what-this-is}

Hermit CRM ist kostenlos. Du zahlst nichts und schuldest nichts.

Es ist Version 1.0 und stabil für den täglichen Gebrauch, aber es ist nicht perfekt: Es
ändert sich zwischen Versionen noch, und es hat Fehler, die noch niemand gefunden hat.

Es kommt mit **keinerlei Gewährleistung**. Nicht dafür, dass es funktioniert. Nicht
dafür, dass es weiter funktioniert. Nicht dafür, dass es zu dem passt, was du damit tun
willst. Es wird „wie besehen“ bereitgestellt.

## Haftung {#liability}

Der Autor haftet nicht für irgendeinen Schaden, der aus der Nutzung dieser Software
entsteht. Dazu gehören, ohne darauf beschränkt zu sein:

- Verlorene, gelöschte, beschädigte oder unlesbare Daten.
- Sicherungen, die nicht liefen, falsch liefen oder nicht wiederhergestellt werden
  konnten.
- Verlorene Abschlüsse, verlorene Kunden, verlorener Umsatz, verlorene Zeit.
- Jeder mittelbare oder Folgeschaden jeder Art.

Das gilt auch, wenn du dem Autor gesagt hast, dass das Problem wahrscheinlich ist, und
auch, wenn der Autor es hätte kommen sehen müssen.

## Sicherungen sind deine Sache {#backups-are-yours}

Hermit CRM schreibt für jede Änderung einen git-Commit und kopiert deinen Ordner alle
paar Minuten in ein zweites Repository. Das ist eine Bequemlichkeit, keine Garantie.

**Du bist für deine eigenen Sicherungen verantwortlich.** Und dafür, zu testen, dass eine
Wiederherstellung wirklich funktioniert. Eine Sicherung, die du nie wiederhergestellt
hast, ist keine Sicherung. Sie ist eine Hoffnung. Stell ab und zu eine in einem
Wegwerfordner wieder her und prüf das Ergebnis mit eigenen Augen.

Wenn die Sicherung nicht läuft, nicht enthält, was du erwartet hast, oder sich nicht
wiederherstellen lässt, wenn du sie brauchst, liegt dieses Risiko bei dir.

## Deine Daten {#your-data}

Hermit CRM läuft auf deinem Rechner. Deine Daten sind ein Ordner voller Dateien, die dir
gehören, auf einer Platte, die du kontrollierst.

- Es sendet **keine Telemetrie**. Keine Nutzungsstatistiken, keine Absturzberichte,
  keine Pings.
- Der Autor **erhält, speichert und verarbeitet deine Daten nie**. Es gibt keinen
  Server, der sie empfängt. Es gibt kein Konto. Es gibt nichts, wovon du dich abmelden
  könntest.
- Nach der DSGVO bist **du der Verantwortliche** für alles, was du hineingibst. Deine
  Kontakte, deine Datensätze, deine Pflichten. Der Autor ist weder Auftragsverarbeiter
  noch gemeinsamer Verantwortlicher, weil nichts von dir je bei ihm ankommt.

Das eine, was die App von sich aus abruft, ist eine Versionsnummer, höchstens einmal am
Tag, um dir zu sagen, dass ein Update da ist. Es werden keine Kennungen gesendet.
Schalte es mit `update_check = false` in `config.toml` oder
`HERMITCRM_NO_UPDATE_CHECK=1` aus.

## Drittanbieter-Integrationen {#third-party-integrations}

Manche Funktionen sprechen mit Diensten, die nicht dem Autor gehören: dein Mail-Anbieter
über IMAP, die geheime Adresse deines Kalenders, Websites und LinkedIn-Seiten, die du es
lesen lässt, und KI-Kommandozeilenwerkzeuge wie Claude Code oder Codex.

- **Du lieferst deine eigenen Schlüssel, Passwörter und Adressen.** Sie bleiben auf
  deinem Rechner. Der Autor sieht sie nie.
- **Du bist dafür verantwortlich, die Bedingungen dieser Anbieter einzuhalten**,
  einschließlich der [LinkedIn-Nutzervereinbarung](https://www.linkedin.com/legal/user-agreement).
  Ob das Abrufen einer bestimmten Seite erlaubt ist, ist Sache zwischen dir und ihnen.
- **Du bist für deine eigenen DSGVO-Pflichten verantwortlich**, wann immer Daten deinen
  Rechner verlassen, zum Beispiel wenn einem KI-Werkzeug die Angaben eines Kontakts zum
  Anreichern oder Entwerfen gegeben werden. Das ist eine Übermittlung, die du gewählt
  hast, auf deiner Rechtsgrundlage, zu den Bedingungen dieses Anbieters.
- Die Kosten sind auch deine. KI-Werkzeuge stellen dir eine Rechnung, nicht dem Autor.

## E-Mail senden {#sending-email}

Hermit CRM sendet E-Mail nur, wenn du den Versand einschaltest, dann aus deinem eigenen
Postfach und nur Mail, die du senden wolltest oder freigegeben hast. Kaltmail braucht in
manchen Ländern die Einwilligung des Empfängers (in Deutschland zum Beispiel); du bist
der Absender und der Verantwortliche, und du entscheidest, wem du schreibst und was du
sendest. Hermit CRM prüft nicht das Recht deines Landes.

## Support {#support}

Den gibt es nicht.

Kein Support, keine Service-Level, keine Antwortzeit, keine Pflicht, irgendetwas zu
reparieren oder überhaupt zu antworten. Fehlerberichte und Patches sind willkommen und
können gut ignoriert werden. Siehe SECURITY.md für Sicherheitsmeldungen, die mit mehr
Sorgfalt gelesen werden, aber ebenfalls kein Versprechen beinhalten.

## Marke {#trademark}

Die Apache License deckt den Code. Sie räumt **keine** Rechte am Namen „Hermit CRM“
oder am Hermit-Logo ein (Apache 2.0, Abschnitt 6).

Fork den Code, ändere ihn, liefer ihn aus. Dafür ist die Lizenz da. Gib deinem Fork
einen anderen Namen, und nutze den Namen oder das Logo nicht so, dass es aussieht, als
unterstütze das Originalprojekt ihn.

Siehe auch: [Sicherungen und Rückgängig](/help/backups), [Einstellungen](/help/settings), [Feedback](/help/feedback)
