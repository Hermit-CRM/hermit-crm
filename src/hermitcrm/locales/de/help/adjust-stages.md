# Mach es zu deinem: Abschlussstufen

Rezept für einen KI-Agenten: Die Stufen, die ein Abschluss durchläuft, mit `hermitcrm stages` umbenennen, hinzufügen, neu ordnen oder entfernen, immer erst als Probelauf.

Nutze dieses Rezept, wenn der Nutzer eigene Stufen will: „Nenn engaged contacted“, „füg vor discovery einen qualified-Schritt ein“, „lass die Stufe temp-disqualified weg“. Die Stufen sind eine Einstellung (`stages` in `config.toml`), aber **bearbeite diese Zeile nicht von Hand und bearbeite keine Firmendateien**. Ein Stufenname steht an jeder Firma und in ihrem `stage_history`, daher muss ein Umbenennen sie alle neu schreiben. `hermitcrm stages` macht beides, in Commits, die du zurücknehmen kannst.

## Die Regeln {#the-rules}

1. **Nutze `hermitcrm stages`.** Es prüft Namen und Rollen, speichert `config.toml`, schreibt die Firmen neu oder verschiebt sie und macht **einen Commit** für alles davon, mit dem Betreff `ai: adjust: ...`, sodass ein Rückgängig die ganze Änderung zurücknimmt.
2. **Erst der Probelauf.** Ohne `--apply` wird nichts geschrieben. Er gibt die neue Liste aus, wie viele Firmen jede Änderung trifft (mit ein paar Slugs) und alles, was noch eine alte Stufe nennt.
3. **Zeig dem Nutzer den Probelauf und warte auf ein Ja.** Eine Stufenänderung schreibt Datensatzdateien neu, also gehört sie nicht zu den Schlüsseln, die du ohne Fragen schreiben darfst. Führe `--apply` erst aus, nachdem der Nutzer genau dieser Änderung zugestimmt hat.
4. **Führe danach `hermitcrm check` aus** und sag dem Nutzer, wenn es etwas meldet. `dashboards/*.toml` und `routines.toml`, die eine alte Stufe nennen, werden vom Befehl *nicht* neu geschrieben; der Probelauf listet sie, und `check` bemängelt den alten Namen (`unknown value 'engaged'`). Repariere diese Dateien, nachdem der Nutzer zugestimmt hat (`hermitcrm help adjust-dashboards`, `hermitcrm help adjust-routines`).
5. Sag dem Nutzer, was sich geändert hat und wie er es rückgängig macht: die Commit-ID (`git log -1`), und `hermitcrm undo <id>` nimmt die ganze Änderung zurück, die Einstellung und die Firmen, mit einem neuen Commit.

## Was eine Stufe ist {#what-a-stage-is}

Eine Stufe hat einen **Namen** und eine **Rolle**. Den Namen siehst du; die Rolle sagt
Hermit, was die Stufe bedeutet, daher ist kein Name besonders.

| Rolle | Bedeutung |
|---|---|
| `open` | Eine Spalte auf dem Board und ein Schritt im Funnel. Die **erste** offene Stufe ist der Start einer neuen Firma und die Rückkehr einer erneut geprüften. Wenn eine Firma darin ihre erste ausgehende Nachricht bekommt, wechselt sie in die nächste Stufe, wenn die auch offen ist. |
| `won` | Ein gewonnener Abschluss. Zählt für die Erfolgsquote und beendet den Funnel. |
| `lost` | Ein verlorener Abschluss. Ein **Grund ist erforderlich**. Zählt gegen die Erfolgsquote. |
| `closed` | Jedes andere Ende, etwa ausgeschlossen. Behält seinen Grund, zählt nicht in der Erfolgsquote. |
| `parked` | Vorerst draußen aus der Pipeline, mit einem Datum für die Rückkehr (`requalify_on`); an diesem Tag kehrt sie in die Einstiegsstufe zurück. |

Eine `open`-Stufe kann auch **einen Wert haben**: Ihre Überschrift in `PIPELINE.md`
zeigt den Monatswert. Standardmäßig sind `discovery` und `offer` mit Wert.

Die Standardwerte, die gelten, wenn `config.toml` keine `stages`-Zeile hat:

```text
prospect (open)  engaged (open)  discovery (open, valued)  offer (open, valued)
won (won)  lost (lost)  disqualified (closed)  temp-disqualified (parked)
```

Namen bestehen aus Kleinbuchstaben `a-z`, `0-9` und einzelnen Bindestrichen, höchstens
30 Zeichen. `yes`, `no`, `on`, `off`, `true`, `false`, `null` und reine Ziffernnamen
werden abgelehnt, weil YAML sie als etwas anderes lesen würde. Mindestens eine Stufe
muss `open` sein; die anderen können fehlen (keine `parked`-Stufe heißt kein
„bis“-Datum; keine `won`-Stufe heißt, der Funnel endet bei der letzten offenen Stufe).

## Befehle {#commands}

```text
hermitcrm stages                                   the stages, their roles and companies
hermitcrm stages rename OLD NEW [--apply]
hermitcrm stages add NAME [--role open] [--valued] [--after STAGE] [--apply]
hermitcrm stages move NAME (--after STAGE | --first) [--apply]
hermitcrm stages set NAME [--role ROLE] [--valued yes|no] [--to A,B | --any] [--apply]
hermitcrm stages rules [off|warn|enforce] [--apply]
hermitcrm stages remove NAME --move-to STAGE [--reason TEXT] [--apply]
```

