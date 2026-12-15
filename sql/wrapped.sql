-- Insel Wrapped: datensparsame, aggregierte Aktivitaetsdaten.
--
-- Es werden keine Nachrichteninhalte, Anhang-Dateinamen, Reaktions-Emojis,
-- Sprachinhalte oder Anwesenheitsstatus gespeichert. Die Tabellen enthalten
-- ausschliesslich Tages-/Stundenzaehler, damit ein Jahresrueckblick spaeter
-- ohne nachtraegliches Auslesen von Discord-Historien erstellt werden kann.

create table if not exists public.wrapped_guild_settings (
  server_id text primary key,
  enabled boolean not null default true,
  retention_years smallint not null default 2 check (retention_years between 1 and 5),
  updated_at timestamp with time zone not null default now()
) tablespace pg_default;

create table if not exists public.wrapped_user_preferences (
  server_id text not null,
  user_id text not null,
  tracking_enabled boolean not null default true,
  updated_at timestamp with time zone not null default now(),
  primary key (server_id, user_id)
) tablespace pg_default;

create table if not exists public.wrapped_user_daily (
  server_id text not null,
  user_id text not null,
  activity_date date not null,
  messages integer not null default 0 check (messages >= 0),
  message_characters integer not null default 0 check (message_characters >= 0),
  message_words integer not null default 0 check (message_words >= 0),
  attachments integer not null default 0 check (attachments >= 0),
  embeds integer not null default 0 check (embeds >= 0),
  stickers integer not null default 0 check (stickers >= 0),
  links integer not null default 0 check (links >= 0),
  reactions_given integer not null default 0 check (reactions_given >= 0),
  reactions_received integer not null default 0 check (reactions_received >= 0),
  commands_used integer not null default 0 check (commands_used >= 0),
  voice_seconds integer not null default 0 check (voice_seconds >= 0),
  stream_seconds integer not null default 0 check (stream_seconds >= 0),
  video_seconds integer not null default 0 check (video_seconds >= 0),
  updated_at timestamp with time zone not null default now(),
  primary key (server_id, user_id, activity_date)
) tablespace pg_default;

create index if not exists idx_wrapped_user_daily_year
  on public.wrapped_user_daily (server_id, user_id, activity_date);

create table if not exists public.wrapped_user_channel_daily (
  server_id text not null,
  user_id text not null,
  channel_id text not null,
  activity_date date not null,
  messages integer not null default 0 check (messages >= 0),
  attachments integer not null default 0 check (attachments >= 0),
  embeds integer not null default 0 check (embeds >= 0),
  stickers integer not null default 0 check (stickers >= 0),
  voice_seconds integer not null default 0 check (voice_seconds >= 0),
  updated_at timestamp with time zone not null default now(),
  primary key (server_id, user_id, channel_id, activity_date)
) tablespace pg_default;

create index if not exists idx_wrapped_user_channel_year
  on public.wrapped_user_channel_daily (server_id, user_id, activity_date);

create table if not exists public.wrapped_user_hourly (
  server_id text not null,
  user_id text not null,
  activity_date date not null,
  hour smallint not null check (hour between 0 and 23),
  messages integer not null default 0 check (messages >= 0),
  reactions_given integer not null default 0 check (reactions_given >= 0),
  commands_used integer not null default 0 check (commands_used >= 0),
  voice_seconds integer not null default 0 check (voice_seconds >= 0),
  updated_at timestamp with time zone not null default now(),
  primary key (server_id, user_id, activity_date, hour)
) tablespace pg_default;

create index if not exists idx_wrapped_user_hourly_year
  on public.wrapped_user_hourly (server_id, user_id, activity_date);

create table if not exists public.wrapped_command_daily (
  server_id text not null,
  user_id text not null,
  activity_date date not null,
  command_name text not null,
  uses integer not null default 0 check (uses >= 0),
  updated_at timestamp with time zone not null default now(),
  primary key (server_id, user_id, activity_date, command_name)
) tablespace pg_default;

create index if not exists idx_wrapped_command_year
  on public.wrapped_command_daily (server_id, user_id, activity_date);

create table if not exists public.wrapped_guild_daily (
  server_id text not null,
  activity_date date not null,
  messages integer not null default 0 check (messages >= 0),
  message_characters integer not null default 0 check (message_characters >= 0),
  message_words integer not null default 0 check (message_words >= 0),
  attachments integer not null default 0 check (attachments >= 0),
  embeds integer not null default 0 check (embeds >= 0),
  stickers integer not null default 0 check (stickers >= 0),
  links integer not null default 0 check (links >= 0),
  reactions_given integer not null default 0 check (reactions_given >= 0),
  commands_used integer not null default 0 check (commands_used >= 0),
  voice_seconds integer not null default 0 check (voice_seconds >= 0),
  stream_seconds integer not null default 0 check (stream_seconds >= 0),
  video_seconds integer not null default 0 check (video_seconds >= 0),
  members_joined integer not null default 0 check (members_joined >= 0),
  members_left integer not null default 0 check (members_left >= 0),
  updated_at timestamp with time zone not null default now(),
  primary key (server_id, activity_date)
) tablespace pg_default;

