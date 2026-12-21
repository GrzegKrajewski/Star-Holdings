-- Privileges. The app connects as the database owner. Supabase's Data API roles (anon,
-- authenticated) and PUBLIC get nothing in our schemas.

DO $$
DECLARE r text;
BEGIN
    FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
            EXECUTE format('REVOKE ALL ON SCHEMA crm, app, audit FROM %I', r);
            EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA crm, app, audit FROM %I', r);
            EXECUTE format('REVOKE ALL ON ALL SEQUENCES IN SCHEMA crm, app, audit FROM %I', r);
            EXECUTE format('REVOKE ALL ON ALL FUNCTIONS IN SCHEMA crm, app, audit FROM %I', r);
        END IF;
    END LOOP;
END $$;

REVOKE ALL ON SCHEMA crm, app, audit FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA crm, app, audit FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA crm, app, audit FROM PUBLIC;
