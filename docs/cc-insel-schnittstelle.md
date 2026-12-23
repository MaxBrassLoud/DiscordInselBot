# InselBot → cc-insel: Ticket-Meldungen

**Stand:** Bot-Code im Repository implementiert; gemeinsamer Live-Test ausstehend. Diese Übergabe beschreibt den Vertrag für die cc-insel-Seite. Die Discord-Weiterleitung von CC-Ankündigungen ist ein eigenständiges System und verwendet diesen Endpunkt nicht.

## Ablauf und Endpunkt

Bei **jedem** neu erstellten Discord-Ticket sendet der InselBot im Hintergrund einen HTTPS-POST an `https://api.cc-insel.de/s26/dienst` (im Bot-Setup änderbar). Ein Fehler bei cc-insel darf die Ticket-Erstellung nicht beeinflussen. `ticketId` ist die Discord-ID des Ticket-Kanals und dient zur Deduplizierung.

```http
POST /s26/dienst
Authorization: Bearer <signiertes-ticket>
Content-Type: application/json
User-Agent: Inselbot
```

```json
{
  "was": "ticket",
  "ticketId": "1234567890123456789",
  "art": "Support",
  "discordId": "987654321098765432",
  "discordName": "Beispielname",
  "minecraftName": "Beispiel_123",
  "text": "Erste Nachricht oder Formulareingabe",
  "erstellt": "2026-12-22T21:30:00.000Z",
  "test": false
}
```

`was` ist derzeit immer `ticket`. `minecraftName` wird weggelassen, wenn unbekannt; `test` wird im Normalbetrieb weggelassen. `ticketId` hat 1–64 Zeichen aus `[A-Za-z0-9_-]`, `art` und `discordName` höchstens 40 Zeichen, `minecraftName` 1–16 Zeichen aus `[A-Za-z0-9_]`. `discordId` ist ein String. `text` darf leer sein, hat höchstens 1000 Zeichen und enthält aufgelöste Discord-Erwähnungen statt `<@…>`. `erstellt` ist ISO 8601 in UTC. Der gesamte JSON-Body ist höchstens **8 KiB** groß.

## Signatur

Der Bearer-Wert ist `rumpf.signatur`:

1. `rumpf` = Base64-URL **ohne `=`** über die UTF-8-Bytes des kompakten JSON `{"t":"dienst","karte":"s26","name":"Inselbot","iat":<jetzt-ms>,"exp":<iat+300000>}`. `karte` und `name` sind im Bot-Setup änderbar.
2. `signatur` = Base64-URL **ohne `=`** über `HMAC-SHA256(secret_utf8, rumpf_ascii)`. Das gemeinsame Geheimnis wird als UTF-8-Text verwendet und vorher nicht dekodiert.

Die cc-insel-Seite soll Signatur (mit konstantem Zeitvergleich), Dienst/Kartenkennung sowie `iat` und `exp` prüfen. Die Bot-Uhr muss stimmen; das Ticket ist höchstens fünf Minuten gültig. Das Geheimnis wird privat ausgetauscht und gehört weder in Code/Repository noch in einen Discord-Kanal.

**Abgleichwert aus der vereinbarten Spezifikation:** Mit dem *nur als Beispiel gedachten* Geheimnis `NUR-EIN-BEISPIEL-nicht-verwenden-0123456789` und dem JSON `{"t":"dienst","karte":"s26","name":"Inselbot","iat":1798000000000,"exp":1798000300000}` lautet das Ticket:

```text
eyJ0IjoiZGllbnN0Iiwia2FydGUiOiJzMjYiLCJuYW1lIjoiSW5zZWxib3QiLCJpYXQiOjE3OTgwMDAwMDAwMDAsImV4cCI6MTc5ODAwMDMwMDAwMH0.PnW7qtNkVl6M1Vws_aivQeobXCr_xHlSZD6LQbZoKYI
```

## Erwartete Antworten und Verarbeitung

| HTTP | JSON | Bedeutung |
| --- | --- | --- |
| 200 | `{"ok":true,"status":"angenommen"}` | Gespeichert und Team wird benachrichtigt |
| 200 | `{"ok":true,"status":"schon_bekannt"}` | `ticketId` wurde bereits verarbeitet |
| 200 | `{"ok":true,"status":"test"}` | `test:true` erfolgreich geprüft; **nicht** speichern oder benachrichtigen |
| 400 | `{"ok":false,"fehler":"ungueltig","hinweis":"<Feld>"}` | Body ungültig |
| 401 | `{"ok":false,"fehler":"kein_recht"}` | Signatur/Zeit/Geheimnis ungültig |
| 429 | `{"ok":false,"fehler":"rate"}` | Mehr als 60 Meldungen pro Stunde |
| 5xx | beliebig | Vorübergehende Störung |

Der Bot setzt pro Versuch ein Timeout von 8 Sekunden und wiederholt **nur** bei Netzfehlern oder 5xx höchstens zweimal innerhalb einer Minute. 400, 401 und 429 werden nicht wiederholt. Bitte `ticketId` serverseitig idempotent behandeln, damit diese Wiederholungen keine doppelten Benachrichtigungen erzeugen.

Laut Vereinbarung speichert cc-insel echte Meldungen sieben Tage, nur für das Kartenteam sichtbar. Die Minecraft-Nachricht wird durch die Karten-Mod ausgelöst; ein Minecraft-Server-Plugin ist nicht nötig. Mit `test:true` werden Authentifizierung und Body geprüft, aber keine Meldung gespeichert und niemand benachrichtigt.

## Inbetriebnahme

1. JosuaM stellt den Endpunkt bereit und übergibt das echte gemeinsame Geheimnis privat.
2. Im InselBot `/cc_insel setup` öffnen und Adresse, Kartenkennung, Dienstname, Geheimnis und zunächst den Modus `test` eintragen. Alternativ: Web-Setup **cc-insel Ticket-Anbindung**.
3. Ein Ticket erstellen: Der Endpunkt soll `200` mit `status:"test"` liefern, ohne eine Nachricht an das Team zu senden.
4. Modus `aktiv` setzen und gemeinsam ein echtes Ticket erstellen. Dessen Meldung soll beim Kartenteam in Minecraft ankommen. Bei wiederholter `ticketId` soll `schon_bekannt` zurückkommen.

Bot-Implementierung: [Signatur und Versand](../bot/features/cc_insel/bridge.py), [Ticket-Auslöser](../bot/features/tickets/manager.py), [Discord-Setup](../bot/features/cc_insel/cog.py).
