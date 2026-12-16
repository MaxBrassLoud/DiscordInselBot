-- RLS migration for the Discord dashboard.
--
-- Prerequisites:
--   1. Apply the existing table scripts in sql/.
--   2. Apply dashboard_users.sql.
--   3. Configure Supabase Auth -> Discord and set the backend environment
--      values documented in README.md.
--
-- The Discord bot always uses the server-only service_role key. Dashboard
-- requests use an authenticated Supabase JWT and are constrained by the
-- policies below. Public/token-based workflows remain backend routes and do
-- not gain direct Data API access.

-- Secure every currently exposed application table first. New public tables
-- should receive their own RLS migration before use.
do $$
declare
    table_record record;
begin
    for table_record in
        select tablename
        from pg_tables
        where schemaname = 'public'
    loop
        execute format('alter table public.%I enable row level security', table_record.tablename);
        execute format('revoke all on table public.%I from anon, authenticated', table_record.tablename);
        execute format('grant select, insert, update, delete on table public.%I to service_role', table_record.tablename);
    end loop;
end $$;

revoke all on all sequences in schema public from anon, authenticated;
grant usage, select, update on all sequences in schema public to service_role;

-- All helpers are SECURITY INVOKER. They therefore never bypass RLS and derive
-- their answer solely from auth.uid() and the backend-provisioned directory.
create or replace function public.dashboard_is_owner()
returns boolean
language sql
stable
security invoker
set search_path = public
as $$
  select exists (
    select 1 from public.dashboard_users
    where auth_user_id = (select auth.uid()) and is_owner
  );
$$;

create or replace function public.dashboard_discord_id()
returns text
language sql
stable
security invoker
set search_path = public
as $$
  select discord_id from public.dashboard_users
  where auth_user_id = (select auth.uid())
  limit 1;
$$;

create or replace function public.dashboard_has_server_access(p_server_id text, p_min_rank smallint default 0)
returns boolean
language sql
stable
security invoker
set search_path = public
as $$
  select public.dashboard_is_owner()
      or exists (
        select 1 from public.dashboard_server_access
        where auth_user_id = (select auth.uid())
          and server_id = p_server_id
          and role_rank >= p_min_rank
      );
$$;

-- PostgreSQL treats numeric literals such as the 2 in a policy expression as
-- integer.  Keep the smallint variant above for typed callers, and provide an
-- integer overload so `dashboard_has_server_access(server_id, 2)` resolves
-- unambiguously.  This also repairs databases where an earlier execution
-- stopped at the first policy with error 42883.
create or replace function public.dashboard_has_server_access(p_server_id text, p_min_rank integer)
returns boolean
language sql
stable
security invoker
set search_path = public
as $$
  select public.dashboard_is_owner()
      or exists (
        select 1 from public.dashboard_server_access
        where auth_user_id = (select auth.uid())
          and server_id = p_server_id
          and role_rank >= p_min_rank::smallint
      );
$$;

revoke all on function public.dashboard_is_owner() from public;
revoke all on function public.dashboard_discord_id() from public;
revoke all on function public.dashboard_has_server_access(text, smallint) from public;
revoke all on function public.dashboard_has_server_access(text, integer) from public;
grant execute on function public.dashboard_is_owner() to authenticated;
grant execute on function public.dashboard_discord_id() to authenticated;
grant execute on function public.dashboard_has_server_access(text, smallint) to authenticated;
grant execute on function public.dashboard_has_server_access(text, integer) to authenticated;

-- The helper functions above are SECURITY INVOKER and intentionally obey the
-- ownership policies installed by dashboard_users.sql.  RLS policies do not
-- replace table privileges, so authenticated users need this narrow SELECT
-- grant in order to evaluate their own directory and server-access rows.
grant select on public.dashboard_users, public.dashboard_server_access to authenticated;

