import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from bot.features.editable_messages import cog


def test_list_messages_scoped_and_paginated(monkeypatch):
    rows = [{"id": i, "channel_id": "123", "message_id": str(900 + i),
             "embed_data": {"title": f"Plan {i}", "segments": [{"name": "Koordinaten"}]}}
            for i in range(1, 6)]
    query = MagicMock()
    query.table.return_value = query
    query.select.return_value = query
    query.eq.return_value = query
    query.order.return_value = query
    query.range.return_value = query
    query.execute.return_value = SimpleNamespace(data=rows)
    monkeypatch.setattr(cog, "get_service_supabase", lambda: query)
    monkeypatch.setattr(cog, "_can_manage_named_messages", lambda interaction: True)
    interaction = SimpleNamespace(guild=object(), guild_id=42,
                                  response=SimpleNamespace(defer=AsyncMock()),
                                  followup=SimpleNamespace(send=AsyncMock()))
    asyncio.run(cog.EditableMessagesCog.list_messages.callback(None, interaction, 2))
    query.eq.assert_called_once_with("guild_id", "42")
    query.range.assert_called_once_with(4, 8)
    embed = interaction.followup.send.call_args.kwargs["embed"]
    assert len(embed.fields) == 4
    assert "ID 1" in embed.fields[0].name
    assert "Koordinaten" in embed.fields[0].value
    assert "seite:3" in embed.footer.text


def test_list_rejects_non_staff(monkeypatch):
    monkeypatch.setattr(cog, "_can_manage_named_messages", lambda interaction: False)
    interaction = SimpleNamespace(guild=object(), response=SimpleNamespace(send_message=AsyncMock()))
    asyncio.run(cog.EditableMessagesCog.list_messages.callback(None, interaction, 1))
    interaction.response.send_message.assert_awaited_once()
