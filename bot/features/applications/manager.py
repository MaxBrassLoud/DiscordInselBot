"""
applications/manager.py  (EXTENDED VERSION)
============================================
Erweitert um:
  - discord_message_id Tracking für Nachrichten
  - mark_app_message_deleted() – Lösch-Markierung
  - append_app_message_edit()  – Bearbeitungs-History
  - load_app_participants()    – Teilnehmer-Tracking
  - control_message_id für die Control-Nachricht im Ticket
  - acceptance_message im Server-Config
  - close_application_channel() zum Schließen nach Annahme

Neue Supabase-Spalten (einmalig ausführen):
    ALTER TABLE application_messages ADD COLUMN IF NOT EXISTS is_deleted    BOOLEAN     DEFAULT FALSE;
    ALTER TABLE application_messages ADD COLUMN IF NOT EXISTS deleted_at    TIMESTAMPTZ;
    ALTER TABLE application_messages ADD COLUMN IF NOT EXISTS edit_history  JSONB       DEFAULT '[]';
    ALTER TABLE application_messages ADD COLUMN IF NOT EXISTS discord_message_id TEXT;

    CREATE TABLE IF NOT EXISTS application_participants (
        id            BIGSERIAL PRIMARY KEY,
        app_id        INTEGER NOT NULL,
        server_id     TEXT    NOT NULL,
        user_id       TEXT    NOT NULL,
        user_name     TEXT,
        avatar_url    TEXT,
        action        TEXT    DEFAULT 'message',
        first_seen    TIMESTAMPTZ DEFAULT now(),
        last_seen     TIMESTAMPTZ DEFAULT now(),
        message_count INTEGER DEFAULT 0,
        UNIQUE (app_id, server_id, user_id)
    );
    CREATE INDEX IF NOT EXISTS idx_app_participants
        ON application_participants (server_id, app_id);

    ALTER TABLE application_servers ADD COLUMN acceptance_message TEXT;
    ALTER TABLE applications ADD COLUMN control_message_id TEXT;
"""

from __future__ import annotations

import io
import os
from datetime import datetime, timedelta, timezone
from html import escape
from urllib.parse import urlsplit

import discord

from bot.core.supabase_client import get_supabase
from bot.features.media.forwarder import IMAGE_EXTENSIONS
from bot.features.media.storage import store_discord_image
from bot.utils.logger import get_logger
from bot.utils.transcript_html import transcript_document, transcript_fact

logger = get_logger("applications.manager")

WEB_BASE_URL = os.getenv("WEB_BASE_URL", "http://localhost:5000")


# ══════════════════════════════════════════════════════════════════════════════
# Storage helpers
# ══════════════════════════════════════════════════════════════════════════════

def save_application(server_id: str, app_id: int, data: dict):
    supabase = get_supabase()
    row = {
        "app_id":            data.get("app_id", app_id),
        "server_id":         data.get("server_id", server_id),
        "creator_id":        data.get("creator_id"),
        "minecraft_name":    data.get("minecraft_name"),
        "status":            data.get("status", "open"),
        "claimed_by":        data.get("claimed_by"),
        "created_at":        data.get("created_at"),
        "closed_at":         data.get("closed_at"),
        "channel_id":        data.get("channel_id"),
        "rejection_reason":  data.get("rejection_reason"),
        "creator_name":      data.get("creator_name"),
        "closed_by":         data.get("closed_by"),
        "control_message_id": data.get("control_message_id"),   # NEU
    }
    row = {k: v for k, v in row.items() if v is not None or k in ("claimed_by", "closed_at", "rejection_reason", "closed_by", "control_message_id")}

    existing = (
        supabase.table("applications")
        .select("app_id")
        .eq("app_id", app_id)
        .eq("server_id", server_id)
        .execute()
    )
    if existing.data:
        supabase.table("applications").update(row).eq("app_id", app_id).eq("server_id", server_id).execute()
    else:
        supabase.table("applications").insert(row).execute()


