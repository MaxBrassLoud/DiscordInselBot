# Funktionen und Bedienung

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

