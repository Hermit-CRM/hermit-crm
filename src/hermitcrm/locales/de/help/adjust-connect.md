# Mach es zu deinem: Daten hereinholen

Ein Rezept für deinen KI-Agenten: Firmen, Kontakte, Mail und Termine aus Dateien und den Werkzeugen, die der Nutzer schon hat, in Hermit holen.

Lies zuerst `hermitcrm help adjust`; seine Regeln gelten auch hier.

## Was der Nutzer fragen kann, und wie {#what-the-user-can-ask-for-and-how}

| Wunsch | Wie | Wer macht es |
|---|---|---|
| „Diese Liste importieren“ (ein CSV-, TSV- oder .xlsx-Export aus einem anderen Werkzeug) | `hermitcrm import FILE`: eine Vorschau, dann `--apply` | du |
| „Meine Mail mit Interessenten protokollieren“ | BCC-Erfassung: ein Postfach, das Hermit jeden Morgen liest | der Nutzer, in Einstellungen > E-Mail & Kalender |
| „Meine Termine protokollieren“ | Kalenderimport über die geheime Adresse des Kalenders | der Nutzer, in Einstellungen > E-Mail & Kalender |
| „LinkedIn-Profile und Websites beim Surfen speichern“ | das Bookmarklet auf der Seite Erweiterung | der Nutzer, im Browser |
| „Claude Desktop oder ChatGPT mein CRM lesen lassen“ | der MCP-Server, `hermitcrm mcp` (siehe `hermitcrm help ai-agents`) | der Nutzer, in den Einstellungen dieser App |
| „Jede Stunde mit meinem anderen Werkzeug abgleichen“, Webhooks, ein API-Schlüssel | noch nicht unterstützt | siehe unten |

BCC und Kalender brauchen ein Passwort oder eine geheime Adresse. Frag nie danach,
schreib sie nie in eine Datei: Schick den Nutzer zu den Einstellungen, die Geheimnisse
aus git heraushalten.

## Ausgearbeitetes Beispiel: ein Import {#worked-example-an-import}

„Importiere ~/Downloads/leads.csv (ein Export aus meinem Akquise-Werkzeug). Gleiche
bestehende Firmen anhand der Website ab; zeig mir zuerst, was angelegt würde.“

```bash
hermitcrm import ~/Downloads/leads.csv
```

Ohne `--apply` gibt das nur den Plan aus: eine Zeile pro Zeile mit ihrer Aktion
(**create**, **update** nur leerer Felder, **keep** oder **skip**) und Warnungen.
Bestehende Firmen werden über Slug oder Website-Domain abgeglichen, Kontakte über die
E-Mail-Adresse, sonst über den Namen, daher legt ein zweiter Import derselben Datei
nichts doppelt an. Zeig dem Nutzer die Zahlen und ein paar Zeilen. Wenn eine Spalte im
falschen Feld gelandet ist, ordne sie zu und zeig die Vorschau erneut:

```bash
hermitcrm import ~/Downloads/leads.csv --map "Company Website=website" --map "Score=custom_fit_score"
```

Ein eigenes Feld des Nutzers wird als `custom_<key>` zugeordnet und braucht dieses Feld
zuerst in `fields.toml` (`hermitcrm help adjust-fields`); eine Spalte, die genau wie der
Schlüssel heißt, ordnet sich von selbst zu. Spalten, die niemand zuordnet, bleiben als
Zeilen in den Notizen. Wenn der Nutzer zustimmt:

```bash
hermitcrm import ~/Downloads/leads.csv --map "Company Website=website" --apply
hermitcrm check
```

`--apply` schreibt alles in einem Commit (`import: 12 companies created, ...`);
committe nicht noch einmal. Rückgängig: `hermitcrm undo <commit>`. Derselbe Import mit
derselben Vorschau steht auf der Seite Import (`/import`) für einen Nutzer, der lieber
klickt.

## Noch nicht unterstützt: Code ausführen {#not-supported-yet-running-code}

Hermit führt keinen Code aus dem Datenordner aus: keine Skripte nach Zeitplan, keine
Webhooks, keine API-Schlüssel für andere Dienste. Ein geklonter oder geteilter Ordner
darf nie von selbst etwas ausführen. Also für „mit meinem anderen Werkzeug abgleichen
halten“:

1. Sag klar, dass Hermit das noch nicht kann.
2. Biete an, was heute geht: ein Export aus diesem Werkzeug, wie oben importiert (und
   später wieder; der Abgleich verhindert doppelte), oder BCC-Erfassung für Mail.
3. Wenn der Nutzer es trotzdem will, schreib die Feature-Anfrage
   (`hermitcrm help adjust-feature`).

Schreib nie ein Skript, das hinter Hermits Rücken Datensätze ändert, und installiere
keins in launchd, cron oder im Ordner.

## Sicherheit {#safety}

- Vor jedem Import die Vorschau; erst anwenden, wenn der Nutzer die Zahlen gesehen hat.
- Importe aktualisieren nur leere Felder; sie überschreiben nie, was der Nutzer
  eingetragen hat.
- Keine Geheimnisse in irgendeiner Datei, nie.

Siehe auch: [Mach es zu deinem](/help/adjust), [Import](/help/import), [Einstellungen](/help/settings), [KI-Agenten](/help/ai-agents)
