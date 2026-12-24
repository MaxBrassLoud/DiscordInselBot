# Whitelist für private Sprachkanäle

Im Kanalpanel können der Besitzer, berechtigte Team-Rollen und Server-Administratoren
über **Whitelist** einzelne Servermitglieder freigeben oder Freigaben entfernen.
Freigegebene Mitglieder können ohne Anfrage beitreten. Die Freigabe bleibt beim
Verlassen und beim Kicken erhalten und endet beim Entfernen von der Liste,
beim Kanalbann oder beim Löschen des Kanals. Ein Wechsel zu öffentlich und
zurück zu privat erhält die Liste.

Für bestehende Installationen muss vor dem Bot-Update
`sql/voice_whitelist.sql` ausgeführt werden. Der Bot benötigt weiterhin
Rollenverwaltungs- und Verschieberechte sowie eine ausreichend hohe Bot-Rolle.
