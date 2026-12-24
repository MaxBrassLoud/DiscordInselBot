# Datenbank und Supabase

## Supabase einrichten

Im Supabase SQL Editor die benötigten Skripte aus [`sql/`](../sql/) ausführen.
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

### Linkschutz

Für Neuinstallationen `sql/link_protection.sql` ausführen. Bei bestehenden
Installationen zusätzlich beziehungsweise vor dem Bot-Update nur
`sql/link_protection_exact_allow.sql` ausführen. Dieses Skript ergänzt die
Tabelle für einzelne URLs und kann erneut ausgeführt werden.

Der Schutz prüft neue und bearbeitete Nachrichten. Administratoren sowie
explizit freigegebene Mitglieder, Rollen und Kanäle sind ausgenommen.
Einzelne URLs lassen sich für ein Mitglied oder serverweit freigeben.
Domains und Pfade werden im Web-Dashboard unter Linkschutz verwaltet.
Freigegebene YouTube- und Twitch-Kanäle lassen sich anhand ihrer
Kanal-URLs erkennen. Video- und Clip-URLs ohne Kanalangabe benötigen eine
eigene Linkfreigabe. Der Bot löst keine externen Weiterleitungen auf.

Nach einer Freigabe muss das Mitglied den gelöschten Link erneut senden.
Der Bot veröffentlicht gelöschte Nachrichten nicht automatisch.

Die Dateinamen beziehen sich auf `sql/`. Bei Fremdschlüsseln zuerst die
referenzierte Tabelle erstellen, insbesondere Ticket-Module vor
Modul-Rollen und Abstimmungen vor Antwort- und Stimmprotokolltabellen.
`dashboard_rls.sql` nach den Basistabellen und Erweiterungen ausführen.
Bei bestehenden Installationen anschließend `dashboard_write_sequences.sql` im
Supabase SQL Editor ausführen. Das Skript ergänzt die Sequenzrechte für schreibbare Dashboard-Tabellen.
Für die Event-Vorschau anschließend `dashboard_events_read_access.sql`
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


