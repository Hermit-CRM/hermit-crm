# Mach es zu deinem: Etwas, das Hermit noch nicht kann

Ein Rezept für deinen KI-Agenten: Wenn ein Wunsch neuen Code braucht, prüf zuerst, ob die Dateien ihn schon abdecken, schreib dann eine Feature-Anfrage oder bau ihn, für einen Entwickler, in dessen eigener Kopie.

Lies zuerst `hermitcrm help adjust`; seine Regeln gelten auch hier.

## 1. Prüfen, ob es schon möglich ist {#1-check-whether-it-is-already-possible}

Die meisten Wünsche sind ein Feld, ein Layout, ein Dashboard, eine Routine oder eine Vorlage in Verkleidung. Probier diese, bevor du etwas anderes tust:

| Der Nutzer will | Es ist |
|---|---|
| Eine eigene Liste von Abschlüssen, Partnern oder Investoren | Firmen mit einem Feld (`type = "partner"`) und einem angepinnten, darauf gefilterten Dashboard (`hermitcrm help adjust-fields`, `hermitcrm help adjust-dashboards`) |
| Ein Abschlusswert, eine Wahrscheinlichkeit, ein Verlängerungsdatum | ein Zahl- oder Datumsfeld |
| „Das ausblenden“, „jenes zuerst“ | ein Seitenlayout (`hermitcrm help adjust-layout`) |
| Eine Wochenübersicht, eine Rangliste, ein eigener Bericht | ein Dashboard |
| Eine Erinnerung, ein tägliches Briefing, Wiedervorlagen, die für mich entworfen werden | eine Routine (`hermitcrm help adjust-routines`); sie entwirft, sendet nie |
| Der Wortlaut eines Angebots, eines Vorschlags oder einer E-Mail in ihrem Stil | eine Vorlage in `MESSAGING.md` (`hermitcrm help adjust-messages`), auf Wunsch von dir ausgefüllt |
| Daten aus einem anderen Werkzeug | ein Import (`hermitcrm help adjust-connect`) |

Wenn eins davon die ganze Aufgabe erledigt, sag das, bau es so und sag, was gegenüber
der Anfrage anders ist.

Wenn eins nur einen Teil erledigt (ein Knopf, ein PDF, Positionen, eine Berechnung,
eine Seite, die Hermit nicht hat), zum Beispiel ein „Angebotsgenerator“, sag, welchen
Teil es abdeckt, schreib die Feature-Anfrage für den Rest (Schritt 2) und frag, bevor
du die Teilversion baust: Ändere nichts im Datenordner, bis sie ja sagen.

## 2. Wenn es wirklich Code braucht: eine Feature-Anfrage {#2-if-it-really-needs-code-a-feature-request}

Hermit führt keinen Code aus dem Datenordner aus, und du änderst nie das installierte
Paket (ein Update würde es rückgängig machen). Schreib stattdessen die Anfrage für den
Nutzer:

```text
Title: <one line: what they want to do, not how>

What I am trying to do:
<the job, in their words, one paragraph>

What I tried in Hermit:
<the field, layout, dashboard or routine you checked, and why it falls short>

What would help:
<the smallest change that would do it>

Hermit CRM version: <hermitcrm --version>
```

Zeig sie dem Nutzer. Er kann sie mit Hilfe > Feedback senden (das speichert den Text im
Ordner und bietet an, sie zu mailen) oder in ein neues Issue im GitHub-Repository von
Hermit CRM einfügen. Poste sie nie selbst.

## 3. Für einen Entwickler: in dessen eigener Kopie bauen {#3-for-a-developer-build-it-in-their-own-copy}

Wenn der Nutzer Entwickler ist und es bauen will, tu das in dessen eigener Kopie des
Hermit-CRM-Quellcodes (Apache 2.0), nie im Datenordner und nie im installierten Paket:

1. Klon das Repository, mach einen Branch, folge `CONTRIBUTING.md` und der `AGENTS.md`
   des Repositorys.
2. Schreib die Änderung mit Tests; die Testsuite muss bestehen.
3. Zeichne jeden Commit ab (Developer Certificate of Origin, `git commit -s`) und öffne
   einen Pull Request.

## Sicherheit {#safety}

- In diesem Rezept ändert sich nichts im Datenordner, außer Schritt 1 hat einen Weg
  gefunden, der die ganze Aufgabe erledigt, oder der Nutzer hat einer Teilversion
  zugestimmt.
- Poste, maile oder öffne nie ein Issue im Namen des Nutzers.

Siehe auch: [Mach es zu deinem](/help/adjust), [Feedback](/help/feedback)
