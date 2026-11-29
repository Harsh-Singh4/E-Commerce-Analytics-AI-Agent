-- Apply to ecommerce_demo as the database owner.
BEGIN;

SELECT pg_advisory_xact_lock(20250107);

DO $$
BEGIN
    IF current_database() <> 'ecommerce_demo' THEN
        RAISE EXCEPTION 'Apply this script to ecommerce_demo';
    END IF;

    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'ecommerce_reader') THEN
        CREATE ROLE ecommerce_reader;
    END IF;

    IF EXISTS (
        SELECT FROM pg_auth_members
        WHERE member = 'ecommerce_reader'::regrole
    ) THEN
        RAISE EXCEPTION 'ecommerce_reader must not be a member of another role';
    END IF;
END
$$;

ALTER ROLE ecommerce_reader
    WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT;
ALTER ROLE ecommerce_reader IN DATABASE ecommerce_demo SET default_transaction_read_only = on;
ALTER ROLE ecommerce_reader IN DATABASE ecommerce_demo SET search_path = pg_catalog, analytics;

REVOKE CONNECT, TEMPORARY ON DATABASE ecommerce_demo FROM PUBLIC;
REVOKE ALL ON DATABASE ecommerce_demo FROM ecommerce_reader;
GRANT CONNECT ON DATABASE ecommerce_demo TO ecommerce_reader;

REVOKE ALL ON SCHEMA analytics FROM PUBLIC, ecommerce_reader;
GRANT USAGE ON SCHEMA analytics TO ecommerce_reader;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC, ecommerce_reader;
REVOKE ALL ON ALL TABLES IN SCHEMA analytics FROM PUBLIC, ecommerce_reader;
GRANT SELECT ON analytics.paid_orders, analytics.paid_order_lines TO ecommerce_reader;

COMMIT;
