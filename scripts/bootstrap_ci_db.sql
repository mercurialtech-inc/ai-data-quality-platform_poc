BEGIN;

-- Safety guard: only initialize the intended CI database.
DO $$
BEGIN
    IF current_database() <> 'ai_dq_test'
       OR current_user <> 'ci_admin' THEN
        RAISE EXCEPTION 'Invalid CI database or administrator';
    END IF;
END $$;

-- Enable extensions required by document persistence.
CREATE EXTENSION IF NOT EXISTS vector;

CREATE EXTENSION IF NOT EXISTS btree_gist;

-- Create separate migration and application roles.
CREATE ROLE ai_dq_migrator
    LOGIN PASSWORD 'ci_migrator_password';

CREATE ROLE ai_dq_user
    LOGIN PASSWORD 'ci_password';

-- Create application schema owned by the migration role.
CREATE SCHEMA dq AUTHORIZATION ai_dq_migrator;

-- Allow both roles to connect to the test database.
GRANT CONNECT ON DATABASE ai_dq_test
    TO ai_dq_migrator, ai_dq_user;

-- Allow the application user to access the schema.
GRANT USAGE ON SCHEMA dq TO ai_dq_user;

COMMIT;