def load_application(server_id: str, app_id: int, *, client=None) -> dict | None:
    supabase = client or get_supabase()
    result = (
        supabase.table("applications")
        .select("*")
        .eq("app_id", app_id)
        .eq("server_id", server_id)
        .execute()
    )
    if not result.data:
        return None
    row = result.data[0]
    row.setdefault("creator_name", "Unbekannt")
    return row


def update_application(server_id: str, app_id: int, fields: dict):
    supabase = get_supabase()
    supabase.table("applications").update(fields).eq("app_id", app_id).eq("server_id", server_id).execute()


# ══════════════════════════════════════════════════════════════════════════════
# Message helpers (extended)
# ══════════════════════════════════════════════════════════════════════════════

def load_app_messages(server_id: str, app_id: int, *, client=None) -> list[dict]:
    """Load all messages for an application, ordered by timestamp."""
    supabase = client or get_supabase()
    result = (
        supabase.table("application_messages")
        .select("*")
        .eq("app_id", app_id)
        .eq("server_id", server_id)
        .order("timestamp", desc=False)
        .execute()
    )
    rows = result.data or []
    out = []
    for r in rows:
        out.append({
            "id":                 r.get("id"),
            "discord_message_id": r.get("discord_message_id"),
            "timestamp":          r.get("timestamp", ""),
            "user":               r.get("user_name", "?"),
            "user_id":            r.get("user_id", ""),
            "content":            r.get("content", ""),
            "attachments":        r.get("attachments") or [],
            "is_deleted":         bool(r.get("is_deleted", False)),
            "deleted_at":         r.get("deleted_at"),
            "edit_history":       r.get("edit_history") or [],
            # legacy keys
            "message": r.get("content", ""),
            "author": {
                "username":    r.get("user_name", "?"),
                "id":          r.get("user_id", ""),
                "global_name": r.get("user_name", "?"),
                "bot":         False,
            },
        })
    return out


def append_app_message(server_id: str, app_id: int, **kwargs):
    """Append a single message to application_messages."""
    supabase = get_supabase()
    supabase.table("application_messages").insert({
        "app_id":             app_id,
        "server_id":          server_id,
        "user_name":          kwargs.get("user", "?"),
        "user_id":            kwargs.get("user_id", ""),
        "content":            kwargs.get("content", ""),
        "attachments":        kwargs.get("attachments") or [],
        "timestamp":          kwargs.get("timestamp") or datetime.now(timezone.utc).isoformat(),
        "discord_message_id": kwargs.get("discord_message_id"),
        "is_deleted":         False,
        "edit_history":       [],
    }).execute()

    # Teilnehmer tracken
    uid = kwargs.get("user_id", "")
    uname = kwargs.get("user", "?")
    if uid:
        _upsert_app_participant(server_id, app_id, uid, uname, action="message")


def mark_app_message_deleted(server_id: str, app_id: int, discord_message_id: str):
    """Markiert eine Bewerbungs-Nachricht als gelöscht."""
    supabase = get_supabase()
    supabase.table("application_messages").update({
        "is_deleted": True,
        "deleted_at": datetime.now(timezone.utc).isoformat(),
    }).eq("server_id", server_id)\
      .eq("app_id", app_id)\
      .eq("discord_message_id", discord_message_id)\
      .execute()


def append_app_message_edit(
    server_id: str,
    app_id: int,
    discord_message_id: str,
    old_content: str,
    new_content: str,
):
    """Fügt einen Edit-Eintrag zur edit_history hinzu und aktualisiert content."""
    supabase = get_supabase()
    result = supabase.table("application_messages")\
        .select("id, edit_history, content")\
        .eq("server_id", server_id)\
        .eq("app_id", app_id)\
        .eq("discord_message_id", discord_message_id)\
        .execute()
    if not result.data:
        return
    row = result.data[0]
    history = row.get("edit_history") or []
    history.append({
        "content":   old_content,
        "edited_at": datetime.now(timezone.utc).isoformat(),
    })
    supabase.table("application_messages").update({
        "content":      new_content,
        "edit_history": history,
    }).eq("id", row["id"]).execute()


