"""
tickets/manager.py
==================
Ticket-Lifecycle – Erstellen, Übernehmen, Schließen.
Alle Daten werden in Supabase gespeichert; kein lokales Dateisystem mehr.
"""

from __future__ import annotations

import io
import os
import logging
import asyncio
from datetime import datetime, timezone
from html import escape
from urllib.parse import urlsplit

import discord

from bot.core.supabase_client import get_supabase
from bot.utils.logger import get_logger
from .storage import save_ticket, update_ticket, append_message, load_messages
from bot.utils.transcript_html import transcript_document, transcript_fact

logger = get_logger("tickets.manager")

WEB_BASE_URL = os.getenv("WEB_BASE_URL", "http://localhost:5000")


def ticket_web_url(server_id: str, ticket_id: int) -> str:
    return f"{WEB_BASE_URL}/dashboard/tickets/{ticket_id}?server_id={server_id}"


# ── HTML log builder (in-memory, no file write) ───────────────────────────────

def _build_log_html(ticket: dict, messages: list[dict], closer: discord.Member) -> bytes:
    ticket_id = ticket.get("ticket_id", "?")
    module = str(ticket.get("module") or "Nicht zugeordnet")
    creator = str(ticket.get("creator_name") or "Unbekannt")
    created_at = str(ticket.get("created_at") or "Nicht angegeben")[:19].replace("T", " ")
    closed_at = str(ticket.get("closed_at") or datetime.now(timezone.utc).isoformat())[:19].replace("T", " ")

    facts = "".join((
        transcript_fact("Ticket-ID", f"#{ticket_id}"),
        transcript_fact("Erstellt von", creator),
        transcript_fact("Ticketmodul", module),
        transcript_fact("Erstellt am", created_at),
        transcript_fact("Geschlossen von", closer.display_name),
        transcript_fact("Geschlossen am", closed_at),
    ))
    sections = [f'<section class="facts">{facts}</section>']
    description = str(ticket.get("description") or "").strip()
    if description:
        sections.append(
            '<section class="section"><div class="section-head"><span class="section-icon">📝</span>'
            '<h2>Ursprüngliche Beschreibung</h2></div>'
            f'<p class="description">{escape(description)}</p></section>'
        )

    message_cards = []
    for msg in messages:
        name = str(msg.get("user") or "Unbekannt")
        content = str(msg.get("content") or msg.get("message") or "").strip()
        timestamp = str(msg.get("timestamp") or "")[:19].replace("T", " ") or "Zeit unbekannt"
        initials = escape("".join(part[:1] for part in name.split()[:2]).upper() or "?")
        tags = []
        if msg.get("is_deleted"):
            tags.append('<span class="message-tag deleted">Nachricht gelöscht</span>')
        edits = len(msg.get("edit_history") or [])
        if edits:
            tags.append(f'<span class="message-tag">{edits}× bearbeitet</span>')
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
            f'<div class="message-text">{content_html}</div>{"".join(tags)}{attachments_html}'
            '</div></article>'
        )
    conversation = "".join(message_cards) or '<div class="empty">Für dieses Ticket ist kein Nachrichtenverlauf gespeichert.</div>'
    sections.append(
        f'<section class="section"><div class="section-head"><span class="section-icon">💬</span>'
        f'<h2>Nachrichtenverlauf</h2></div><p class="section-caption">{len(messages)} Nachrichten im Vorgang</p>'
        f'<div class="conversation">{conversation}</div></section>'
    )
    return transcript_document(
        title=f"Ticket #{ticket_id}", subtitle=f"{module} · Gesprächsprotokoll",
        icon="🎫", status="Geschlossen", tone="closed", content="".join(sections),
        document_title=f"Ticket #{ticket_id} – Gesprächsprotokoll",
    )


# ── TicketManager ─────────────────────────────────────────────────────────────

