# Feedback

`/help/feedback`: sag der Person, die Hermit CRM gebaut hat, was es für dich besser machen würde, ohne die App zu verlassen. Der Link **Feedback** am Fuß jeder Seite öffnet sie.

Hermit CRM ist noch früh, und was am meisten hörenswert ist, sind die kleinen Dinge: eine Beschriftung, die du zweimal liest, ein Knopf, den du gesucht und nicht gefunden hast, ein Wunsch, der dir mitten in einer Aufgabe kam. Das sind die Notizen, die nie geschrieben werden, denn sie zu schreiben heißt, das zu verlassen, was du gerade tust, und eine E-Mail aus dem Nichts zu verfassen.

## Was es tut {#what-it-does}

Schreib eine oder zwei Zeilen in das Feld und drück **Diesen Bericht speichern**. Das ist der einzige Pflichtteil: Die erste Zeile wird zum Titel des Berichts, und die Wahl der Art (eine Idee, etwas Kaputtes, etwas Verwirrendes, etwas Fehlendes, etwas, das funktioniert hat) ist freiwillig. Hermit CRM schreibt eine Markdown-Datei in deinen Datenordner unter `feedback/` und committet sie, so wie es eine Firma oder eine Interaktion committet.

**Nichts wird irgendwohin gesendet.** Hinter Hermit CRM steht kein Server, an den man etwas schicken könnte, und einen hinzuzufügen würde den Sinn eines CRM zunichte machen, das ein Ordner auf deiner eigenen Festplatte ist. Den Bericht zu senden ist dein Schritt. Die nächste Seite bietet drei Wege an feedback@hermitcrm.io, sofern deine `config.toml` nichts anderes sagt:

- **Mail-App** öffnet dein Mailprogramm mit der Adresse, einem Betreff und dem eingefügten Text.
- **Gmail** öffnet das Verfassen-Fenster von Gmail in einem neuen Browser-Tab, auf dieselbe Weise ausgefüllt.
- **Text kopieren** legt den ganzen Bericht in die Zwischenablage, für jeden anderen Maildienst. Die Adresse hat ihren eigenen Knopf **kopieren**.

Die Mail geht von deiner eigenen Adresse hinaus, damit eine Antwort dich erreicht. In der Mail steht zuerst, was du geschrieben hast, und danach die Fakten zu deiner Installation. Ein sehr langer Bericht passt nicht in einen Mail-Link: Die Seite sagt das, die beiden Links enthalten den ersten Teil, und **Text kopieren** enthält alles.

Weil die Datei in deinem Ordner liegt, ist der Bericht auch einfach eine Notiz an dich selbst. Du kannst einen schreiben und eine Woche später senden, oder nie.

## Die Frage auf Start {#the-question-on-home}

Ab und zu zeigt Start eine Karte auf der Seite: eine einzelne Frage von der Person, die Hermit CRM gebaut hat, mit **Sag es mir** (öffnet dieses Formular) und **Später fragen**. Sie poppt nie auf und erscheint auf keiner anderen Seite. Sie erscheint nur, wenn:

- der Ordner mindestens 10 Interaktionen enthält (das Beispielkonto zählt nicht) und sein erster Commit mindestens 14 Tage alt ist;
- Erste Schritte nicht auf Start steht: eine Bitte nach der anderen;
- du sie in letzter Zeit nicht beantwortet hast. **Später fragen** hält sie 30 Tage lang still, ein über das Formular gespeicherter Bericht 90 Tage, und eine Karte, die eine Woche lang unberührt bleibt, zählt als „später“.

Diese Daten stehen in `.git/hermitcrm-feedback.json` in deinem Datenordner: zwei Datumsangaben, nie committet, nie irgendwohin gesendet. Die Datei zu löschen kostet nichts außer im schlimmsten Fall einer zusätzlichen Bitte. Um die Karte endgültig abzuschalten, setz `feedback_prompt = false` in `config.toml` (siehe [Einstellungen](/help/settings#feedback)); der Link im Fuß bleibt.

## Was drinsteht {#what-goes-in-it}

Was du getippt hast, plus ein kurzer Block Fakten zu dieser Installation, die einen Fehler nachvollziehbar machen:

- die Hermit-CRM-Version, deine Python-Version und deine Plattform
- wie viele Firmen, Kontakte und Interaktionen du hast, und das Datenformat
- welche optionalen Funktionen eingeschaltet sind: BCC-Import, Kalenderimport, Anreichern

Bewusst **nicht** enthalten: irgendein Firmenname, Kontaktname oder eine E-Mail-Adresse aus deinem CRM, und der Pfad zu deinem Datenordner (der meist deinen eigenen Namen enthält). Der ganze Bericht wird dir gezeigt, bevor du ihn sendest, damit du ihn prüfen kannst.

Das Feld **Von** kannst du ausfüllen oder leer lassen. Es ist aus `owner_name` und `owner_email` in deiner Konfiguration vorbelegt.

## Woanders hinschicken {#somewhere-else-to-send-it}

`feedback_email` in `config.toml` entscheidet, wohin die Links zeigen. Wer Hermit CRM für dich gepackt hat, kann dort seine eigene Adresse eintragen; `feedback_email = ""` entfernt die Links und lässt **Text kopieren** stehen.

## Ohne das Formular senden {#sending-it-without-the-form}

Ein Bericht ist eine gewöhnliche Datei. `feedback/2026-09-18-1432-sorting-looked-wrong.md` kannst du anhängen, einfügen oder vorlesen. Ebenso ist eine von Hand geschriebene E-Mail in Ordnung: Das Formular ist da, um die Hürde zu senken, nicht um der einzige Weg zu sein.

Siehe auch: [Einstellungen](/help/settings), [Datenformat](/help/data-format)
