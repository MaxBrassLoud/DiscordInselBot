# DiscordInselBot

Ein modularer Discord-Bot für Community- und Serververwaltung. Der Bot verbindet
Discord mit einer Flask-Weboberfläche und Supabase. Er verwaltet unter anderem
Tickets, Bewerbungen, Moderation, Events und Abstimmungen. Externe Dienste können
über die authentifizierte Open-API auf freigegebene Funktionen zugreifen.

## Inhalt

- [Funktionsübersicht](#funktionsübersicht)
- [Voraussetzungen](#voraussetzungen)
- [Installation und Start](#installation-und-start)
- [Umgebungsvariablen](#umgebungsvariablen)
- [Supabase einrichten](#supabase-einrichten)
- [Discord und Dashboard einrichten](#discord-und-dashboard-einrichten)
- [Befehle und Bedienung](#befehle-und-bedienung)
- [Open-API für Integrationen](#open-api-für-integrationen)
- [Betrieb, Backups und Datenschutz](#betrieb-backups-und-datenschutz)
- [Entwicklung und Tests](#entwicklung-und-tests)
- [Fehlersuche](#fehlersuche)

## Funktionsübersicht

| Bereich | Funktionen |
| --- | --- |
| Tickets | Konfigurierbare Ticket-Module und Rollen, private Kanäle, Teilnehmer, Übernahme, Abschluss, Gesprächsprotokolle und Erinnerungen |
| Bewerbungen | Bewerbungs-Panel, Minecraft-Name, Bearbeiter, Annahme mit Rollenwechsel, Ablehnung mit Begründung und Wartezeit, Abschluss mit HTML-Transkript |
| Moderation | Verwarnungen, Timeouts und Moderationslogs, Raid-Schutz, Moderator-Rollen, Ausnahmen und Wortfilter mit Testfunktion |
| Rollen | Konfigurierbare Rollenvergabe über Discord-Nachrichten und Interaktionen |
| Willkommen | Begrüßungs- und Abschiedsnachrichten sowie Geburtstagswünsche mit konfigurierbaren Kanälen |
| Level | XP, Level, Ranglisten und administrative Anpassungen, einschließlich Voice-Tracking |
| Voice | Automatisch erstellte Voice-Kanäle mit konfigurierbaren Einstellungen und Aufräumlogik |
| Events und Spieleabende | Erstellen und Bearbeiten von Events beziehungsweise Spieleabenden, Event-Follower und Benachrichtigungen |
| Abstimmungen | Webbasierte Abstimmungen mit Freigabelisten, Ergebnissen und optionaler Verschlüsselung |
| Medien | Weiterleitung konfigurierter Medien und Links in vorgesehene Kanäle |
| Stream-Alerts | Twitch- und YouTube-Livestatus, Benachrichtigungen, Einladungen sowie optionale Streamer- und Live-Rollen |
| Minecraft | Minecraft-Namen erfassen und aktualisieren |
| Insel Wrapped | Persönlicher Jahresrückblick aus Aktivitätszählern mit Opt-out und serverweiter Pause |
| FAQ und Vorschläge | FAQ-Antworten sowie Feature-Vorschläge über Discord und Web |
| Dashboard | Discord-Anmeldung, Serverauswahl, Übersicht, Suche, Detailansichten und Feature-Konfiguration |
| Open-API | API-Key-geschützter Zugriff auf Mitglieder, Rollen, Serverdaten, Events, Ranglisten und Bewerbungstickets |
| Betrieb | Datenbank-Backups, Wiederherstellung, Logdateien und Werkzeuge für API-Keys und Importe |

Feature Requests lassen sich außerdem über ein CLI für Codex und lokale
Entwicklung lesen und pflegen. Die Befehle `list`, `show` und `update` stehen
unter [Feature-Request-CLI](#feature-request-cli).

Die geladenen Module stehen in `FEATURE_COGS` in
[`bot/core/server.py`](bot/core/server.py). Der Linkschutz ist im Repository
vorhanden und in dieser Liste standardmäßig auskommentiert. Zum Aktivieren müssen
auch seine Tabellen und Einstellungen eingerichtet sein.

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

## Supabase einrichten

Im Supabase SQL Editor die benötigten Skripte aus [`sql/`](sql/) ausführen.
Viele Basisskripte enthalten einfache `CREATE TABLE`- oder
`ALTER TABLE`-Anweisungen. Sie sind für eine neue Installation gedacht und
sollten bei bestehenden Tabellen vor dem erneuten Ausführen geprüft werden.
Vor Schemaänderungen ein Backup erstellen.

| Bereich | Skripte |
| --- | --- |
| Grundeinstellungen und Rollen | `settings.sql`, `role_modules.sql` |
| Tickets | `ticket_servers.sql`, `ticket_modules.sql`, `ticket_modules_roles.sql`, `tickets.sql`, `ticket_messages.sql`, `ticket_participants.sql`, `ticket_reminders.sql` |
| Bewerbungen | `application_servers.sql`, `applications.sql`, `application_messages.sql`, `application_participants.sql`, anschließend `application_ticket_api.sql` |
| Moderation | `moderation_logs.sql`, `word_filter.sql`, `raid_forbidden_images.sql`, `raid_ignored_roles.sql`, bei Linkschutz `link_protection.sql` |
| Community | `birthdays.sql`, `minecraft_names.sql`, `user_levels.sql`, `events.sql`, `game_nights.sql`, `feature_suggestions.sql`, `editable_messages.sql` |
| Voice und Streams | `voice_channels.sql`, `voice_creator_config.sql`, `stream_notifications_accounts.sql`, `stream_live_nicknames.sql` |
| Abstimmungen | `votings.sql`, `voting_responses.sql`, `voting_voter_log.sql` |
| Jahresrückblick | `wrapped.sql` |
| Backups und API | `database_backup.sql`, `api_keys.sql` |
| Dashboard | `dashboard_users.sql`, danach `dashboard_rls.sql` |

Die Dateinamen beziehen sich auf `sql/`. Bei Fremdschlüsseln zuerst die
referenzierte Tabelle erstellen, insbesondere Ticket-Module vor
Modul-Rollen und Abstimmungen vor Antwort- und Stimmprotokolltabellen.
`dashboard_rls.sql` nach den Basistabellen und Erweiterungen ausführen.
Bei bestehenden Installationen anschließend `dashboard_write_sequences.sql` im
Supabase SQL Editor ausführen. Das Skript ergänzt die Sequenzrechte für schreibbare Dashboard-Tabellen.
Für die Event-Vorschau anschließend `20261215212157_dashboard_events_read_access.sql`
ausführen. Das Skript gewährt angemeldeten Dashboard-Mitgliedern Lesezugriff auf Events ihrer Server.
Das Skript aktiviert RLS und entzieht öffentlichen Rollen direkte Tabellenrechte
mit gezielten Ausnahmen für das Dashboard. Für später neu angelegte Tabellen
die Rechte und RLS gesondert prüfen.

`api_keys.sql` richtet den Zugriff auf API-Keys für das Backend ein.
Der Generator benötigt keine Schreibrechte für `anon` oder `authenticated`.
`application_ticket_api.sql` ergänzt Zeitstempel und die private
Transkripttabelle. Beide Skripte können auf bestehenden Installationen erneut
ausgeführt werden.

### Supabase Auth

1. Unter Authentication den Discord-Provider aktivieren und die OAuth-Daten
   der Discord-Anwendung eintragen.
2. In Discord als OAuth-Redirect die von Supabase angegebene Callback-URL
   `https://<project-ref>.supabase.co/auth/v1/callback` hinterlegen.
3. In Supabase unter URL Configuration die Site URL auf `WEB_BASE_URL` setzen.
   Als Redirect URLs `<WEB_BASE_URL>/auth/callback` und
   `<WEB_BASE_URL>/vote/callback` eintragen.

Für lokale Tests dieselben Pfade mit `http://localhost:5000` verwenden, sofern
dies der konfigurierte Port ist. Dashboard-Sitzungen werden serverseitig
überprüft und können widerrufen werden. Im Standardmodus erfolgen
Dashboard-Datenzugriffe mit dem Nutzer-JWT und den Supabase-RLS-Regeln.

## Discord und Dashboard einrichten

1. Bot starten und prüfen, ob die Slash-Befehle auf dem Server erscheinen.
2. Mit `/web features` als berechtigter Administrator die zentrale Einrichtung
   öffnen oder die jeweiligen Setup-Befehle verwenden.
3. Für jedes Modul Kanäle, Rollen und Berechtigungen konfigurieren. Bei Tickets
   und Bewerbungen die privaten Kategorien und Staff-Rollen kontrollieren.
4. Im Dashboard anmelden. Die verfügbaren Server und Ansichten richten sich
   nach den zugewiesenen Rechten. Web-Admin-Rollen lassen sich über
   `/web setup` konfigurieren.
5. Testnachrichten, Panels und Rollenwechsel auf einem Testserver prüfen.

Die Weboberfläche bietet Übersichten für Tickets, Bewerbungen, Moderation,
Nutzer, Feature-Vorschläge und Abstimmungen. Setup-Seiten bearbeiten die
jeweilige Serverkonfiguration. Private Ansichten und Dashboard-APIs benötigen
eine angemeldete Sitzung und passende Serverrechte. Die öffentliche
Open-API verwendet eigene API-Keys.

## Befehle und Bedienung

Die folgende Liste zeigt wichtige Slash-Befehle. Discord zeigt die verfügbaren
Parameter und Unterbefehle an. Viele Setup- und Verwaltungsbefehle prüfen
Admin-, Moderator- oder Inhaberrechte.

| Bereich | Befehle |
| --- | --- |
| Zentrale Einrichtung | `/web features`, `/web setup` |
| Tickets | `/ticket setup`, `/ticket bearbeiten`, `/ticket open`, `/ticket add`, `/ticket remove`, `/ticket info` |
| Bewerbungen | `/bewerbung setup`, `/bewerbung bearbeiten`; Annahme und Ablehnung über die Kanal-Buttons |
| Moderation | `/moderation setup`, `/moderation warn`, `/moderation warnings`, `/moderation timeout`, `/moderation untimeout`, `/moderation logs` |
| Raid und Filter | `/raid moderation`, `/raid allow`, `/raid forbidden_count`, `/wordfilter setup`, `/wordfilter test`, `/wordfilter list`, `/wordfilter add` |
| Rollen und Voice | `/rollen setup`, `/rollen bearbeiten`, `/voice setup`, `/voice bearbeiten` |
| Willkommen und Geburtstage | `/welcomer setup`, `/geburtstag eintragen`, `/geburtstag anzeigen`, `/geburtstag liste`, `/geburtstag setup` |
| Level | `/level info`, `/level top`, `/level setup`, `/level editxp`, `/level reset` |
| Events | `/event setup`, `/event erstellen`, `/event list`, `/event edit`, `/spieleabend erstellen`, `/spieleabend loeschen` |
| Streams | `/streamalerts setup`, `/streamalerts add`, `/streamalerts list`, `/streamalerts check`, `/streamalerts toggle`, `/streamalerts resend` |
| Medien und Namen | `/media setup_media`, `/media bearbeiten`, `/media exportieren`, `/name minecraft`, `/name others` |
| Bearbeitbare Nachrichten | `/nachricht neu`, `/nachricht bearbeiten` (Embeds mit Minecraft-Koordinaten, Fortschritt und Material-/Aufgabenlisten) |
| Abstimmungen | `/abstimmung erstellen`, `/abstimmung status`, `/abstimmung link`, `/abstimmung beenden` |
| Wrapped | `/wrapped info`, `/wrapped vorschau`, `/wrapped tracking`, `/wrapped server` |
| Hilfe und Vorschläge | `/faq answer`, `/suggest` |
| Backups und Zeitzone | `/backup create`, `/backup status`, `/backup load`, `/time` |

Die Zeitzone kann serverweit über `/time` eingestellt werden. Ohne Einstellung
wird `Europe/Berlin` verwendet. Zeitpunkte werden in UTC gespeichert und für
lokale Eingaben entsprechend umgerechnet.

### Typische Abläufe

- **Support** – Mit `/ticket setup` Kategorien, Module, Staff-Rollen und
  Log-Kanal einrichten. Mitglieder öffnen Tickets über das Panel.
  Staff erstellt mit `/ticket open` ein Ticket für ein anderes Mitglied.
  Staff bearbeitet Tickets im privaten Kanal und kann weitere Teilnehmer
  hinzufügen oder entfernen.
- **Bewerbungen** – Mit `/bewerbung setup` Panel, Rollen, Staff und
  Nachrichten konfigurieren. Bewerber eröffnen über das Panel einen Kanal.
  Staff übernimmt und entscheidet im Kanal. Bei Ablehnung wird die
  konfigurierte Wiederbewerbungsfrist berücksichtigt.
- **Moderation** – Zuerst Log-Kanal über `/moderation setup` einrichten.
  `/raid moderation add` verwaltet berechtigte Moderator-Rollen.
  Den Wortfilter mit `/wordfilter setup` konfigurieren und Regeln vor dem
  Aktivieren mit `/wordfilter test` prüfen.
- **Community** – Events über `/event erstellen` anlegen und
  Spieleabende über `/spieleabend erstellen` verwalten. Für
  Abstimmungen kann `/abstimmung erstellen` eine Web-Abstimmung anlegen.
  Freigabelisten und Ergebnisse im vorgesehenen Abstimmungsbereich prüfen.
- **Automatisierung** – Mit `/voice setup` den Ersteller für Voice-Kanäle
  einrichten. `/streamalerts setup` legt den Alert-Kanal fest.
  Über `/streamalerts add` lassen sich Twitch- und YouTube-Kanäle hinzufügen.
  Der Bot prüft den Livestatus mit `yt-dlp`.

## Open-API für Integrationen

Alle Pfade beginnen mit `/open-api`. Die API ist für serverseitige Integrationen
gedacht. Antworten sind JSON. Die dynamische Endpunktliste unter
`GET /open-api/endpoints` liefert die vom API-Tester verwendeten Metadaten.
Sie ist mit jedem gültigen API-Key abrufbar.

### Schlüssel und Berechtigungen

Den Schlüssel auf einem vertrauenswürdigen Rechner erzeugen

~~~powershell
python -m bot.tools.api_key_generator
~~~

Bezeichnung, optional eine Discord-Server-ID, Scopes, Rate-Limit und Ablauf
eintragen. Der Klartext-Key wird einmal angezeigt. Supabase speichert den
SHA-256-Hash. Den Key sicher in der Integration hinterlegen und bei Verlust
deaktivieren. Der Generator benötigt die serverseitigen Supabase-Variablen.

Bevorzugt den Key im Header senden

~~~http
Authorization: Bearer insel_...
Accept: application/json
~~~

Alternativ wird `X-API-Key: insel_...` unterstützt. Der Legacy-Queryparameter
`api_key` funktioniert ebenfalls, kann jedoch in Proxy- und Zugriffslogs
landen. Für neue Integrationen Header verwenden.

| Scope | Zugriff |
| --- | --- |
| `users.read` | Mitglieder, Events, Rangliste und Metadaten |
| `guild.read` | Serverinformationen und Rollen |
| `tickets.read` | Status von Bewerbungstickets |
| `tickets.write` | Bewerbung übernehmen, annehmen, ablehnen und schließen |
| `admin` | Alle Scopes, nur für vertrauenswürdige Integrationen |

Ein servergebundener Key verwendet automatisch seinen Server. Bei einem
ungebundenen Key ist für serverbezogene Endpunkte `guild_id` als
Queryparameter erforderlich. Eine abweichende Server-ID bei einem gebundenen
Key führt zu HTTP 403. Standardmäßig sind 60 Anfragen pro Minute und Key
erlaubt. Das Limit ist pro Key konfigurierbar und wird im Prozess gezählt.

### Endpunkte

| Methode und Pfad | Scope | Parameter und Ergebnis |
| --- | --- | --- |
| `GET /open-api/users` | `users.read` | `role` erforderlich, optional `guild_id` gemäß Key-Bindung. Mitglieder der Rolle mit Online-Status und Rollen-IDs |
| `GET /open-api/guild` | `guild.read` | Serverinformationen, Mitglieder- und Boost-Zahlen |
| `GET /open-api/guild/roles` | `guild.read` | Optional `role_id` für eine einzelne Rolle, sonst Rollenliste mit Mitgliederzahlen |
| `GET /open-api/leaderboard` | `users.read` | `limit` 1–100, Standard 25, `offset` 0–10000, Standard 0. Liste `top` nach XP |
| `GET /open-api/events` | `users.read` | Optional `status` und `limit` 1–50, Standard 10. Nicht archivierte Events |
| `GET /open-api/tickets/{kanal}` | `tickets.read` | Status eines Bewerbungstickets anhand der Discord-Kanal-ID |
| `POST /open-api/tickets/{kanal}/uebernehmen` | `tickets.write` | Externen Bearbeiter zuweisen |
| `POST /open-api/tickets/{kanal}/annehmen` | `tickets.write` | Bewerbung annehmen und konfigurierte Rollen ändern |
| `POST /open-api/tickets/{kanal}/ablehnen` | `tickets.write` | Bewerbung mit Begründung ablehnen |
| `POST /open-api/tickets/{kanal}/schliessen` | `tickets.write` | Transkript sichern und Kanal schließen |
| `GET /open-api/health` | `users.read` | Bot-Bereitschaft und Serveranzahl |
| `GET /open-api/version` | `users.read` | API- und Bot-Version sowie verfügbare Funktionen |
| `GET /open-api/whoami` | `users.read` | Metadaten des verwendeten Keys |
| `GET /open-api/endpoints` | gültiger Key | Maschinenlesbare Endpunktliste für den Tester |
| `GET /open-api/_debug/bot` | `users.read` | Diagnose der Bot-Instanz |

Discord-IDs als Strings behandeln. Event-Statuswerte sind `upcoming`,
`live`, `open_end`, `delayed`, `cancelled`, `ended` und `tba`.
Zeitangaben sind meist ISO-8601-Zeitstempel. `geaendert` beim Ticket ist ein
Unix-Zeitstempel in Sekunden.

### Antwortfelder

| Endpunkt | Wichtige Felder |
| --- | --- |
| `users` | `guild_id`, `role_id`, `count`, `online_count`, `offline_count`, `users` |
| `users` je Mitglied | `id`, `username`, `display_name`, `nickname`, `status`, `is_online`, `role_ids`, `avatar_url`, `is_bot` |
| `guild` | `id`, `name`, `member_count`, `human_count`, `bot_count`, `online_count`, `boost_count`, `features` |
| `guild/roles` | `roles` mit `id`, `name`, `color`, `position`, `member_count`. Bei `role_id` heißt das einzelne Objekt `role` |
| `leaderboard` | `top` mit `rank`, `user_id`, `display_name`, `level`, `xp`, `messages`, `voice_minutes`, `reactions`. Dazu `total_entries` und Pagination |
| `events` | `events` mit `id`, `title`, `description`, `status`, `start_time`, `end_time`, `follower_count`, `has_started` |
| `health` | `bot_ready`, `bot_user`, `guild_count`, Versionsfelder |
| `whoami` | `label`, `guild_bound`, `scopes`, `rate_limit`, Ablauf- und Nutzungszeitpunkte |

Die meisten Erfolgsantworten enthalten `ok: true`. Optionale Discord-Felder
können `null` sein. Online- und Mitgliederzahlen hängen vom Discord-Cache
und den aktivierten Intents ab.

Beispiel für einen Mitgliedsabruf mit Python

~~~python
import os
import requests

response = requests.get(
    "https://<bot-host>/open-api/users",
    headers={"Authorization": f"Bearer {os.environ['INSEL_API_KEY']}"},
    params={"role": "123456789012345678", "guild_id": "987654321098765432"},
    timeout=15,
)
response.raise_for_status()
for member in response.json()["users"]:
    print(member["id"], member["display_name"])
~~~

### Beispiele

In PowerShell die Basis-URL und den Key für die laufende Sitzung setzen

~~~powershell
$base = "https://<bot-host>"
$headers = @{ Authorization = "Bearer $env:INSEL_API_KEY" }
Invoke-RestMethod -Uri "$base/open-api/health" -Headers $headers
Invoke-RestMethod -Uri "$base/open-api/users?role=123456789012345678&guild_id=987654321098765432" -Headers $headers
~~~

Bei servergebundenen Keys kann `guild_id` entfallen. Für eine Rangliste kann
die nächste Seite mit einem höheren `offset` geladen werden.

~~~powershell
Invoke-RestMethod -Uri "$base/open-api/leaderboard?guild_id=987654321098765432&limit=25&offset=0" -Headers $headers
~~~

### Bewerbungstickets

Der Pfadparameter `kanal` ist die Discord-Kanal-ID des Bewerbungstickets.
Allgemeine Support-Tickets werden von diesen Endpunkten nicht bearbeitet.
Bei ungebundenen Keys zusätzlich `?guild_id=...` an den Pfad anhängen.

~~~powershell
$kanal = "123456789012345678"
Invoke-RestMethod -Uri "$base/open-api/tickets/$kanal" -Headers $headers

$body = @{ bearbeiter = "Milo" } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "$base/open-api/tickets/$kanal/uebernehmen" -Headers $headers -ContentType "application/json" -Body $body
~~~

Beispiel für eine Statusantwort

~~~json
{
  "ok": true,
  "status": "uebernommen",
  "bearbeiter": "Milo",
  "bewerber_id": "234567890123456789",
  "minecraft_name": "Steve",
  "geaendert": 1767225600
}
~~~

Mögliche Statuswerte sind `offen`, `uebernommen`, `angenommen`,
`abgelehnt` und `geschlossen`. Die Übernahme ist eine separate Zuordnung.
Ein menschliches Staff-Mitglied kann eine externe Übernahme überschreiben.
Geschlossene Tickets bleiben anhand ihrer Kanal-ID abfragbar. Abgelehnte
Bewerbungen bleiben als `abgelehnt` sichtbar.

Alle POST-Aktionen erwarten JSON mit `bearbeiter`. Bei `ablehnen` ist
zusätzlich `grund` mit höchstens 500 Zeichen erforderlich.

~~~powershell
$body = @{ bearbeiter = "Milo"; grund = "Die Angaben sind unvollständig." } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "$base/open-api/tickets/$kanal/ablehnen" -Headers $headers -ContentType "application/json; charset=utf-8" -Body ([System.Text.Encoding]::UTF8.GetBytes($body))
~~~

Für Annahme und Schließen nur `{"bearbeiter":"Milo"}` an den jeweiligen
Pfad senden. Die Aktionen nutzen dieselben zentralen Funktionen wie die
Discord-Buttons. Annahme aktualisiert Rollen und Status und sendet die
Willkommensnachricht. Ablehnung berücksichtigt die konfigurierte
Wiederbewerbungsfrist und den Log-Kanal. Für sieben Tage
`rejection_cooldown_hours` auf `168` setzen. Vor dem Löschen des Kanals
wird das HTML-Transkript in `application_transcripts` gespeichert.

Erfolgsantworten enthalten `ok`, `status` und `bearbeiter`. Bei einer
Wiederholung einer bereits ausgeführten Aktion kann HTTP 409 zurückkommen.
Nach einem Timeout oder HTTP 503 zuerst den Status abrufen, bevor eine
schreibende Aktion erneut gesendet wird.

~~~json
{
  "ok": false,
  "fehler": "schon_uebernommen",
  "text": "Die Bewerbung wurde bereits übernommen."
}
~~~

### Fehler und Wiederholungen

| HTTP | Bedeutung |
| --- | --- |
| 400 | Fehlende oder ungültige Parameter beziehungsweise ungültiger JSON-Body |
| 401 | Key fehlt, ist ungültig, deaktiviert oder abgelaufen |
| 403 | Scope oder Serverberechtigung fehlt |
| 404 | Ticket, Server oder Rolle unbekannt |
| 409 | Aktion passt nicht zum aktuellen Ticketstatus |
| 429 | Rate-Limit erreicht |
| 500 | Interner Fehler, beispielsweise beim Laden von Ranglisten |
| 503 | Bot oder benötigte Aktion derzeit nicht verfügbar |

Ticketfehler liefern `ok`, `fehler` und `text`. Andere bestehende Endpunkte
verwenden überwiegend `error` und gegebenenfalls weitere Felder. Bei HTTP 429
mit Abstand und begrenzter Anzahl erneut versuchen. Schreibende Aktionen nach
unklarem Ergebnis zuerst über GET prüfen. Ticketaufrufe werden ohne API-Key
unter `open_api.tickets` protokolliert.

### API-Tester

~~~powershell
python -m bot.tools.api_tester_gui
~~~

Basis-URL und API-Key eintragen, **Endpunkte laden** wählen und einen Endpunkt
auswählen. Der Tester zeigt Pfadparameter, Queryparameter und bei schreibenden
Methoden den JSON-Editor. Bei Ticket-Aktionen die Kanal-ID und den Bearbeiter
eintragen. Annahme, Ablehnung und Schließen verändern echte Discord-Daten.
Zum Testen einen separaten Server und einen eingeschränkten Key verwenden.

## Betrieb, Backups und Datenschutz

- Für Produktion `WEB_BASE_URL` auf die öffentliche HTTPS-Adresse setzen.
  Bei Render kann `RENDER_EXTERNAL_URL` als Basis-Fallback dienen. Den
  tatsächlich verwendeten Port über `WEB_PORT` konfigurieren. Die bisherige
  Render-Adresse ist `https://discordinselbot.onrender.com`.
- Flask läuft zusammen mit dem Discord-Bot. Mehrere unabhängige Bot-Prozesse
  können doppelte Discord-Aktionen verursachen. Änderungen und Neustarts
  kontrolliert durchführen.
- Logs werden nach `Log/app.log` geschrieben und täglich rotiert. Fehler in
  Discord, Supabase und Hintergrundaufgaben dort prüfen.
- Das Backup-Modul erstellt regelmäßig Datenbank-Backups. Mit
  `/backup create`, `/backup status` und `/backup load` können berechtigte
  Personen Backups verwalten. Eine Wiederherstellung vorher prüfen und ein
  aktuelles Backup sichern.
- Die Standard-Backup-Liste steht in
  [`bot/core/database_backup.py`](bot/core/database_backup.py).
  API-Keys und die neue Transkripttabelle sind standardmäßig nicht enthalten.
  Für diese Daten eine gesonderte, geschützte Sicherung einplanen.
- Ticket- und Bewerbungsprotokolle können personenbezogene Nachrichten
  enthalten. Zugriff auf Logs, Transkripte und Backups einschränken und
  Aufbewahrungsfristen festlegen.
- Wrapped speichert aggregierte Aktivitätsdaten wie Nachrichtenanzahl,
  Wort- und Medienzahlen, Reaktionen, die Gesamtzahl der Bot-Befehle und
  Voice-Zeit als Tageszähler. Einzelne Befehlsnamen, Kanal-IDs, Uhrzeiten,
  Nachrichten- und Sprachinhalte werden nicht gespeichert. `/wrapped tracking`
  deaktiviert auf Wunsch die persönliche Erfassung und löscht bisherige
  persönliche Wrapped-Aggregate des Servers. Bereits gebildete Serversummen
  bleiben erhalten. `/wrapped server` pausiert die neue Erfassung serverweit.
- Im Dashboard zeigt **Nutzer → Insel Wrapped** die persönlichen Jahreswerte
  auf Servern mit entsprechender Berechtigung, inklusive einer zoombaren
  Tagesgrafik für Nachrichten und Voice-Zeit. Der Reiter **Wrapped** zeigt
  Web-Administratoren und MBL die Serverstatistik. Mit **Wrapped für alle starten**
  wird das gewählte Jahr für den Server freigegeben. Mitglieder können ihren
  interaktiven, privaten Rückblick mit `/wrapped start` öffnen. Die Werte
  werden beim Öffnen neu berechnet. Es werden keine Direktnachrichten versendet.

### Bestehende Wrapped-Installation umstellen

1. Datenbank-Backup erstellen. Das spätere Bereinigungsskript löscht die alten
   Detailtabellen dauerhaft. Die bestehenden Tageszähler bleiben erhalten.
2. `sql/wrapped.sql` im Supabase SQL Editor ausführen.
3. Den aktualisierten Bot und das Dashboard bereitstellen. Alte Bot-Prozesse
   vorher beenden, damit sie keine neuen Detaildaten mehr schreiben.
4. `sql/wrapped_simplify_existing.sql` ausführen. Alte Backups können weiterhin
   Detaildaten enthalten und unterliegen der Backup-Aufbewahrung. Beim
   Wiederherstellen werden die entfernten Detailtabellen übersprungen.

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

## Fehlersuche

| Problem | Prüfung |
| --- | --- |
| Bot startet nicht | `DISCORD_TOKEN`, Supabase-Variablen, Python-Abhängigkeiten und Logdatei prüfen |
| Flask beendet sich beim Start | `FLASK_SECRET_KEY` mit mindestens 32 Zeichen und `VOTER_SALT` setzen |
| Slash-Befehle fehlen | OAuth-Scope `applications.commands`, Bot-Verbindung und Synchronisationslogs prüfen |
| Rollenwechsel schlägt fehl | Discord-Recht „Rollen verwalten“ und Rollen-Hierarchie prüfen |
| Supabase meldet `42501` | Beim Generator Service-Role- oder Secret-Key prüfen, danach `sql/api_keys.sql` ausführen |
| API liefert 401 oder 403 | Key, Ablauf, Scopes und Serverbindung prüfen |
| API liefert 429 | Rate-Limit prüfen und Anfragen reduzieren |
| Dashboard-Login schlägt fehl | OAuth-Redirects, `WEB_BASE_URL`, Supabase-Auth und Fernet-Key prüfen |
| Stream-Status bleibt unverändert | Kanal-URL, Erreichbarkeit und `yt-dlp`-Version prüfen. Fehler können die Erkennung verzögern |
| Ticket lässt sich nicht schließen | Bot-Rechte zum Lesen des Verlaufs, Supabase-Zugriff und Transkripttabelle prüfen |
