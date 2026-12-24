from __future__ import annotations

import os
import re

from flask import render_template


def _legal_details() -> dict[str, str]:
    # Never fall back to a personal address or an old contact address.
    email = os.getenv("LEGAL_PUBLIC_EMAIL", "").strip()
    if not re.fullmatch(r"[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+", email):
        email = ""
    return {
        "owner_name": os.getenv("LEGAL_OWNER_NAME", "").strip(),
        "address": os.getenv("LEGAL_ADDRESS", "").strip(),
        "email": email,
        "responsible": os.getenv("LEGAL_RESPONSIBLE", "").strip(),
        "hosting": os.getenv("LEGAL_HOSTING_PROVIDER", "").strip()
        or ("Render" if os.getenv("RENDER") else ""),
        "last_updated": os.getenv("LEGAL_LAST_UPDATED", "").strip() or "24.12.2026",
    }


def _section(title: str, *body: str) -> dict:
    return {"title": title, "body": list(body)}


def register_legal_routes(app):
    @app.get("/datenschutz")
    def privacy_policy():
        details = _legal_details()
        sections = [
            _section(
                "1. Verantwortlicher und Kontakt",
                "Verantwortlich für den Betrieb des Insel Bot und dieses Dashboards ist "
                + (details["owner_name"] or "der noch zu benennende Betreiber") + ".",
                *([details["address"]] if details["address"] else []),
                "Für Datenschutzanfragen und andere Anliegen können Sie das Kontaktformular nutzen.",
                *([f"E-Mail: {details['email']}"] if details["email"] else []),
            ),
            _section(
                "2. Website und Anmeldung",
                "Beim Aufruf können IP-Adresse, Zeitpunkt, angeforderte Seite und technische Browserdaten "
                "in Server- oder Hosting-Protokollen verarbeitet werden. Dies dient der Auslieferung, "
                "Fehleranalyse und Sicherheit.",
                "Bei der Anmeldung über Discord und gegebenenfalls Supabase Auth werden je nach "
                "Anmeldeverfahren insbesondere Discord-ID, Benutzername, Anzeigename, Avatar, "
                "Server- und Rolleninformationen sowie Anmelde- und Sitzungsdaten verarbeitet. "
                "Sie werden zur Anmeldung und Prüfung der Zugriffsrechte benötigt.",
            ),
            _section(
                "3. Funktionen des Bots",
                "Je nach aktivierten Serverfunktionen verarbeitet der Bot Discord- und Server-IDs, "
                "Konfigurationen, Moderationsereignisse, Ticket- und Bewerbungsinhalte, "
                "Abstimmungsdaten sowie gegebenenfalls Minecraft-Namen. Serververantwortliche "
                "legen die Nutzung und Zugriffsrechte für ihre Server fest. Bei Anfragen zu "
                "serverbezogenen Inhalten kann auch die jeweilige Serververwaltung zuständig sein.",
                "Insel Wrapped kann für aktivierte Server tägliche Zähler für Nachrichten, "
                "Wörter, Medien, Reaktionen, Befehlsanzahl und Sprachzeit speichern. "
                "Die Zähler enthalten keine Nachrichten- oder Sprachinhalte. Die persönliche "
                "Erfassung lässt sich mit /wrapped tracking deaktivieren und bisherige "
                "persönliche Aggregate werden dabei gelöscht. Bereits gebildete Serversummen bleiben erhalten.",
            ),
            _section(
                "4. Kontaktformular",
                "Wenn Sie das Formular absenden, werden Anliegen, Nachricht und freiwillig "
                "angegebene Rückkontaktinformationen an den Betreiber über Discord als private "
                "Bot-Nachricht übermittelt. Discord verarbeitet die Nachricht für die Zustellung "
                "und Bereitstellung. Ohne Rückkontakt ist eine individuelle Antwort in der Regel nicht möglich.",
                "Bitte geben Sie keine Passwörter, Zugangsdaten oder besonders sensiblen Daten ein. "
                "Zum Schutz vor Missbrauch werden Übermittlungsversuche vorübergehend anhand "
                "technischer Angaben begrenzt.",
            ),
            _section(
                "5. Zwecke und Rechtsgrundlagen",
                "Soweit eine Verarbeitung zur Erfüllung eines Vertrags oder für vorvertragliche "
                "Maßnahmen erforderlich ist, beruht sie auf Art. 6 Abs. 1 lit. b DSGVO. "
                "Für den sicheren Betrieb, die Missbrauchsabwehr und die Bearbeitung allgemeiner "
                "Anfragen ist, soweit einschlägig, Art. 6 Abs. 1 lit. f DSGVO maßgeblich. "
                "Die berechtigten Interessen liegen im sicheren Betrieb und in der Bearbeitung von Anliegen.",
                "Soweit eine Einwilligung erforderlich ist, gilt Art. 6 Abs. 1 lit. a DSGVO. "
                "Gesetzlich vorgeschriebene Verarbeitungen können auf Art. 6 Abs. 1 lit. c DSGVO beruhen.",
            ),
            _section(
                "6. Empfänger und Übermittlungen",
                "Discord wird für Bot-Kommunikation, Anmeldung und private Kontakt-DMs eingesetzt. "
                "Supabase wird für Datenbank und gegebenenfalls Authentifizierung eingesetzt. "
                "Berechtigte Serververantwortliche können im Rahmen der jeweiligen Funktionen Zugriff erhalten.",
                "Hosting-Anbieter: " + (details["hosting"] or "der für die Bereitstellung eingesetzte Hosting-Dienst") + ". "
                "Bei diesen Diensten können Daten auch außerhalb des EWR verarbeitet werden. "
                "Je nach Empfänger und Verarbeitung sind hierfür ein Angemessenheitsbeschluss "
                "oder geeignete Garantien nach Art. 46 DSGVO erforderlich. Informationen zu "
                "den eingesetzten Garantien können über den Kontakt angefragt werden.",
                "Datenschutzhinweise der Anbieter finden Sie unter discord.com/privacy, "
                "supabase.com/privacy und bei Ihrem Hosting-Anbieter.",
            ),
            _section(
                "7. Cookies und lokaler Speicher",
                "Das Dashboard nutzt ein Session-Cookie für Anmeldung und Sitzungsverwaltung. "
                "Der lokale Browserspeicher merkt sich auf Wunsch die Design- und Ansichtspräferenz. "
                "Für unbedingt erforderliche Zugriffe auf das Endgerät gilt § 25 Abs. 2 TDDDG. "
                "Gespeicherte Einstellungen können über die Browser-Einstellungen gelöscht werden.",
            ),
            _section(
                "8. Speicherdauer",
                "Sitzungsdaten werden für die Dauer der Sitzung beziehungsweise bis zum Ablauf "
                "oder Widerruf der gespeicherten Sitzung benötigt. Protokolle dienen der "
                "Fehleranalyse und Sicherheit. Ticket-, Bewerbungs-, Moderations- und "
                "Abstimmungsdaten werden abhängig von Funktion, Serverkonfiguration und "
                "Nachweisbedarf aufbewahrt. Sobald der jeweilige Zweck entfällt und keine "
                "Aufbewahrungspflicht besteht, sind die Daten zu löschen oder zu anonymisieren.",
                "Kontakt-DMs können im Discord-Nachrichtenverlauf verbleiben. "
                "Anfragen werden nur so lange benötigt, wie ihre Bearbeitung oder rechtliche "
                "Pflichten dies erfordern.",
            ),
            _section(
                "9. Ihre Rechte",
                "Sie können nach Maßgabe der DSGVO Auskunft, Berichtigung, Löschung, "
                "Einschränkung und Datenübertragbarkeit verlangen sowie Widerspruch gegen "
                "Verarbeitungen auf Grundlage berechtigter Interessen einlegen. "
                "Eine Einwilligung können Sie mit Wirkung für die Zukunft widerrufen.",
                "Sie können sich bei einer Datenschutzaufsichtsbehörde beschweren, "
                "insbesondere an Ihrem Wohnort oder am Ort des mutmaßlichen Verstoßes. "
                "Für nichtöffentliche Stellen in Bayern ist regelmäßig das Bayerische Landesamt "
                "für Datenschutzaufsicht zuständig (lda.bayern.de).",
            ),
        ]
        return render_template("legal.html", page="datenschutz", details=details, sections=sections)

    @app.get("/impressum")
    def imprint():
        details = _legal_details()
        sections = [
            _section(
                "Anbieter",
                details["owner_name"] or "Betreibername noch nicht hinterlegt.",
                details["address"] or "Ladungsfähige Anschrift noch nicht hinterlegt.",
            ),
            _section(
                "Kontakt",
                *([f"E-Mail: {details['email']}"] if details["email"] else
                  ["Eine öffentliche E-Mail-Adresse ist derzeit nicht hinterlegt."]),
                "Weitere Kontaktaufnahme über das Kontaktformular.",
            ),
        ]
        if details["responsible"]:
            sections.append(_section(
                "Verantwortlich für journalistisch-redaktionelle Inhalte",
                details["responsible"],
                *([details["address"]] if details["address"] else []),
            ))
        return render_template("legal.html", page="impressum", details=details, sections=sections)
