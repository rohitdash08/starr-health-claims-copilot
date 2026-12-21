#!/usr/bin/env bash

set -Eeuo pipefail

services=(
    identity
    claims
    documents
    policy
    adjudication
    integration
)

passed=0
failed=0

pass_check() {
    echo "[PASS] $1"
    passed=$((passed + 1))
}

fail_check() {
    echo "[FAIL] $1"
    failed=$((failed + 1))
}

# Connect through TCP to exercise password authentication.
run_query() {
    local username="$1"
    local password="$2"
    local database="$3"
    local statement="$4"

    PGPASSWORD="$password" PGCONNECT_TIMEOUT=5 \
        psql \
            --host 127.0.0.1 \
            --username "$username" \
            --dbname "$database" \
            --no-psqlrc \
            --no-password \
            --set ON_ERROR_STOP=1 \
            --tuples-only \
            --no-align \
            --quiet \
            --command "$statement"
}

echo "Starting ClaimIQ PostgreSQL verification."

for service in "${services[@]}"; do

    database="claimiq_${service}"

    app_role="${service}_app"
    migrator_role="${service}_migrator"

    service_upper="${service^^}"

    app_key="${service_upper}_DB_APP_PASSWORD"
    migrator_key="${service_upper}_DB_MIGRATOR_PASSWORD"

    app_password="${!app_key}"
    migrator_password="${!migrator_key}"

    echo ""
    echo "Checking ${database}"

    # 1. Verify application login.
    if run_query \
        "$app_role" "$app_password" "$database" \
        "SELECT 1;" > /dev/null; then

        pass_check "$app_role can access its database"

    else
        fail_check "$app_role cannot access its database"
        continue
    fi

    # 2. Verify migration login.
    if run_query \
        "$migrator_role" "$migrator_password" "$database" \
        "SELECT 1;" > /dev/null; then

        pass_check "$migrator_role can access its database"

    else
        fail_check "$migrator_role cannot access its database"
        continue
    fi

    # 3. Verify migration role can create application tables.
    if run_query \
        "$migrator_role" "$migrator_password" "$database" \
        "BEGIN;
         CREATE TABLE app._claimiq_permission_probe (
             id BIGSERIAL PRIMARY KEY,
             value TEXT NOT NULL
         );
         ROLLBACK;" > /dev/null; then

        pass_check "$migrator_role can create tables"

    else
        fail_check "$migrator_role cannot create tables"
    fi

    # 4. Verify application cannot create tables.
    # Verify that application DDL fails specifically
    # because of insufficient schema privileges.

    if error_message=$(run_query \
        "$app_role" "$app_password" "$database" \
        "BEGIN;
         CREATE TABLE app._claimiq_forbidden_probe (id INT);
         ROLLBACK;" 2>&1); then

        fail_check "$app_role unexpectedly has CREATE privileges"

    elif [[ "$error_message" == *"permission denied for schema app"* ]]; then

        pass_check "$app_role cannot create tables"

    else
        fail_check "Unexpected CREATE TABLE verification error"
    fi

    # Verify real application CRUD permissions.
    # Use a unique verification table to avoid naming conflicts.

    test_table="permission_probe_${BASHPID}_${RANDOM}"

    if run_query \
        "$migrator_role" "$migrator_password" "$database" \
        "CREATE TABLE app.${test_table} (
            id BIGSERIAL PRIMARY KEY,
            value TEXT NOT NULL
        );" > /dev/null; then

        pass_check "$migrator_role created verification table"

    else
        fail_check "$migrator_role could not create verification table"
        continue
    fi

    # Verify INSERT and automatic sequence generation.
    if inserted_id=$(run_query \
        "$app_role" "$app_password" "$database" \
        "INSERT INTO app.${test_table} (value)
         VALUES ('claim-created')
         RETURNING id;") && [[ "$inserted_id" == "1" ]]; then

        pass_check "$app_role can insert records and use sequences"

    else
        fail_check "$app_role cannot insert records"
    fi

    # Verify SELECT.
    if selected_value=$(run_query \
        "$app_role" "$app_password" "$database" \
        "SELECT value FROM app.${test_table}
         WHERE id = 1;") && [[ "$selected_value" == "claim-created" ]]; then

        pass_check "$app_role can read records"

    else
        fail_check "$app_role cannot read records"
    fi

    # Verify UPDATE.
    if updated_value=$(run_query \
        "$app_role" "$app_password" "$database" \
        "UPDATE app.${test_table}
         SET value = 'claim-updated'
         WHERE id = 1
         RETURNING value;") && [[ "$updated_value" == "claim-updated" ]]; then

        pass_check "$app_role can update records"

    else
        fail_check "$app_role cannot update records"
    fi

    # Verify application cannot truncate tables.
    if error_message=$(run_query \
        "$app_role" "$app_password" "$database" \
        "BEGIN;
         TRUNCATE TABLE app.${test_table};
         ROLLBACK;" 2>&1); then

        fail_check "$app_role unexpectedly has TRUNCATE privileges"

    elif [[ "$error_message" == *"permission denied for table"* ]]; then

        pass_check "$app_role cannot truncate tables"

    else
        fail_check "Unexpected TRUNCATE verification error"
    fi

    # Verify application cannot drop tables.
    if error_message=$(run_query \
        "$app_role" "$app_password" "$database" \
        "BEGIN;
         DROP TABLE app.${test_table};
         ROLLBACK;" 2>&1); then

        fail_check "$app_role unexpectedly dropped a table"

    elif [[ "$error_message" == *"must be owner"* ]]; then

        pass_check "$app_role cannot drop tables"

    else
        fail_check "Unexpected DROP TABLE verification error"
    fi

    # Verify DELETE.
    if deleted_id=$(run_query \
        "$app_role" "$app_password" "$database" \
        "DELETE FROM app.${test_table}
         WHERE id = 1
         RETURNING id;") && [[ "$deleted_id" == "1" ]]; then

        pass_check "$app_role can delete records"

    else
        fail_check "$app_role cannot delete records"
    fi

    # Remove the verification table using the migration identity.
    if run_query \
        "$migrator_role" "$migrator_password" "$database" \
        "DROP TABLE app.${test_table};" > /dev/null; then

        pass_check "$migrator_role removed verification table"

    else
        fail_check "$migrator_role could not remove verification table"
    fi

    # 5. Verify every other service database rejects access.
    for other_service in "${services[@]}"; do

        if [[ "$service" == "$other_service" ]]; then
            continue
        fi

        other_database="claimiq_${other_service}"

        if error_message=$(
            run_query \
                "$app_role" "$app_password" "$other_database" \
                "SELECT 1;" 2>&1
        ); then

            fail_check "$app_role accessed $other_database"

        elif [[ "$error_message" == *"permission denied for database"* ]]; then

            pass_check "$app_role denied access to $other_database"

        else
            fail_check "Unexpected connection error for $other_database"
        fi

        # Verify that migration users are also isolated.
        if error_message=$(run_query \
            "$migrator_role" \
            "$migrator_password" \
            "$other_database" \
            "SELECT 1;" 2>&1); then

            fail_check "$migrator_role accessed $other_database"

        elif [[ "$error_message" == *"permission denied for database"* ]]; then

            pass_check "$migrator_role denied access to $other_database"

        else
            fail_check "Unexpected migration connection error for $other_database"
        fi

    done

    # 6. Verify extension placement.
    vector_installed=$(
        run_query \
            "$app_role" "$app_password" "$database" \
            "SELECT COUNT(*) FROM pg_extension WHERE extname = 'vector';"
    )

    if [[ "$service" == "policy" || "$service" == "documents" ]]; then

        if [[ "$vector_installed" == "1" ]]; then
            pass_check "pgvector installed in $database"
        else
            fail_check "pgvector missing in $database"
        fi

        # 7. Verify cosine similarity through pgvector.
        if similarity=$(
            run_query \
                "$app_role" "$app_password" "$database" \
                "SELECT 1 - ('[1,0,0]'::vector <=> '[1,0,0]'::vector);"
        ) && [[ "$similarity" == "1" ]]; then

            pass_check "Vector similarity works in $database"

        else
            fail_check "Vector similarity failed in $database"
        fi

        # Verify actual vector storage and nearest-neighbor retrieval.
        vector_table="vector_probe_${BASHPID}_${RANDOM}"

        if run_query \
            "$migrator_role" "$migrator_password" "$database" \
            "CREATE TABLE app.${vector_table} (
                id BIGSERIAL PRIMARY KEY,
                clause TEXT NOT NULL,
                embedding vector(3) NOT NULL
            );" > /dev/null; then

            pass_check "Vector table creation works in $database"

            if run_query \
                "$app_role" "$app_password" "$database" \
                "INSERT INTO app.${vector_table}
                    (clause, embedding)
                 VALUES
                    ('Room rent', '[1,0,0]'),
                    ('Co-payment', '[0,1,0]'),
                    ('Waiting period', '[0,0,1]');" > /dev/null; then

                pass_check "Vector insertion works in $database"

            else
                fail_check "Vector insertion failed in $database"
            fi

            if nearest_clause=$(run_query \
                "$app_role" "$app_password" "$database" \
                "SELECT clause
                 FROM app.${vector_table}
                 ORDER BY embedding <=> '[0.95,0.05,0]'::vector
                 LIMIT 1;") && [[ "$nearest_clause" == "Room rent" ]]; then

                pass_check "Nearest-neighbor retrieval works in $database"

            else
                fail_check "Nearest-neighbor retrieval failed in $database"
            fi

            if run_query \
                "$migrator_role" "$migrator_password" "$database" \
                "DROP TABLE app.${vector_table};" > /dev/null; then

                pass_check "Vector verification table removed from $database"

            else
                fail_check "Vector verification cleanup failed in $database"
            fi

        else
            fail_check "Vector table creation failed in $database"
        fi

    else

        if [[ "$vector_installed" == "0" ]]; then
            pass_check "pgvector absent from $database"
        else
            fail_check "Unexpected pgvector installation in $database"
        fi

    fi

done

echo ""
echo "=========================================="
echo "ClaimIQ infrastructure verification"
echo "Passed: $passed"
echo "Failed: $failed"
echo "=========================================="

if [[ "$failed" -gt 0 ]]; then
    exit 1
fi

echo "PostgreSQL verification completed successfully."