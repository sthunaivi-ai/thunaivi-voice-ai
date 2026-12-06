-- Upgrade an existing database to: calls made by a person with the dashboard's Call button.
-- Run after 001 and 002. New installs do not need this. Safe to run twice.
--   docker compose exec -T db psql -U postgres -d voiceagent < db/upgrade/003-manual-calls.sql

BEGIN;

ALTER TABLE calls DROP CONSTRAINT IF EXISTS calls_direction_check;
ALTER TABLE calls ADD CONSTRAINT calls_direction_check
    CHECK (direction IN ('inbound', 'outbound', 'manual'));
CREATE INDEX IF NOT EXISTS calls_asterisk_id_idx ON calls (asterisk_id);

COMMIT;
