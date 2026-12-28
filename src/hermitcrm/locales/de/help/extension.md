# Erweiterung

`/extension`: mach die Seite, die du gerade ansiehst, mit einem Klick zu einem
Firmendatensatz, ohne den Namen zweimal zu tippen.

Die Konkurrenz eines CRM ist nicht ein anderes CRM, sondern der Datensatz, der nie
geschrieben wird. Die Erweiterung ist der kurze Weg: Du bist auf der Website einer
Firma oder ihrer LinkedIn-Firmenseite, du klickst ein Lesezeichen an, und ein Formular
für eine neue Firma öffnet sich mit bereits ausgefüllten Feldern.

## Ein Profil ergibt einen Kontakt {#a-profile-makes-a-contact}

Ein LinkedIn- oder Xing-Profil ist eine Person, keine Firma, deshalb öffnet es das
Formular für einen neuen Kontakt statt für eine neue Firma, mit dem Arbeitgeber ins
Firmenfeld getippt. Dieses Feld gleicht mit dem ab, was du schon hast, sodass drei
Personen aus derselben Firma alle drei auf einem Datensatz landen, statt drei Firmen
anzulegen.

**In einem LinkedIn-Profil, in dem du angemeldet bist, liest das Bookmarklet die
Seite, die du ansiehst.** Dein Tab zeigt schon alles, also schickt es Teile dieser
Seite an Hermit CRM und nichts wird abgerufen: keine zweite Anfrage an LinkedIn, keine
kopierten Cookies, nichts, das eine Automatisierungsprüfung bemerken könnte. Es füllt
aus:

- **Name** und **Titel**: die aktuelle Rolle aus „Berufserfahrung“ („Head of
  Compliance“), oder die Headline, wenn „Berufserfahrung“ nicht auf der Seite ist
- **Firma**: die, die die Seite als aktuelle Firma kennzeichnet, und ihre
  **LinkedIn-Seite**, die eine neue Firma behält -- so landet die nächste Person,
  die du erfasst, auf demselben Datensatz, auch wenn die Namen leicht abweichen
- **E-Mail**, nur wenn du vor dem Klicken *Kontaktdaten* geöffnet hast (deine
  Kontakte ersten Grades)
- den **Ort**, oben über dem Formular angezeigt

Es liest die Reihenfolge der Zeilen und die Beschriftungen, die ein Bildschirmleser
bekommt, nicht LinkedIns Klassennamen, die sich ständig ändern. Wenn LinkedIn die
Dinge umstellt, bleibt ein Feld, das es nicht einordnen kann, lieber leer als falsch.
Kommt das Formular fast leer hoch, war das Profil vermutlich noch nicht fertig geladen:
Klick noch einmal, sobald es das ist.

Abgemeldet -- eine eingefügte URL, oder ein Bookmarklet, das du vor dieser Version
genommen hast -- ruft Hermit CRM das Profil selbst ab, und LinkedIn zeigt einem
gewöhnlichen Mitglied so fast nichts: oft HTTP 999, sonst Stellenbezeichnungen maskiert
als `*****`. Das Formular öffnet sich trotzdem, mit der Profiladresse und dem darin
geschriebenen Namen; nimm das Bookmarklet von dieser Seite noch einmal, um das Echte
zu lesen. Die Headline einer Person wird nie als Einzeiler einer Firma gelesen -- das
ergab Sätze wie „Most companies don't have a lead problem... - Experience: ...
- 500+ connections on LinkedIn“, und so wurde der Profilweg gefunden.

## Zur Recherche hinzufügen: jemanden, den du hast, mit einer wartenden Karte {#add-to-research-someone-you-have-with-a-card-waiting}

Wenn das Profil schon im CRM ist und sein Kontakt eine Akquise-Karte hat, die **als
Entwurf vorliegt**, bringt das Bookmarklet dich nicht nur zum Kontakt. Es öffnet
**Zur Recherche hinzufügen**: die oberste Karte, den Bereich **Über** und den Text der
**Beiträge und Kommentare von ihnen** aus ihrer Aktivität (ihre Likes, Reposts und
Beiträge anderer bleiben außen vor), jedes in einem Feld, das du kürzen kannst. Drück
die Schaltfläche, und die KI (keine Werkzeuge; sie liest den Text als Daten) macht aus
dem, was übrig bleibt, Erkenntnisse, die auf dieses Profil belegt sind. Sie gesellen
sich zu den Erkenntnissen der Karte (Dubletten werden übersprungen), du kannst sie wie
jede andere entfernen, und **Neu entwerfen** nutzt sie. Das ist der verlässliche Weg
zu Details auf Personenebene, weil LinkedIn anonyme Abrufe blockiert. Der Text, den du
gekürzt hast, wird nicht aufbewahrt, nur die Erkenntnisse; die Nachricht der Karte
bleibt unangetastet. Es braucht deine KI-CLI. Eine Karte, die noch recherchiert oder
schon bereit ist, sagt, dass sie jetzt keine Recherche annehmen kann. Nimm das
Bookmarklet von dieser Seite noch einmal: Ältere schicken kein „Über“ und keine
Aktivität (die oberste Karte geht weiterhin).

