"""Einrichtungen für die Serverübersicht im Dashboard und auf Discord."""

from dataclasses import dataclass


@dataclass(frozen=True)
class SetupFeature:
    key: str
    icon: str
    name: str
    description: str
    command: str
    cog: str | None
    editor: str | None
    web: bool = True
    channel_label: str | None = None


SETUP_GROUPS = {
    "Mitglieder & Rollen": (
        SetupFeature('welcomer', '👋', 'Willkommens-Nachrichten', 'Willkommen und Abschied gezielt aktivieren.', '/welcomer bearbeiten', 'WelcomerCog', 'welcomer_bearbeiten'),
        SetupFeature('applications', '📋', 'Bewerbungs-System', 'Panel, Rollen, Texte und Cooldown konfigurieren.', '/bewerbung bearbeiten', 'ApplicationsCog', 'bewerbung_bearbeiten'),
        SetupFeature('rollen', '🏷️', 'Rollenvergabe', 'Selbstvergebbare Rollen-Module erstellen.', '/rollen bearbeiten', 'RollenCog', 'rollen_bearbeiten'),
        SetupFeature('level', '⭐', 'Level-System', 'XP-System und Level-Update-Kanal konfigurieren.', '/level bearbeiten', 'LevelsCog', 'level_bearbeiten'),
        SetupFeature('geburtstage', '🎂', 'Geburtstage', 'Kanal für automatische Glückwünsche auswählen.', '/geburtstag setup', 'BirthdaysCog', 'cmd_setup', channel_label='Kanal für Geburtstagsgrüße'),
    ),
    "Support & Moderation": (
        SetupFeature('tickets', '🎫', 'Ticket-System', 'Supportkanal, Ticketarten und zuständiges Team festlegen.', '/ticket bearbeiten', 'TicketsCog', 'ticket_bearbeiten'),
        SetupFeature('moderation', '🛡️', 'Moderation', 'Log-Kanal für Moderationsaktionen festlegen.', '/moderation bearbeiten', 'ModerationCog', 'moderation_bearbeiten'),
        SetupFeature('linkprotection', '🔗', 'Linkschutz', 'Regeln für Links und Ausnahmen festlegen.', '/linkprotection setup', 'LinkProtectionCog', 'linkprotection_setup', web=False),
        SetupFeature('wordfilter', '🔤', 'Wortfilter', 'Wortfilter und Moderationsaktionen festlegen.', '/wordfilter setup', 'WordFilterCog', 'wordfilter_setup', web=False),
        SetupFeature('webdashboard', '🌐', 'Web-Dashboard', 'WebAdmin-Rollen für Tickets und Bewerbungen vergeben.', '/web setup', 'WebCog', 'web_setup'),
    ),
    "Kanäle & Aktivitäten": (
        SetupFeature('voice', '🎙️', 'Voice Channel Creator', 'Automatische Voice-Kanäle konfigurieren.', '/voice bearbeiten', 'VoiceCog', 'voice_bearbeiten'),
        SetupFeature('events', '📅', 'Event-System', 'Ankündigungs-Kanal und berechtigte Rollen festlegen.', '/event bearbeiten', 'EventsCog', 'event_bearbeiten'),
        SetupFeature('spieleabend', '🎮', 'Spieleabende', 'Ping-Rolle, Kanal und Lösch-Rollen verwalten.', '/spieleabend bearbeiten', 'SpielabendCog', 'spieleabend_bearbeiten'),
        SetupFeature('media', '📷', 'Medien-Weiterleitung', 'Medienkanal und einzelne Weiterleitungen steuern.', '/media bearbeiten', 'MediaCog', 'media_bearbeiten'),
        SetupFeature('streamnotifications', '📺', 'Stream-Benachrichtigungen', 'Live-Meldungen und ihren Zielkanal verwalten.', '/streamalerts setup', 'StreamAlertsCog', 'setup_cmd', channel_label='Kanal für Live-Meldungen'),
    ),
    "CC-Anbindung": (
        SetupFeature('cc-insel', '🌉', 'cc-insel Ticket-Anbindung', 'Neue Tickets an den Kartenserver melden.', '/cc_insel setup', 'CCInselSetupCog', 'cc_insel_setup'),
        SetupFeature('cc-announcements', '🔔', 'CC-Ankündigungen', 'Weitergeleitete Server-Nachrichten erkennen und Rollen pingen.', '/cc_ankuendigungen setup', None, None),
    ),
}
