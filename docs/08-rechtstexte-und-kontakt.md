# Rechtstexte und Kontaktformular

Die öffentlichen Seiten liegen unter `/datenschutz`, `/impressum` und `/kontakt`.
Das Formular sendet ohne Login eine private Discord-Nachricht an die für MBL
konfigurierte ID (`MBL_DISCORD_ID`, ersatzweise `MBL`). Der Bot muss laufen und
MBL muss DMs des Bots empfangen können. Bei gesperrten DMs oder einem
ausgeschalteten Bot meldet das Formular keine erfolgreiche Zustellung.

## Konfiguration

Die folgenden Variablen in der Umgebung des Webdienstes setzen, beispielsweise
in Render unter Environment. Die Werte müssen den tatsächlichen Betreiber und
die tatsächliche Bereitstellung beschreiben.

| Variable | Bedeutung |
| --- | --- |
| `LEGAL_OWNER_NAME` | Vollständiger Name des tatsächlichen Betreibers |
| `LEGAL_ADDRESS` | Ladungsfähige Anschrift, sofern erforderlich |
| `LEGAL_PUBLIC_EMAIL` | Funktionierende öffentliche Kontaktadresse, zum Beispiel ein eigenes Alias mit Weiterleitung |
| `LEGAL_RESPONSIBLE` | Verantwortliche Person für journalistisch-redaktionelle Inhalte, falls einschlägig |
| `LEGAL_HOSTING_PROVIDER` | Tatsächlicher Hosting-Anbieter |
| `LEGAL_LAST_UPDATED` | Stand der Rechtstexte, zum Beispiel `24.12.2026` |

Die alte Variable `LEGAL_EMAIL` und die frühere fest hinterlegte Adresse werden
absichtlich nicht mehr verwendet. Ohne `LEGAL_PUBLIC_EMAIL` erscheint keine
E-Mail-Adresse. Eine Pflicht zur Veröffentlichung einer E-Mail-Adresse, etwa
nach § 5 DDG bei einem einschlägigen geschäftsmäßigen digitalen Dienst, wird
durch das Formular allein nicht erfüllt. Ein separates, regelmäßig geprüftes
Alias kann an ein nicht veröffentlichtes Postfach weiterleiten. Auch beim
Antworten auf Anfragen die Absenderadresse prüfen.

Vor Veröffentlichung Betreiberangaben, tatsächliche Verarbeitung, Anbieter,
Auftragsverarbeitung, Drittlandübermittlungen und Löschfristen prüfen. Die
Rechtstexte ersetzen keine Prüfung des konkreten Betriebs. Die Software legt
keine allgemeine automatische Löschfrist für sämtliche Bot-Daten oder
Discord-DMs fest. Diese muss organisatorisch geregelt werden.

Das Formular begrenzt Versuche im Arbeitsspeicher je sichtbarer Netzwerkadresse
und insgesamt pro Prozess. Hinter einem gemeinsamen Proxy können mehrere Nutzer
dieselbe Grenze teilen. Für mehrere Instanzen oder starken öffentlichen Verkehr
zusätzlich einen gemeinsamen Schutz am vertrauenswürdigen Reverse Proxy einrichten.
Es werden keine Formulardaten in einer eigenen Datenbank gespeichert. Die
Nachricht verbleibt im Discord-Verlauf, bis sie dort gelöscht wird. Hosting-Logs
unterliegen den Einstellungen des Hosting-Anbieters.
