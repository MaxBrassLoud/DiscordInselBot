-- Einmalig vor dem Start der neuen Bot-Version ausführen.
ALTER TABLE public.applications
    ADD COLUMN IF NOT EXISTS updated_at timestamptz,
    ADD COLUMN IF NOT EXISTS channel_closed_at timestamptz,
    ADD COLUMN IF NOT EXISTS channel_closed_by text,
    ADD COLUMN IF NOT EXISTS close_notice_attempted_at timestamptz;

UPDATE public.applications
SET updated_at = COALESCE(updated_at, closed_at, created_at, now())
WHERE updated_at IS NULL;

ALTER TABLE public.applications
    ALTER COLUMN updated_at SET DEFAULT now(),
    ALTER COLUMN updated_at SET NOT NULL;

CREATE OR REPLACE FUNCTION public.touch_application_updated_at()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS application_updated_at ON public.applications;
CREATE TRIGGER application_updated_at BEFORE UPDATE ON public.applications
FOR EACH ROW EXECUTE FUNCTION public.touch_application_updated_at();

CREATE INDEX IF NOT EXISTS idx_applications_channel_id
    ON public.applications (channel_id);

CREATE TABLE IF NOT EXISTS public.application_transcripts (
    server_id text NOT NULL,
    app_id integer NOT NULL,
    channel_id text NOT NULL,
    html text NOT NULL,
    saved_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (server_id, app_id),
    FOREIGN KEY (server_id, app_id)
        REFERENCES public.applications (server_id, app_id) ON DELETE CASCADE
);

ALTER TABLE public.application_transcripts ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.application_transcripts FROM anon, authenticated;
GRANT ALL ON public.application_transcripts TO service_role;
