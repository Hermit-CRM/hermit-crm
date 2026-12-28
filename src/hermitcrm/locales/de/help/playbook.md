# Playbook

`MESSAGING.md` in deinem Datenordner: was du verkaufst, an wen, und wie du schreibst, pro Ansatz.

Das Playbook ist der eine Ort, an dem Hermit CRM etwas über dein Geschäft lernt. Die
Akquise-Entwürfe, Routinen und dein eigener KI-Agent lesen es. Es funktioniert für jedes
B2B-Geschäft (eine Dienstleistung, Software, eine Agentur); jeder Teil ist optional außer dem
Minimum, das der Akquise-Bot braucht (unten, unter „Bereit für den Akquise-Bot“).

Fülle es unter **Einstellungen > Playbook** (`/settings/playbook`) aus: ein Tab pro
Ansatz, ein Feld pro Teil mit einem Beispiel daneben, eine Anzeige, die zeigt, wie
viel ausgefüllt ist, und ein Speichern-Knopf, der im Blick bleibt. Oder bearbeite `MESSAGING.md`
selbst, oder bitte deinen KI-Agenten darum.

## Ansätze {#approaches}

Ein Ansatz ist ein Angebot an eine Zielgruppe. Die meisten haben einen. Wenn du
verschiedenen Firmen verschiedene Dinge verkaufst (Coaching für Gründer, die noch
selbst verkaufen, Teamaufbau für Firmen, die schon Vertriebler haben), gib jedem seinen eigenen Ansatz. Jeder Ansatz ist für sich vollständig:
Angebotszeile, idealer Kunde, Personas, Belege, Stimme, Kanäle, Don'ts,
Ausschlusskriterien und Lektionen.

- **Neuer Ansatz** beginnt leer oder als Kopie eines anderen; **Diesen Ansatz
  duplizieren** kopiert alles, sodass du nur änderst, was sich unterscheidet.
- Der Akquise-Bot wählt den Ansatz, zu dem eine Firma passt (siehe „Welcher Ansatz zu einer
  Firma passt“), und entwirft nur mit den Teilen dieses Ansatzes.
- Ein Ansatz, der noch nicht ausgefüllt ist, wird einfach nicht benutzt; die anderen schon.

Für ein getrenntes Geschäft mit eigener Pipeline benutze stattdessen einen zweiten Datenordner
(`hermitcrm init`): ein Ordner hält eine Pipeline und einen Satz
Nachrichtenstatistiken.

## Zwei Hälften {#two-halves}

- **Das Frontmatter** (das YAML zwischen den beiden `---`-Zeilen oben) ist
  für Hermit CRM selbst: pro Ansatz sein Name, Angebotszeile, idealer Kunde, harte
  Ausschlusskriterien, Personas und, wenn du es setzt, seine Nachrichten-Leitfäden. Die App
  liest es, um Interessenten zu wählen und zu sortieren; einer KI wird es nie als Anweisung gegeben.
- **Der Textkörper** (alles darunter) ist für Menschen und KI: die allgemeinen Hinweise zu
  Slots und Sprachen, dann ein Block `# Approach: <name>` pro Ansatz
  mit dem Rest.

## Das Frontmatter {#the-front-matter}

```yaml
---
approaches:
  - name: Booking software
    offer_line: "We build booking software for clinics."
    icp:
      industries: [healthcare, dental]
      countries: [NL, BE, DE]  # two-letter codes
      ranges:                  # your own company fields: [min, max]
        employees: [5, 200]
      funding: [bootstrapped, seed]
      signals: [new-location, hiring-reception]   # positive signals
    disqualifiers:
      - tag_present: [customer, do-not-contact]
    personas:
      owner: {titles: ["Owner", "Practice Manager", "Managing Director"]}
      ops: {titles: ["Operations Manager", "COO"]}
---
```