# ══════════════════════════════════════════════════════════════════════════════
# Participants
# ══════════════════════════════════════════════════════════════════════════════

def _upsert_app_participant(
    server_id: str,
    app_id: int,
    user_id: str,
    user_name: str,
    action: str = "message",
    avatar_url: str | None = None,
):
    supabase = get_supabase()
    now = datetime.now(timezone.utc).isoformat()
    try:
        existing = supabase.table("application_participants")\
            .select("id, message_count")\
            .eq("app_id", app_id)\
            .eq("server_id", server_id)\
            .eq("user_id", user_id)\
            .execute()
        if existing.data:
            row = existing.data[0]
            upd: dict = {"last_seen": now}
            if action == "message":
                upd["message_count"] = (row.get("message_count") or 0) + 1
            if avatar_url:
                upd["avatar_url"] = avatar_url
            if user_name:
                upd["user_name"] = user_name
            supabase.table("application_participants").update(upd).eq("id", row["id"]).execute()
        else:
            supabase.table("application_participants").insert({
                "app_id":        app_id,
                "server_id":     server_id,
                "user_id":       user_id,
                "user_name":     user_name,
                "avatar_url":    avatar_url,
                "action":        action,
                "first_seen":    now,
                "last_seen":     now,
                "message_count": 1 if action == "message" else 0,
            }).execute()
    except Exception as e:
        logger.warning(f"[_upsert_app_participant] {e}")


def load_app_participants(server_id: str, app_id: int, *, client=None) -> list[dict]:
    supabase = client or get_supabase()
    try:
        result = supabase.table("application_participants")\
            .select("*")\
            .eq("app_id", app_id)\
            .eq("server_id", server_id)\
            .order("message_count", desc=True)\
            .execute()
        return result.data or []
    except Exception as e:
        logger.warning(f"[load_app_participants] {e}")
        return []


def add_app_participant_event(
    server_id: str,
    app_id: int,
    user_id: str,
    user_name: str,
    action: str,
    avatar_url: str | None = None,
):
    _upsert_app_participant(server_id, app_id, user_id, user_name, action, avatar_url)


def app_web_url(server_id: str, app_id: int) -> str:
    return f"{WEB_BASE_URL}/dashboard/applications/{app_id}?server_id={server_id}"


# ══════════════════════════════════════════════════════════════════════════════
# Rejection cooldown
# ══════════════════════════════════════════════════════════════════════════════

async def check_rejection_cooldown(
    server_id: str,
    user_id: str,
    cooldown_hours: int,
) -> tuple[bool, timedelta]:
    if cooldown_hours <= 0:
        return False, timedelta(0)

    supabase = get_supabase()
    result = (
        supabase.table("applications")
        .select("closed_at")
        .eq("server_id", server_id)
        .eq("creator_id", user_id)
        .eq("status", "rejected")
        .order("closed_at", desc=True)
        .limit(1)
        .execute()
    )
    if not result.data:
        return False, timedelta(0)

    closed_at_str = result.data[0].get("closed_at")
    if not closed_at_str:
        return False, timedelta(0)

    try:
        closed_at = datetime.fromisoformat(closed_at_str.replace("Z", "+00:00"))
        if closed_at.tzinfo is None:
            closed_at = closed_at.replace(tzinfo=timezone.utc)
    except Exception:
        return False, timedelta(0)

    now          = datetime.now(timezone.utc)
    cooldown_end = closed_at + timedelta(hours=cooldown_hours)
    if now < cooldown_end:
        return True, cooldown_end - now
    return False, timedelta(0)


# ══════════════════════════════════════════════════════════════════════════════
# HTML log builder
# ══════════════════════════════════════════════════════════════════════════════

