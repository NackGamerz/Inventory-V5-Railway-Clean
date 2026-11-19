-- Inventory V5.0 STAGING: rename Manajemen -> Operator.
-- STOP: Run ONLY after a verified PostgreSQL backup and restore test.
-- Run against the intended STAGING database ONLY. This changes existing accounts.
-- This transaction is idempotent once the roles are migrated.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '30s';

-- The baseline schema uses users_role_check. Fail closed if it differs.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'users'::regclass
          AND conname = 'users_role_check'
          AND contype = 'c'
          AND pg_get_constraintdef(oid) LIKE '%Manajemen%'
    ) THEN
        IF EXISTS (
            SELECT 1 FROM pg_constraint
            WHERE conrelid = 'users'::regclass
              AND conname = 'users_role_check'
              AND contype = 'c'
              AND pg_get_constraintdef(oid) LIKE '%Operator%'
        ) THEN
            RAISE NOTICE 'Operator constraint already exists.';
        ELSE
            RAISE EXCEPTION 'Unexpected users_role_check definition. No changes applied.';
        END IF;
    END IF;
END $$;

-- Drop old constraint if present, only after above verification.
ALTER TABLE users DROP CONSTRAINT IF EXISTS users_role_check;
-- Force affected users to login again, preserving accounts and transaction history.
DELETE FROM sessions WHERE user_id IN (SELECT id FROM users WHERE role='Manajemen');
UPDATE users SET role='Operator' WHERE role='Manajemen';
ALTER TABLE users ADD CONSTRAINT users_role_check
    CHECK (role IN ('Developer','Admin','Operator'));
COMMIT;

-- Read-only verification:
-- SELECT role, count(*) FROM users GROUP BY role ORDER BY role;
-- SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint
-- WHERE conrelid = 'users'::regclass AND conname = 'users_role_check';
