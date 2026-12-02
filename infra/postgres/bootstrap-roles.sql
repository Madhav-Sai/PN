-- Run as a PostgreSQL administrator before applying the migrations.
DO $$
DECLARE
    group_name text;
BEGIN
    FOREACH group_name IN ARRAY ARRAY['sentinel_auth', 'sentinel_runtime', 'sentinel_worker'] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = group_name) THEN
            EXECUTE format(
                'CREATE ROLE %I NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS',
                group_name
            );
        ELSIF EXISTS (
            SELECT 1 FROM pg_roles
            WHERE rolname = group_name AND (
                rolcanlogin OR rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls
            )
        ) THEN
            RAISE EXCEPTION 'Unsafe privileges on PostgreSQL role %', group_name;
        END IF;
    END LOOP;
END
$$;
