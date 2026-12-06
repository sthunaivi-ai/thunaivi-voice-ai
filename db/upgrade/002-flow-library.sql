-- Upgrade an existing database to: a saved list of call flows ("Call flows" page), and
-- campaigns that follow a call flow. Run after 001. New installs do not need this.
--   docker compose exec -T db psql -U postgres -d voiceagent < db/upgrade/002-flow-library.sql
-- Safe to run twice.

BEGIN;

CREATE TABLE IF NOT EXISTS flows (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    name        text NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
    data        jsonb NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (business_id, id)
);
ALTER TABLE flows ENABLE ROW LEVEL SECURITY;
ALTER TABLE flows FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON flows;
CREATE POLICY tenant_isolation ON flows
    USING (business_id = current_business_id()) WITH CHECK (business_id = current_business_id());
GRANT SELECT, INSERT, UPDATE, DELETE ON flows TO app_user;

ALTER TABLE agents ADD COLUMN IF NOT EXISTS flow_id uuid;
ALTER TABLE agents DROP CONSTRAINT IF EXISTS agents_flow_fk;
ALTER TABLE agents ADD CONSTRAINT agents_flow_fk FOREIGN KEY (business_id, flow_id)
    REFERENCES flows (business_id, id) ON DELETE SET NULL (flow_id);

ALTER TABLE campaigns ADD COLUMN IF NOT EXISTS flow_id uuid;
ALTER TABLE campaigns DROP CONSTRAINT IF EXISTS campaigns_flow_fk;
ALTER TABLE campaigns ADD CONSTRAINT campaigns_flow_fk FOREIGN KEY (business_id, flow_id)
    REFERENCES flows (business_id, id) ON DELETE RESTRICT;

-- Move each agent's single saved flow (agents.flow, from 001) into the new list.
DO $$
DECLARE a record; new_id uuid;
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns
                WHERE table_name = 'agents' AND column_name = 'flow') THEN
        FOR a IN EXECUTE 'SELECT id, business_id, flow FROM agents WHERE flow IS NOT NULL' LOOP
            INSERT INTO flows (business_id, name, data)
            VALUES (a.business_id, 'Incoming calls', a.flow) RETURNING id INTO new_id;
            UPDATE agents SET flow_id = new_id WHERE id = a.id;
        END LOOP;
        ALTER TABLE agents DROP COLUMN flow;
    END IF;
END $$;

COMMIT;
