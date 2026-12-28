# Datenformat

Jeder Datensatz ist eine Markdown-Datei mit YAML-Frontmatter in einer festen Schlüsselreihenfolge; die Dateien sind die einzige Wahrheitsquelle.

```text
<data>/
  config.toml                 settings, every key optional and commented with its default
  messages.toml               optional draft wording, merged over the package defaults
  layout.toml                 optional page layout: section order, hidden fields, list columns
  .secrets.toml               optional secrets (gitignored, mode 600)
  .hermitcrm-format              data format version, one integer, committed
  PIPELINE.md                 generated, never edit by hand
  CLAUDE.md, AGENTS.md        rules for AI agents
  .claude/settings.json       git commands Claude Code may not run (see Backups and undo)
  .claude/skills/hermit/SKILL.md  the /hermit skill: Claude Code runs `hermitcrm help adjust` (Make it yours)
  .claude/skills/hermit-*/SKILL.md  five everyday skills: daily, log, research, weekly, import (see AI agents)
  MESSAGING.md                your outreach playbook (hermitcrm help playbook)
  outreach/<id>.md            one outreach item each; outreach/suppressed.toml, addresses never mailed again
  dashboards/<name>.toml      optional pages of your own at /d/<name> (see Dashboards)
  inbox/                      BCC and calendar items waiting for a decision
  routines.toml               optional routines: a morning brief, AI drafts (see Routines)
  drafts/                     drafts the routines wrote, waiting on Home; handled.tsv remembers closed ones
  companies/<slug>/company.md
  companies/<slug>/contacts/<contact-slug>.md
  companies/<slug>/interactions/<id>.md
  companies/<slug>/attachments/<hash>-<name>   files kept with notes, referenced from the interaction
```

Schreibvorgänge sind deterministisch: bekannte Schlüssel in der Reihenfolge unten,
unbekannte Schlüssel danach nach Namen sortiert und so erhalten, wie sie waren,
Datumswerte als `YYYY-MM-DD`, Zeitstempel als `YYYY-MM-DDTHH:MM` (Ortszeit), leere
Werte als `key:`, Texte Byte für Byte. Zwei Schreibvorgänge derselben Daten ergeben
identische Dateien, sodass Diffs nur echte Änderungen zeigen.

## Firma (`company.md`) {#company-company-md}

| Schlüssel | Typ | Hinweise |
|---|---|---|
| name | Text | Pflicht |
| slug | Text | entspricht dem Ordnernamen; ändert sich nie |
| website | Text | normalisiert, sodass das Schema dabei ist |
| linkedin | Text | |
| country | Code oder leer | ISO 3166-1 alpha-2; wählt auch die Sprache der Entwürfe |
| source | Enum | linkedin-search, referral, inbound, event, list, network, other |
| stage | Text | eine der Stufen in `config.toml` (`stages`); standardmäßig prospect, engaged, discovery, offer, won, lost, disqualified, temp-disqualified. Ein Name, den die Einstellungen nicht auflisten, wird trotzdem geladen (`check` warnt) |
| stage_changed | Datum | wird gesetzt, wann immer sich die Stufe ändert |
| lost_reason | Text | Pflicht in einer Stufe mit der Rolle verloren (standardmäßig `lost`); optional in einer geschlossenen oder geparkten Stufe (`disqualified`, `temp-disqualified`); sonst geleert |
| requalify_on | Datum oder leer | nur in einer geparkten Stufe (standardmäßig `temp-disqualified`): der Tag, an dem sie zurück in die Einstiegsstufe (`prospect`) geht |
| value_eur_month | Ganzzahl oder leer | |
| product_oneliner | Text | |
| next_step | Text | eine Zeile |
| next_step_due | Datum oder leer | |
| next_step_status | Enum | offen oder erledigt |
| next_step_done_on | Datum | der Tag, an dem es als erledigt markiert wurde; sonst weggelassen |
| tags | Liste | kann `[]` sein |
| stage_history | Liste von Maps | siehe unten; weggelassen, solange leer |
| created, updated | Zeitstempel | |

`tasks` ist eine Liste von Maps, fehlt, bis es eine gibt, an einer Firma **und** an
einem Kontakt:

```yaml
tasks:
  - {text: send the pricing page, due: 2026-09-24}
  - {text: check whether the audit landed, done: true, done_on: 2026-09-21}
```

