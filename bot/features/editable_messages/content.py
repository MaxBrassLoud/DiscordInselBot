"""Shared segment formatting for the Discord and web editors."""
import re


def _text(data, key, limit, required=True):
    value = data.get(key, "")
    if not isinstance(value, str):
        raise ValueError(f"{key}: Bitte Text eingeben.")
    value = value.strip()
    if (required and not value) or len(value) > limit:
        raise ValueError(f"{key}: {'1' if required else '0'} bis {limit} Zeichen erforderlich.")
    return value


def build_segment(data):
    if not isinstance(data, dict):
        raise ValueError("Ungültiges Modul.")
    kind = data.get("type", "text")
    if kind not in ("text", "coordinates", "progress", "checklist"):
        raise ValueError("Unbekannter Modultyp.")
    segment = {"type": kind, "name": _text(data, "name", 256),
               "inline": bool(data.get("inline", False))}
    if kind == "coordinates":
        for key in ("x", "y", "z"):
            segment[key] = _text(data, key, 24)
        segment["dimension"] = _text(data, "dimension", 64)
        segment["value"] = (f"📍 X: **{segment['x']}** · Y: **{segment['y']}** · Z: **{segment['z']}**\n"
                            f"🌍 **Dimension:** {segment['dimension']}")
    elif kind == "progress":
        for key in ("current", "target"):
            raw = str(data.get(key, "")).strip()
            if not re.fullmatch(r"[0-9]{1,16}", raw):
                raise ValueError("Fortschritt und Ziel müssen nichtnegative ganze Zahlen sein (höchstens 16 Stellen).")
            segment[key] = int(raw)
        current, target = segment["current"], segment["target"]
        if target <= 0:
            raise ValueError("Der Zielwert muss größer als 0 sein.")
        segment["unit"] = _text(data, "unit", 32, required=False)
        percent = round(current / target * 100)
        filled = min(10, max(0, round(current / target * 10)))
        bar = "█" * filled + "░" * (10 - filled)
        suffix = f" {segment['unit']}" if segment["unit"] else ""
        segment["value"] = f"`{bar}` **{percent}%**\n{current:,} / {target:,}{suffix}"
    elif kind == "checklist":
        source = {"items_text": data.get("items_text", data.get("value", ""))}
        lines = [line.strip() for line in _text(source, "items_text", 1024).splitlines() if line.strip()]
        segment["items_text"] = "\n".join(lines)
        segment["value"] = "\n".join(
            line if line.startswith(("⬜", "✅", "☑️", "❌")) else f"⬜ {line}" for line in lines
        )
    else:
        segment["value"] = _text(data, "value", 1024)
    if len(segment["value"]) > 1024:
        raise ValueError("Ein Modul darf nach der Formatierung höchstens 1.024 Zeichen enthalten.")
    return segment


def build_message(data, segments, record_id=None):
    message_format = data.get("format", "embed")
    if message_format not in ("embed", "text"):
        raise ValueError("Unbekanntes Nachrichtenformat.")
    if not isinstance(segments, list) or len(segments) > 25:
        raise ValueError("Eine Nachricht darf höchstens 25 Module enthalten.")
    result = {"title": _text(data, "title", 256, required=False),
              "description": _text(data, "description", 4000, required=False),
              "color": data.get("color", 0x3498DB),
              "segments": [build_segment(segment) for segment in segments]}
    if type(result["color"]) is not int or not 0 <= result["color"] <= 0xFFFFFF:
        raise ValueError("Ungültige Embed-Farbe.")
    if not (result["title"] or result["description"] or result["segments"]):
        raise ValueError("Füge einen Titel, eine Beschreibung oder ein Modul hinzu.")
    # Reserve room for the ID footer, including a future BIGINT ID on creation.
    footer = f"ID: {record_id}" if record_id else "ID: 9223372036854775807"
    total = len(result["title"]) + len(result["description"]) + len(footer)
    total += sum(len(s["name"]) + len(s["value"]) for s in result["segments"])
    if message_format == "text":
        result["format"] = "text"
        if len(render_text(result)) > 2000:
            raise ValueError("Eine Textnachricht darf höchstens 2.000 Zeichen enthalten.")
        return result
    result["format"] = "embed"
    if total > 6000:
        raise ValueError("Die gesamte Nachricht einschließlich Modulen und ID darf höchstens 6.000 Zeichen enthalten.")
    return result


def render_text(data):
    """Render the same editor fields as a regular Discord message."""
    parts = []
    if data.get("title"):
        parts.append(f"**{data['title']}**")
    if data.get("description"):
        parts.append(data["description"])
    for segment in data.get("segments", []):
        parts.append(f"**{segment['name']}**\n{segment['value']}")
    return "\n\n".join(parts)
