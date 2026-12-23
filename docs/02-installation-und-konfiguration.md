# Installation und Konfiguration

## Voraussetzungen

- Python 3.13 oder neuer für die aktuellen Abhängigkeiten aus `requirements.txt`
- Ein Supabase-Projekt mit SQL-Editor und serverseitigem Schlüssel
- Eine Discord-Anwendung mit Bot-Token und einem Server, auf dem der Bot installiert ist
- Für Dashboard und Web-Abstimmungen Discord OAuth sowie Supabase Auth
- Ein erreichbarer HTTPS-Endpunkt für den produktiven Webbetrieb

Im Discord Developer Portal die privilegierten Intents **Server Members**,
**Message Content** und **Presence** aktivieren. Den Bot mit den Scopes
`bot` und `applications.commands` einladen. Die benötigten Rechte hängen von
den aktivierten Funktionen ab. Für Tickets und Bewerbungen sind insbesondere
Kanäle verwalten, Nachrichten senden, Nachrichtenverlauf lesen, Links einbetten
und Dateien anhängen relevant. Für Rollenwechsel benötigt der Bot Rollen
verwalten und eine Rolle oberhalb der betroffenen Rollen. Moderation,
Voice-Verwaltung und Nickname-Änderungen benötigen die jeweiligen Discord-Rechte.

## Installation und Start

Im Projektverzeichnis unter PowerShell

~~~powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip install -r requirements-dev.txt
~~~

Unter Linux oder macOS wird die Umgebung mit `source .venv/bin/activate`
aktiviert. Anschließend die Umgebungsvariablen setzen und die SQL-Skripte
einrichten. Eine lokale `.env` im Projektverzeichnis wird beim Bot-Start geladen.

~~~powershell
python -m bot.core.server
~~~

Der Prozess startet den Discord-Bot und Flask im selben Prozess. Flask lauscht
standardmäßig auf Port 5000. Beim Verbinden synchronisiert der Bot die
Slash-Befehle. Mit `?Ping` lässt sich die Discord-Verbindung prüfen. Das
Dashboard ist lokal unter `http://localhost:5000` erreichbar.

## Umgebungsvariablen

Beispiel für eine lokale `.env`. Platzhalter durch eigene Werte ersetzen.
Die Datei enthält Geheimnisse und darf nicht eingecheckt oder geteilt werden.

~~~dotenv
DISCORD_TOKEN=
DISCORD_CLIENT_ID=
DISCORD_CLIENT_SECRET=
MBL=
SUPABASE_URL=
SUPABASE_SERVICE_ROLE_KEY=
SUPABASE_PUBLISHABLE_KEY=
FLASK_SECRET_KEY=
DASHBOARD_TOKEN_ENCRYPTION_KEY=
VOTER_SALT=
WEB_BASE_URL=http://localhost:5000
WEB_PORT=5000
~~~

| Variable | Verwendung |
| --- | --- |
| `DISCORD_TOKEN` | Bot-Token aus dem Discord Developer Portal |
| `DISCORD_CLIENT_ID`, `DISCORD_CLIENT_SECRET` | Discord-OAuth für die Web-Anmeldung und unterstützte Anmeldepfade |
| `MBL` | Discord-ID des Bot-Inhabers für besonders geschützte Funktionen |
| `MBL_DISCORD_ID` | Alternative Inhaber-ID für Dashboard und Abstimmungen, falls gesetzt |
| `SUPABASE_URL` | URL des Supabase-Projekts |
| `SUPABASE_SECRET_KEY` | Serverseitiger Supabase-Secret-Key, alternativ `SUPABASE_SERVICE_ROLE_KEY` |
| `SUPABASE_PUBLISHABLE_KEY` | Öffentlicher Supabase-Key für Auth/RLS, alternativ `SUPABASE_PUBLIC_KEY` oder `SUPABASE_ANON_KEY` |
| `FLASK_SECRET_KEY` | Zufälliger Flask-Sitzungsschlüssel mit mindestens 32 Zeichen |
| `DASHBOARD_TOKEN_ENCRYPTION_KEY` | Fernet-Schlüssel zum Verschlüsseln von Supabase-Sitzungstoken |
| `VOTER_SALT` | Geheimer, stabiler Salt für die Hashes im Abstimmungssystem |
| `WEB_BASE_URL` | Öffentliche Basis-URL für Links und OAuth, produktiv mit HTTPS |
| `WEB_PORT` | Port des Flask-Servers, standardmäßig 5000 |
| `DASHBOARD_AUTH_MODE`, `VOTING_AUTH_MODE` | Standard ist Supabase-Auth. `discord` ist ein Übergangsmodus ohne die Supabase-RLS-Bindung |
| `DASHBOARD_SESSION_DAYS` | Sitzungsdauer in Tagen, standardmäßig 14 |
| `DB_BACKUP_INTERVAL_HOURS`, `DB_BACKUP_KEEP` | Backup-Intervall und Anzahl aufzubewahrender Backups |
| `DB_BACKUP_TABLES` | Optionale kommagetrennte Liste der zu sichernden Tabellen |
| `DB_BACKUP_DIR` | Verzeichnis für die Migration älterer lokaler Backups |

`SUPABASE_KEY` wird vom Bot als Legacy-Fallback gelesen. Dafür ausschließlich
einen Service-Role-Key verwenden. Der API-Key-Generator prüft die Schlüsselart.
Service-Role- und Secret-Keys gehören ausschließlich auf den Server.

Zufälligen Flask-Schlüssel und Fernet-Schlüssel separat erzeugen

~~~powershell
python -c "import secrets; print(secrets.token_hex(32))"
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
~~~

Auch `VOTER_SALT` muss zufällig und dauerhaft stabil sein. Schlüssel und Salt
bei Deployments beibehalten. Bei mehreren Instanzen müssen die jeweiligen
Werte identisch sein.

