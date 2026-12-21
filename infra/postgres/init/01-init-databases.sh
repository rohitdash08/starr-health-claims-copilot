#!/usr/bin/env bash

# Stop immediately if initialization fails.
set -Eeuo pipefail

# Database suffixes and corresponding service names.
services=(
    identity
    claims
    documents
    policy
    adjudication
    integration
)

echo "Starting ClaimIQ database initialization."

# Verify all passwords before creating database objects.
for service in "${services[@]}"; do

    service_upper="${service^^}"

    app_password_key="${service_upper}_DB_APP_PASSWORD"
    migrator_password_key="${service_upper}_DB_MIGRATOR_PASSWORD"

    if [[ -z "${!app_password_key:-}" ]]; then
        echo "Missing application password for ${service}."
        exit 1
    fi

    if [[ -z "${!migrator_password_key:-}" ]]; then
        echo "Missing migration password for ${service}."
        exit 1
    fi

done

# Restrict access to administrative databases.
psql \
    --username "$POSTGRES_USER" \
    --dbname postgres \
    --set ON_ERROR_STOP=1 \
    --no-psqlrc <<'SQL'

REVOKE ALL ON DATABASE postgres FROM PUBLIC;
REVOKE ALL ON DATABASE template1 FROM PUBLIC;

SQL

for service in "${services[@]}"; do

    database="claimiq_${service}"

    owner_role="${service}_owner"
    app_role="${service}_app"
    migrator_role="${service}_migrator"

    service_upper="${service^^}"

    app_password_key="${service_upper}_DB_APP_PASSWORD"
    migrator_password_key="${service_upper}_DB_MIGRATOR_PASSWORD"

    # Pass credentials without embedding them in SQL source.
    export CLAIMIQ_APP_PASSWORD="${!app_password_key}"
    export CLAIMIQ_MIGRATOR_PASSWORD="${!migrator_password_key}"

    echo "Initializing database: ${database}"

    # --------------------------------------------------
    # Create roles and isolated database.
    # --------------------------------------------------

    psql \
        --username "$POSTGRES_USER" \
        --dbname postgres \
        --no-psqlrc \
        --set ON_ERROR_STOP=1 \
        --set database="$database" \
        --set owner_role="$owner_role" \
        --set app_role="$app_role" \
        --set migrator_role="$migrator_role" <<'SQL'

\getenv app_password CLAIMIQ_APP_PASSWORD
\getenv migrator_password CLAIMIQ_MIGRATOR_PASSWORD

-- Administrative owner without login privileges.
CREATE ROLE :"owner_role"
    NOLOGIN
    NOSUPERUSER
    NOCREATEDB
    NOCREATEROLE
    NOREPLICATION
    NOBYPASSRLS;

-- Application identity with restricted privileges.
CREATE ROLE :"app_role"
    LOGIN
    PASSWORD :'app_password'
    NOSUPERUSER
    NOCREATEDB
    NOCREATEROLE
    NOREPLICATION
    NOBYPASSRLS;

-- Dedicated identity for Alembic migrations.
CREATE ROLE :"migrator_role"
    LOGIN
    PASSWORD :'migrator_password'
    NOSUPERUSER
    NOCREATEDB
    NOCREATEROLE
    NOREPLICATION
    NOBYPASSRLS;

-- Create a database owned by its non-login owner.
CREATE DATABASE :"database"
    OWNER :"owner_role"
    TEMPLATE template0
    ENCODING 'UTF8';

-- Remove default connection and temporary table privileges.
REVOKE ALL ON DATABASE :"database" FROM PUBLIC;

-- Allow only the assigned login roles.
GRANT CONNECT ON DATABASE :"database"
    TO :"app_role", :"migrator_role";

SQL

    # --------------------------------------------------
    # Configure service-specific schema and permissions.
    # --------------------------------------------------

    psql \
        --username "$POSTGRES_USER" \
        --dbname "$database" \
        --no-psqlrc \
        --set ON_ERROR_STOP=1 \
        --set database="$database" \
        --set app_role="$app_role" \
        --set migrator_role="$migrator_role" <<'SQL'

-- Prevent public schema modification and implicit usage.
REVOKE ALL ON SCHEMA public FROM PUBLIC;

-- Migration role owns the service's application schema.
CREATE SCHEMA app AUTHORIZATION :"migrator_role";

-- Application can access, but cannot modify, the schema.
GRANT USAGE ON SCHEMA app TO :"app_role";

-- Automatically grant CRUD privileges on future tables
-- created by the migration role.
ALTER DEFAULT PRIVILEGES
    FOR ROLE :"migrator_role"
    IN SCHEMA app
    GRANT SELECT, INSERT, UPDATE, DELETE
    ON TABLES TO :"app_role";

-- Allow application use of generated sequence values.
ALTER DEFAULT PRIVILEGES
    FOR ROLE :"migrator_role"
    IN SCHEMA app
    GRANT USAGE, SELECT
    ON SEQUENCES TO :"app_role";

-- Prevent implicit public execution of future functions.
ALTER DEFAULT PRIVILEGES
    FOR ROLE :"migrator_role"
    REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;

-- Resolve application objects under the app schema.
ALTER ROLE :"app_role"
    IN DATABASE :"database"
    SET search_path = app, public;

ALTER ROLE :"migrator_role"
    IN DATABASE :"database"
    SET search_path = app, public;

-- Protect against abandoned transactions.
ALTER ROLE :"app_role"
    IN DATABASE :"database"
    SET idle_in_transaction_session_timeout = '60s';

-- Initial application query timeout.
ALTER ROLE :"app_role"
    IN DATABASE :"database"
    SET statement_timeout = '30s';

SQL

    # --------------------------------------------------
    # Enable vector storage only where required.
    # --------------------------------------------------

    if [[ "$service" == "policy" || "$service" == "documents" ]]; then

        echo "Enabling pgvector in ${database}"

        psql \
            --username "$POSTGRES_USER" \
            --dbname "$database" \
            --no-psqlrc \
            --set ON_ERROR_STOP=1 \
            --set app_role="$app_role" \
            --set migrator_role="$migrator_role" <<'SQL'

CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;

-- Allow access to extension types and operators.
GRANT USAGE ON SCHEMA public
    TO :"app_role", :"migrator_role";

SQL

    fi

    unset CLAIMIQ_APP_PASSWORD
    unset CLAIMIQ_MIGRATOR_PASSWORD

    echo "Successfully initialized ${database}"

done

echo "All six ClaimIQ databases initialized successfully."