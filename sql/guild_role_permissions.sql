-- Backend-only, per-guild grants. Run in the Supabase SQL editor.
create table if not exists public.guild_role_permissions (
    guild_id text not null,
    role_id text not null,
    permissions jsonb not null default '[]'::jsonb
        check (jsonb_typeof(permissions) = 'array'),
    updated_by text not null,
    updated_at timestamptz not null default now(),
    primary key (guild_id, role_id)
);

alter table public.guild_role_permissions enable row level security;
revoke all on table public.guild_role_permissions from anon, authenticated;
grant select, insert, update, delete on table public.guild_role_permissions to service_role;
