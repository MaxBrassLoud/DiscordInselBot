# DiscordInselBot

DiscordInselBot ist ein modularer Discord-Bot für Community- und Serververwaltung. Er verbindet Discord-Cogs, eine Flask-Weboberfläche und Supabase. Dazu gehören Tickets und Bewerbungen, Moderation, Events, Rollen, Voice-Kanäle, Stream-Benachrichtigungen, Abstimmungen und eine API für externe Integrationen.

## Dokumentation

| Kapitel | Inhalt |
| --- | --- |
| [Überblick und Architektur](DOCS/01-ueberblick-und-architektur.md) | Komponenten, Programmstart, Datenfluss und Projektstruktur |
| [Installation und Konfiguration](DOCS/02-installation-und-konfiguration.md) | Voraussetzungen, lokale Installation, Umgebungsvariablen und Discord-OAuth |
| [Datenbank und Supabase](DOCS/03-datenbank-und-supabase.md) | SQL-Skripte, Reihenfolge, RLS und Auth |
| [Funktionen und Bedienung](DOCS/04-funktionen-und-bedienung.md) | Module, Slash-Befehle und typische Arbeitsabläufe |
| [Dashboard](DOCS/05-dashboard.md) | Anmeldung, Rechte, Ansichten und Einrichtung |
| [Open-API](DOCS/06-open-api.md) | Schlüssel, Scopes, Endpunkte, Beispiele und Fehlerbehandlung |
| [Betrieb und Datenschutz](DOCS/07-betrieb-und-datenschutz.md) | Deployment, Logs, Backups, Wrapped und sensible Daten |
| [Entwicklung und Tests](DOCS/08-entwicklung-und-tests.md) | Code-Struktur, Feature-Request-CLI und Tests |
| [Fehlersuche](DOCS/09-fehlersuche.md) | Häufige Probleme und gezielte Prüfungen |
| [CC-Insel-Schnittstelle](DOCS/cc-insel-schnittstelle.md) | Vertrag der Ticket-Weiterleitung an cc-insel |

## Schnellstart

Vorausgesetzt werden Python 3.13 oder neuer, eine Discord-Anwendung mit Bot-Token und ein Supabase-Projekt. Im Discord Developer Portal müssen **Server Members**, **Message Content** und **Presence** aktiviert sein. Die vollständige Einrichtung steht in [Installation und Konfiguration](DOCS/02-installation-und-konfiguration.md) und [Datenbank und Supabase](DOCS/03-datenbank-und-supabase.md).

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m bot.core.server
```

Vor dem Start die benötigten Werte in einer lokalen `.env` setzen und die SQL-Skripte einrichten. Die `.env` enthält Geheimnisse und darf nicht ins Repository. Der Bot startet Discord und Flask im selben Prozess. Das Dashboard ist standardmäßig unter `http://localhost:5000` erreichbar.

## Orientierung im Repository

```text
bot/core/       Start, Datenbankanbindung, Flask und Backups
bot/features/   Discord-Module und Geschäftslogik
bot/tools/      Verwaltungs- und Importwerkzeuge
bot/utils/      Logging und gemeinsame Hilfsfunktionen
sql/            Datenbankschema, Erweiterungen und RLS
tests/          Automatisierte Tests
DOCS/           Ausführliche Dokumentation
```

Für einen ersten Funktionstest im Discord-Server eignet sich `?Ping`. Die zentral geladenen Module sind in `FEATURE_COGS` in [bot/core/server.py](bot/core/server.py) eingetragen.