`text` ist Pflicht; `due`, `done` und `done_on` (der Tag, an dem sie abgehakt
wurde, von der App geschrieben) sind optional. Der nächste Schritt einer Firma
wird abgeleitet, nicht gespeichert: Er ist die offene Aufgabe, die zuerst fällig
ist -- über die `tasks` der Firma, die `tasks` ihrer Kontakte und die
`next_step`-Felder hinweg, die ältere Dateien nutzen und die als eine weitere
Aufgabe gelesen werden.

Dazu jeder Schlüssel, den du selbst definiert hast (siehe unten), und jeder
Schlüssel, den Hermit CRM nicht kennt, der erhalten und unangetastet
zurückgeschrieben wird.

## Eigene Felder {#fields-of-your-own}

`fields.toml` neben deinen Daten beschreibt Felder, die Hermit CRM nicht hat:

```toml
[[field]]
key = "fit_score"          # the front-matter key, and the filter key
label = "fit"              # what the interface calls it
type = "number"            # text, number, date or select
applies_to = "company"     # company, contact or interaction
help = "0 to 100"          # optional, shown under the input
show_in = ["detail", "companies"]   # where it appears
```

`show_in` nimmt `detail` (die eigene Seite des Datensatzes) plus die Tabellen, in
denen der Datensatz vorkommt: `board` und `companies` für ein Firmenfeld,
`contacts` für einen Kontakt, `messages` für eine Interaktion. Wo ein Feld eine
Spalte ist, lässt es sich filtern und sortieren wie jedes eingebaute. Ein
`select`-Feld braucht `options`, und ein Feld mit `enrich = true` und einer
`description` wird der KI angeboten, wenn du Anreichern drückst.

Die Werte sind gewöhnliches Frontmatter, ein Feld, das du nicht mehr beschreibst,
verliert also nichts: Der Schlüssel bleibt in der Datei und kehrt zurück, sobald
du das Feld wieder beschreibst. Ein Schlüssel, den ein eingebautes Feld schon
nutzt, wird abgelehnt, denn ein eigenes Feld mit diesem Namen würde es verdecken.

Hermit CRM hatte bis 0.3.0 vier solche Felder eingebaut -- `my_score`,
`fit_score`, `fte_estimate` und `ae_count` --, die die Arbeitsweise einer einzelnen
Person waren statt die eines CRM. Ein bestehender Ordner, der sie nutzte, bekommt
eine `fields.toml`, die sie beschreibt, automatisch geschrieben, ohne dass eine
einzige Firmendatei angefasst wird.

Kein Text mehr seit Format 19: Das Frontmatter ist die ganze Datei. Der Freitext
einer Firma sind Firmennotizen, also Notiz-Interaktionen ohne Kontakt;
`hermitcrm check` warnt vor einem von Hand geschriebenen Text.

## Seitenlayout {#page-layout}

`layout.toml` neben deinen Daten ändert, wie die Seiten angeordnet sind, und
sonst nichts: die Reihenfolge der Abschnitte auf der Firmen-, Kontakt- und
Startseite und welche versteckt sind, die Felder, die eine Datensatzseite
verbirgt, und die Spalten der Listen Firmen und Kontakte.

```toml
[company]
sections = ["timeline"]              # first; the other sections follow in their usual order
hide_sections = ["merge"]
hide_fields = ["value_eur_month"]    # built-in or your own; the value stays in the file

[companies]
columns = ["name", "stage", "fit_score", "country", "next_step"]
```

Die Datei ist optional, und jeder Schlüssel ebenso; ohne sie sind die Seiten wie
ausgeliefert. Ein verstecktes Feld behält seinen Wert, auch wenn du ein Formular
speicherst, das es nicht zeigt. `hermitcrm check` meldet unbekannte Namen und
Syntaxfehler; die App überspringt sie so lange. Jeder Abschnittsname, jedes Feld
und jeder Spaltenschlüssel steht in [Seitenlayout](/help/adjust-layout).

## Dashboards (`dashboards/<name>.toml`) {#dashboards-dashboards-name-toml}

Optional, eine Datei pro Dashboard, angezeigt unter `/d/<name>`: ein `title`, ein
optionales `pin = true` (ein Link in der Seitenleiste) und `description`, und eine
`[[widget]]`-Tabelle pro Widget (eine Liste, eine Zählung, Balken pro Wert oder
ein Abschnitt der Berichte). Widgets nutzen die Filter-Schlüssel und die
Filter-Syntax der Listenseiten selbst, sie brauchen also nie eine Migration.
Sonst liest nichts diesen Ordner; `hermitcrm check` prüft ihn Zeile für Zeile.
Die vollständige Referenz steht in [Dashboards](/help/adjust-dashboards).

