-- Persistent identities and revocable browser sessions for the Flask dashboard.
--
-- Apply this script once in the Supabase SQL editor before deploying the
-- dashboard changes.  The Flask backend must use a server-side/service key;
-- never expose that key in a browser. RLS denies all anonymous access and
-- keeps session metadata private; authenticated users may only read their own
-- identity and the server-access rows allocated by the backend.

create table if not exists public.dashboard_users (
    discord_id text primary key,
    auth_user_id uuid unique references auth.users(id) on delete set null,
    username text not null,
    display_name text not null,
    avatar_url text,
    is_owner boolean not null default false,
    first_seen_at timestamptz not null default now(),
    last_login_at timestamptz not null default now(),
    last_seen_at timestamptz not null default now(),
    login_count integer not null default 0 check (login_count >= 0)
);

create table if not exists public.dashboard_sessions (
    id uuid primary key,
    discord_id text not null references public.dashboard_users(discord_id) on delete cascade,
    supabase_user_id uuid references auth.users(id) on delete set null,
    -- Fernet-encrypted at rest by Flask; never sent to the browser.
    supabase_access_token text,
    supabase_refresh_token text,
    supabase_access_token_expires_at timestamptz,
    created_at timestamptz not null default now(),
    last_seen_at timestamptz not null default now(),
    expires_at timestamptz not null,
    revoked_at timestamptz
);

-- Idempotent upgrades for installations that already applied the first version.
alter table public.dashboard_users
    add column if not exists auth_user_id uuid references auth.users(id) on delete set null,
    add column if not exists is_owner boolean not null default false;
create unique index if not exists dashboard_users_auth_user_id_key
    on public.dashboard_users (auth_user_id) where auth_user_id is not null;

alter table public.dashboard_sessions
    add column if not exists supabase_user_id uuid references auth.users(id) on delete set null,
    add column if not exists supabase_access_token text,
    add column if not exists supabase_refresh_token text,
    add column if not exists supabase_access_token_expires_at timestamptz;

create table if not exists public.dashboard_server_access (
    auth_user_id uuid not null references auth.users(id) on delete cascade,
    server_id text not null,
    -- 0=Mitglied, 1=Staff, 2=Web-Admin, 3=Eigentümer
    role_rank smallint not null check (role_rank between 0 and 3),
    updated_at timestamptz not null default now(),
    primary key (auth_user_id, server_id)
);

create index if not exists dashboard_sessions_active_idx
    on public.dashboard_sessions (discord_id, expires_at desc)
    where revoked_at is null;

alter table public.dashboard_users enable row level security;
alter table public.dashboard_sessions enable row level security;
alter table public.dashboard_server_access enable row level security;

revoke all on table public.dashboard_users from anon, authenticated;
revoke all on table public.dashboard_sessions from anon, authenticated;
revoke all on table public.dashboard_server_access from anon, authenticated;
grant select, insert, update, delete on table public.dashboard_users to service_role;
grant select, insert, update, delete on table public.dashboard_sessions to service_role;
grant select, insert, update, delete on table public.dashboard_server_access to service_role;

-- A signed-in user may only inspect its own identity and assigned servers.
grant select on table public.dashboard_users, public.dashboard_server_access to authenticated;
drop policy if exists "dashboard user reads own identity" on public.dashboard_users;
create policy "dashboard user reads own identity"
on public.dashboard_users for select to authenticated
using ((select auth.uid()) = auth_user_id);
drop policy if exists "dashboard user reads own server access" on public.dashboard_server_access;
create policy "dashboard user reads own server access"
on public.dashboard_server_access for select to authenticated
using ((select auth.uid()) = auth_user_id);

comment on table public.dashboard_users is
    'Private dashboard identity directory; written only by the backend.';
comment on table public.dashboard_sessions is
    'Private, revocable server-side session records for the Flask dashboard.';
