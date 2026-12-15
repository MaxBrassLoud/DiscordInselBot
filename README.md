# DiscordInselBot

## Live-Namen bei Stream-Benachrichtigungen

Vor dem Bot-Start einmal [`sql/stream_live_nicknames.sql`](sql/stream_live_nicknames.sql)
im Supabase SQL Editor ausführen. Der Bot speichert dort die ursprünglichen
Server-Nicknames und setzt während eines Streams den Präfix `🔴 `. Sobald
kein verknüpfter Kanal mehr live ist, stellt er den Nickname wieder her und
entfernt die konfigurierte Live-Rolle. Beim Neustart prüft er den Status erneut.
Der Bot benötigt „Nicknames verwalten“ und „Rollen verwalten“. Seine Rolle
muss über den betroffenen Mitgliedern und der Live-Rolle stehen.
This is the Disord Bot for "Die Insel" Discord Server


Parts coded with AI

## Dashboard: persistente Nutzer, Sitzungen und RLS

Das Dashboard trennt nun strikt zwischen dem Bot-Backend mit
`service_role` und einem request-gebundenen Supabase-Client mit dem JWT des
angemeldeten Nutzers. Dadurch werden Datenzugriffe der Dashboard-Routen durch
Postgres-RLS eingeschränkt; der Browser erhält weder einen Service-Key noch
das Supabase-Token.

Vor dem Deployment müssen – nach den vorhandenen Tabellenmigrationen – diese
Skripte im Supabase SQL Editor ausgeführt werden:

1. [`sql/dashboard_users.sql`](sql/dashboard_users.sql)
2. [`sql/dashboard_rls.sql`](sql/dashboard_rls.sql)

## Insel Wrapped

Für den Jahresrückblick muss vor dem nächsten Bot-Start einmal
[`sql/wrapped.sql`](sql/wrapped.sql) im Supabase SQL Editor ausgeführt werden.
Danach sammelt der Bot ausschließlich zusammengefasste Aktivitäts-Metadaten
für das spätere Insel Wrapped – keine Nachrichteninhalte oder Sprachinhalte.

Pro Mitglied und lokalem Kalendertag werden Nachrichten-, Wort-, Zeichen-,
Link- und Medienanzahlen, gegebene/erhaltene Reaktionen, Bot-Befehle sowie
Voice-/Stream-/Videozeit gespeichert. Dazu kommen Stunde und Kanal-ID, damit
die Jahresauswertung aktive Zeiten und Lieblingsorte ableiten kann. Für den
Server werden zusätzlich nur aggregierte Tageswerte und Zu-/Abgänge gezählt.
Die Tagesdaten bleiben standardmäßig für das aktuelle und das vorherige
Kalenderjahr erhalten und werden dann automatisch bereinigt.
Bereits erstellte Datenbank-Backups folgen weiterhin der vorhandenen globalen
Backup-Aufbewahrung.

- `/wrapped info` erklärt die gespeicherten und ausdrücklich nicht gespeicherten Daten.
- `/wrapped tracking aktiviert:False` deaktiviert die persönliche Erfassung und
  löscht die bisherigen persönlichen Wrapped-Aggregate auf diesem Server.
- `/wrapped vorschau` zeigt eine persönliche Zwischenbilanz; so kann die
  Datengrundlage schon vor dem finalen Wrapped geprüft werden.
- `/wrapped server aktiviert:False` pausiert die neue Erfassung serverweit
  (nur Admins), ohne vorhandene Aggregate zu löschen.

In Supabase Auth den Provider **Discord** aktivieren und sowohl
`<WEB_BASE_URL>/auth/callback` als auch `<WEB_BASE_URL>/vote/callback` als
Redirect-URLs hinterlegen. Diese Backend-Variablen sind erforderlich:

- `SUPABASE_URL`
- `SUPABASE_SECRET_KEY` – der aktuelle `sb_secret_...`-Server-Schlüssel,
  ausschließlich auf dem Server. Alternativ funktioniert der ältere
  `SUPABASE_SERVICE_ROLE_KEY` mit einem Legacy-`service_role`-JWT.
  Keinen dieser Schlüssel im Browser oder Frontend verwenden.
- `SUPABASE_PUBLISHABLE_KEY` – der aktuelle `sb_publishable_...`-Schlüssel
  für Auth/RLS-Clients. Die Aliase `SUPABASE_PUBLIC_KEY` und
  `SUPABASE_ANON_KEY` bleiben für bestehende Konfigurationen unterstützt.
- `SUPABASE_KEY` bleibt ausschließlich als Übergangskompatibilität erhalten
  und darf nicht mehr auf einen Anon-/Publishable-Key zeigen.
- `DASHBOARD_TOKEN_ENCRYPTION_KEY` – ein Fernet-Key zum verschlüsselten
  Ablegen der kurzlebigen Supabase-Sitzungstoken. Erzeugen mit
  `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.
  Dieser Wert muss in Render dauerhaft unverändert bleiben und bei mehreren
  Instanzen exakt identisch sein; er darf nicht bei jedem Deployment neu
  erzeugt werden.
- `FLASK_SECRET_KEY` (mindestens 32 Zeichen)
- `WEB_BASE_URL` (für HTTPS-Produktivbetrieb; aktiviert Secure-Cookies). Für
  Render lautet der Wert hier konkret
  `https://discordinselbot.onrender.com` – ohne abschließenden Slash.
- optional `DASHBOARD_SESSION_DAYS` (Standard: `14`)

### Render und Supabase Auth

In **Render** muss `WEB_BASE_URL=https://discordinselbot.onrender.com` gesetzt
sein. Das Dashboard verwendet auf Render zusätzlich `RENDER_EXTERNAL_URL` als
sicheren Fallback, falls versehentlich eine Loopback-Adresse wie
`http://localhost:3000` konfiguriert wurde.

In Supabase unter **Authentication → URL Configuration** müssen diese Werte
hinterlegt sein:

- **Site URL:** `https://discordinselbot.onrender.com`
- **Redirect URLs:** `https://discordinselbot.onrender.com/auth/callback`
  und `https://discordinselbot.onrender.com/vote/callback`

Für die lokale Entwicklung kann zusätzlich
`http://localhost:7777/auth/callback` sowie
`http://localhost:7777/vote/callback` eingetragen bleiben. Die Callback-URL
in der Discord-Developer-Anwendung bleibt dagegen die Supabase-URL
`https://<project-ref>.supabase.co/auth/v1/callback`.

`DASHBOARD_AUTH_MODE=supabase` ist der Standard und aktiviert die RLS-
gebundene Anmeldung. Nur für einen zeitlich begrenzten Umzug kann
`DASHBOARD_AUTH_MODE=discord` gesetzt werden; dabei läuft das bisherige
Discord-OAuth weiter, ohne Nutzer-JWT und damit ohne Dashboard-RLS.

Abstimmungen verwenden ebenfalls standardmäßig Supabase-Auth mit Discord und
PKCE. `VOTING_AUTH_MODE` erbt den Wert von `DASHBOARD_AUTH_MODE`; die explizite
Einstellung `VOTING_AUTH_MODE=discord` ist nur als kurzfristiger
Migrationsmodus vorgesehen. Der Abstimmungs-Callback speichert weder
Supabase-Zugriffs- noch Refresh-Tokens im Browser und prüft nach jeder
Anmeldung weiterhin die aktuelle Servermitgliedschaft und die Freigabeliste.