| Schlüssel | Was er enthält |
|---|---|
| `name` | Der Name des Ansatzes, eindeutig in der Datei; sein Textkörper-Block ist `# Approach: <name>`. |
| `offer_line` | Was du verkaufst, in einem Satz. Eine pro Ansatz: eine Liste wird abgelehnt. |
| `first_step_offer` | Optional. Der erste Schritt, den eine Antwort auf Interesse anbietet, in einem Satz („Der erste Anruf ist kostenlos und dreht sich ganz um dich, ohne Verkaufsgespräch.“). Bleibt im Entwurf weg, wenn es leer ist. |
| `icp` | Der ideale Kunde: `industries`, `countries`, `funding`, `signals` (Listen kurzer Wörter) und `ranges` (unten). Lass jedes davon leer. |
| `disqualifiers` | Harte Gründe, warum eine Firma kein Interessent für diesen Ansatz ist (unten). |
| `personas` | Pro Käufertyp die Job-`titles`, die dazugehören. Optionale Listen `pains`, `cares` und `ignores`. |
| `frameworks` | Optional. Der Nachrichten-Leitfaden, mit dem dieser Ansatz Erstnachrichten schreibt, und die, die man dagegen testet (unten). Weggelassen benutzt der Ansatz `house`. |

### Bereiche auf deinen eigenen Feldern {#ranges-on-your-own-fields}

Hermit CRM hat keine eingebaute Mitarbeiter- oder Teamgröße: was eine Firma „ist“, lebt
in den Feldern, die du selbst definiert hast ([Felder anpassen](/help/adjust-fields),
`fields.toml`). `ranges` ordnet eines dieser Firmenfelder `[min, max]` zu,
so viele du willst: eine Mitarbeiterzahl, ein Umsatzband, die Zahl der Vertriebler,
die Zahl der Standorte. Ein Zahlenfeld wird gelesen, wie es ist; ein Textfeld nach
der ersten Zahl darin, sodass `~13` als 13 zählt. `hermitcrm check` warnt, wenn ein
Bereich ein Feld nennt, das der Ordner nicht hat.

### Kein Interessent {#not-a-prospect}

Schreibe jeden Grund, warum eine Firma kein Interessent für diesen Ansatz ist, in seinen
Abschnitt `## Disqualifiers`, einen pro Zeile („sie haben schon einen Vertriebsleiter“,
„sie arbeiten mit einer Agentur“, „öffentlicher Sektor“). Die KI wägt sie gegen das ab, was
sie findet, und sagt warum; du entscheidest.

Eine Prüfung macht die App selbst, ohne KI: `tag_present` lässt jede
Firma mit einem dieser Tags aus (`customer`, `do-not-contact`).

### Welcher Ansatz zu einer Firma passt {#which-approach-a-company-gets}

Der ideale Kunde entscheidet, auf Basis dessen, was Hermit CRM weiß: deine Bereiche, das
Land und Branchen als Tags. Ein Ansatz, in dessen Bereich oder Länder die
Firma nicht fällt, oder dessen Tags sie ausschließen, wird ausgelassen. Von den übrigen
gewinnt der mit den meisten Treffern. Ein leeres Feld kann nicht entscheiden: wenn zwei
Ansätze gleich bleiben, fragt der Bot dich und sagt, was fehlte („keine
Mitarbeiter“). Finanzierung und positive Signale sind für die Recherche, nicht für diese
Wahl.

### Abmeldezeile (optional) {#opt-out-line-optional}

Neben `approaches:` darf das Frontmatter ein `opt_out` für den ganzen
Ordner enthalten: die Zeile, die der Akquise-Bot am Ende einer kalten ersten E-Mail hinzufügt.
Ein Satz für jede Sprache, oder einer pro Sprachcode, mit Rückfall auf
`en`:

```yaml
opt_out:
  en: "Not for you? Say so and I won't write again."
  de: "Passt nicht? Sag kurz Bescheid, dann schreibe ich nicht mehr."
```

Ohne es wird keine solche Zeile hinzugefügt.

