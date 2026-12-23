from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import re
import time
from datetime import datetime, timezone

import aiohttp

from bot.core.supabase_client import get_service_supabase
from bot.utils.logger import get_logger

logger = get_logger("cc_insel")
_MENTION_RE = re.compile(r"<@!?\d+>|<@&\d+>|<#\d+>")
_MC_NAME_RE = re.compile(r"^[A-Za-z0-9_]{1,16}$")


def _read_config(server_id: str) -> dict | None:
    result = (get_service_supabase().table("cc_insel_bridge_config").select("*")
              .eq("server_id", str(server_id)).limit(1).execute())
    return result.data[0] if result.data else None


async def load_config(server_id: str) -> dict | None:
    try:
        return await asyncio.to_thread(_read_config, str(server_id))
    except Exception as exc:
        logger.error("Konfiguration für Server %s konnte nicht geladen werden: %s", server_id, exc)
        return None


def _b64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _signed_ticket(secret: str, card_code: str, service_name: str) -> str:
    now_ms = int(time.time() * 1000)
    body = json.dumps({
        "t": "dienst", "karte": card_code, "name": service_name,
        "iat": now_ms, "exp": now_ms + 300_000,
    }, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    encoded = _b64url(body)
    signature = hmac.new(secret.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256).digest()
    return f"{encoded}.{_b64url(signature)}"


def _clean_text(value: str, guild, max_length: int = 1000) -> str:
    def replace(match: re.Match) -> str:
        token = match.group(0)
        digits = re.search(r"\d+", token)
        if not digits:
            return ""
        raw_id = digits.group(0)
        if token.startswith("<@&"):
            role = guild.get_role(int(raw_id))
            return f"@{role.name}" if role else "@Rolle"
        if token.startswith("<#"):
            channel = guild.get_channel(int(raw_id))
            return f"#{channel.name}" if channel else "#Kanal"
        member = guild.get_member(int(raw_id))
        return f"@{member.display_name}" if member else "@Mitglied"

    cleaned = _MENTION_RE.sub(replace, str(value or "")).strip()
    return cleaned if len(cleaned) <= max_length else cleaned[:max_length - 1].rstrip() + "…"


async def notify_ticket_created(*, guild, channel, creator, module: dict, description: str,
                                created_at: str | None = None) -> None:
    config = await load_config(str(guild.id))
    if not config or not config.get("ticket_enabled"):
        return
    secret = str(config.get("signing_secret") or "")
    endpoint = str(config.get("endpoint_url") or "").strip()
    if not secret or not endpoint.startswith("https://"):
        logger.warning("CC-Insel Ticketmeldung übersprungen: Geheimnis oder HTTPS-Adresse fehlt (Server %s).", guild.id)
        return

    minecraft_name = ""
    try:
        row = (await asyncio.to_thread(
            lambda: get_service_supabase().table("minecraft_names").select("mc_name")
            .eq("server_id", str(guild.id)).eq("user_id", str(creator.id)).limit(1).execute()
        )).data
        if row:
            candidate = str(row[0].get("mc_name") or "")
            if _MC_NAME_RE.fullmatch(candidate):
                minecraft_name = candidate
    except Exception as exc:
        logger.info("Minecraft-Name für Ticket %s nicht verfügbar: %s", channel.id, exc)

    payload = {
        "was": "ticket",
        "ticketId": str(channel.id),
        "art": str(module.get("name") or "Ticket")[:40],
        "discordId": str(creator.id),
        "discordName": str(creator.display_name)[:40],
    }
    if minecraft_name:
        payload["minecraftName"] = minecraft_name
    payload.update({
        "text": _clean_text(description, guild),
        "erstellt": created_at or datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
    })
    if config.get("test_mode"):
        payload["test"] = True

    # Keep within the receiver's strict 8 KiB request limit, even with Unicode.
    serialized = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    while len(serialized) > 8192 and payload.get("text"):
        payload["text"] = payload["text"][:max(0, len(payload["text"]) - 100)]
        if payload["text"] and not payload["text"].endswith("…"):
            payload["text"] = payload["text"].rstrip() + "…"
        serialized = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

    headers = {
        "Authorization": "Bearer " + _signed_ticket(
            secret, str(config.get("card_code") or "s26"), str(config.get("service_name") or "Inselbot")
        ),
        "Content-Type": "application/json",
        "User-Agent": "Inselbot",
    }
    timeout = aiohttp.ClientTimeout(total=8)
    for attempt in range(3):
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(endpoint, data=serialized, headers=headers) as response:
                    if 200 <= response.status < 300:
                        body = await response.json(content_type=None)
                        logger.info("CC-Insel Ticket %s: %s", channel.id, body.get("status", response.status))
                        return
                    if response.status >= 500 and attempt < 2:
                        await asyncio.sleep(2 + attempt * 3)
                        continue
                    logger.warning("CC-Insel Ticket %s abgelehnt (HTTP %s); kein Retry.", channel.id, response.status)
                    return
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            if attempt < 2:
                await asyncio.sleep(2 + attempt * 3)
                continue
            logger.warning("CC-Insel Ticket %s nach Netzwerkfehlern aufgegeben: %s", channel.id, exc)
            return
        except Exception as exc:
            logger.error("Unerwarteter Fehler bei CC-Insel Ticket %s: %s", channel.id, exc)
            return
