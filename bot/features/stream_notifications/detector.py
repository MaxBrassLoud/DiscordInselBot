"""Platform-independent live status lookup for the stream notifier.

The notifier deliberately uses ``yt-dlp`` here instead of requiring a Twitch
client secret or a YouTube API key. All blocking extractor work is run in an
executor and every unsuccessful lookup is represented as an error; a lookup
failure must never turn a known live stream off.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import parse_qs, urlsplit

import yt_dlp
from yt_dlp.utils import UserNotLive

from bot.utils.logger import get_logger

logger = get_logger("stream_notifications.detector")


class _QuietYtDlpLogger:
    """Route extractor diagnostics away from stdout/stderr.

    yt-dlp writes an ``ERROR`` line for the entirely normal Twitch response
    "channel is not currently live". The notifier maps that response to a
    regular offline status, so printing it as an error is both noisy and wrong.
    """

    def debug(self, _message: str) -> None:
        return

    def warning(self, _message: str) -> None:
        return

    def error(self, _message: str) -> None:
        return


_OFFLINE_RESULT = object()


@dataclass(slots=True)
class LiveStatus:
    is_live: bool = False
    title: Optional[str] = None
    thumbnail: Optional[str] = None
    viewer_count: Optional[int] = None
    url: Optional[str] = None
    channel_name: Optional[str] = None
    recording_url: Optional[str] = None
    error: Optional[str] = None


class StreamDetector:
    """Fetches a channel page and turns extractor output into a stable model."""

    TIMEOUT_SECONDS = 35
    INVALID_TWITCH_HANDLES = frozenset({
        "videos", "directory", "settings", "subscriptions", "inventory",
        "wallet", "drops", "downloads", "jobs", "turbo", "p", "search",
    })

    @staticmethod
    def build_url(
        platform: str,
        account_id: str,
        source_url: Optional[str] = None,
    ) -> Optional[str]:
        """Return the URL to inspect.

        ``source_url`` is retained for legacy YouTube ``/c`` and ``/user``
        URLs, whose identifier is not necessarily the modern @handle.
        """
        if source_url and source_url.startswith(("https://", "http://")):
            return source_url

        platform = (platform or "").casefold()
        account_id = (account_id or "").strip()
        if platform == "twitch":
            if not account_id or account_id.casefold() in StreamDetector.INVALID_TWITCH_HANDLES:
                return None
            return f"https://www.twitch.tv/{account_id}"
        if platform == "youtube":
            if not account_id:
                return None
            if account_id.startswith("UC") and len(account_id) >= 20:
                return f"https://www.youtube.com/channel/{account_id}"
            return f"https://www.youtube.com/@{account_id.lstrip('@')}"
        return None

    @staticmethod
    def _is_not_live_error(error: BaseException) -> bool:
        text = str(error).casefold()
        return isinstance(error, UserNotLive) or any(marker in text for marker in (
            "not currently live", "user is not live", "channel is offline",
        ))

    @staticmethod
    def _fetch_info_blocking(url: str) -> dict[str, Any] | object | None:
        options = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "noplaylist": True,
            "socket_timeout": 20,
            "retries": 1,
            "extractor_retries": 1,
            "logger": _QuietYtDlpLogger(),
        }
        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                return ydl.extract_info(url, download=False)
        except UserNotLive:
            return _OFFLINE_RESULT
        except Exception as exc:  # yt-dlp has many extractor-specific errors
            if StreamDetector._is_not_live_error(exc):
                return _OFFLINE_RESULT
            logger.info("[detector] Abfrage fehlgeschlagen für %s: %s", url, exc)
            return None

    @staticmethod
    def is_recording_url(platform: str, url: Optional[str]) -> bool:
        """True only for a concrete replay/video URL, never for a channel."""
        if not url:
            return False
        try:
            parsed = urlsplit(url)
        except ValueError:
            return False
        host = (parsed.hostname or "").casefold().removeprefix("www.")
        parts = [part for part in parsed.path.split("/") if part]
        if platform == "youtube" and host in {"youtube.com", "m.youtube.com", "youtu.be"}:
            return (
                (parsed.path == "/watch" and bool(parse_qs(parsed.query).get("v")))
                or (len(parts) >= 2 and parts[0] in {"live", "shorts"})
                or (host == "youtu.be" and bool(parts))
            )
        return (
            platform == "twitch"
            and host == "twitch.tv"
            and len(parts) >= 2
            and parts[-2] == "videos"
            and parts[-1].isdigit()
        )

    @staticmethod
    def _fetch_latest_twitch_vod_blocking(account_id: str) -> dict[str, Any] | None:
        """Return the most recent Twitch archive, if Twitch exposes one."""
        options = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "extract_flat": True,
            "playlistend": 3,
            "socket_timeout": 20,
            "retries": 1,
            "extractor_retries": 1,
        }
        url = f"https://www.twitch.tv/{account_id}/videos?filter=archives&sort=time"
        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(url, download=False) or {}
            entries = info.get("entries") or []
            for entry in entries:
                candidate = entry.get("webpage_url") or entry.get("url")
                if StreamDetector.is_recording_url("twitch", candidate):
                    return entry
        except Exception as exc:
            logger.info("[detector] Twitch-VOD-Abfrage fehlgeschlagen für %s: %s", account_id, exc)
        return None

    @classmethod
    async def find_recording(
        cls,
        platform: str,
        account_id: str,
        last_stream_url: Optional[str],
        live_since: Optional[str] = None,
    ) -> Optional[str]:
        """Find a replay conservatively; it is better to omit than link an old VOD."""
        if cls.is_recording_url(platform, last_stream_url):
            return last_stream_url
        if platform != "twitch":
            return None
        try:
            entry = await asyncio.wait_for(
                asyncio.get_running_loop().run_in_executor(
                    None, cls._fetch_latest_twitch_vod_blocking, account_id
                ),
                timeout=cls.TIMEOUT_SECONDS,
            )
        except (asyncio.TimeoutError, Exception):
            return None
        if not entry:
            return None
        candidate = entry.get("webpage_url") or entry.get("url")
        if not cls.is_recording_url("twitch", candidate):
            return None
        if live_since:
            try:
                started = datetime.fromisoformat(live_since.replace("Z", "+00:00"))
                if started.tzinfo is None:
                    started = started.replace(tzinfo=timezone.utc)
                published = entry.get("release_timestamp") or entry.get("timestamp")
                # Do not attach an archive from an earlier day to this alert.
                if isinstance(published, int) and published < started.timestamp() - 900:
                    return None
            except (TypeError, ValueError):
                pass
        return candidate

    @staticmethod
    def from_info(info: dict[str, Any] | None, fallback_url: str) -> LiveStatus:
        """Map yt-dlp's platform-specific result to one predictable status."""
        if not info:
            return LiveStatus(error="Keine Stream-Information erhalten")

        # ``is_upcoming`` is intentionally *not* live. Announcing scheduled
        # streams as live used to be the most common source of false alerts.
        live_status = str(info.get("live_status") or "").casefold()
        is_live = bool(info.get("is_live")) or live_status == "is_live"
        raw_viewers = info.get("concurrent_view_count")
        viewer_count = raw_viewers if isinstance(raw_viewers, int) else None
        stream_url = info.get("webpage_url") or info.get("original_url") or fallback_url
        extractor = str(info.get("extractor_key") or info.get("extractor") or "").casefold()
        recording_platform = "youtube" if "youtube" in extractor else "twitch" if "twitch" in extractor else ""
        return LiveStatus(
            is_live=is_live,
            title=info.get("title") or None,
            thumbnail=info.get("thumbnail") or None,
            viewer_count=viewer_count,
            url=stream_url,
            channel_name=(
                info.get("channel") or info.get("uploader") or info.get("creator") or None
            ),
            recording_url=(
                stream_url if StreamDetector.is_recording_url(recording_platform, stream_url) else None
            ),
        )

    @classmethod
    async def check(
        cls,
        platform: str,
        account_id: str,
        source_url: Optional[str] = None,
    ) -> LiveStatus:
        url = cls.build_url(platform, account_id, source_url)
        if not url:
            return LiveStatus(error=f"Ungültiger Stream-Account: {platform}/{account_id}")

        try:
            loop = asyncio.get_running_loop()
            info = await asyncio.wait_for(
                loop.run_in_executor(None, cls._fetch_info_blocking, url),
                timeout=cls.TIMEOUT_SECONDS,
            )
        except asyncio.TimeoutError:
            logger.info("[detector] Timeout für %s", url)
            return LiveStatus(error="Timeout bei der Stream-Abfrage")
        except Exception as exc:
            logger.warning("[detector] Unerwarteter Fehler für %s: %s", url, exc)
            return LiveStatus(error="Stream-Abfrage fehlgeschlagen")

        if info is _OFFLINE_RESULT:
            return LiveStatus(is_live=False, url=url)
        return cls.from_info(info, url)
