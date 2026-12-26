-- run_scope.sql pins existing tables to the service login at provisioning.
-- An upgrade on a provisioned cluster must cover the new tables as well.
DO $$
DECLARE
    relation_name text;
    pinned boolean;
BEGIN
    SELECT EXISTS(
        SELECT FROM pg_catalog.pg_policy
        WHERE polrelid='growth.player'::regclass AND polname='pinned_run' AND NOT polpermissive
    ) INTO pinned;
    IF pinned IS DISTINCT FROM (to_regclass('da2_endpoint.business_grant') IS NOT NULL) THEN
        RAISE EXCEPTION 'inconsistent growth run pin';
    END IF;
    -- On a new database the endpoint is provisioned later, after all domains.
    IF NOT pinned THEN
        RETURN;
    END IF;
    FOREACH relation_name IN ARRAY ARRAY[
        'makina_goal_hint', 'makina_visit', 'makina_visit_event',
        'makina_setting', 'equipped_item', 'personal_memory', 'practice_checklist',
        'makina_review', 'makina_send_intent', 'makina_progress'
    ] LOOP
        -- Preserve policies already installed by run_scope on a new or
        -- partially upgraded cluster. Release verification checks their shape.
        IF EXISTS (SELECT FROM pg_catalog.pg_policy
                   WHERE polrelid=format('growth.%I', relation_name)::regclass AND polname='pinned_run') THEN
            CONTINUE;
        END IF;
        EXECUTE format(
            'CREATE POLICY pinned_run ON growth.%I AS RESTRICTIVE TO da2_growth_app
                USING (run_id=(SELECT da2_endpoint.authorized_run()))
                WITH CHECK (run_id=(SELECT da2_endpoint.authorized_run()))', relation_name);
    END LOOP;
END $$;
