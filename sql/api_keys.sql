-- sql/api_keys.sql
CREATE TABLE IF NOT EXISTS public.api_keys (
    id           BIGSERIAL PRIMARY KEY,
    key_hash     TEXT NOT NULL UNIQUE,      -- SHA-256 Hash des Keys (nie den Key selbst speichern!)
    label        TEXT,                       -- z.B. "Insel Website", "Monitoring"
    guild_id     TEXT,                       -- optional: nur für einen Server gültig
    scopes       TEXT NOT NULL DEFAULT 'users.read',  -- Komma-separiert
    enabled      BOOLEAN NOT NULL DEFAULT TRUE,
    rate_limit   INTEGER NOT NULL DEFAULT 60,          -- Anfragen pro Minute
    last_used_at TIMESTAMPTZ,
    created_by   TEXT,
    created_at   TIMESTAMPTZ DEFAULT now(),
    expires_at   TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_api_keys_hash ON public.api_keys (key_hash) WHERE enabled = TRUE;

-- API-Schlüssel werden ausschließlich vom Backend verwaltet.
ALTER TABLE public.api_keys ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.api_keys FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.api_keys TO service_role;

DO $$
DECLARE
    id_sequence text := pg_get_serial_sequence('public.api_keys', 'id');
BEGIN
    IF id_sequence IS NOT NULL THEN
        EXECUTE format('REVOKE ALL ON SEQUENCE %s FROM PUBLIC, anon, authenticated', id_sequence);
        EXECUTE format('GRANT USAGE, SELECT ON SEQUENCE %s TO service_role', id_sequence);
    END IF;
END;
$$;
