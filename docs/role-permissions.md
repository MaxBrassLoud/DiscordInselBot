# Bot-Berechtigungen

## Einrichtung

1. `sql/guild_role_permissions.sql` einmal im SQL Editor des verwendeten Supabase-Projekts ausführen.
2. Bot und Dashboard mit der aktualisierten Version starten.
3. Als Discord-Administrator oder MBL im Dashboard **Konfiguration → Bot-Berechtigungen** öffnen. Alternativ führt `/web berechtigungen` zum Editor.
4. Server und Rolle auswählen, Rechte markieren und speichern. Jede Rolle wird einzeln gespeichert. Eine leere Auswahl entfernt ihre Einträge.

## Verhalten

- Discord-Administratoren, Serverinhaber und MBL behalten Vollzugriff. Die Rechteverwaltung und die sicherheitsrelevanten Rollen-, Ticket- und Bewerbungs-Setups bleiben ihnen vorbehalten.
- Web-Rechte unterscheiden zwischen Lesen und Bearbeiten. Bearbeiten schließt Lesen ein. Dashboard-Rechte für Tickets, Bewerbungen und Moderationsnotizen gelten jeweils für den ausgewählten Server.
- Discord-Rechte gelten für den jeweiligen Befehl. Die Freigabe von Link-Anfragen hat ein eigenes Recht.
- Die Rechte mehrerer Rollen werden vereinigt. Rechte für `@everyone` gelten für alle Servermitglieder.
- Bestehende Berechtigungen aus Ticket-Modulen, Bewerbungen, Event-Rollen und anderen vorhandenen Prüfungen bleiben wirksam. Das System erteilt zusätzliche Rechte. Öffentliche Befehle bleiben öffentlich.
- Rechte für Setup-Editoren können die Bot-Konfiguration und damit den Zugriff auf Serverfunktionen verändern. Insbesondere Änderungen an Rollen, Kanälen und Schutzregeln sollten nur vertrauenswürdigen Rollen erlaubt werden.
- Gespeicherte Rechte werden im Prozess bis zu 15 Sekunden zwischengespeichert. Änderungen aus dem Editor invalidieren den lokalen Cache. Die Discord-Mitgliedschaft im Dashboard wird regelmäßig aktualisiert.
- Die Tabelle ist nur für den Backend-Service zugänglich. Bei fehlender Migration oder Datenbankfehlern werden keine neuen Rollenrechte gewährt.
