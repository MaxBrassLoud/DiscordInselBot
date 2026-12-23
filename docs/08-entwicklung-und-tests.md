# Entwicklung und Tests

## Entwicklung und Tests

### Feature-Request-CLI

Das CLI liest Feature Requests samt Verlauf aus Supabase und kann Status,
Priorität sowie einen Kommentar aktualisieren. Es lädt die lokale `.env` und
benötigt dieselben Supabase-Variablen wie der Bot. Für Kommentare und
Statuswechsel muss außerdem `MBL` oder `MBL_DISCORD_ID` gesetzt sein.

~~~powershell
python -m bot.tools.feature_requests list --status accepted
python -m bot.tools.feature_requests show 42
python -m bot.tools.feature_requests update 42 --status in_progress
python -m bot.tools.feature_requests update 42 --status done --comment "Umgesetzt: ..."
~~~

Die lokale Codex-Fähigkeit `.codex/skills/feature-requests` beschreibt, wie
Requests geprüft, umgesetzt und anschließend im Board dokumentiert werden.

~~~text
bot/
  core/                 Start, Supabase, Backups und Flask-Anwendung
  features/             Discord-Cogs und zugehörige Geschäftslogik
  tools/                API-Generator, Tester, Import- und Hilfswerkzeuge
  utils/                Logging und Berechtigungshelfer
sql/                    Tabellen, Erweiterungen und RLS
tests/                  Automatisierte Tests
~~~

Neue Discord-Module liegen unter `bot/features/`. Die Erweiterung wird in
`FEATURE_COGS` registriert. Gemeinsame Geschäftslogik möglichst im jeweiligen
Manager halten, damit Discord- und API-Aufrufe dieselben Regeln verwenden.
Flask läuft in einem eigenen Thread. Discord-Coroutines müssen auf dem
Bot-Event-Loop ausgeführt werden.

~~~powershell
python -m pytest -q
~~~

Die Tests verwenden für viele Integrationen Test-Doubles. Änderungen an
Discord, OAuth oder RLS zusätzlich in einer isolierten Testumgebung prüfen.
Weitere Werkzeuge in `bot/tools/` umfassen einen RSA-Key-Generator für
Abstimmungen sowie Import- und Download-Hilfen. Beim TicketTool-Import zuerst
den Dry-Run prüfen

~~~powershell
python -m bot.tools.import_tickettool --server-id 987654321098765432 --dry-run
~~~

Der ältere TicketTool-Importer liest derzeit `SUPABASE_KEY`. Für einen
Schreibimport muss diese Variable in der betreffenden Prozessumgebung einen
Service-Role-Key enthalten. Importdateien werden unter
`imports/<SERVER_ID>/tickets/` und `imports/<SERVER_ID>/applications/`
erwartet. Für alle Server steht `--all` zur Verfügung.

Importe und Backups können sensible Gesprächsdaten enthalten. Eingabedateien
und Ausgaben entsprechend schützen.