class TicketManager:

    @staticmethod
    async def get_next_ticket_id(server_id: str) -> int:
        supabase = get_supabase()
        result = (
            supabase.table("ticket_servers")
            .select("ticket_counter")
            .eq("server_id", str(server_id))
            .execute()
        )
        if not result.data:
            return 1
        counter = result.data[0].get("ticket_counter", 0) + 1
        supabase.table("ticket_servers").update({"ticket_counter": counter}).eq("server_id", str(server_id)).execute()
        return counter

    @staticmethod
    async def get_open_tickets_for_user(server_id: str, user_id: str, module_name: str) -> int:
        supabase = get_supabase()
        result = (
            supabase.table("tickets")
            .select("ticket_id")
            .eq("server_id", str(server_id))
            .eq("creator_id", str(user_id))
            .eq("module", module_name)
            .eq("status", "open")
            .execute()
        )
        return len(result.data)

    @staticmethod
    async def get_module(module_id: int) -> dict | None:
        supabase = get_supabase()
        result = supabase.table("ticket_modules").select("*").eq("id", module_id).execute()
        if not result.data:
            return None
        module = result.data[0]
        roles  = supabase.table("ticket_module_roles").select("role_id").eq("module_id", module_id).execute()
        module["staff_role_ids"] = [r["role_id"] for r in (roles.data or [])]
        return module

    @staticmethod
    async def get_server_config(server_id: str) -> dict | None:
        supabase = get_supabase()
        result = supabase.table("ticket_servers").select("*").eq("server_id", str(server_id)).execute()
        return result.data[0] if result.data else None

    @staticmethod
    async def get_server_modules(server_id: str) -> list[dict]:
        supabase = get_supabase()
        result   = supabase.table("ticket_modules").select("*").eq("server_id", str(server_id)).execute()
        modules  = result.data or []
        for mod in modules:
            roles = supabase.table("ticket_module_roles").select("role_id").eq("module_id", mod["id"]).execute()
            mod["staff_role_ids"] = [r["role_id"] for r in (roles.data or [])]
        return modules

    @staticmethod
    async def create_ticket(
        guild:       discord.Guild,
        creator:     discord.Member,
        module:      dict,
        description: str,
        category_id: int,
    ) -> tuple[discord.TextChannel, int]:
        supabase  = get_supabase()
        server_id = str(guild.id)
        ticket_id = await TicketManager.get_next_ticket_id(server_id)

        effective_category_id = category_id
        if module.get("category_id"):
            try:
                effective_category_id = int(module["category_id"])
            except (TypeError, ValueError):
                pass

        safe_user   = creator.display_name.lower().replace(" ", "-")[:15]
        safe_module = module["name"].lower().replace(" ", "-")[:10]
        channel_name = f"{ticket_id}-{safe_user}-{safe_module}"

        category   = guild.get_channel(effective_category_id)
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            creator:            discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
            guild.me:           discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True),
        }
        for role_id in module.get("staff_role_ids", []):
            role = guild.get_role(int(role_id))
            if role:
                overwrites[role] = discord.PermissionOverwrite(
                    view_channel=True, send_messages=True, read_message_history=True
                )

        channel = await guild.create_text_channel(
            name=channel_name, category=category, overwrites=overwrites,
            reason=f"Ticket #{ticket_id} erstellt von {creator.display_name}",
        )

        now = datetime.now(timezone.utc).isoformat()
        ticket_data = {
            "ticket_id":    ticket_id,
            "server_id":    server_id,
            "module":       module["name"],
            "creator_id":   str(creator.id),
            "creator_name": creator.display_name,
            "description":  description,
            "created_at":   now,
            "status":       "open",
            "claimed_by":   None,
            "channel_id":   str(channel.id),
            "added_users":  [],
        }
        # save_ticket does an upsert – the INSERT branch will fire here
        save_ticket(server_id, ticket_id, ticket_data)

        # A cc-insel outage must never hold up or undo Discord ticket creation.
        from bot.features.cc_insel.bridge import notify_ticket_created
        asyncio.create_task(notify_ticket_created(
            guild=guild, channel=channel, creator=creator, module=module, description=description,
            created_at=now,
        ))

        server_cfg = await TicketManager.get_server_config(server_id)
        web_url    = ticket_web_url(server_id, ticket_id)

        # ── Log channel ───────────────────────────────────────────────────────
        if server_cfg and server_cfg.get("log_channel_id"):
            log_channel = guild.get_channel(int(server_cfg["log_channel_id"]))
            if log_channel:
                log_embed = discord.Embed(
                    title=f"🎫 Neues Ticket #{ticket_id}",
                    color=discord.Color.blurple(),
                    timestamp=datetime.now(timezone.utc),
                )
                log_embed.add_field(name="👤 Ersteller",    value=creator.mention,     inline=True)
                log_embed.add_field(name="📂 Modul",        value=module["name"],       inline=True)
                log_embed.add_field(name="💬 Kanal",        value=channel.mention,      inline=True)
                log_embed.add_field(name="🌐 Web-Link",     value=f"[Dashboard öffnen]({web_url})", inline=False)
                log_embed.add_field(name="📝 Beschreibung", value=description[:500],    inline=False)
                try:
                    await log_channel.send(embed=log_embed)
                except Exception as e:
                    logger.error(f"[create_ticket] Log-Kanal: {e}")

        # ── Staff ping channel ────────────────────────────────────────────────
        if server_cfg and server_cfg.get("staff_ping_channel_id"):
            ping_channel = guild.get_channel(int(server_cfg["staff_ping_channel_id"]))
            if ping_channel:
                role_mentions = " ".join(
                    f"<@&{rid}>" for rid in module.get("staff_role_ids", [])
                    if guild.get_role(int(rid))
                )
                ping_embed = discord.Embed(
                    title=f"🔔 Neues Ticket: {module['name']} #{ticket_id}",
                    description=description[:800],
                    color=discord.Color.orange(),
                    timestamp=datetime.now(timezone.utc),
                )
                ping_embed.add_field(name="👤 Ersteller",  value=creator.mention,           inline=True)
                ping_embed.add_field(name="💬 Kanal",      value=channel.mention,            inline=True)
                ping_embed.add_field(name="🌐 Dashboard",  value=f"[Ticket öffnen]({web_url})", inline=False)
                ping_embed.set_footer(text=f"Ticket #{ticket_id}")
                try:
                    await ping_channel.send(content=role_mentions or None, embed=ping_embed)
                except Exception as e:
                    logger.error(f"[create_ticket] Staff-Ping: {e}")

        return channel, ticket_id

    @staticmethod
    async def close_ticket(
        guild:   discord.Guild,
        channel: discord.TextChannel,
        ticket:  dict,
        closer:  discord.Member,
    ):
        supabase  = get_supabase()
        server_id = ticket["server_id"]
        ticket_id = ticket["ticket_id"]
        now       = datetime.now(timezone.utc).isoformat()
        web_url   = ticket_web_url(server_id, ticket_id)

        messages = load_messages(server_id, ticket_id)

        update_ticket(server_id, ticket_id, {
            "status":    "closed",
            "closed_at": now,
            "closed_by": str(closer.id),
        })
        ticket.update({"status": "closed", "closed_at": now, "closed_by": str(closer.id)})

        # ── DM an Ticket-Ersteller ────────────────────────────────────────────
        creator_id = ticket.get("creator_id")
        if creator_id:
            try:
                creator = guild.get_member(int(creator_id))
                if creator:
                    html_bytes = _build_log_html(ticket, messages, closer)
                    log_file   = discord.File(fp=io.BytesIO(html_bytes), filename=f"ticket-{ticket_id}-log.html")
                    creator_embed = discord.Embed(
                        title=f"🎫 Dein Ticket #{ticket_id} wurde geschlossen",
                        description=(
                            "Im Anhang findest du das vollständige Gesprächs-Log.\n\n"
                            f"[📊 Im Dashboard ansehen]({web_url})"
                        ),
                        color=discord.Color.blurple(),
                        timestamp=datetime.now(timezone.utc),
                    )
                    creator_embed.add_field(name="📂 Modul",           value=ticket.get("module", "?"),    inline=True)
                    creator_embed.add_field(name="🔒 Geschlossen von", value=closer.display_name,          inline=True)
                    creator_embed.add_field(name="💬 Nachrichten",     value=str(len(messages)),            inline=True)
                    creator_embed.set_footer(text=f"Server: {guild.name}")
                    await creator.send(embed=creator_embed, file=log_file)
            except Exception as e:
                logger.warning(f"[close_ticket] DM fehlgeschlagen: {e}")

        # ── Log channel ───────────────────────────────────────────────────────
        server_cfg = await TicketManager.get_server_config(server_id)
        if server_cfg and server_cfg.get("log_channel_id"):
            log_channel = guild.get_channel(int(server_cfg["log_channel_id"]))
            if log_channel:
                close_embed = discord.Embed(
                    title=f"🔒 Ticket #{ticket_id} geschlossen",
                    color=discord.Color.red(),
                    timestamp=datetime.now(timezone.utc),
                )
                close_embed.add_field(name="🔒 Geschlossen von", value=closer.mention,         inline=True)
                close_embed.add_field(name="📂 Modul",           value=ticket.get("module","?"), inline=True)
                close_embed.add_field(name="💬 Nachrichten",     value=str(len(messages)),       inline=True)
                close_embed.add_field(name="🌐 Web-Link",        value=f"[Dashboard]({web_url})", inline=False)
                try:
                    await log_channel.send(embed=close_embed)
                except Exception as e:
                    logger.error(f"[close_ticket] Log-Kanal: {e}")

        try:
            await channel.delete(reason=f"Ticket #{ticket_id} geschlossen von {closer.display_name}")
        except Exception as e:
            logger.error(f"[close_ticket] Kanal-Löschung: {e}")

        logger.info(f"Ticket #{ticket_id} geschlossen von {closer.display_name}")
