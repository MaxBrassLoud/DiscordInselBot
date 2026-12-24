"""Collect aggregate Discord activity for the annual Insel Wrapped.

The collector deliberately never writes message text, attachment names, emoji
names, voice contents, presence, or message IDs. It batches per-user and
server daily totals without storing command names, channels, or hourly activity.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
import time
from typing import DefaultDict, Iterable

import discord
import httpx
from discord import app_commands
from discord.ext import commands, tasks

from bot.core.guild_time import get_timezone
from bot.core.supabase_client import get_service_supabase
from bot.utils.logger import get_logger
from bot.utils.permissions import has_admin_rights, has_command_rights
from .presentation import WrappedPages, wrapped_page
from .service import (
    YearSummary,
    build_year_summary,
    message_metadata,
    split_interval_by_local_day,
)


logger = get_logger("wrapped")

FLUSH_INTERVAL_SECONDS = 300
FLUSH_EVENT_THRESHOLD = 75
CACHE_TTL_SECONDS = 300
DEFAULT_RETENTION_YEARS = 2

DAILY_METRICS = (
    "messages", "message_characters", "message_words", "attachments", "embeds",
    "stickers", "links", "reactions_given", "reactions_received", "commands_used",
    "voice_seconds", "stream_seconds", "video_seconds",
)
GUILD_METRICS = (
    "messages", "message_characters", "message_words", "attachments", "embeds",
    "stickers", "links", "reactions_given", "commands_used", "voice_seconds",
    "stream_seconds", "video_seconds", "members_joined", "members_left",
)


@dataclass(frozen=True)
class GuildTrackingConfig:
    enabled: bool
    timezone_name: str
    retention_years: int


@dataclass(frozen=True)
class CacheValue:
    value: object
    expires_at: float


@dataclass
class VoiceSession:
    checkpoint: datetime
    streaming: bool
    video: bool


def _format_number(value: int) -> str:
    return f"{value:,}".replace(",", ".")


def _format_duration(seconds: int) -> str:
    hours, remainder = divmod(max(0, seconds), 3600)
    minutes = remainder // 60
    if hours:
        return f"{hours} Std. {minutes} Min."
    return f"{minutes} Min."


def _current_year_limit(year: int) -> tuple[str, str]:
    return f"{year}-01-01", f"{year + 1}-01-01"


class WrappedCog(commands.Cog):
    """Metadata-only event collector plus user-controlled recap preview."""

    wrapped = app_commands.Group(
        name="wrapped",
        description="Insel Wrapped: deine Jahresrückblicke und Privatsphäre",
    )

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._guild_cache: dict[str, CacheValue] = {}
        self._preference_cache: dict[tuple[str, str], CacheValue] = {}
        self._user_daily: DefaultDict[tuple[str, str, str], dict[str, int]] = defaultdict(dict)
        self._guild_daily: DefaultDict[tuple[str, str], dict[str, int]] = defaultdict(dict)
        self._voice_sessions: dict[tuple[str, str], VoiceSession] = {}
        self._privacy_deletions: set[tuple[str, str]] = set()
        self._flush_lock = asyncio.Lock()
        self._event_count = 0
        self._initial_voice_sync_done = False
        self.flush_task.start()
        self.retention_task.start()

    def cog_unload(self):
        self.flush_task.cancel()
        self.retention_task.cancel()
        # Cog unloading normally happens during graceful shutdown. Do one
        # best-effort synchronous write instead of silently discarding data.
        payload = self._drain_pending()
        if payload:
            try:
                self._write_payload(payload)
            except Exception as error:
                logger.error("[wrapped] Finaler Flush fehlgeschlagen: %s", error)

    # ------------------------------------------------------------------
    # Cached configuration and privacy preference
    # ------------------------------------------------------------------
    def _load_guild_config(self, server_id: str) -> GuildTrackingConfig:
        sb = get_service_supabase()
        wrapped_result = (
            sb.table("wrapped_guild_settings")
            .select("enabled, retention_years")
            .eq("server_id", server_id)
            .execute()
        )
        wrapped_row = wrapped_result.data[0] if wrapped_result.data else {}
        settings_result = (
            sb.table("settings")
            .select("timezone")
            .eq("guild_id", server_id)
            .execute()
        )
        settings_row = settings_result.data[0] if settings_result.data else {}
        return GuildTrackingConfig(
            enabled=wrapped_row.get("enabled", True) is not False,
            timezone_name=str(settings_row.get("timezone") or "Europe/Berlin"),
            retention_years=int(wrapped_row.get("retention_years") or DEFAULT_RETENTION_YEARS),
        )

    async def _guild_config(self, server_id: str) -> GuildTrackingConfig:
        cached = self._guild_cache.get(server_id)
        if cached and cached.expires_at > time.monotonic():
            return cached.value  # type: ignore[return-value]
        try:
            config = await asyncio.to_thread(self._load_guild_config, server_id)
        except Exception as error:
            # Do not collect if the privacy/configuration state cannot be read.
            logger.error("[wrapped] Konfiguration für %s nicht lesbar: %s", server_id, error)
            config = GuildTrackingConfig(False, "Europe/Berlin", DEFAULT_RETENTION_YEARS)
        self._guild_cache[server_id] = CacheValue(config, time.monotonic() + CACHE_TTL_SECONDS)
        return config

    def _load_user_preference(self, server_id: str, user_id: str) -> bool:
        result = (
            get_service_supabase().table("wrapped_user_preferences")
            .select("tracking_enabled")
            .eq("server_id", server_id)
            .eq("user_id", user_id)
            .execute()
        )
        return result.data[0].get("tracking_enabled", True) if result.data else True

    async def _user_tracking_enabled(self, server_id: str, user_id: str) -> bool:
        key = (server_id, user_id)
        cached = self._preference_cache.get(key)
        if cached and cached.expires_at > time.monotonic():
            return bool(cached.value)
        try:
            enabled = await asyncio.to_thread(self._load_user_preference, server_id, user_id)
        except Exception as error:
            logger.error("[wrapped] Privatsphäre-Einstellung nicht lesbar: %s", error)
            enabled = False
        self._preference_cache[key] = CacheValue(enabled, time.monotonic() + CACHE_TTL_SECONDS)
        return enabled

    async def _context_for_user(self, server_id: str, user_id: str) -> GuildTrackingConfig | None:
        config = await self._guild_config(server_id)
        if not config.enabled or not await self._user_tracking_enabled(server_id, user_id):
            return None
        return config

    async def _context_for_guild(self, server_id: str) -> GuildTrackingConfig | None:
        config = await self._guild_config(server_id)
        return config if config.enabled else None

    # ------------------------------------------------------------------
    # In-memory aggregation
    # ------------------------------------------------------------------
    @staticmethod
    def _add(bucket: dict[str, int], metrics: dict[str, int], allowed: Iterable[str]) -> None:
        allowed_set = set(allowed)
        for name, value in metrics.items():
            if name in allowed_set and value:
                bucket[name] = bucket.get(name, 0) + int(value)

    def _record_user_metrics(
        self,
        server_id: str,
        user_id: str,
        event_at: datetime,
        config: GuildTrackingConfig,
        metrics: dict[str, int],
        *,
        include_guild: bool = True,
    ) -> None:
        if (server_id, user_id) in self._privacy_deletions:
            return
        local = event_at.astimezone(get_timezone(config.timezone_name))
        day = local.date().isoformat()
        self._add(self._user_daily[(server_id, user_id, day)], metrics, DAILY_METRICS)
        if include_guild:
            self._add(self._guild_daily[(server_id, day)], metrics, GUILD_METRICS)
        self._mark_event()

    def _record_guild_metrics(
        self,
        server_id: str,
        event_at: datetime,
        config: GuildTrackingConfig,
        metrics: dict[str, int],
    ) -> None:
        day = event_at.astimezone(get_timezone(config.timezone_name)).date().isoformat()
        self._add(self._guild_daily[(server_id, day)], metrics, GUILD_METRICS)
        self._mark_event()

    def _record_voice_interval(
        self,
        server_id: str,
        user_id: str,
        session: VoiceSession,
        end: datetime,
        config: GuildTrackingConfig,
    ) -> None:
        if (server_id, user_id) in self._privacy_deletions:
            return
        tz = get_timezone(config.timezone_name)
        for day, seconds in split_interval_by_local_day(session.checkpoint, end, tz):
            metrics = {"voice_seconds": seconds}
            if session.streaming:
                metrics["stream_seconds"] = seconds
            if session.video:
                metrics["video_seconds"] = seconds
            self._add(self._user_daily[(server_id, user_id, day)], metrics, DAILY_METRICS)
            self._add(self._guild_daily[(server_id, day)], metrics, GUILD_METRICS)
            self._mark_event()

    def _mark_event(self) -> None:
        self._event_count += 1

    # ------------------------------------------------------------------
    # Batched persistence
    # ------------------------------------------------------------------
    def _drain_pending(self) -> dict[str, list[dict[str, object]]] | None:
        if not any((self._user_daily, self._guild_daily)):
            return None

        payload: dict[str, list[dict[str, object]]] = {
            "p_user_daily": [
                {"server_id": server, "user_id": user, "activity_date": day, **metrics}
                for (server, user, day), metrics in self._user_daily.items()
            ],
            "p_guild_daily": [
                {"server_id": server, "activity_date": day, **metrics}
                for (server, day), metrics in self._guild_daily.items()
            ],
        }
        self._user_daily = defaultdict(dict)
        self._guild_daily = defaultdict(dict)
        self._event_count = 0
        return payload

    def _restore_pending(self, payload: dict[str, list[dict[str, object]]]) -> None:
        for row in payload["p_user_daily"]:
            key = (str(row["server_id"]), str(row["user_id"]), str(row["activity_date"]))
            self._add(self._user_daily[key], row, DAILY_METRICS)
        for row in payload["p_guild_daily"]:
            key = (str(row["server_id"]), str(row["activity_date"]))
            self._add(self._guild_daily[key], row, GUILD_METRICS)

    @staticmethod
    def _write_payload(payload: dict[str, list[dict[str, object]]]) -> None:
        get_service_supabase().rpc("wrapped_apply_totals", payload).execute()

    async def flush(self) -> None:
        async with self._flush_lock:
            payload = self._drain_pending()
            if not payload:
                return
            try:
                await asyncio.to_thread(self._write_payload, payload)
                count = sum(len(rows) for rows in payload.values())
                logger.debug("[wrapped] %s aggregierte Datensätze gespeichert", count)
            except Exception as error:
                self._restore_pending(payload)
                logger.error("[wrapped] Flush fehlgeschlagen: %s", error)

    @tasks.loop(seconds=FLUSH_INTERVAL_SECONDS)
    async def flush_task(self):
        await self._checkpoint_voice_sessions()
        await self.flush()

    @flush_task.before_loop
    async def before_flush_task(self):
        await self.bot.wait_until_ready()

    # ------------------------------------------------------------------
    # Discord events
    # ------------------------------------------------------------------
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if (
            not message.guild or message.author.bot or message.webhook_id
            or message.type != discord.MessageType.default
        ):
            return
        server_id, user_id = str(message.guild.id), str(message.author.id)
        config = await self._context_for_user(server_id, user_id)
        if not config:
            return
        metrics = message_metadata(
            message.content,
            attachments=len(message.attachments),
            embeds=len(message.embeds),
            stickers=len(message.stickers),
        )
        self._record_user_metrics(
            server_id, user_id, message.created_at, config, metrics,
        )
        if self._event_count >= FLUSH_EVENT_THRESHOLD:
            await self.flush()

    @commands.Cog.listener()
    async def on_reaction_add(self, reaction: discord.Reaction, user: discord.User):
        message = reaction.message
        if not message.guild or user.bot:
            return
        server_id, user_id = str(message.guild.id), str(user.id)
        config = await self._context_for_user(server_id, user_id)
        if not config:
            return
        now = datetime.now(timezone.utc)
        self._record_user_metrics(
            server_id, user_id, now, config, {"reactions_given": 1},
        )

        # A received reaction is stored only in the recipient's own aggregate;
        # emoji identity and message identity are intentionally discarded.
        author = message.author
        if not author.bot:
            recipient_config = await self._context_for_user(server_id, str(author.id))
            if recipient_config:
                self._record_user_metrics(
                    server_id, str(author.id), now, recipient_config,
                    {"reactions_received": 1}, include_guild=False,
                )
        if self._event_count >= FLUSH_EVENT_THRESHOLD:
            await self.flush()

    @commands.Cog.listener()
    async def on_interaction(self, interaction: discord.Interaction):
        if (
            interaction.type is not discord.InteractionType.application_command
            or not interaction.guild_id
            or getattr(interaction.user, "bot", False)
        ):
            return
        server_id, user_id = str(interaction.guild_id), str(interaction.user.id)
        config = await self._context_for_user(server_id, user_id)
        if not config:
            return
        self._record_user_metrics(
            server_id, user_id, datetime.now(timezone.utc), config,
            {"commands_used": 1},
        )
        if self._event_count >= FLUSH_EVENT_THRESHOLD:
            await self.flush()

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if member.bot:
            return
        config = await self._context_for_guild(str(member.guild.id))
        if config:
            self._record_guild_metrics(
                str(member.guild.id), datetime.now(timezone.utc), config, {"members_joined": 1}
            )

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        if member.bot:
            return
        config = await self._context_for_guild(str(member.guild.id))
        if config:
            self._record_guild_metrics(
                str(member.guild.id), datetime.now(timezone.utc), config, {"members_left": 1}
            )

    @staticmethod
    def _voice_is_trackable(state: discord.VoiceState) -> bool:
        return bool(state.channel and not state.deaf and not state.self_deaf)

    @classmethod
    def _member_voice_is_trackable(cls, member: discord.Member, state: discord.VoiceState) -> bool:
        return cls._voice_is_trackable(state) and (
            not member.guild.afk_channel or state.channel.id != member.guild.afk_channel.id
        )

    @commands.Cog.listener()
    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ):
        if member.bot:
            return
        server_id, user_id = str(member.guild.id), str(member.id)
        key = (server_id, user_id)
        now = datetime.now(timezone.utc)
        existing = self._voice_sessions.pop(key, None)
        config = await self._context_for_user(server_id, user_id)
        if existing and config:
            self._record_voice_interval(server_id, user_id, existing, now, config)
        if self._member_voice_is_trackable(member, after) and config:
            self._voice_sessions[key] = VoiceSession(
                checkpoint=now,
                streaming=bool(after.self_stream),
                video=bool(after.self_video),
            )
        if self._event_count >= FLUSH_EVENT_THRESHOLD:
            await self.flush()

    @commands.Cog.listener()
    async def on_ready(self):
        if self._initial_voice_sync_done:
            return
        self._initial_voice_sync_done = True
        # Bot downtime is deliberately not inferred. We start from now, so the
        # recap never claims voice time the bot did not observe itself.
        started = 0
        for guild in self.bot.guilds:
            config = await self._context_for_guild(str(guild.id))
            if not config:
                continue
            started += await self._start_current_voice_members(guild)
        logger.info("[wrapped] Voice-Erfassung fuer %s Mitglieder gestartet", started)

    async def _start_current_voice_members(self, guild: discord.Guild) -> int:
        started = 0
        for channel in guild.voice_channels:
            for member in channel.members:
                key = (str(guild.id), str(member.id))
                voice_state = member.voice
                if (
                    member.bot or key in self._voice_sessions or not voice_state
                    or not self._member_voice_is_trackable(member, voice_state)
                ):
                    continue
                if not await self._user_tracking_enabled(*key):
                    continue
                # The member may leave or move while the preference lookup is
                # awaiting the database. Re-read state before creating a session.
                voice_state = member.voice
                if not voice_state or not self._member_voice_is_trackable(member, voice_state):
                    continue
                self._voice_sessions[key] = VoiceSession(
                    checkpoint=datetime.now(timezone.utc),
                    streaming=bool(voice_state.self_stream),
                    video=bool(voice_state.self_video),
                )
                started += 1
        return started

    async def _checkpoint_voice_sessions(self):
        now = datetime.now(timezone.utc)
        for (server_id, user_id), session in list(self._voice_sessions.items()):
            guild = self.bot.get_guild(int(server_id))
            member = guild.get_member(int(user_id)) if guild else None
            if (
                not member
                or not member.voice
                or not self._member_voice_is_trackable(member, member.voice)
            ):
                self._voice_sessions.pop((server_id, user_id), None)
                continue
            config = await self._context_for_user(server_id, user_id)
            if not config:
                # Do not count time before an opt-out should a preference have
                # changed while the member remained in the channel.
                session.checkpoint = now
                continue
            self._record_voice_interval(server_id, user_id, session, now, config)
            session.checkpoint = now
            session.streaming = bool(member.voice.self_stream)
            session.video = bool(member.voice.self_video)

    # ------------------------------------------------------------------
    # Privacy settings and annual-preview reader
    # ------------------------------------------------------------------
    @staticmethod
    def _set_user_preference_sync(server_id: str, user_id: str, enabled: bool) -> None:
        get_service_supabase().table("wrapped_user_preferences").upsert(
            {
                "server_id": server_id,
                "user_id": user_id,
                "tracking_enabled": enabled,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            },
            on_conflict="server_id,user_id",
        ).execute()

    @staticmethod
    def _delete_user_data_sync(server_id: str, user_id: str) -> None:
        sb = get_service_supabase()
        sb.table("wrapped_user_daily").delete().eq("server_id", server_id).eq("user_id", user_id).execute()

    def _discard_pending_user_data(self, server_id: str, user_id: str) -> None:
        for key in list(self._user_daily):
            if key[:2] == (server_id, user_id):
                del self._user_daily[key]
        session = self._voice_sessions.get((server_id, user_id))
        if session:
            session.checkpoint = datetime.now(timezone.utc)

    @wrapped.command(name="tracking", description="Aktiviere oder lösche deine Wrapped-Datenerfassung")
    @app_commands.describe(aktiviert="Aus löscht deine bisherigen Wrapped-Daten auf diesem Server.")
    async def wrapped_tracking(self, interaction: discord.Interaction, aktiviert: bool):
        if not interaction.guild_id:
            await interaction.response.send_message("❌ Dieser Befehl funktioniert nur auf einem Server.", ephemeral=True)
            return
        server_id, user_id = str(interaction.guild_id), str(interaction.user.id)
        deletion_key = (server_id, user_id)
        if not aktiviert:
            # Event handlers already holding a formerly valid context must not
            # add a late row while the destructive opt-out is in progress.
            self._privacy_deletions.add(deletion_key)
        self._preference_cache[(server_id, user_id)] = CacheValue(
            aktiviert, time.monotonic() + CACHE_TTL_SECONDS
        )
        preference_saved = False
        try:
            await asyncio.to_thread(self._set_user_preference_sync, server_id, user_id, aktiviert)
            preference_saved = True
            if not aktiviert:
                # Wait for any already drained batch before deleting its rows.
                async with self._flush_lock:
                    self._discard_pending_user_data(server_id, user_id)
                    await asyncio.to_thread(self._delete_user_data_sync, server_id, user_id)
                message = (
                    "✅ Wrapped-Tracking wurde deaktiviert und deine bisherigen persönlichen "
                    "Wrapped-Aggregate aus den aktiven Tabellen auf diesem Server wurden gelöscht. "
                    "Für vorhandene Datenbank-Backups gilt deren normale Aufbewahrung."
                )
            else:
                self._privacy_deletions.discard(deletion_key)
                session = self._voice_sessions.get((server_id, user_id))
                if session:
                    session.checkpoint = datetime.now(timezone.utc)
                elif isinstance(interaction.user, discord.Member) and interaction.user.voice:
                    voice = interaction.user.voice
                    if self._member_voice_is_trackable(interaction.user, voice):
                        self._voice_sessions[(server_id, user_id)] = VoiceSession(
                            checkpoint=datetime.now(timezone.utc),
                            streaming=bool(voice.self_stream),
                            video=bool(voice.self_video),
                        )
                message = "✅ Wrapped-Tracking ist aktiv. Ab jetzt werden nur die beschriebenen Aggregate erfasst."
            await interaction.response.send_message(message, ephemeral=True)
        except Exception as error:
            self._preference_cache.pop((server_id, user_id), None)
            if aktiviert or not preference_saved:
                self._privacy_deletions.discard(deletion_key)
            logger.error("[wrapped] Tracking-Einstellung konnte nicht gespeichert werden: %s", error)
            message = (
                "Tracking ist deaktiviert, die Löschung konnte nicht abgeschlossen werden. Bitte erneut versuchen."
                if preference_saved and not aktiviert else "Die Einstellung konnte nicht gespeichert werden."
            )
            await interaction.response.send_message(message, ephemeral=True)

    @wrapped.command(name="info", description="Zeigt, welche Wrapped-Metadaten gespeichert werden")
    async def wrapped_info(self, interaction: discord.Interaction):
        embed = discord.Embed(
            title="🏝️ Insel Wrapped – Datenschutz",
            description=(
                "Für den Jahresrückblick speichern wir nur zusammengefasste Zähler. "
                "Nachrichten-, Anhangs- und Sprachinhalte werden nie abgelegt."
            ),
            color=discord.Color.teal(),
        )
        embed.add_field(
            name="Gespeichert",
            value=(
                "Nachrichten-, Wort-, Zeichen-, Link- und Medienanzahl; Reaktionen "
                "gegeben/erhalten; Nutzung von Bot-Befehlen; Voice-, Stream- und "
                "Videozeit als Tageszähler pro Nutzer und Server. Befehlsnamen, "
                "Kanal-IDs und einzelne Uhrzeiten werden nicht gespeichert."
            ),
            inline=False,
        )
        embed.add_field(
            name="Nicht gespeichert",
            value=(
                "Kein Nachrichtentext, keine Dateinamen/-inhalte, keine Emoji-Namen, "
                "keine Message-IDs, keine Audio-/Video-Inhalte und kein Presence-Verlauf."
            ),
            inline=False,
        )
        embed.add_field(
            name="Deine Wahl",
            value="`/wrapped tracking aktiviert:False` beendet die Erfassung und löscht deine persönlichen Wrapped-Daten auf diesem Server.",
            inline=False,
        )
        embed.add_field(
            name="Backups",
            value="Bereits erstellte Datenbank-Backups folgen der normalen globalen Backup-Aufbewahrung; die aktive Wrapped-Datenbank wird sofort bereinigt.",
            inline=False,
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @staticmethod
    def _set_guild_enabled_sync(server_id: str, enabled: bool) -> None:
        get_service_supabase().table("wrapped_guild_settings").upsert(
            {
                "server_id": server_id,
                "enabled": enabled,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            },
            on_conflict="server_id",
        ).execute()

    @wrapped.command(name="server", description="[Admin] Aktiviere oder pausiere Insel-Wrapped auf diesem Server")
    @app_commands.describe(aktiviert="Bei Aus werden keine neuen Wrapped-Aggregate erfasst.")
    async def wrapped_server(self, interaction: discord.Interaction, aktiviert: bool):
        if not has_command_rights(interaction):
            await interaction.response.send_message("❌ Keine Berechtigung.", ephemeral=True)
            return
        server_id = str(interaction.guild_id)
        try:
            previous = await self._guild_config(server_id)
            await asyncio.to_thread(self._set_guild_enabled_sync, server_id, aktiviert)
            self._guild_cache[server_id] = CacheValue(
                GuildTrackingConfig(aktiviert, previous.timezone_name, previous.retention_years),
                time.monotonic() + CACHE_TTL_SECONDS,
            )
            if aktiviert and not previous.enabled:
                # Exclude time spent in voice while the server was paused.
                for (sid, _), voice_session in self._voice_sessions.items():
                    if sid == server_id:
                        voice_session.checkpoint = datetime.now(timezone.utc)
            state = "aktiv" if aktiviert else "pausiert"
            await interaction.response.send_message(
                f"✅ Insel-Wrapped ist jetzt **{state}**. Bestehende Aggregate bleiben erhalten.",
                ephemeral=True,
            )
            if aktiviert and interaction.guild:
                await self._start_current_voice_members(interaction.guild)
        except Exception as error:
            logger.error("[wrapped] Server-Einstellung konnte nicht gespeichert werden: %s", error)
            if not interaction.response.is_done():
                await interaction.response.send_message("❌ Die Einstellung konnte nicht gespeichert werden.", ephemeral=True)

    @staticmethod
    def _fetch_year_summary_sync(server_id: str, user_id: str, year: int) -> YearSummary:
        start, end = _current_year_limit(year)
        sb = get_service_supabase()

        result = (
            sb.table("wrapped_user_daily")
            .select("*")
            .eq("server_id", server_id)
            .eq("user_id", user_id)
            .gte("activity_date", start)
            .lt("activity_date", end)
            .execute()
        )
        return build_year_summary(year, result.data or [])

    @staticmethod
    def _is_released_sync(server_id: str, year: int) -> bool:
        return bool(
            get_service_supabase().table("wrapped_releases")
            .select("year").eq("server_id", server_id).eq("year", year).limit(1).execute().data
        )

    @wrapped.command(name="start", description="Starte dein persönliches Insel Wrapped")
    @app_commands.describe(jahr="Das Jahr des Rückblicks, standardmäßig das aktuelle Jahr")
    async def wrapped_start(self, interaction: discord.Interaction, jahr: int | None = None):
        if not interaction.guild_id:
            await interaction.response.send_message("Dieser Befehl funktioniert nur auf einem Server.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        server_id, user_id = str(interaction.guild_id), str(interaction.user.id)
        config = await self._context_for_user(server_id, user_id)
        if not config:
            await interaction.followup.send("Dein Wrapped-Tracking ist derzeit deaktiviert.", ephemeral=True)
            return
        current_year = datetime.now(get_timezone(config.timezone_name)).year
        year = jahr if jahr is not None else current_year
        if not 2020 <= year <= current_year:
            await interaction.followup.send("Bitte wähle ein gültiges, bereits begonnenes Jahr.", ephemeral=True)
            return
        try:
            if not await asyncio.to_thread(self._is_released_sync, server_id, year):
                await interaction.followup.send(
                    f"Das Insel Wrapped {year} wurde auf diesem Server noch nicht gestartet.", ephemeral=True
                )
                return
            await self._checkpoint_voice_sessions()
            await self.flush()
            summary = await asyncio.to_thread(self._fetch_year_summary_sync, server_id, user_id, year)
        except Exception as error:
            logger.error("[wrapped] Start fehlgeschlagen: %s", error)
            await interaction.followup.send("Dein Wrapped konnte nicht geladen werden.", ephemeral=True)
            return
        if not summary.active_days:
            await interaction.followup.send("Für dieses Jahr liegen noch keine Wrapped-Daten vor.", ephemeral=True)
            return
        name = discord.utils.escape_markdown(discord.utils.escape_mentions(interaction.user.display_name))
        await interaction.followup.send(
            embed=wrapped_page(summary, name, 0),
            view=WrappedPages(summary, interaction.user.id, name),
            ephemeral=True,
        )

    @wrapped.command(name="vorschau", description="Zeigt deine bisherige Jahresrückblick-Vorschau")
    @app_commands.describe(jahr="Leer lassen für das aktuelle Jahr")
    async def wrapped_preview(self, interaction: discord.Interaction, jahr: int | None = None):
        if not interaction.guild_id:
            await interaction.response.send_message("❌ Dieser Befehl funktioniert nur auf einem Server.", ephemeral=True)
            return
        server_id, user_id = str(interaction.guild_id), str(interaction.user.id)
        config = await self._context_for_user(server_id, user_id)
        if not config:
            await interaction.response.send_message(
                "Für dich ist Insel-Wrapped derzeit nicht aktiv. Mit `/wrapped tracking aktiviert:True` kannst du es einschalten.",
                ephemeral=True,
            )
            return
        current_year = datetime.now(get_timezone(config.timezone_name)).year
        year = jahr or current_year
        if year < 2020 or year > current_year:
            await interaction.response.send_message("❌ Bitte wähle ein gültiges, bereits begonnenes Jahr.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        await self._checkpoint_voice_sessions()
        await self.flush()
        try:
            summary = await asyncio.to_thread(self._fetch_year_summary_sync, server_id, user_id, year)
        except Exception as error:
            logger.error("[wrapped] Vorschau konnte nicht geladen werden: %s", error)
            await interaction.followup.send("❌ Die Vorschau konnte nicht geladen werden.", ephemeral=True)
            return
        if not any((summary.messages, summary.voice_seconds, summary.reactions_given, summary.commands_used)):
            await interaction.followup.send(
                f"Noch keine Wrapped-Daten für **{year}**. Die Erfassung startet ab deiner Aktivierung.",
                ephemeral=True,
            )
            return
        embed = discord.Embed(
            title=f"🏝️ Deine Insel Wrapped Vorschau {year}",
            color=discord.Color.teal(),
        )
        embed.add_field(name="💬 Nachrichten", value=_format_number(summary.messages), inline=True)
        embed.add_field(name="🎙️ Voice", value=_format_duration(summary.voice_seconds), inline=True)
        embed.add_field(name="🗓️ Aktive Tage", value=_format_number(summary.active_days), inline=True)
        embed.add_field(
            name="✨ Interaktionen",
            value=(
                f"{_format_number(summary.reactions_given)} Reaktionen gegeben\n"
                f"{_format_number(summary.reactions_received)} Reaktionen erhalten\n"
                f"{_format_number(summary.attachments)} Medien geteilt"
            ),
            inline=True,
        )
        embed.add_field(name="🤖 Bot-Befehle", value=_format_number(summary.commands_used), inline=True)
        embed.set_footer(text="Vorschau aus aggregierten Metadaten – der finale Jahresrückblick kommt zum Jahresende.")
        await interaction.followup.send(embed=embed, ephemeral=True)

    @tasks.loop(hours=24)
    async def retention_task(self):
        # Data is retained for the current and previous configured calendar
        # years only. Preferences are retained so an opt-out survives restarts.
        for guild in self.bot.guilds:
            server_id = str(guild.id)
            config = await self._guild_config(server_id)
            cutoff = f"{datetime.now(get_timezone(config.timezone_name)).year - config.retention_years + 1}-01-01"
            try:
                await asyncio.to_thread(self._purge_old_data_sync, server_id, cutoff)
            except Exception as error:
                logger.exception("[wrapped] Aufräumen für %s fehlgeschlagen: %s", server_id, error)

    @retention_task.before_loop
    async def before_retention_task(self):
        await self.bot.wait_until_ready()

    @staticmethod
    def _purge_old_data_sync(server_id: str, cutoff: str) -> None:
        sb = get_service_supabase()
        tables = ("wrapped_user_daily", "wrapped_guild_daily")
        for attempt in range(3):
            try:
                for table in tables:
                    sb.table(table).delete().eq("server_id", server_id).lt("activity_date", cutoff).execute()
                return
            except (httpx.TransportError, OSError):
                if attempt == 2:
                    raise
                time.sleep(2 ** attempt)


async def setup(bot: commands.Bot):
    await bot.add_cog(WrappedCog(bot))
