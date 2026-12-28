# Zusammenführen

Führe zwei Firmen oder zwei Kontakte einer Firma in einem einzigen Commit zu einem Datensatz zusammen.

## Firmen {#companies}

Auf der Firmenseite wählst du die Firma, die **in diese hier** zusammengeführt wird,
und klickst auf Vergleichen. Die Seite zum Zusammenführen zeigt jedes Feld
nebeneinander mit einem Auswahlknopf pro Seite; der Standard ist der Wert dieser
Firma, oder der der anderen, wenn diese leer ist. Tags lassen sich kombinieren. Eine
Notizzeile erscheint nur, solange eine Firma noch einen alten Notiztext hat (von vor
Format 19); Firmennotizen sind protokollierte Interaktionen und wandern mit dem Rest
mit. Kontakte und Interaktionen der aufgegebenen Firma wandern mit (ein kollidierender
Kontakt-Slug bekommt `-2`), ihr Stufenverlauf wird nach Datum zusammengeführt, ihr
Ordner wird gelöscht, und der Commit lautet
`company: <dropped> merged into <kept>`. Der Verlauf bleibt in git.

## Kontakte {#contacts}

Auf einer Kontaktseite (wenn die Firma mehr als einen Kontakt hat) wählst du einen
anderen Kontakt, der in diesen hier zusammengeführt wird. Dieselbe Wahl nebeneinander;
die Interaktionen des aufgegebenen Kontakts werden umgehängt und auf den behaltenen
Kontakt umbenannt. Commit: `contact: <company>/<dropped> merged into <kept>`.

## Rückgängig {#undo}

Jedes Zusammenführen ist ein Commit: `git revert <sha>` im Datenordner, dann
`hermitcrm rebuild`.

Siehe auch: [Firmen](/help/companies), [Kontakte](/help/contacts), [Datenformat](/help/data-format)