-- Server configuration: all dashboard members can identify a configured
-- server; only Web-Admins (rank >= 2) may change configuration.
grant select on public.ticket_servers, public.application_servers to authenticated;
grant insert, update, delete on public.ticket_servers, public.application_servers to authenticated;

drop policy if exists "dashboard reads ticket server" on public.ticket_servers;
create policy "dashboard reads ticket server" on public.ticket_servers for select to authenticated
using (public.dashboard_has_server_access(server_id, 0));
drop policy if exists "dashboard manages ticket server" on public.ticket_servers;
create policy "dashboard manages ticket server" on public.ticket_servers for all to authenticated
using (public.dashboard_has_server_access(server_id, 2))
with check (public.dashboard_has_server_access(server_id, 2));

drop policy if exists "dashboard reads application server" on public.application_servers;
create policy "dashboard reads application server" on public.application_servers for select to authenticated
using (public.dashboard_has_server_access(server_id, 0));
drop policy if exists "dashboard manages application server" on public.application_servers;
create policy "dashboard manages application server" on public.application_servers for all to authenticated
using (public.dashboard_has_server_access(server_id, 2))
with check (public.dashboard_has_server_access(server_id, 2));

-- Tickets and applications: owners may see their own records; staff (rank >=
-- 1) may see all server records. The bot remains the writer for these tables.
grant select on public.tickets, public.applications to authenticated;

drop policy if exists "dashboard reads permitted tickets" on public.tickets;
create policy "dashboard reads permitted tickets" on public.tickets for select to authenticated
using (
  public.dashboard_has_server_access(server_id, 1)
  or creator_id = public.dashboard_discord_id()
  or coalesce(added_users, '[]'::jsonb) @> jsonb_build_array(public.dashboard_discord_id())
);

drop policy if exists "dashboard reads permitted applications" on public.applications;
create policy "dashboard reads permitted applications" on public.applications for select to authenticated
using (
  public.dashboard_has_server_access(server_id, 1)
  or creator_id = public.dashboard_discord_id()
);

grant select on public.ticket_participants, public.ticket_messages to authenticated;
drop policy if exists "dashboard reads ticket participants" on public.ticket_participants;
create policy "dashboard reads ticket participants" on public.ticket_participants for select to authenticated
using (
  exists (
    select 1 from public.tickets
    where tickets.server_id = ticket_participants.server_id
      and tickets.ticket_id = ticket_participants.ticket_id
  )
);
drop policy if exists "dashboard reads ticket messages" on public.ticket_messages;
create policy "dashboard reads ticket messages" on public.ticket_messages for select to authenticated
using (
  exists (
    select 1 from public.tickets
    where tickets.server_id = ticket_messages.server_id
      and tickets.ticket_id = ticket_messages.ticket_id
  )
);

grant select on public.application_participants, public.application_messages to authenticated;
drop policy if exists "dashboard reads application participants" on public.application_participants;
create policy "dashboard reads application participants" on public.application_participants for select to authenticated
using (
  exists (
    select 1 from public.applications
    where applications.server_id = application_participants.server_id
      and applications.app_id = application_participants.app_id
  )
);
drop policy if exists "dashboard reads application messages" on public.application_messages;
create policy "dashboard reads application messages" on public.application_messages for select to authenticated
using (
  exists (
    select 1 from public.applications
    where applications.server_id = application_messages.server_id
      and applications.app_id = application_messages.app_id
  )
);

-- Moderation and member history are sensitive. Only Web-Admins can access
-- moderation, while staff may inspect member-level dashboard data.
grant select, insert on public.moderation_logs to authenticated;
grant usage, select on sequence public.moderation_logs_id_seq to authenticated;
drop policy if exists "dashboard reads moderation logs" on public.moderation_logs;
create policy "dashboard reads moderation logs" on public.moderation_logs for select to authenticated
using (public.dashboard_has_server_access(server_id, 2));
drop policy if exists "dashboard admins add moderation notes" on public.moderation_logs;
create policy "dashboard admins add moderation notes" on public.moderation_logs for insert to authenticated
with check (
  action = 'note'
  and source = 'dashboard'
  and public.dashboard_has_server_access(server_id, 2)
);

