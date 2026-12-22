"""Read and manage feature requests from the configured Supabase project.

Examples::

    python -m bot.tools.feature_requests list
    python -m bot.tools.feature_requests show 42
    python -m bot.tools.feature_requests update 42 --status in_progress
    python -m bot.tools.feature_requests update 42 --status done --comment "Implemented ..."
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

from bot.core.supabase_client import get_service_supabase, init_supabase

STATUSES = ("proposed", "accepted", "in_progress", "done", "rejected")
PRIORITIES = ("important", "normal", "can_wait", "bug")


def _client():
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    url = os.getenv("SUPABASE_URL", "").strip()
    key = (os.getenv("SUPABASE_SECRET_KEY")
           or os.getenv("SUPABASE_SERVICE_ROLE_KEY")
           or os.getenv("SUPABASE_KEY", "")).strip()
    if not url or not key:
        raise RuntimeError("SUPABASE_URL und ein serverseitiger Supabase-Key fehlen.")
    init_supabase(url, key)
    return get_service_supabase()


def _json(value):
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str))


def _load_request(sb, request_id: int):
    result = (sb.table("feature_suggestions").select("*")
              .eq("id", request_id).execute())
    if not result.data:
        raise ValueError(f"Feature Request #{request_id} wurde nicht gefunden.")
    suggestion = result.data[0]
    comments = (sb.table("feature_suggestion_comments").select("*")
                .eq("suggestion_id", request_id).order("created_at").execute())
    suggestion["comments"] = comments.data or []
    return suggestion


def _list(sb, args):
    query = sb.table("feature_suggestions").select("*")
    if args.status:
        query = query.eq("status", args.status)
    rows = query.order("created_at", desc=True).execute().data or []
    _json(rows)


def _show(sb, args):
    _json(_load_request(sb, args.id))


def _update(sb, args):
    current = _load_request(sb, args.id)
    status_changed = bool(args.status and args.status != current.get("status"))
    author_id = os.getenv("MBL_DISCORD_ID", "").strip() or os.getenv("MBL", "").strip()
    if (status_changed or args.comment) and not author_id:
        raise RuntimeError("MBL oder MBL_DISCORD_ID muss für den Verlauf gesetzt sein.")

    changes = {"updated_at": datetime.now(timezone.utc).isoformat()}
    if args.status:
        changes["status"] = args.status
    if args.priority:
        changes["priority"] = args.priority
    sb.table("feature_suggestions").update(changes).eq("id", args.id).execute()

    if status_changed or args.comment:
        content = args.comment or f"Status geändert zu {args.status}"
        sb.table("feature_suggestion_comments").insert({
            "suggestion_id": args.id,
            "author_id": author_id,
            "author_name": "Codex",
            "author_is_mbl": True,
            "content": content,
            "from_status": current.get("status") if status_changed else None,
            "to_status": args.status if status_changed else None,
        }).execute()
    _json({"ok": True, "suggestion": _load_request(sb, args.id)})


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    list_parser = commands.add_parser("list", help="Feature Requests auflisten")
    list_parser.add_argument("--status", choices=STATUSES)
    show_parser = commands.add_parser("show", help="Request samt Verlauf anzeigen")
    show_parser.add_argument("id", type=int)
    update_parser = commands.add_parser("update", help="Status, Priorität oder Kommentar speichern")
    update_parser.add_argument("id", type=int)
    update_parser.add_argument("--status", choices=STATUSES)
    update_parser.add_argument("--priority", choices=PRIORITIES)
    update_parser.add_argument("--comment")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "update" and not (args.status or args.priority or args.comment):
        parser.error("update benötigt mindestens --status, --priority oder --comment")
    try:
        sb = _client()
        {"list": _list, "show": _show, "update": _update}[args.command](sb, args)
    except Exception as exc:
        print(f"Fehler: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
