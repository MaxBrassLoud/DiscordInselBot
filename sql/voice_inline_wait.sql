-- Server voice flags are guild-wide. Keep their original values even if a
-- member disconnects or the bot restarts before it can restore them.
create table if not exists public.voice_wait_states (
  server_id text not null,
  user_id text not null,
  channel_id text not null,
  was_muted boolean not null,
  was_deafened boolean not null,
  active boolean not null default true,
  original_nick text,
  applied_nick text,
  request_message_id text,
  created_at timestamptz not null default now(),
  primary key (server_id, user_id)
);
alter table public.voice_wait_states enable row level security;
