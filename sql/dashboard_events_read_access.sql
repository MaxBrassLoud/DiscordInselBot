-- Apply after dashboard_users.sql and dashboard_rls.sql on existing installations.
-- Event previews are visible to dashboard members of the corresponding guild.
begin;
alter table public.events enable row level security;
grant select (id, guild_id, title, description, start_time, status, archived)
    on public.events to authenticated;
drop policy if exists "dashboard reads events" on public.events;
create policy "dashboard reads events" on public.events for select to authenticated
using (public.dashboard_has_server_access(guild_id, 0));
commit;
