# Überblick und Architektur

## Komponenten und Datenfluss

Der Prozess startet in `bot/core/server.py`. Er lädt `.env`, initialisiert Supabase, erstellt den Discord-Bot und verbindet ihn mit Flask. `keep_alive_async()` startet Flask in einem separaten Thread. Danach lädt `FEATURE_COGS` die Discord-Erweiterungen und stellt die Discord-Verbindung her. Beim `on_ready`-Ereignis synchronisiert der Bot die Slash-Befehle.

Discord-Interaktionen werden in `bot/features/` verarbeitet. Die Weboberfläche und JSON-Routen liegen in `bot/core/web_app/flask_app/`. Beide Bereiche nutzen Supabase für persistente Daten. Die Open-API verwendet eigene API-Keys; das Dashboard nutzt standardmäßig Supabase Auth und Row Level Security. Flask-Routen müssen Discord-Coroutines über den Bot-Event-Loop ausführen.

## Projektstruktur

```text
bot/core/       Start, Datenbank, Web-App und Backups
bot/features/   Discord-Cogs und Fachlogik
bot/tools/      Generatoren, Import und Hilfsprogramme
bot/utils/      Logging, Berechtigungen und Transkripte
sql/            Datenbankschema, Erweiterungen und RLS
tests/          Automatisierte Tests
DOCS/           Dokumentation
```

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
[`bot/core/server.py`](../bot/core/server.py). Der Linkschutz ist im Repository
vorhanden und in dieser Liste standardmäßig auskommentiert. Zum Aktivieren müssen
auch seine Tabellen und Einstellungen eingerichtet sein.