def build_app_log_html(app: dict, messages: list[dict], actor_name: str) -> bytes:
    app_id = app.get("app_id", "?")
    mc_name = str(app.get("minecraft_name") or "Nicht angegeben")
    creator = str(app.get("creator_name") or "Unbekannt")
    raw_status = str(app.get("status") or "open")
    status_label, tone = {
        "open": ("In Bearbeitung", ""),
        "accepted": ("Angenommen", "accepted"),
        "rejected": ("Abgelehnt", "rejected"),
        "closed": ("Geschlossen", "closed"),
    }.get(raw_status, (raw_status.capitalize(), ""))
    created_at = str(app.get("created_at") or "Nicht angegeben")[:19].replace("T", " ")

    fact_items = [
        transcript_fact("Bewerbung", f"#{app_id}"),
        transcript_fact("Minecraft-Name", mc_name),
        transcript_fact("Discord", creator),
        transcript_fact("Eingereicht am", created_at),
        transcript_fact("Bearbeitet von", actor_name),
    ]
    if app.get("closed_at"):
        fact_items.append(transcript_fact(
            "Entschieden am", str(app["closed_at"])[:19].replace("T", " "),
        ))
    facts = "".join(fact_items)
    sections = [f'<section class="facts">{facts}</section>']
    reason = str(app.get("rejection_reason") or "").strip()
    if reason:
        sections.append(
            '<section class="section"><div class="section-head"><span class="section-icon">⚑</span>'
            '<h2>Ablehnungsgrund</h2></div>'
            f'<div class="notice rejected">{escape(reason)}</div></section>'
        )

    message_cards = []
    for msg in messages:
        if msg.get("is_deleted"):
            continue  # Gelöschte Nachrichten bleiben wie bisher aus dem Bewerbungslog ausgeschlossen.
        name = str(msg.get("user") or "Unbekannt")
        content = str(msg.get("content") or msg.get("message") or "").strip()
        timestamp = str(msg.get("timestamp") or "")[:19].replace("T", " ") or "Zeit unbekannt"
        initials = escape("".join(part[:1] for part in name.split()[:2]).upper() or "?")
        attachments = []
        for raw_url in msg.get("attachments") or []:
            url = str(raw_url)
            parsed = urlsplit(url)
            if parsed.scheme not in {"http", "https"}:
                continue
            filename = parsed.path.rsplit("/", 1)[-1] or "Anhang öffnen"
            safe_url = escape(url, quote=True)
            if filename.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tiff")):
                attachments.append(
                    f'<a class="attachment attachment-image" href="{safe_url}" target="_blank" rel="noopener noreferrer">'
                    f'<img src="{safe_url}" alt="{escape(filename, quote=True)}" loading="lazy"></a>'
                )
            else:
                attachments.append(
                    f'<a class="attachment" href="{safe_url}" target="_blank" rel="noopener noreferrer">'
                    f'📎 {escape(filename)}</a>'
                )
        content_html = escape(content) if content else '<span class="time">Keine Textnachricht</span>'
        attachments_html = f'<div class="attachments">{"".join(attachments)}</div>' if attachments else ""
        message_cards.append(
            f'<article class="message"><div class="avatar">{initials}</div><div class="message-main">'
            f'<div class="message-meta"><strong class="author">{escape(name)}</strong><time class="time">{escape(timestamp)}</time></div>'
            f'<div class="message-text">{content_html}</div>{attachments_html}</div></article>'
        )
    conversation = "".join(message_cards) or '<div class="empty">Für diese Bewerbung ist kein Nachrichtenverlauf gespeichert.</div>'
    sections.append(
        f'<section class="section"><div class="section-head"><span class="section-icon">💬</span>'
        f'<h2>Gesprächsverlauf</h2></div><p class="section-caption">{len(message_cards)} Nachrichten im Verlauf</p>'
        f'<div class="conversation">{conversation}</div></section>'
    )
    return transcript_document(
        title=f"Bewerbung #{app_id}", subtitle=f"{mc_name} · Bewerbungsprotokoll",
        icon="⛏️", status=status_label, tone=tone, content="".join(sections),
        document_title=f"Bewerbung #{app_id} – Gesprächsprotokoll",
    )


