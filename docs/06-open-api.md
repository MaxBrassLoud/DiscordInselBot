# Open-API für Integrationen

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

