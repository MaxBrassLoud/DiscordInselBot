
-- Exact URL grants preserve query strings and fragments. Empty user_id means server-wide.
CREATE TABLE IF NOT EXISTS public.link_protection_exact_allow (
    server_id TEXT NOT NULL,
    user_id TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (server_id, user_id, url)
);
ALTER TABLE public.link_protection_exact_allow ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.link_protection_exact_allow FROM anon, authenticated;
GRANT ALL ON TABLE public.link_protection_exact_allow TO service_role;
