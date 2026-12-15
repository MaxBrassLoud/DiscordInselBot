-- Apply after dashboard_rls.sql on existing installations.
-- Grant sequence USAGE for dashboard-writable tables with generated IDs.
-- Table privileges and RLS policies remain unchanged.
begin;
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
commit;