## Kontakt (`contacts/<slug>.md`) {#contact-contacts-slug-md}

`first_name`, `last_name` (mindestens eines von beiden), `slug`, `title`,
`linkedin`, `email` (klein geschrieben), `phone`, `role` (champion,
decision-maker, influencer, gatekeeper oder leer), `created`, `updated`. `phone`
ist Freitext und darf mehrere Nummern enthalten, getrennt durch ein Komma, ein
Semikolon, `|` oder eine neue Zeile, jede mit einer optionalen Bezeichnung davor
und einem Doppelpunkt dahinter oder einer Bezeichnung danach in Klammern
(`mobile: +49 30 23125 111; +44 20 7946 0123 (direct)`); das Anruf-Menü liest
jede einzelne (siehe [Kontakte](/help/contacts#call)). Kein Text mehr seit
Format 7: Notizen zu einer Person sind Notiz-Interaktionen (`hermitcrm check`
listet einen von Hand geschriebenen Text auf). Eine Datei, die noch einen
einzelnen `name`-Schlüssel hat, wird gelesen, indem beim ersten Leerzeichen
geteilt wird, und beim nächsten Speichern mit beiden Schlüsseln neu geschrieben.

## Interaktion (`interactions/<id>.md`) {#interaction-interactions-id-md}

`date` (Zeitstempel), `channel` (email, linkedin, call, whatsapp, meeting, note),
`direction` (out, in; für eine Notiz leer), `contact` (Kontakt-Slug; nur in
älteren oder importierten Dateien leer), `subject`, `framework` (optional,
weggelassen, wenn leer: die ID des Akquise-Leitfadens, mit dem die Nachricht
gebaut wurde, etwa `house` oder `trigger-tension-trust`, Kleinbuchstaben, Ziffern
und Bindestriche; sie wird die des Eintrags, wenn das Protokollieren einen
Akquise-Eintrag als gesendet markiert, und die ID bleibt, wenn der Leitfaden
später entfernt wird), `approach` (optional, weggelassen, wenn leer: der
Playbook-Ansatz, für den die Nachricht war), `lead_rule` (optional, weggelassen,
wenn leer: die Recherche-Regel, deren Lücke die Nachricht ausgelöst hat, etwa
`r08`; Kleinbuchstaben, Ziffern, Bindestriche und Unterstriche; sie wird die des
Eintrags, wenn das Protokollieren einen Akquise-Eintrag als gesendet markiert),
`outcome` (eine Zeile; siehe die konfigurierten Ergebnisse), `call_outcome` und
`call_type` (optional, weggelassen, wenn leer, nur bei einem ausgehenden Anruf:
was am Telefon passiert ist und wofür der Anruf war, jeweils eines von
`call_outcomes` / `call_types` in `config.toml`, gespeichert als der konfigurierte
Name; ein Name, der später aus der Liste entfernt wird, bleibt am Anruf, der ihn
hat; Migration 26 trimmt einen von Hand geschriebenen), `result` (alte Form:
success, unsuccessful oder leer), `source` (manual, bcc-import, calendar-import,
migration, outreach), `message_id` (Importe und E-Mails, die Hermit CRM selbst
gesendet hat: die Message-ID der Mail, oder
`ical:<UID>:<RECURRENCE-ID>:<attendee>` für ein Meeting), `attachments` (optional,
weggelassen, wenn leer, nach `message_id`: eine Liste mit einer Flow-Map pro
Datei, `{file: <hash>-<name>, name: <name>, size: <bytes>, type: <media type>}`;
`file` ist der Name unter `companies/<slug>/attachments/` (zwölf Hexzeichen des
SHA-256 des Inhalts, ein Bindestrich, der bereinigte Name), und `type` wird beim
Lesen aus dem Namen ermittelt). Text: die Nachricht oder Notizen wörtlich. ID:
`YYYY-MM-DDTHHMM-<channel>-<direction>-<contact or company>` (eine Notiz:
`YYYY-MM-DDTHHMM-note-<contact>`), bei Kollision `-2`, `-3`. Eine Notiz ist ein
Merkzettel, kein Kontaktpunkt: sie verschiebt nie den letzten Kontaktpunkt,
Ergebnisse, Wiedervorlagen oder Berichte.

## Stufenverlauf {#stage-history}

`stage_history` wird nur ergänzt, eine Map pro Stufenwechsel, der über Hermit CRM
gemacht wurde: `{date: YYYY-MM-DD, from: <stage>, to: <stage>, reason: <text>}`
(`reason` weggelassen, wenn leer; `from` ist `''` für die Stufe, in der eine Firma
angelegt wurde, wenn das nicht die Einstiegsstufe war, die erste offene:
standardmäßig `prospect`). Eine in den Einstellungen umbenannte Stufe wird in
jedem Eintrag umbenannt. Zusammenführen kombiniert beide Listen nach Datum. Er
speist den Funnel, die Zeit in der Stufe und die Abschlussdaten auf der Seite
Berichte. `hermitcrm backfill-history` rekonstruiert ihn aus Git für ältere
Firmen.

## Slugs {#slugs}

Klein geschriebenes ASCII, Wörter mit einzelnen Bindestrichen verbunden, höchstens
60 Zeichen; Umlaute und Akzente umgeschrieben (`ä` zu `ae`, `é` zu `e`);
Rechtsformen (gmbh, ag, bv, ltd, inc, sas, ...) nur aus dem Slug gestrichen; bei
Kollision `-2`, `-3`.

## Entwürfe von Routinen (`drafts/<id>.md`) {#routine-drafts-drafts-id-md}

Geschrieben von einem Routinen-Lauf (`routines.toml`, siehe
[Routinen](/help/adjust-routines)), entfernt, wenn du *Ich habe es gesendet*
drückst (was eine ausgehende Interaktion protokolliert) oder *Verwerfen*.
Frontmatter: `routine`, `made`, `record` (Firmen-Slug, oder `company/contact` für
eine Kontakt-Routine), `company`, `contact`, `channel`, `subject`, `basis` (die
Interaktion, auf die sie nachfasst), `reason`; der Text ist die Nachricht.
`drafts/handled.tsv` hat eine Zeile pro geschlossenem oder übersprungenem Entwurf
(Routine, Datensatz, Basis, was, wann), damit eine Routine denselben nicht
zweimal schreibt. Die letzten Läufe stehen in `inbox/.last-routines.json`, das
nicht in Git ist.

## Formatversion und Migrationen {#format-version-and-migrations}

`.hermitcrm-format` enthält eine Ganzzahl. Ändert eine Version das Format,
migriert der nächste Befehl den Ordner in einem Commit namens
`migrate: data format N → M (...)`, ohne je einen Interaktionstext anzufassen
(Format 6 ergänzt `.claude/settings.json` und die Sicherungsregeln in `CLAUDE.md`
/ `AGENTS.md`; Format 7 verschiebt den Notiztext jedes Kontakts in
Notiz-Interaktionen, eine Zeile, die mit `DD/MM/YYYY:` beginnt, auf jenen Tag
datiert, der Rest auf das `created` des Kontakts; Format 8 ergänzt den
`/hermit`-Skill (eine eigene Skill-Datei bleibt erhalten), die Regeln
„Adjusting Hermit“ in `CLAUDE.md` / `AGENTS.md`, wenn sie `hermitcrm help adjust`
noch nicht
nennen, und `inbox/.last-routines.json` in `.gitignore`; Format 9 räumt einen von
Hand geschriebenen Interaktionsschlüssel auf (Format 18 entfernt ihn wieder);
Format 12 ergänzt die Schlüssel für Planung, Versand und den Schreibvorgang der
LinkedIn-Sitzung an jedem Akquise-Eintrag (`queued`, `send_at`, `send_hash`,
`message_id`, `send_tries`, `send_error`, `send_note`, `invite_sent`, `accepted`,
`pitch_sent`), leer; Format 13 erlaubt `source: outreach` an einer Interaktion und
ändert keine Datei; Format 14 ergänzt die Regeln „Sending mail“ in `CLAUDE.md` /
`AGENTS.md`: ein Agent plant oder sendet nie ungefragt, siehe
[Versand](/help/sending); Format 15 und 16 trimmen einen von Hand geschriebenen
`framework`, schreiben ihn klein und entfernen einen leeren, erst an
Akquise-Einträgen und dann an Interaktionen); Format 17 entfernt den Schlüssel
`angle` aus Akquise-Einträgen und Format 18 aus Interaktionen. Format 19
verschiebt den Notiztext jeder Firma in Notiz-Interaktionen (Kanal `note`, kein
Kontakt, `source: migration`): eine Zeile, die mit einem Datum beginnt
(`21-10-2026`, `21/10/2026`, `21.10.2026` oder `2026-10-21`, gefolgt vom
Zeilenende, einem Leerzeichen, `:` oder `-`), öffnet an diesem Tag eine Notiz mit
den Zeilen darunter, Text vor der ersten datierten Zeile ist eine Notiz vom
Anlegen der Firma (sonst vom letzten Update), und `Imported fields (yyyy-mm-dd):`
öffnet auch eine. Die Tageszeit bleibt nicht erhalten. `company.md` behält sein
Frontmatter Byte für Byte, `updated` inklusive. Format 20 und 21 reservieren
Interaktionsanhänge und die Quelle `linkedin-import`, und Format 22 reserviert den
Akquise-Schlüssel `stage_override` (fehlt, wenn leer: die Stufe einer Firma, die
nicht offen war, als absichtlich ein Entwurf für sie gemacht wurde) und den
Überspringgrund `company-closed`, und Format 23 reserviert den
Akquise-Schlüssel `attachments` (fehlt, wenn leer: die Dateien, die mit einer
E-Mail hinausgehen, siehe [Versand](/help/sending)); keine ändert eine Datei.
Format 24 und 25 reservieren den Schlüssel `lead_rule` an Akquise-Einträgen und
dann an Interaktionen (fehlt, wenn leer; ein von Hand geschriebener wird getrimmt
und klein geschrieben, und ein leerer oder einer, der nicht wie eine Regel-ID
geformt ist, wird verworfen). Format 26 lässt eine Interaktion ein Anrufergebnis
und einen Anruftyp erfassen. Format 27 und 28 reservieren, was Sequenzen
schreiben, und ändern keine Datei: an einem Akquise-Eintrag die Schlüssel
`enrolment`, `step` und `mailbox` (fehlt, wenn leer), den Zustand `planned` (die
freigegebene Mail einer Sequenz, die auf ihren Tag wartet), den Überspringgrund
`sequence-stopped` und den Kanal `whatsapp`; an einer Interaktion die Quelle
`reply-import`. Die Aufnahme einer Sequenz ist eine Datei in `sequences/<id>.md`,
nur Frontmatter, und die Definitionen stehen in `sequences.toml`. Format 29
ergänzt die Regeln „Sequences“ in `CLAUDE.md` / `AGENTS.md`: ein Agent gibt nie
eine Sequenz frei. Format 30 lässt eine Aufnahme `auto_replies` erfassen, die
Message-IDs der Abwesenheitsmails, die sie pausiert haben (fehlt, wenn keine;
keine Datei ändert sich). Format 31 ändert einen Punkt in den Regeln „Sending
mail“ in `CLAUDE.md` / `AGENTS.md`: ein Agent ändert auch die Liste `mailboxes`
in `config.toml` nicht. Eine Datei, die du bearbeitet hast, bleibt unangetastet.
Das neueste Format ist 31; `hermitcrm migrate --dry-run` listet zuerst die
Dateien, und `git revert` macht es rückgängig. Ein Ordner, den ein neueres
Hermit CRM geschrieben hat, wird abgelehnt, bis du aktualisierst.

## Commits {#commits}

Ein Commit pro Schreibvorgang, mit fester Nachrichtenform:
`company: <slug> created`, `company: <slug> stage <old> -> <new>`,
`contact: <company>/<slug> updated`, `interaction: <company> <channel> <direction> <contact> <date>`,
`import: ...`, `bcc: ...`, `calendar: ...`, `bulk: <summary>` für ein
`hermitcrm set` (viele Datensätze, ein Commit, mit eigenem Rückgängig),
`routine: <name>: ...`, `ai: ...` für Anreicherung und von Agenten gemachte
Änderungen (`ai: adjust: <what>` für eine Änderung über
[Mach es zu deinem](/help/adjust)), `pipeline: rebuild`. Zurückrollen geht mit
`hermitcrm undo <sha>`, einem neuen Commit namens `Revert "<subject>"` (Gits
eigenes Revert), oder mit einfachem Git: `git checkout <sha> -- <path>`, dann
`hermitcrm rebuild`.

Siehe auch: [Firmen](/help/companies), [Interaktionen](/help/interactions), [KI-Agenten](/help/ai-agents), [Versand](/help/sending), [CLI](/help/cli)