### Personas {#personas}

Der Titel eines Kontakts wählt die Persona: ganze Wörter, jede Schreibweise, und der längste
passende Titel gewinnt, sodass `Head of Sales Operations` nicht als
`Head of Sales` genommen wird. Ein Titel, den keine Persona listet, bekommt keine Persona.

### Leitfäden {#frameworks}

Ein Leitfaden ist ein Rezept für eine erste Nachricht: seine Teile, wie lang sie sein darf
und was sie fragt. `frameworks` ist optional. Ohne es benutzt ein Ansatz `house`,
das Rezept, das Erstnachrichten schon immer benutzt haben, und nichts ändert sich.

```yaml
approaches:
  - name: Booking software
    frameworks:
      default: trigger-tension-trust
      testing: [house]
      answers: {deal: large, buyer: exec, volume: low, research: five, tone: plain}
```

- `default` ist eine Leitfaden-id. Der Akquise-Bot schreibt die Erstnachrichten dieses Ansatzes
  damit.
- `testing` ist eine Liste von bis zu zwei ids, die man gegen den Standard testet: keine doppelt,
  und nicht der Standard selbst. Split-Tests und der Vergleichsmodus benutzen sie; sie kommen
  in einer späteren Version.
- `answers` vermerkt die Antworten auf die Einrichtungsfragen, aus denen der Standard gewählt
  wurde. Die Einrichtungsfragen kommen in einer späteren Version; bis dahin stellt `hermitcrm check`
  nur sicher, dass jede Antwort eine ist, die es kennt: `deal` (small, mid, large, xl),
  `buyer` (exec, lead, staff), `volume` (low, mid, high), `research` (minute,
  five, fifteen) und `tone` (plain, warm, blunt).

Die ids sind die der Leitfadenbibliothek: `default_frameworks.toml` im
Hermit-CRM-Paket, mit jedem Leitfaden, den du in `frameworks.toml`
in deinem Datenordner hinzufügst oder änderst, obendrauf. Eine Hilfeseite, die jeden Leitfaden beschreibt, kommt
später. `hermitcrm check` nennt eine id, die die Bibliothek nicht hat, und einen Schlüssel oder eine
Antwort, die es nicht kennt.

Drei Schlüssel eines Leitfadens in `frameworks.toml` ändern, was eine erste Nachricht darf.
`questions = [min, max]` setzt, wie viele Fragen sie stellt, bis zu zwei
(`[2, 2]` ist genau zwei; eine LinkedIn-Kontaktnachricht darf auch keine stellen).
`links = "allowed"` erlaubt ihr, einen Link zu tragen; ein Buchungslink wird so oder so abgelehnt,
und eine Antwort oder ein Follow-up bekommt nie einen Link. `needs = ["gap"]` lässt ihn eine
brauchbare, frische Lücke aus deinen Rechercheregeln brauchen; ohne eine fällt der Entwurf auf
den Standard-Leitfaden des Ansatzes zurück, oder auf `house`, und sagt das auf der Karte.

## Der Textkörper {#the-body}

Jeder Ansatz-Block enthält diese `## `-Überschriften. Ein Kommentar unter jeder Überschrift sagt,
was dort hinkommt; der Text, den du darunter schreibst, zählt.

| Überschrift | Was dort hinkommt |
|---|---|
| `## Offer` | Das Ergebnis, das ein Kunde bekommt, wie eine Zusammenarbeit läuft, was du nicht machst. |
| `## Personas` | Pro Persona: die 2-3 wichtigsten Probleme, was sie interessiert und was nicht. |
| `## Proof` | Kundenergebnisse, eines pro Zeile, beginnend mit `- `. Entwürfe dürfen nur diese zitieren. |
| `## Why you` | Warum du, statt es selbst zu machen, jemanden einzustellen, einen anderen Dienstleister zu nehmen oder gar nichts zu tun. |
| `## Voice` | Ton, Wörter, die du benutzt und vermeidest, Grußformel, förmliche oder informelle Anrede. |
| `## Channels` | Pro Kanal: wofür eine erste Nachricht ist, ihre Länge, was sie fragt. |
| `## Don'ts` | Was eine Nachricht nie tun darf. |
| `## Disqualifiers` | Weitere Gründe, warum eine Firma kein Interessent ist, für die KI zum Abwägen. |
| `## Lessons` | `### Worked`, `### Didn't work` und `### Still testing`: was du probiert hast. Entwürfe folgen dem, was funktioniert hat, und meiden, was nicht. |

