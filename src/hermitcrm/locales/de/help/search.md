# Suche und die Tastatur

Das Suchfeld oben auf jeder Seite findet Firmen, Personen, den Text protokollierter Nachrichten, Aufgaben, Hilfeseiten und die eigenen Seiten der App, alles auf einmal; Cmd K (Strg K) tut dasselbe von überall aus, mit Verknüpfungen für häufige Arbeit.

## Was die Suche findet {#what-search-finds}

Tippe in das Feld oben und drücke Enter: `/search` listet die Treffer auf, in
Gruppen.

| Gruppe | Treffer über |
|---|---|
| Firmen | Name, Slug, Website, Tags, Einzeiler |
| Kontakte | Name, E-Mail, Titel |
| Interaktionen | Betreff, den Nachrichtentext, die Namen angehängter Dateien |
| Aufgaben | den Text der Aufgabe, offen und erledigt (offene zuerst) |
| Seiten | die Seiten in der Seitenleiste, nach Namen |
| Hilfe | die Titel dieser Hilfeseiten |

Jedes Wort, das du tippst, muss irgendwo im selben Datensatz vorkommen, in
irgendeinem Feld, groß oder klein: `pricing berlin` findet eine Nachricht, die
beides sagt, nicht jede Nachricht, die eines davon sagt. Ein Teil eines Wortes
genügt: `north` findet *Northwind*. Eine Interaktion zeigt das Stück Text um den
ersten Treffer, mit markierten Treffern, und öffnet sich an ihrer Stelle in der
Zeitleiste.

Innerhalb einer Gruppe kommt ein Name, der mit dem Getippten beginnt, zuerst,
dann, was zuletzt angefasst wurde. Jede Gruppe zeigt ihre ersten acht; **Alle
anzeigen** listet den Rest dieser Gruppe auf. Die Suche liest den Ordner so, wie
er im Speicher liegt; nichts wird indexiert und nichts geschrieben; eine neue
Nachricht ist auffindbar, sobald sie protokolliert ist.

Die Liste **Nachrichten** hat ihr eigenes Suchfeld, zum Filtern dieser Tabelle.

## Die Befehlspalette {#the-command-palette}

Drücke auf einem Mac **Cmd K** (anderswo **Strg K**) auf einer beliebigen Seite
oder **/**, wenn du nicht gerade in einem Feld tippst, um zu suchen, ohne die
Seite zu verlassen. Dieselben Ergebnisse erscheinen, während du tippst, einen
Moment nachdem du aufhörst, mit den Aktionen darunter:

- **Neue Firma**, **Neuer Kontakt**, **Gehe zu Pipeline**, **Aufgaben**, **Akquise**,
  **Einstellungen**: vor dem Tippen gezeigt und immer, wenn das Getippte zu ihnen
  passt.
- **Feedback senden**: wenn das Getippte dazu passt (*feedback*, *idee*, *wunsch*);
  öffnet das [Feedback](/help/feedback)-Formular.
- **Anruf protokollieren mit** der ersten gefundenen Person: öffnet das
  Protokollformular mit dieser Person und *Anruf* schon gewählt.
- **Aufgabe hinzufügen für** die erste gefundene Firma: öffnet die Firma bei ihrer
  Aufgabenliste.
- **Schnellerfassung:** was du getippt hast: öffnet die
  [Schnellerfassung](/help/quick-capture) mit dem Text im Feld. Eingelesen wird er
  erst, wenn du **Einlesen** drückst.
- **Ask Hermit:** was du getippt hast: legt es ins Ask-Feld und öffnet es. Die
  Frage wird erst gestellt, wenn du **Fragen** drückst.
- **Alle Ergebnisse**: die vollständige Ergebnisseite.

Jeder Eintrag öffnet eine Seite oder ein Formular; nichts wird gespeichert, bis du
die Taste dieses Formulars selbst drückst.

Mit den Pfeiltasten wählst du, Enter öffnet. Cmd Enter (Strg Enter) öffnet die
vollständige Ergebnisseite. Esc schließt die Palette und bringt dich dorthin
zurück, wo du warst. Wenn du Enter drückst, bevor die Ergebnisse zu deiner Eingabe
da sind, öffnet sich die vollständige Ergebnisseite. Mit einem Screenreader liest
sich das Feld als Liste, durch die du mit den Pfeiltasten gehst, und die Zahl der
Treffer wird angesagt.

## Tastatur {#keyboard}

Diese funktionieren auf jeder Seite, wenn du nicht in einem Feld tippst. Drücke
**?**, um die Liste in der Palette zu sehen.

| Tasten | Was sie tun |
|---|---|
| Cmd K / Strg K | Suche und Befehle (auch in einem Feld) |
| / | Suche und Befehle |
| g dann h | Gehe zu Start |
| g dann p | Gehe zu Pipeline |
| g dann t | Gehe zu Aufgaben |
| g dann c | Gehe zu Firmen |
| g dann o | Gehe zu Akquise |
| n | Neue Firma |
| [ | Menü links ein- oder ausklappen |
| ? | Diese Liste der Tasten |

Drücke die beiden Tasten eines *g*-Paares nacheinander, innerhalb von
anderthalb Sekunden. Tasten mit Cmd, Strg oder Alt bleiben dem Browser
überlassen.

Verwandt: [Firmen](/help/companies), [Interaktionen](/help/interactions), [Aufgaben](/help/tasks)
