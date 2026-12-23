# Dashboard

Die Dashboard-Routen und Sitzungslogik liegen in `bot/core/web_app/flask_app/app.py`. Weitere Setup-Routen sind auf Dateien im selben Verzeichnis verteilt. Die Ansichten werden aus `templates/` gerendert; JSON-Daten stehen unter `/api/...` bereit.

## Anmeldung und Rechte

Im Standardmodus `supabase` meldet sich der Nutzer über Discord als Supabase-Auth-Provider an. Die Sitzung wird serverseitig geprüft. Dashboard-Tabellenzugriffe verwenden den Nutzer-JWT unter den Regeln aus `sql/dashboard_rls.sql`. Discord- und Supabase-Redirects müssen zu `WEB_BASE_URL` passen. `DASHBOARD_AUTH_MODE=discord` ist ein Übergangsmodus.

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