async def save_application_transcript(channel, app: dict, actor_name: str) -> bytes:
    """Save the complete live channel before it can be deleted."""
    messages = []
    async for message in channel.history(limit=None, oldest_first=True):
        parts = [message.content or ""]
        persistent_attachments = []
        for attachment in message.attachments:
            is_image = (
                (attachment.content_type and attachment.content_type.startswith("image/"))
                or any(attachment.filename.lower().endswith(ext) for ext in IMAGE_EXTENSIONS)
            )
            if is_image:
                try:
                    persistent_attachments.append(await store_discord_image(
                        attachment,
                        guild_id=message.guild.id,
                        channel_id=message.channel.id,
                        message_id=message.id,
                    ))
                    continue
                except Exception as storage_error:
                    logger.warning(
                        f"[application transcript] Bild {attachment.filename} konnte nicht dauerhaft gespeichert werden: "
                        f"{storage_error}"
                    )
            persistent_attachments.append(attachment.url)
        for embed in message.embeds:
            parts.extend(str(value) for value in (embed.title, embed.description) if value)
            parts.extend(f"{field.name}: {field.value}" for field in embed.fields)
        messages.append({
            "user": message.author.display_name,
            "timestamp": message.created_at.isoformat(),
            "content": "\n".join(part for part in parts if part),
            "attachments": persistent_attachments,
        })
    html = build_app_log_html(app, messages, actor_name)
    get_supabase().table("application_transcripts").upsert({
        "server_id": str(app["server_id"]),
        "app_id": app["app_id"],
        "channel_id": str(channel.id),
        "html": html.decode("utf-8"),
        "saved_at": datetime.now(timezone.utc).isoformat(),
    }, on_conflict="server_id,app_id").execute()
    return html


# ══════════════════════════════════════════════════════════════════════════════
# ApplicationManager
# ══════════════════════════════════════════════════════════════════════════════

