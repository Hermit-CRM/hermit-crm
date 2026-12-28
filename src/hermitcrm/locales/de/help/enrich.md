# Anreichern

Zwei Wege, leere Felder einer Firma oder eines Kontakts zu füllen: **Von URL holen** liest eine Webseite (keine KI); **Anreichern** fragt eine KI-CLI, die du schon hast, standardmäßig mit dem mittleren Modell; die Vorschlagsseite bietet **Erneut mit** dem starken Modell an (Claude: Fable).

Beide zeigen zuerst eine Vorschlagsseite: jeden vorgeschlagenen Wert mit einem Kästchen und einem bearbeitbaren Feld, dazu die Quellen. Nur die angehakten Felder werden geschrieben, in einem Commit (`ai: company <slug> enriched`, `ai: contact <slug>/<contact> enriched`). Felder, die schon einen Wert haben, werden nie angefasst.

## Von URL holen {#fetch-from-url}

Auf der Firmenseite. Liest die angegebene Website- oder LinkedIn-Firmen-URL (standardmäßig die der Firma selbst) mit der Standardbibliothek: Titel, Meta-Beschreibung, Links, JSON-LD und die Länder-TLD der Domain werden zu Vorschlägen für Website, LinkedIn, Land und den Einzeiler. LinkedIn liefert seine öffentliche Seite für manche anonymen Anfragen aus und lehnt andere ab (HTTP 999); die Fehlermeldung sagt das. CLI: `hermitcrm fetch <slug> [--url URL] [--apply]`.

## Anreichern {#enrich}

Auf Firmen- und Kontaktseiten, wenn eine CLI verfügbar ist. Firmenfelder: Website, LinkedIn, Land, Einzeiler, dazu jedes eigene Feld, das `enrich = true` gesetzt hat. Kontaktfelder: Titel, LinkedIn. Die CLI wird um eine JSON-Antwort mit Quellen gebeten; was sie nicht prüfen kann, kommt als „nicht gefunden“ zurück, nie geraten. Wenn nichts geprüft werden konnte, die CLI aber Quellen gefunden hat (etwa ein LinkedIn-Profil bei einer anderen Firma, was oft bedeutet, dass der Kontakt unter der falschen Firma sitzt), öffnet sich die Vorschlagsseite trotzdem mit ihren Hinweisen und Quellen, damit du von Hand nachsehen kannst. Ein Aufruf kann eine Minute dauern und verbraucht das Guthaben dieser CLI. Das Anreichern einer Firma läuft im Hintergrund: Während die CLI arbeitet, zeigt eine Fortschrittsseite an, wie weit es ist (du kannst woanders hingehen; die Marke oben meldet, wenn es fertig ist), und danach öffnet sich die Vorschlagsseite. CLI: `hermitcrm enrich <slug> [--contact <cslug>] [--apply]`.

## Welche CLI {#which-cli}

Auf der Einstellungsseite oder in `config.toml` gesetzt: `enrich_provider` ist `auto` (das erste gefundene aus claude, codex, gemini, grok), einer dieser Namen oder `custom` mit `enrich_command`; `enrich_model` und `enrich_timeout` (Sekunden, Standard 180) sind wahlfrei. Die Binärdatei wird im PATH gesucht und, weil launchd und systemd mit einem kargen PATH starten, auch in `/usr/local/bin`, `/opt/homebrew/bin`, `~/.local/bin` und den üblichen npm-, bun-, pipx- und cargo-Ordnern. Die Einstellungsseite zeigt, was aufgelöst wurde; `hermitcrm doctor` meldet es auch.

Verwandt: [Einstellungen](/help/settings), [Firmen](/help/companies), [Kontakte](/help/contacts), [CLI](/help/cli)
