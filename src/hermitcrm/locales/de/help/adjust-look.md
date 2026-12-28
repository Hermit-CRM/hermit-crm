# Mach es zu deinem: der Look

Ein Rezept für deinen KI-Agenten: Farben, Schriftarten und Dichte von Hermit mit einer `theme.css` im Datenordner ändern.

Lies zuerst `hermitcrm help adjust`; seine Regeln gelten auch hier.

## Was der Nutzer fragen kann {#what-the-user-can-ask-for}

„Mach es blau“, „kühler und kompakter“, „dunklere Seitenleiste“, „Überschriften in
derselben Schrift wie der Rest“, „größerer Text“, „weniger rund“. Alles zu Farbe,
Schrift, Abständen und Rahmen. Nicht: Teile einer Seite verschieben oder ausblenden
(das ist `hermitcrm help adjust-layout`).

## Die Datei, die du schreiben darfst {#the-file-you-may-write}

`theme.css` im Datenordner, nichts anderes. Die App lädt sie nach ihren eigenen Stilen,
daher gewinnt, was sie setzt, und sie wird bei jeder Seite gelesen: Die Änderung
erscheint beim nächsten Laden der Seite. Löschst du die Datei, kehrt der Standard-Look
zurück. Bearbeite nie `static/tokens.css` oder `style.css` im Hermit-CRM-Paket.

## Tokens {#tokens}

Die meisten Looks brauchen einen `:root`-Block mit Tokens. Eine Farbe ist
`light-dark(<light value>, <dark value>)`, sodass eine Zeile den Nachtmodus aus und an
abdeckt. Die Tokens, die sich zu ändern lohnen, mit ihren Standardwerten:

| Token | Was es färbt | Standard |
|---|---|---|
| `--accent` | Links, Knöpfe, Fokus | `light-dark(#166b4a, #6bc49a)` |
| `--bg` | Seitenhintergrund | `light-dark(#f5f1e8, #1c1b18)` |
| `--surface` | Karten und Tabellen | `light-dark(#fbf9f4, #24221e)` |
| `--surface-2` | gedämpfte Kästen | `light-dark(#f2eee6, #292723)` |
| `--subtle` | Tabellenköpfe, Knöpfe | `light-dark(#ece7dc, #302d28)` |
| `--text` | Fließtext | `light-dark(#17181a, #ece7dc)` |
| `--muted` | sekundärer Text | `light-dark(#5c574e, #a8a193)` |
| `--line` | Rahmen | `light-dark(#d2c8b4, #3f3a33)` |
| `--line-strong` | Rahmen von Eingabefeldern | `light-dark(#8f8778, #7a7264)` |
| `--sidebar` | das Menü links | `light-dark(#efebe2, #211f1c)` |
| `--sidebar-hover` | ein Menüpunkt unter der Maus | `light-dark(#e7e1d5, #2b2924)` |
| `--sidebar-active` | der Menüpunkt, auf dem du bist | `light-dark(#ded7c8, #35322c)` |
| `--sans` | die Hauptschrift | die Sans-Serif des Systems |
| `--title-font` | Seitentitel, der Name im Menü, die Zahlen auf Start | `var(--serif)` |
| `--mono` | Code und Textfelder | die Monospace des Systems |

Die vollständige Liste ist `static/tokens.css` im installierten Paket: Lies sie dort,
ändere sie nie.

Ein wärmerer oder kühlerer Look heißt, dass sich jedes Grau gemeinsam bewegt: `--bg`,
`--surface`, `--surface-2`, `--subtle`, `--line`, `--sidebar`, `--sidebar-hover` und
`--sidebar-active`. Änderst du eines und lässt den Rest, zeigt sich die alte Farbe als
beiger Menüpunkt oder brauner Rahmen.

## Ausgearbeitetes Beispiel {#worked-example}

„Mach Hermit kühler und kompakter: einen blauen Akzent und dichtere Tabellenzeilen.“
Schreib `theme.css`:

```css
/* My look for Hermit CRM. Delete this file to go back to the default. */
:root {
  --accent: light-dark(#1a4fd6, #7ea6ff);
  --bg: light-dark(#fbfbfc, #16171b);
  --surface: light-dark(#ffffff, #1e1f24);
  --surface-2: light-dark(#f7f7f9, #23242a);
  --subtle: light-dark(#f2f2f5, #2a2b32);
  --line: light-dark(#d9d9de, #34353d);
  --sidebar: light-dark(#eeeef1, #1b1c21);
  --sidebar-hover: light-dark(#e4e4e8, #25262c);
  --sidebar-active: light-dark(#dadae0, #2f3037);
  --title-font: var(--sans);
}
/* tighter tables */
th, td { padding: 2px 6px; }
```

Dann:

```bash
hermitcrm check
git add theme.css && git commit -m "ai: adjust: cooler, more compact look"
```

Wenn `theme.css` schon existiert, ändere sie, statt neu anzufangen: Behalte, was der
Nutzer hatte, außer er hat einen frischen Look verlangt.

## Prüfung {#check}

`hermitcrm check` nennt jede Zeile, die die App blockieren wird, und jedes Token, das
fast ein echtes ist:

```text
theme.css: line 4: url(https://fonts.example.com/a.woff) loads a file; the app blocks it (only data: URLs work)
theme.css: line 2: --acent is not a token the app uses (did you mean --accent?)
```

## Sicherheit {#safety}

- Die Datei kann nichts laden: `@import` und `url()` auf eine andere Datei oder Seite
  sind blockiert, Schriftarten müssen also schon auf dem Rechner sein.
- Halte Text lesbar: mindestens 4,5:1 Kontrast zum Hintergrund, sowohl hell als auch
  dunkel.
- Einfache CSS-Regeln dürfen nach dem `:root`-Block folgen, aber halt sie knapp:
  Klassennamen in der App können sich zwischen Versionen ändern, Tokens nicht.
- Commit: `ai: adjust: <what>`. Rückgängig: `hermitcrm undo <commit>`, oder lösch die
  Datei und committe das.

Siehe auch: [Mach es zu deinem](/help/adjust), [Einstellungen](/help/settings)
