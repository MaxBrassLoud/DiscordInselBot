# Betrieb, Backups und Datenschutz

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
  [`bot/core/database_backup.py`](../bot/core/database_backup.py).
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