- `rename` schreibt `stage` und jeden `stage_history`-Eintrag (`from` und `to`) an jeder
  Firma neu, in einem Commit. Ein Umbenennen ändert das `updated`-Datum einer Firma
  nicht.
- `add` setzt eine neue offene Stufe hinter die letzte offene, außer du sagst `--after`;
  andere Rollen kommen ans Ende.
- `remove` braucht `--move-to`, wenn Firmen in der Stufe sind: Sie werden mit einem
  gewöhnlichen Stufenwechsel verschoben, sodass jeder Verlauf es festhält. In eine
  `lost`-Stufe zu verschieben braucht `--reason`.
- `set --role lost` wird abgelehnt, solange Firmen in dieser Stufe keinen Grund haben.
- Eine neue Stufe an den Anfang zu stellen oder eine dorthin zu verschieben ändert die
  Einstiegsstufe. Der Anfang eines alten Verlaufs ist „in der Einstiegsstufe
  angelegt“, daher schreibt der Befehl diesen Anfang zuerst in die Dateien von Firmen,
  die ihn nur andeuten (im selben Commit), und nichts wird neu datiert.

## Stufenregeln: welche Wechsel erlaubt sind {#stage-rules-which-moves-are-legal}

Eine Stufe kann sagen, wohin eine Firma in ihr als Nächstes gehen darf. Fehlt das, ist
jede Stufe erlaubt, wie immer.

- `set NAME --to A,B` beschränkt die Wechsel aus NAME auf A und B (`--to ""` heißt
  nirgendwohin). `set NAME --any` hebt die Beschränkung auf. Es wird als
  `to = ["A", "B"]` an der Stufe in `config.toml` gespeichert; Umbenennen oder
  Entfernen einer Stufe aktualisiert jede Liste, die sie nennt.
- `hermitcrm stages rules` zeigt den Modus und die Listen; `rules warn` oder
  `rules enforce --apply` ändert den Modus (`stage_rules` in `config.toml`). Standard
  ist `off`: Die Listen werden nicht angesehen. Bei `warn` passiert ein verbotener
  Wechsel trotzdem und sagt es; bei `enforce` wird er mit
  `offer -> prospect is not allowed (allowed: discovery, won, lost)` abgelehnt.
- Eine geparkte Firma darf immer in die erste Stufe zurück, und eine neue Firma darf in
  jeder Stufe starten.
- **Das sind die Regeln des Nutzers, nicht deine.** Schalte sie nicht aus und lockere
  sie nicht, um einen Wechsel durchzubekommen. Wird ein Wechsel abgelehnt, sag dem
  Nutzer, welcher und die erlaubte Liste. Nur der Nutzer setzt sich darüber hinweg:
  `hermitcrm set companies --where ... --stage X --force` (oder **Trotzdem
  verschieben** in der App), und der Commit sagt es. MCP hat kein Übergehen, und
  `stage_rules` ist keiner der `config.toml`-Schlüssel, die du schreiben darfst.

## Ausgearbeitetes Beispiel: umbenennen und einfügen {#worked-example-rename-and-insert}

Der Nutzer fragt: „Nenn engaged contacted und füg danach einen qualified-Schritt ein.“

```bash
hermitcrm stages rename engaged contacted
```

```text
Stages after this change:
  prospect  open  341 companies
  contacted  open  21 companies (was engaged)
  discovery  open valued  1 company
  ...
Rename "engaged" to "contacted": 28 companies rewritten (21 in it now, the rest only in their stage_history), e.g. acme, beta, gamma
Dry run; add --apply to write (one commit, undoable).
```

Deine Antwort: „Das Umbenennen von engaged zu contacted schreibt 28 Firmendateien neu
(21 sind jetzt darin, die übrigen sind durchgelaufen). Soll ich es anwenden?“ Nach
einem Ja führ es mit `--apply` aus, dann:

```bash
hermitcrm stages add qualified --after contacted
hermitcrm stages add qualified --after contacted --apply
hermitcrm check
```

## Was `hermitcrm check` sagt {#what-hermitcrm-check-says}

- `config.toml: stages entry 2: ...` die Einstellung ist falsch (ein schlechter Name,
  eine unbekannte Rolle, eine Stufe doppelt, keine offene Stufe). Die App behält die
  Stufen, die sie hatte, bis die Zeile repariert ist.
- `companies/<slug>: stage 'x' is not in config.toml stages` eine Firma steht in einer
  Stufe, die die Einstellung nicht listet (die Einstellung wurde von Hand bearbeitet).
  Die Firma lädt trotzdem. Sie sitzt neben dem Board, grau in der Firmenliste, bis sie
  in eine vorhandene Stufe verschoben oder die Stufe wieder hinzugefügt wird.
- `dashboards/...: filter stage: unknown value 'engaged'` ein Dashboard oder eine
  Routine nennt noch eine alte Stufe.

Siehe auch: [Mach es zu deinem](/help/adjust), [CLI](/help/cli), [Firmen](/help/companies), [Pipeline](/help/pipeline), [Einstellungen](/help/settings)
