create table if not exists public.cc_insel_bridge_config (
  server_id text primary key,
  ticket_enabled boolean not null default false,
  test_mode boolean not null default false,
  endpoint_url text not null default 'https://api.cc-insel.de/s26/dienst',
  signing_secret text not null default '',
  card_code text not null default 's26',
  service_name text not null default 'Inselbot',
  updated_at timestamptz not null default now()
);

alter table public.cc_insel_bridge_config
  add column if not exists ticket_enabled boolean not null default false;

alter table public.cc_insel_bridge_config enable row level security;
revoke all on public.cc_insel_bridge_config from anon;
grant select, insert, update, delete on public.cc_insel_bridge_config to authenticated;
grant all on public.cc_insel_bridge_config to service_role;
drop policy if exists "dashboard manages cc insel bridge" on public.cc_insel_bridge_config;
create policy "dashboard manages cc insel bridge" on public.cc_insel_bridge_config for all to authenticated
using (public.dashboard_has_server_access(server_id, 2))
with check (public.dashboard_has_server_access(server_id, 2));