create or replace function public.wrapped_apply_activity(
  p_user_daily jsonb default '[]'::jsonb,
  p_user_channel_daily jsonb default '[]'::jsonb,
  p_user_hourly jsonb default '[]'::jsonb,
  p_command_daily jsonb default '[]'::jsonb,
  p_guild_daily jsonb default '[]'::jsonb
)
returns void
language plpgsql
security invoker
set search_path = public
as $$
begin
  insert into public.wrapped_user_daily (
    server_id, user_id, activity_date, messages, message_characters,
    message_words, attachments, embeds, stickers, links, reactions_given,
    reactions_received, commands_used, voice_seconds, stream_seconds, video_seconds
  )
  select item->>'server_id', item->>'user_id', (item->>'activity_date')::date,
    coalesce((item->>'messages')::integer, 0),
    coalesce((item->>'message_characters')::integer, 0),
    coalesce((item->>'message_words')::integer, 0),
    coalesce((item->>'attachments')::integer, 0),
    coalesce((item->>'embeds')::integer, 0),
    coalesce((item->>'stickers')::integer, 0),
    coalesce((item->>'links')::integer, 0),
    coalesce((item->>'reactions_given')::integer, 0),
    coalesce((item->>'reactions_received')::integer, 0),
    coalesce((item->>'commands_used')::integer, 0),
    coalesce((item->>'voice_seconds')::integer, 0),
    coalesce((item->>'stream_seconds')::integer, 0),
    coalesce((item->>'video_seconds')::integer, 0)
  from jsonb_array_elements(p_user_daily) as item
  on conflict (server_id, user_id, activity_date) do update set
    messages = wrapped_user_daily.messages + excluded.messages,
    message_characters = wrapped_user_daily.message_characters + excluded.message_characters,
    message_words = wrapped_user_daily.message_words + excluded.message_words,
    attachments = wrapped_user_daily.attachments + excluded.attachments,
    embeds = wrapped_user_daily.embeds + excluded.embeds,
    stickers = wrapped_user_daily.stickers + excluded.stickers,
    links = wrapped_user_daily.links + excluded.links,
    reactions_given = wrapped_user_daily.reactions_given + excluded.reactions_given,
    reactions_received = wrapped_user_daily.reactions_received + excluded.reactions_received,
    commands_used = wrapped_user_daily.commands_used + excluded.commands_used,
    voice_seconds = wrapped_user_daily.voice_seconds + excluded.voice_seconds,
    stream_seconds = wrapped_user_daily.stream_seconds + excluded.stream_seconds,
    video_seconds = wrapped_user_daily.video_seconds + excluded.video_seconds,
    updated_at = now();

  insert into public.wrapped_user_channel_daily (
    server_id, user_id, channel_id, activity_date, messages, attachments,
    embeds, stickers, voice_seconds
  )
  select item->>'server_id', item->>'user_id', item->>'channel_id',
    (item->>'activity_date')::date,
    coalesce((item->>'messages')::integer, 0),
    coalesce((item->>'attachments')::integer, 0),
    coalesce((item->>'embeds')::integer, 0),
    coalesce((item->>'stickers')::integer, 0),
    coalesce((item->>'voice_seconds')::integer, 0)
  from jsonb_array_elements(p_user_channel_daily) as item
  on conflict (server_id, user_id, channel_id, activity_date) do update set
    messages = wrapped_user_channel_daily.messages + excluded.messages,
    attachments = wrapped_user_channel_daily.attachments + excluded.attachments,
    embeds = wrapped_user_channel_daily.embeds + excluded.embeds,
    stickers = wrapped_user_channel_daily.stickers + excluded.stickers,
    voice_seconds = wrapped_user_channel_daily.voice_seconds + excluded.voice_seconds,
    updated_at = now();

  insert into public.wrapped_user_hourly (
    server_id, user_id, activity_date, hour, messages, reactions_given,
    commands_used, voice_seconds
  )
  select item->>'server_id', item->>'user_id', (item->>'activity_date')::date,
    (item->>'hour')::smallint,
    coalesce((item->>'messages')::integer, 0),
    coalesce((item->>'reactions_given')::integer, 0),
    coalesce((item->>'commands_used')::integer, 0),
    coalesce((item->>'voice_seconds')::integer, 0)
  from jsonb_array_elements(p_user_hourly) as item
  on conflict (server_id, user_id, activity_date, hour) do update set
    messages = wrapped_user_hourly.messages + excluded.messages,
    reactions_given = wrapped_user_hourly.reactions_given + excluded.reactions_given,
    commands_used = wrapped_user_hourly.commands_used + excluded.commands_used,
    voice_seconds = wrapped_user_hourly.voice_seconds + excluded.voice_seconds,
    updated_at = now();

  insert into public.wrapped_command_daily (
    server_id, user_id, activity_date, command_name, uses
  )
  select item->>'server_id', item->>'user_id', (item->>'activity_date')::date,
    item->>'command_name', coalesce((item->>'uses')::integer, 0)
  from jsonb_array_elements(p_command_daily) as item
  on conflict (server_id, user_id, activity_date, command_name) do update set
    uses = wrapped_command_daily.uses + excluded.uses,
    updated_at = now();

  insert into public.wrapped_guild_daily (
    server_id, activity_date, messages, message_characters, message_words,
    attachments, embeds, stickers, links, reactions_given, commands_used,
    voice_seconds, stream_seconds, video_seconds, members_joined, members_left
  )
  select item->>'server_id', (item->>'activity_date')::date,
    coalesce((item->>'messages')::integer, 0),
    coalesce((item->>'message_characters')::integer, 0),
    coalesce((item->>'message_words')::integer, 0),
    coalesce((item->>'attachments')::integer, 0),
    coalesce((item->>'embeds')::integer, 0),
    coalesce((item->>'stickers')::integer, 0),
    coalesce((item->>'links')::integer, 0),
    coalesce((item->>'reactions_given')::integer, 0),
    coalesce((item->>'commands_used')::integer, 0),
    coalesce((item->>'voice_seconds')::integer, 0),
    coalesce((item->>'stream_seconds')::integer, 0),
    coalesce((item->>'video_seconds')::integer, 0),
    coalesce((item->>'members_joined')::integer, 0),
    coalesce((item->>'members_left')::integer, 0)
  from jsonb_array_elements(p_guild_daily) as item
  on conflict (server_id, activity_date) do update set
    messages = wrapped_guild_daily.messages + excluded.messages,
    message_characters = wrapped_guild_daily.message_characters + excluded.message_characters,
    message_words = wrapped_guild_daily.message_words + excluded.message_words,
    attachments = wrapped_guild_daily.attachments + excluded.attachments,
    embeds = wrapped_guild_daily.embeds + excluded.embeds,
    stickers = wrapped_guild_daily.stickers + excluded.stickers,
    links = wrapped_guild_daily.links + excluded.links,
    reactions_given = wrapped_guild_daily.reactions_given + excluded.reactions_given,
    commands_used = wrapped_guild_daily.commands_used + excluded.commands_used,
    voice_seconds = wrapped_guild_daily.voice_seconds + excluded.voice_seconds,
    stream_seconds = wrapped_guild_daily.stream_seconds + excluded.stream_seconds,
    video_seconds = wrapped_guild_daily.video_seconds + excluded.video_seconds,
    members_joined = wrapped_guild_daily.members_joined + excluded.members_joined,
    members_left = wrapped_guild_daily.members_left + excluded.members_left,
    updated_at = now();
