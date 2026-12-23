create table if not exists public.cc_announcement_config (
  server_id text primary key,
  enabled boolean not null default false,
  allowed_source_guild_ids text not null default '',
  updates_source_channel_id text,
  updates_target_channel_id text,
  survival_events_source_channel_id text,
  survival_events_target_channel_id text,
  cc_events_role_id text,
  survival_role_id text,
  world_event_keywords text not null default '',
  survival_update_keywords text not null default '',
  updated_at timestamptz not null default now()
);

create table if not exists public.cc_announcement_processed_messages (
  server_id text not null,
  message_id text not null,
  processed_at timestamptz not null default now(),
  primary key (server_id, message_id)
);

alter table public.cc_announcement_config enable row level security;
revoke all on public.cc_announcement_config from anon;
grant select, insert, update, delete on public.cc_announcement_config to authenticated;
grant all on public.cc_announcement_config, public.cc_announcement_processed_messages to service_role;
drop policy if exists "dashboard manages cc announcements" on public.cc_announcement_config;
create policy "dashboard manages cc announcements" on public.cc_announcement_config for all to authenticated
using (public.dashboard_has_server_access(server_id, 2))
with check (public.dashboard_has_server_access(server_id, 2));

alter table public.cc_announcement_processed_messages enable row level security;
revoke all on public.cc_announcement_processed_messages from anon, authenticated;