## Hermit: Unterhaltung {#hermit-conversation}

Die Seite hat auch ein zweites Lesezeichen, **Hermit: Unterhaltung**. Öffne eine
LinkedIn-Unterhaltung (die Seite „Messaging“, oder die Chatblase, die sich über die
Schaltfläche *Nachricht* eines Profils öffnet), klick es an, und Hermit CRM öffnet
sich mit gelesener Unterhaltung, einem Kontakt zugeordnet und gegen das geprüft, was
du schon protokolliert hast. Du siehst es dir an und drückst **Import**; jede neue
Nachricht wird zu einer `linkedin`-Interaktion, in einem Schritt. Nichts wird
abgerufen und nichts geht an LinkedIn: Das Lesezeichen liest die Unterhaltung in
deinem eigenen Tab und reicht sie an Hermit CRM weiter, und nichts wird geschrieben,
bis du auf Import drückst. Es liest nur die Nachrichten, die die Seite geladen hat.

LinkedIns Nutzungsbedingungen (8.2) verbieten automatisierten Zugriff und Software,
die ihre Seiten abgreift oder kopiert, und nennen Browser-Plug-ins und Add-ons in
dieser Liste. Das Lesezeichen ist die mildeste Form davon (es läuft nur, wenn du es
anklickst, bei der einen Unterhaltung, die du offen hast, und liest nur, was die Seite
schon zeigt), aber es ist nichts, das LinkedIn freigegeben hat. Nutze es in diesem
Wissen.

## Das Bookmarklet {#the-bookmarklet}

Die Seite `/extension` hat einen Link zum Ziehen in deine Lesezeichenleiste. Er zeigt
auf die Adresse, auf der dieses Hermit CRM läuft, also nimm ihn noch einmal, wenn du
später `serve` auf einem anderen Host oder Port startest. Manche Browser weigern sich,
ein Bookmarklet auszuführen, das von einer Seite aus angeklickt wird; es zuerst in die
Leiste zu ziehen funktioniert immer, und der Code steht auf der Seite, um ihn von Hand
in ein Lesezeichen einzufügen.

Es gibt auf derselben Seite auch ein schlichtes Feld: Füge eine URL ein, drücke
**Die Seite lesen**. Dasselbe Ergebnis, kein Lesezeichen.

## Was es liest {#what-it-reads}

In einem LinkedIn-Profil die Seite in deinem eigenen Tab (oben). Überall sonst die
Metadaten der Seite selbst, direkt von deinem Rechner abgerufen: Nichts wird
irgendwohin geschickt, und keine KI ist beteiligt. Es schlägt den Firmennamen vor, die
Website, die LinkedIn-Firmenseite, auf die die Site verlinkt, das Land, einen Hinweis
zur Mitarbeiterzahl und eine einzeilige Beschreibung. Derselbe Parser wie **Von URL
holen** bei einer bestehenden Firma ([Anreichern](/help/enrich)); die Erweiterung
führt ihn nur andersherum aus, erst die Seite, dann der Datensatz.

Die Vermutungen sind Vermutungen. Das Land besonders wird aus der Seite abgeleitet und
ist manchmal falsch, deshalb sagt das Formular, du sollst die Felder prüfen. **Nichts
wird geschrieben, bis du auf Firma anlegen drückst.**

## Wenn du es schon hast {#if-you-already-have-it}

Es sucht nach einer bestehenden Firma mit dieser Website oder LinkedIn-Seite, bevor es
das Formular anbietet. Findet es eine, sagt es das und verlinkt sie, sodass ein zweiter
Klick auf dasselbe Lesezeichen den Datensatz öffnet statt ein Duplikat anzulegen.

Ein Profil, das du schon gespeichert hast, öffnet diesen Kontakt, egal auf welcher
Seite des Profils du geklickt hast: `/in/x/overlay/contact-info/`,
`nl.linkedin.com/in/x` und `/in/x?miniProfileUrn=...` sind eine Person, gespeichert
als `https://www.linkedin.com/in/x`. Nichts wird abgerufen, um das herauszufinden.

Siehe auch: [Anreichern](/help/enrich), [Firmen](/help/companies), [Import](/help/import)
