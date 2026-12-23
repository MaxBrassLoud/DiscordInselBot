# Fehlersuche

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

