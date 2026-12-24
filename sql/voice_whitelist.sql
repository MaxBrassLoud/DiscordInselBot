-- Explicit private-channel access, retained until the channel is deleted.
alter table public.voice_channels
  add column if not exists whitelisted_user_ids jsonb not null default '[]'::jsonb;
