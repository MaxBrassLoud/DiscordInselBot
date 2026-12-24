# Voice-Kanalsteuerung

Im Kanalpanel wechselt **Privat / Öffentlich** den Modus. Unter **Verwalten**
stehen die zum Modus passenden Einstellungen zur Verfügung.

Unter **Verwalten → Host übergeben** kann der bisherige Host oder ein
Server-Administrator die Kontrolle an ein anderes Mitglied im Sprachkanal
übertragen. Die Übergabe wird vor dem Anwenden bestätigt. Ein Mitglied mit
eigenem Voice-Kanal kann keinen zweiten übernehmen.

Die Kontrollnachricht zeigt die Mitglieder des Kanals. Bei Wartenden erscheinen
der Beginn und die relative Zeit als Discord-Zeitstempel. Discord aktualisiert
die relative Anzeige selbstständig.

Private Kanäle verwenden keinen separaten Warteraum mehr. Nicht freigegebene
Mitglieder werden beim Beitritt serverseitig stumm- und taubgeschaltet.
Besitzer und berechtigte Rollen können die Anfrage im Textbereich des
Sprachkanals annehmen oder ablehnen. Bei Freigabe und beim Verlassen stellt
der Bot den vorherigen Server-Voice-Status wieder her. Nach einer Trennung
erfolgt die Wiederherstellung beim nächsten Voice-Beitritt.

Während des Wartens erscheint 🟠 vor dem Namen. Ein aktiver Stream hat mit 🔴
Vorrang. Endet der Stream während des Wartens, erscheint wieder 🟠.

## Betrieb

Die Migration `sql/voice_inline_wait.sql` muss vor dem Bot-Update ausgeführt
werden. Der Bot benötigt Mitglieder stummschalten, taubschalten und verschieben,
Rollen und Kanäle verwalten sowie Nicknamen verwalten. Seine Rolle muss über
den betroffenen Mitgliedern liegen. Nicknamen können bei fehlenden Rechten
unverändert bleiben.

Discord stellt keine kanalbezogene Hörsperre bereit. Der Bot setzt Server-Deafen
nach dem Beitritt. Bei fehlender Verbindung oder fehlenden Rechten kann es
deshalb zu einer kurzen ungeschützten Phase kommen. Schlägt das Einschränken
fehl, versucht der Bot, das Mitglied zu trennen. Bestehende separate
Warteräume werden beim Start zusammengeführt und anschließend gelöscht.
