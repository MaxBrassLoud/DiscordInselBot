alter table public.voice_creator_config
  add column if not exists position_after_channel_id text null;