grant select on public.user_levels, public.birthdays, public.minecraft_names to authenticated;
drop policy if exists "dashboard reads levels" on public.user_levels;
create policy "dashboard reads levels" on public.user_levels for select to authenticated
using (public.dashboard_has_server_access(server_id, 1) or user_id = public.dashboard_discord_id());
drop policy if exists "dashboard reads birthdays" on public.birthdays;
create policy "dashboard reads birthdays" on public.birthdays for select to authenticated
using (public.dashboard_has_server_access(server_id, 1) or user_id = public.dashboard_discord_id());
drop policy if exists "dashboard reads minecraft names" on public.minecraft_names;
create policy "dashboard reads minecraft names" on public.minecraft_names for select to authenticated
using (public.dashboard_has_server_access(server_id, 1) or user_id = public.dashboard_discord_id());

-- Event previews are visible to dashboard members of the corresponding guild.
grant select (id, guild_id, title, description, start_time, status, archived)
    on public.events to authenticated;
drop policy if exists "dashboard reads events" on public.events;
create policy "dashboard reads events" on public.events for select to authenticated
using (public.dashboard_has_server_access(guild_id, 0));

-- Dashboard settings may be changed only by Web-Admins.
grant select, insert, update, delete on public.settings, public.voice_creator_config,
    public.voice_channels, public.role_modules, public.ticket_modules,
    public.ticket_module_roles, public.stream_notifications_config,
    public.stream_notifications_accounts to authenticated;

drop policy if exists "dashboard manages settings" on public.settings;
create policy "dashboard manages settings" on public.settings for all to authenticated
using (public.dashboard_has_server_access(guild_id, 2))
with check (public.dashboard_has_server_access(guild_id, 2));
drop policy if exists "dashboard manages voice config" on public.voice_creator_config;
create policy "dashboard manages voice config" on public.voice_creator_config for all to authenticated
using (public.dashboard_has_server_access(server_id, 2))
with check (public.dashboard_has_server_access(server_id, 2));
drop policy if exists "dashboard manages voice channels" on public.voice_channels;
create policy "dashboard manages voice channels" on public.voice_channels for all to authenticated
using (public.dashboard_has_server_access(server_id, 2))
with check (public.dashboard_has_server_access(server_id, 2));
drop policy if exists "dashboard manages role modules" on public.role_modules;
create policy "dashboard manages role modules" on public.role_modules for all to authenticated
using (public.dashboard_has_server_access(guild_id, 2))
with check (public.dashboard_has_server_access(guild_id, 2));
drop policy if exists "dashboard manages ticket modules" on public.ticket_modules;
create policy "dashboard manages ticket modules" on public.ticket_modules for all to authenticated
using (public.dashboard_has_server_access(server_id, 2))
with check (public.dashboard_has_server_access(server_id, 2));
drop policy if exists "dashboard manages ticket module roles" on public.ticket_module_roles;
create policy "dashboard manages ticket module roles" on public.ticket_module_roles for all to authenticated
using (
  exists (
    select 1 from public.ticket_modules
    where ticket_modules.id = ticket_module_roles.module_id
      and public.dashboard_has_server_access(ticket_modules.server_id, 2)
  )
)
with check (
  exists (
    select 1 from public.ticket_modules
    where ticket_modules.id = ticket_module_roles.module_id
      and public.dashboard_has_server_access(ticket_modules.server_id, 2)
  )
);
drop policy if exists "dashboard manages stream notification config" on public.stream_notifications_config;
create policy "dashboard manages stream notification config" on public.stream_notifications_config for all to authenticated
using (public.dashboard_has_server_access(guild_id, 2))
with check (public.dashboard_has_server_access(guild_id, 2));
drop policy if exists "dashboard manages stream notification accounts" on public.stream_notifications_accounts;
create policy "dashboard manages stream notification accounts" on public.stream_notifications_accounts for all to authenticated
using (public.dashboard_has_server_access(guild_id, 2))
with check (public.dashboard_has_server_access(guild_id, 2));

