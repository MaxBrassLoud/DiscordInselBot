from __future__ import annotations

import asyncio
import contextvars
import secrets
import threading
import time
from collections import deque

import discord
from flask import make_response, render_template, request, session


_TOPICS = {
    "support": "Problem oder Support",
    "privacy": "Datenschutzanfrage",
    "other": "Sonstiger Kontakt",
}


def register_contact_routes(app, get_bot, owner_id):
    # Short-lived, per-process abuse protection. Do not trust forwarded IP headers.
    attempts: dict[str, deque[float]] = {}
    global_attempts: deque[float] = deque()
    lock = threading.Lock()

    def allow_submission(ip: str) -> bool:
        now = time.monotonic()
        cutoff = now - 600
        with lock:
            while global_attempts and global_attempts[0] <= cutoff:
                global_attempts.popleft()
            for key in list(attempts):
                bucket = attempts[key]
                while bucket and bucket[0] <= cutoff:
                    bucket.popleft()
                if not bucket:
                    del attempts[key]
            bucket = attempts.get(ip)
            if len(global_attempts) >= 30 or (bucket and len(bucket) >= 5):
                return False
            if bucket is None:
                if len(attempts) >= 4096:
                    return False
                bucket = attempts[ip] = deque()
            bucket.append(now)
            global_attempts.append(now)
            return True

    def deliver(topic: str, message: str, reply: str) -> bool:
        bot = get_bot()
        if bot is None or not str(owner_id).isdigit():
            return False
        try:
            loop = bot.loop
            if loop.is_closed() or not loop.is_running():
                return False
        except (AttributeError, RuntimeError):
            return False

        async def send():
            user = bot.get_user(int(owner_id)) or await bot.fetch_user(int(owner_id))
            content = (
                f"Kontaktformular · {_TOPICS[topic]}\n"
                f"Rückkontakt: {reply or 'nicht angegeben'}\n\n{message}"
            )
            await user.send(content, allowed_mentions=discord.AllowedMentions.none())

        coroutine = send()
        try:
            future = contextvars.Context().run(
                asyncio.run_coroutine_threadsafe, coroutine, loop
            )
        except RuntimeError:
            coroutine.close()
            return False
        try:
            future.result(timeout=15)
            return True
        except Exception:
            # A timeout can occur after Discord has accepted the message.
            future.cancel()
            return False

    @app.route("/kontakt", methods=["GET", "POST"])
    def contact():
        if "contact_csrf" not in session:
            session["contact_csrf"] = secrets.token_urlsafe(32)
        error = ""
        sent = False
        topic, message, reply = "support", "", ""
        status = 200
        if request.method == "POST":
            # Limit the body before parsing it. Only accept ordinary form posts.
            if (request.mimetype != "application/x-www-form-urlencoded"
                    or request.content_length is None or request.content_length > 12000):
                error, status = "Ungültige oder zu große Anfrage.", 400
            else:
                token = request.form.get("csrf", "")
                if not secrets.compare_digest(token.encode(), session["contact_csrf"].encode()):
                    error, status = "Das Formular ist abgelaufen. Bitte erneut laden.", 400
                elif not allow_submission(request.remote_addr or "unknown"):
                    error, status = "Zu viele Versuche. Bitte später erneut versuchen.", 429
                else:
                    topic = request.form.get("topic", "")
                    message = request.form.get("message", "").strip()
                    reply = request.form.get("reply", "").strip()
                    if (topic not in _TOPICS or not 1 <= len(message) <= 1500
                            or len(reply) > 150 or any(c in reply for c in "\r\n")):
                        error, status = "Bitte Eingaben und Zeichenlängen prüfen.", 400
                    elif deliver(topic, message, reply):
                        sent = True
                        topic, message, reply = "support", "", ""
                        session["contact_csrf"] = secrets.token_urlsafe(32)
                    else:
                        error, status = (
                            "Die Zustellung konnte nicht bestätigt werden. Der Bot ist möglicherweise "
                            "nicht erreichbar oder DMs sind gesperrt. Bitte später erneut versuchen.",
                            503,
                        )
        response = make_response(render_template(
            "contact.html", topics=_TOPICS, topic=topic, message=message, reply=reply,
            csrf=session["contact_csrf"], error=error, sent=sent,
        ), status)
        response.headers["Cache-Control"] = "no-store"
        return response
