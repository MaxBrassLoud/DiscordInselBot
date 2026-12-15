-- Vor dem Bot-Start einmal in Supabase ausführen. Wiederholbar.
-- Ein Eintrag pro Discord-Mitglied, auch bei mehreren verknüpften Kanälen.
CREATE TABLE IF NOT EXISTS public.stream_live_nicknames (
    guild_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    original_nick TEXT,
    applied_nick TEXT NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);

-- Nur das Bot-Backend mit service_role soll diese Daten lesen und ändern.
ALTER TABLE public.stream_live_nicknames ENABLE ROW LEVEL SECURITY;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.stream_live_nicknames TO service_role;
