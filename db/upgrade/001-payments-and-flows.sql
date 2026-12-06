-- Upgrade an existing database to: payment reminder campaigns + drag-and-drop call flows.
-- New installs do not need this (db/init already has it). Run once:
--   docker compose exec -T db psql -U postgres -d voiceagent < db/upgrade/001-payments-and-flows.sql

BEGIN;

-- (the flows themselves are in a table of their own: run 002 after this)
ALTER TABLE agents ADD COLUMN IF NOT EXISTS flow_on boolean NOT NULL DEFAULT false;
ALTER TABLE calls ADD COLUMN IF NOT EXISTS answers jsonb;

ALTER TABLE campaigns ADD COLUMN IF NOT EXISTS kind text NOT NULL DEFAULT 'general'
    CHECK (kind IN ('general', 'payment'));
ALTER TABLE campaigns ADD COLUMN IF NOT EXISTS pay_days int[] NOT NULL DEFAULT '{}';
ALTER TABLE campaigns ADD COLUMN IF NOT EXISTS pay_how text;
ALTER TABLE campaigns DROP CONSTRAINT IF EXISTS campaigns_payment_rules;   -- safe to run twice
ALTER TABLE campaigns ADD CONSTRAINT campaigns_payment_rules
    CHECK (kind <> 'payment' OR (window_start >= '08:00' AND window_end <= '19:00'
                                 AND cardinality(pay_days) BETWEEN 1 AND 10));

ALTER TABLE campaign_contacts ADD COLUMN IF NOT EXISTS amount numeric(12,2) CHECK (amount > 0);
ALTER TABLE campaign_contacts ADD COLUMN IF NOT EXISTS due_date date;
ALTER TABLE campaign_contacts ADD COLUMN IF NOT EXISTS stage int NOT NULL DEFAULT 1;
ALTER TABLE campaign_contacts ADD COLUMN IF NOT EXISTS pay_status text
    CHECK (pay_status IN ('paid', 'promised', 'cannot_pay', 'dispute', 'not_available'));
ALTER TABLE campaign_contacts ADD COLUMN IF NOT EXISTS promise_date date;

COMMIT;