-- Feature suggestions belong to their creator; the owner account can moderate
-- all of them. Token-based feature links are handled by the backend service.
grant select on public.feature_suggestions, public.feature_suggestion_comments to authenticated;
grant insert, update on public.feature_suggestions, public.feature_suggestion_comments to authenticated;
drop policy if exists "dashboard reads own feature suggestions" on public.feature_suggestions;
create policy "dashboard reads own feature suggestions" on public.feature_suggestions for select to authenticated
using (creator_id = public.dashboard_discord_id() or public.dashboard_is_owner());
drop policy if exists "dashboard owner manages feature suggestions" on public.feature_suggestions;
create policy "dashboard owner manages feature suggestions" on public.feature_suggestions for all to authenticated
using (public.dashboard_is_owner()) with check (public.dashboard_is_owner());

-- Restore sequence USAGE only for tables the dashboard can write. Table INSERT
-- grants do not cover BIGSERIAL defaults; RLS still controls row access.
do $$
declare
    table_name text;
    sequence_name text;
begin
    foreach table_name in array array[
        'ticket_servers', 'settings', 'voice_creator_config',
        'voice_channels', 'role_modules', 'ticket_modules', 'ticket_module_roles',
        'stream_notifications_config', 'stream_notifications_accounts',
        'feature_suggestions', 'feature_suggestion_comments',
        'voting_responses', 'voting_voter_log'
    ] loop
        sequence_name := pg_get_serial_sequence(format('public.%I', table_name), 'id');
        if sequence_name is not null then
            execute format('grant usage on sequence %s to authenticated', sequence_name);
        end if;
    end loop;
end $$;
drop policy if exists "dashboard reads feature comments" on public.feature_suggestion_comments;
create policy "dashboard reads feature comments" on public.feature_suggestion_comments for select to authenticated
using (
  public.dashboard_is_owner() or exists (
    select 1 from public.feature_suggestions
    where feature_suggestions.id = feature_suggestion_comments.suggestion_id
      and feature_suggestions.creator_id = public.dashboard_discord_id()
  )
);
drop policy if exists "dashboard owner writes feature comments" on public.feature_suggestion_comments;
create policy "dashboard owner writes feature comments" on public.feature_suggestion_comments for all to authenticated
using (public.dashboard_is_owner()) with check (public.dashboard_is_owner());

-- Voting administration is owner-only. Casting a public vote stays a backend
-- workflow and therefore has no direct authenticated-table grant.
grant select, insert, update, delete on public.votings, public.voting_responses,
    public.voting_voter_log to authenticated;
drop policy if exists "dashboard owner manages votings" on public.votings;
create policy "dashboard owner manages votings" on public.votings for all to authenticated
using (public.dashboard_is_owner()) with check (public.dashboard_is_owner());
drop policy if exists "dashboard owner reads vote responses" on public.voting_responses;
create policy "dashboard owner reads vote responses" on public.voting_responses for select to authenticated
using (public.dashboard_is_owner());
drop policy if exists "dashboard owner manages vote responses" on public.voting_responses;
create policy "dashboard owner manages vote responses" on public.voting_responses for all to authenticated
using (public.dashboard_is_owner()) with check (public.dashboard_is_owner());
drop policy if exists "dashboard owner reads voter log" on public.voting_voter_log;
create policy "dashboard owner reads voter log" on public.voting_voter_log for select to authenticated
using (public.dashboard_is_owner());
drop policy if exists "dashboard owner manages voter log" on public.voting_voter_log;
create policy "dashboard owner manages voter log" on public.voting_voter_log for all to authenticated
using (public.dashboard_is_owner()) with check (public.dashboard_is_owner());