class ApplicationManager:

    @staticmethod
    async def get_server_config(server_id: str) -> dict | None:
        supabase = get_supabase()
        r = supabase.table("application_servers").select("*").eq("server_id", str(server_id)).execute()
        return r.data[0] if r.data else None

    @staticmethod
    async def get_next_app_id(server_id: str) -> int:
        supabase = get_supabase()
        r = (
            supabase.table("applications")
            .select("app_id")
            .eq("server_id", str(server_id))
            .order("app_id", desc=True)
            .limit(1)
            .execute()
        )
        next_id = (r.data[0]["app_id"] + 1) if r.data else 1
        supabase.table("application_servers").update({"app_counter": next_id}).eq("server_id", str(server_id)).execute()
        return next_id

    @staticmethod
    async def create_application(
        guild:          discord.Guild,
        applicant:      discord.Member,
        minecraft_name: str,
        cfg:            dict,
        bot:            discord.Client,
    ) -> tuple[discord.TextChannel, int]:
        supabase  = get_supabase()
        server_id = str(guild.id)
        app_id    = await ApplicationManager.get_next_app_id(server_id)

        try:
            await applicant.edit(nick=minecraft_name, reason="Bewerbung eingereicht")
        except Exception as e:
            logger.warning(f"[create_application] Nickname-Fehler: {type(e).__name__}: {e}")

        safe_mc      = minecraft_name.lower().replace(" ", "-")[:20]
        channel_name = f"{app_id}-{safe_mc}-bewerbung"

        category_id = cfg.get("category_id")
        category    = guild.get_channel(int(category_id)) if category_id else None

        staff_role_ids = [r.strip() for r in (cfg.get("staff_role_ids") or "").split(",") if r.strip()]
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            applicant:          discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
            guild.me:           discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True),
        }
        for rid in staff_role_ids:
            role = guild.get_role(int(rid))
            if role:
                overwrites[role] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)

        try:
            channel = await guild.create_text_channel(
                name=channel_name, category=category, overwrites=overwrites,
                reason=f"Bewerbung #{app_id} von {applicant.display_name}",
            )
        except Exception as e:
            logger.error(f"[create_application] Channel-Erstellung fehlgeschlagen: {type(e).__name__}: {e}")
            raise

        now = datetime.now(timezone.utc).isoformat()
        app_data = {
            "app_id":          app_id,
            "server_id":       server_id,
            "creator_id":      str(applicant.id),
            "creator_name":    applicant.display_name,
            "minecraft_name":  minecraft_name,
            "created_at":      now,
            "status":          "open",
            "claimed_by":      None,
            "channel_id":      str(channel.id),
            "rejection_reason": None,
        }
        save_application(server_id, app_id, app_data)

        # Ersteller als ersten Teilnehmer eintragen
        _upsert_app_participant(
            server_id, app_id,
            str(applicant.id), applicant.display_name,
            action="created",
            avatar_url=str(applicant.display_avatar.url) if applicant.display_avatar else None,
        )

        # Control-Nachricht (Buttons) senden und ID speichern
        from .views import ApplicationChannelView   # <-- Lazy import
        view = ApplicationChannelView(
            app_id=app_id,
            server_id=server_id,
            applicant_id=str(applicant.id),
            cfg=cfg,
            bot=bot,
            status="open",
        )
        # Temporäres Embed für die Control-Nachricht
        control_embed = discord.Embed(title="Bewerbung", description="Verwaltung der Bewerbung", color=discord.Color.blurple())
        control_msg = await channel.send(embed=control_embed, view=view)
        # Control-Message-ID speichern
        update_application(server_id, app_id, {"control_message_id": str(control_msg.id)})

        return channel, app_id

    @staticmethod
    async def accept_application(
        guild:    discord.Guild,
        channel:  discord.TextChannel,
        app:      dict,
        acceptor: discord.Member,
        cfg:      dict,
        bot:      discord.Client,
    ):
        supabase  = get_supabase()
        server_id = app["server_id"]
        app_id    = app["app_id"]
        now       = datetime.now(timezone.utc).isoformat()
        web_url   = app_web_url(server_id, app_id)

        member_role_id = cfg.get("member_role_id")
        newbie_role_id = cfg.get("newbie_role_id")
        applicant      = guild.get_member(int(app["creator_id"]))
        if applicant is None:
            raise RuntimeError("Bewerber ist auf dem Server nicht verfügbar.")

        if applicant:
            if member_role_id:
                role = guild.get_role(int(member_role_id))
                if role:
                    try:
                        if role not in applicant.roles:
                            await applicant.add_roles(role, reason="Bewerbung angenommen")
                    except Exception as e:
                        raise RuntimeError("Mitgliedsrolle konnte nicht vergeben werden.") from e
                else:
                    raise RuntimeError("Mitgliedsrolle wurde nicht gefunden.")
            if newbie_role_id:
                role = guild.get_role(int(newbie_role_id))
                if role:
                    try:
                        if role in applicant.roles:
                            await applicant.remove_roles(role, reason="Bewerbung angenommen")
                    except Exception as e:
                        raise RuntimeError("Neulingsrolle konnte nicht entfernt werden.") from e
                else:
                    raise RuntimeError("Neulingsrolle wurde nicht gefunden.")

        update_application(server_id, app_id, {"status": "accepted", "closed_at": now, "closed_by": str(acceptor.id)})

        # Acceptor als Teilnehmer tracken
        if str(acceptor.id).isdigit():
            _upsert_app_participant(
                server_id, app_id,
                str(acceptor.id), acceptor.display_name,
                action="closed",
                avatar_url=str(acceptor.display_avatar.url) if acceptor.display_avatar else None,
            )

        # Acceptance-Nachricht im Ticket senden
        acceptance_text = cfg.get("acceptance_message") or "Willkommen im Clan, {player}! 🎉"
        if acceptance_text and applicant:
            text = acceptance_text.replace("{player}", applicant.mention).replace("{mc}", app.get("minecraft_name", ""))
            embed = discord.Embed(
                title="✅ Bewerbung angenommen",
                description=text,
                color=discord.Color.green(),
            )
            await channel.send(embed=embed)

        # Control-Message auf "accepted"-Status umstellen
        control_msg_id = app.get("control_message_id")
        if control_msg_id:
            try:
                control_msg = await channel.fetch_message(int(control_msg_id))
                from .views import ApplicationChannelView   # <-- Lazy import
                new_view = ApplicationChannelView(
                    app_id=app_id,
                    server_id=server_id,
                    applicant_id=app["creator_id"],
                    cfg=cfg,
                    bot=bot,
                    status="accepted",
                )
                await control_msg.edit(view=new_view)
            except Exception as e:
                logger.warning(f"[accept] Konnte Control-Nachricht nicht editieren: {e}")

        # DM mit Log (optional)
        if applicant:
            try:
                messages   = load_app_messages(server_id, app_id)
                html_bytes = build_app_log_html({
                    **app, "status": "accepted", "closed_at": now,
                    "closed_by": str(acceptor.id),
                }, messages, acceptor.display_name)
                log_file   = discord.File(io.BytesIO(html_bytes), filename=f"bewerbung-{app_id}-log.html")
                embed = discord.Embed(
                    title="🎉 Deine Bewerbung wurde angenommen!",
                    description=(
                        f"Willkommen im Clan, **{app['minecraft_name']}**! 🎮\n\n"
                        f"Im Anhang findest du das Log eurer Unterhaltung.\n"
                        f"[📊 Im Dashboard ansehen]({web_url})"
                    ),
                    color=discord.Color.green(),
                    timestamp=datetime.now(timezone.utc),
                )
                embed.set_footer(text=f"Server: {guild.name} · Angenommen von {acceptor.display_name}")
                await applicant.send(embed=embed, file=log_file)
            except Exception as e:
                logger.warning(f"[accept] DM fehlgeschlagen: {e}")

        # KEIN channel.delete() mehr

    @staticmethod
    async def reject_application(
        guild:    discord.Guild,
        channel:  discord.TextChannel,
        app:      dict,
        rejector: discord.Member,
        reason:   str,
        cfg:      dict,
    ):
        supabase  = get_supabase()
        server_id = app["server_id"]
        app_id    = app["app_id"]
        now       = datetime.now(timezone.utc).isoformat()
        web_url   = app_web_url(server_id, app_id)

        html_bytes = await save_application_transcript(
            channel, {
                **app, "status": "rejected", "rejection_reason": reason,
                "closed_at": now, "closed_by": str(rejector.id),
            }, rejector.display_name
        )
        update_application(server_id, app_id, {
            "status":           "rejected",
            "closed_at":        now,
            "closed_by":        str(rejector.id),
            "rejection_reason": reason,
        })

        if str(rejector.id).isdigit():
            _upsert_app_participant(
                server_id, app_id,
                str(rejector.id), rejector.display_name,
                action="closed",
                avatar_url=str(rejector.display_avatar.url) if rejector.display_avatar else None,
            )

        applicant      = guild.get_member(int(app["creator_id"]))
        cooldown_hours = int(cfg.get("rejection_cooldown_hours") or 0)
        cooldown_text  = ""
        if cooldown_hours > 0:
            cooldown_end = datetime.now(timezone.utc) + timedelta(hours=cooldown_hours)
            cooldown_text = (
                f"\n\n⏳ **Wartezeit:** Du kannst dich frühestens am "
                f"<t:{int(cooldown_end.timestamp())}:F> wieder bewerben "
                f"(<t:{int(cooldown_end.timestamp())}:R>)."
            )

        if applicant:
            try:
                log_file    = discord.File(io.BytesIO(html_bytes), filename=f"bewerbung-{app_id}-log.html")
                embed = discord.Embed(
                    title="❌ Deine Bewerbung wurde abgelehnt",
                    description=(
                        f"Leider wurde deine Bewerbung abgelehnt.\n\n"
                        f"**Begründung:** {reason}"
                        f"{cooldown_text}\n\n"
                        f"Im Anhang findest du das Log eurer Unterhaltung.\n"
                        f"[📊 Im Dashboard ansehen]({web_url})"
                    ),
                    color=discord.Color.red(),
                    timestamp=datetime.now(timezone.utc),
                )
                embed.set_footer(text=f"Server: {guild.name} · Abgelehnt von {rejector.display_name}")
                await applicant.send(embed=embed, file=log_file)
            except Exception as e:
                logger.warning(f"[reject] DM fehlgeschlagen: {e}")

        log_channel_id = cfg.get("log_channel_id")
        if log_channel_id:
            log_channel = guild.get_channel(int(log_channel_id))
            if log_channel:
                try:
                    embed = discord.Embed(title=f"Bewerbung #{app_id} abgelehnt", color=discord.Color.red())
                    embed.add_field(name="Bewerber", value=f"<@{app['creator_id']}>")
                    embed.add_field(name="Bearbeiter", value=rejector.display_name)
                    embed.add_field(name="Begründung", value=reason[:1024], inline=False)
                    await log_channel.send(embed=embed, file=discord.File(
                        io.BytesIO(html_bytes), filename=f"bewerbung-{app_id}-log.html"
                    ), allowed_mentions=discord.AllowedMentions.none())
                except Exception as e:
                    logger.warning(f"[reject] Log-Kanal: {e}")
        update_application(server_id, app_id, {"channel_closed_at": now, "channel_closed_by": str(rejector.id)})
        try:
            await channel.delete(reason=f"Bewerbung #{app_id} abgelehnt von {rejector.display_name}")
        except Exception:
            update_application(server_id, app_id, {"channel_closed_at": None, "channel_closed_by": None})
            raise

    @staticmethod
    async def close_application_channel(
        guild:    discord.Guild,
        channel:  discord.TextChannel,
        app:      dict,
        closer:   discord.Member,
    ):
        """Sichert das Transkript vor dem Löschen des Bewerbungskanals."""
        now = datetime.now(timezone.utc).isoformat()
        transcript_app = {
            **app,
            "status": "closed" if app.get("status") == "open" else app.get("status"),
            "closed_at": app.get("closed_at") or now,
            "closed_by": str(closer.id),
        }
        await save_application_transcript(channel, transcript_app, closer.display_name)
        fields = {"channel_closed_at": now, "channel_closed_by": str(closer.id)}
        if not app.get("close_notice_attempted_at"):
            fields["close_notice_attempted_at"] = now
        if app.get("status") == "open":
            fields.update(status="closed", closed_at=now, closed_by=str(closer.id))
        update_application(app["server_id"], app["app_id"], fields)
        if not app.get("close_notice_attempted_at"):
            try:
                await channel.send(f"🔒 Ticket wird von {closer.mention} geschlossen.",
                                   allowed_mentions=discord.AllowedMentions.none())
            except Exception as exc:
                logger.warning("[close] Abschlussnachricht fehlgeschlagen: %s", type(exc).__name__)
        try:
            await channel.delete(reason=f"Bewerbung #{app['app_id']} geschlossen von {closer.display_name}")
        except Exception:
            update_application(app["server_id"], app["app_id"], {
                "channel_closed_at": None, "channel_closed_by": None, "status": app.get("status"),
                "closed_at": app.get("closed_at"), "closed_by": app.get("closed_by"),
            })
            raise