end;
$$;

-- The dashboard gets no direct access to Wrapped data. The service-role bot
-- is the sole reader/writer; all personal previews are rendered by the bot.
alter table public.wrapped_guild_settings enable row level security;
alter table public.wrapped_user_preferences enable row level security;
alter table public.wrapped_user_daily enable row level security;
alter table public.wrapped_user_channel_daily enable row level security;
alter table public.wrapped_user_hourly enable row level security;
alter table public.wrapped_command_daily enable row level security;
alter table public.wrapped_guild_daily enable row level security;

revoke all on table public.wrapped_guild_settings, public.wrapped_user_preferences,
  public.wrapped_user_daily, public.wrapped_user_channel_daily,
  public.wrapped_user_hourly, public.wrapped_command_daily,
  public.wrapped_guild_daily from anon, authenticated;
grant select, insert, update, delete on table public.wrapped_guild_settings,
  public.wrapped_user_preferences, public.wrapped_user_daily,
  public.wrapped_user_channel_daily, public.wrapped_user_hourly,
  public.wrapped_command_daily, public.wrapped_guild_daily to service_role;

revoke all on function public.wrapped_apply_activity(jsonb, jsonb, jsonb, jsonb, jsonb)
  from public, anon, authenticated;
grant execute on function public.wrapped_apply_activity(jsonb, jsonb, jsonb, jsonb, jsonb)
  to service_role;
