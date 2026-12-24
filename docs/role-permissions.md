# Bot-Berechtigungen

## Einrichtung

1. `sql/guild_role_permissions.sql` einmal im SQL Editor des verwendeten Supabase-Projekts ausführen. Für die Schnellauswahl ist keine weitere Migration erforderlich.
2. Bot und Dashboard mit der aktualisierten Version starten.
3. Als Discord-Administrator oder MBL im Dashboard **Konfiguration → Bot-Berechtigungen** öffnen. Alternativ führt `/web berechtigungen` zum Editor.
4. Server und Rolle auswählen. Für jedes Recht gibt es Standard, Erlauben und Verweigern. Standard verwendet die bisherigen Regeln. Änderungen werden ausschließlich in diesem Web-Editor gespeichert.
5. Kategorien lassen sich gemeinsam erlauben, verweigern oder auf Standard setzen. „Ansicht auswählen“ erlaubt die aktuell gefilterten Rechte. Jede Rolle wird einzeln gespeichert.
6. „Alle Bot-Rechte“ erlaubt auch künftig registrierte Serverrechte. Einzelne Rechte können verweigert werden. Wird ein Recht auf Standard zurückgesetzt, wird die übrige Auswahl als einzelne Rechte gespeichert.

## Verhalten

- Discord-Administratoren, Serverinhaber und MBL behalten Vollzugriff. Nur sie dürfen die Bot-Berechtigungen vergeben. „Alle Bot-Rechte“ erteilt keine Discord-Administratorrechte und keinen Zugriff auf die Rechteverwaltung.
- Serverbezogene Setups und Aktionen können einzeln vergeben werden. Besonders sensibel sind Einstellungen für Rollenvergabe, WebAdmin und Bewerbungen. Globale Bot-Inhaber-Funktionen bleiben dem Bot-Inhaber vorbehalten.
- Web-Rechte unterscheiden zwischen Lesen und Bearbeiten. Bearbeiten schließt Lesen ein. Dashboard-Rechte für Tickets, Bewerbungen und Moderationsnotizen gelten jeweils für den ausgewählten Server.
- Discord-Rechte gelten für den jeweiligen Befehl. Die Freigabe von Link-Anfragen hat ein eigenes Recht.
- Die Verwaltung über Ticket-, Bewerbungs- und Voice-Schaltflächen hat eigene Rechte. Öffentlich nutzbare Befehle bleiben öffentlich.
- Bei delegierter Rollenvergabe dürfen Rollen mit bestehenden Bot-Rechten und Rollen oberhalb der eigenen Position oder mit weitergehenden Discord-Rechten nicht zur automatischen Vergabe ausgewählt werden.
- Ohne ausdrückliche Einstellung gelten die bisherigen Regeln, etwa Ticket-Modulrollen, Bewerbungsrollen, Event-Rollen und Discord-Berechtigungen.
- Erlauben und Verweigern überschreiben diese Regeln für die ausgewählte Rolle. Bei mehreren Rollen hat Verweigern Vorrang. Einstellungen für `@everyone` gelten für alle Mitglieder.
- Öffentliche Befehle ohne Berechtigungsprüfung bleiben öffentlich. Discord-Admins und MBL behalten die bisherigen Administratorrechte.
- Rechte für Setup-Editoren können die Bot-Konfiguration und damit den Zugriff auf Serverfunktionen verändern. Insbesondere Änderungen an Rollen, Kanälen und Schutzregeln sollten nur vertrauenswürdigen Rollen erlaubt werden.
- Gespeicherte Rechte werden im Prozess bis zu 15 Sekunden zwischengespeichert. Änderungen aus dem Editor invalidieren den lokalen Cache. Die Discord-Mitgliedschaft im Dashboard wird regelmäßig aktualisiert.
- Die Tabelle ist nur für den Backend-Service zugänglich. Bei einem Datenbankfehler gelten die bisherigen Standardregeln. Gespeicherte Überschreibungen sind dann vorübergehend nicht verfügbar.