Schreibe sie in irgendeiner Sprache; ein Entwurf wird trotzdem in der Sprache des Kontakts geschrieben.

## Bereit für den Akquise-Bot {#ready-for-the-outreach-bot}

Ein Ansatz ist bereit, wenn er eine Angebotszeile, etwas im Profil des idealen Kunden,
eine Persona mit Titeln und eine Belegzeile hat. Der Akquise-Bot läuft,
wenn mindestens ein Ansatz bereit ist, und benutzt nur die bereiten.
`hermitcrm playbook` (oder `hermitcrm playbook status`) sagt pro Ansatz, was
ausgefüllt ist und was fehlt; Einstellungen > Playbook zeigt dasselbe.

## Entwirf es aus meiner Website oder einem Dokument {#draft-it-from-my-website-or-a-document}

Unter Einstellungen > Playbook gib deine Website-Adresse an, lade eine PDF-, Word- (.docx-)
oder Textdatei hoch (ein Sales-Deck, ein One-Pager), oder füge Text ein, und klicke
**Entwerfen**. Hermit CRM liest die Startseite der Website und bis zu vier Seiten
derselben Website, die das Geschäft beschreiben (Über uns, Leistungen, Preise und
so). Deine KI-CLI (die unter Einstellungen > KI, ohne Werkzeuge ausgeführt) schlägt dann
jeden Teil des Ansatzes allein aus diesem Text vor. Der Vorschlag füllt das
Formular; nichts wird gespeichert, bis du Speichern klickst. Er erfindet nie Belege: ein Ergebnis,
das dein Text nicht nennt, bleibt leer.

## Meine Stimme aus meinen gesendeten E-Mails lernen {#learn-my-voice-from-my-sent-emails}

Wenn das CRM E-Mails hat, die du gesendet hast (von Hand protokolliert, per BCC-Erfassung oder mit der
Erweiterung), gibt **Meine Stimme aus meinen gesendeten E-Mails lernen** deine neuesten
(der zitierte Thread unter jeder bleibt heraus) an deine KI-CLI, die deine
Stimme im Feld Stimme beschreibt. Prüfe es, dann Speichern.

## Ein Playbook von früher {#a-playbook-from-before}

Ein Datenordner, der entstanden ist, bevor das Playbook Ansätze hatte, behält sein `MESSAGING.md`
genau wie es ist; nichts ändert sich von selbst. `hermitcrm check` sagt „nicht für den
Akquise-Bot eingerichtet“ (ein Hinweis, kein Fehler). So richtest du es ein:

```
hermitcrm playbook upgrade --dry-run   # print the result, write nothing
hermitcrm playbook upgrade             # one commit
```

Es fügt das Frontmatter mit einem Ansatz oben hinzu und den Block dieses Ansatzes
am Ende, und behält jede Zeile, die du hattest, Byte für Byte (deine „Was
funktioniert hat“-Notizen eingeschlossen). Es noch einmal laufen zu lassen ändert nichts. Einstellungen > Playbook
zu speichern tut dasselbe und füllt es sofort aus.

Verwandt: [Akquise-Bot](/help/outreach), [Nachrichten](/help/messages), [Nachrichten anpassen](/help/adjust-messages), [Einstellungen](/help/settings), [Anreichern](/help/enrich), [CLI](/help/cli)
