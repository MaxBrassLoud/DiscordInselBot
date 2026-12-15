-- Run after deploying the new bot and installing wrapped.sql.
-- These detail tables cannot be recovered without a backup. Daily totals remain.
begin;
drop function if exists public.wrapped_apply_activity(jsonb, jsonb, jsonb, jsonb, jsonb);
drop table if exists public.wrapped_command_daily;
drop table if exists public.wrapped_user_channel_daily;
drop table if exists public.wrapped_user_hourly;
-- The primary key already covers this index.
drop index if exists public.idx_wrapped_user_daily_year;
commit;
