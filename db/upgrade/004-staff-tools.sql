-- Upgrade an existing database to: do-not-call list, holidays, call notes, messages marked done,
-- each login's own phone, alerts, staff 0+number calls saved, and closing calls stuck "In progress".
-- Run after 001, 002 and 003. New installs do not need this. Safe to run twice:
--   docker compose exec -T db psql -U postgres -d voiceagent < db/upgrade/004-staff-tools.sql

BEGIN;

ALTER TABLE businesses ADD COLUMN IF NOT EXISTS notify_email text;
ALTER TABLE businesses ADD COLUMN IF NOT EXISTS notify_webhook text;
ALTER TABLE businesses DROP CONSTRAINT IF EXISTS businesses_notify_email_check;
ALTER TABLE businesses ADD CONSTRAINT businesses_notify_email_check
    CHECK (notify_email ~ '^[^@\s]+@[^@\s]+\.[^@\s]+$');
ALTER TABLE businesses DROP CONSTRAINT IF EXISTS businesses_notify_webhook_check;
ALTER TABLE businesses ADD CONSTRAINT businesses_notify_webhook_check CHECK (notify_webhook ~ '^https://');

ALTER TABLE calls ADD COLUMN IF NOT EXISTS notes text;
ALTER TABLE calls ADD COLUMN IF NOT EXISTS done_at timestamptz;
CREATE INDEX IF NOT EXISTS calls_business_id_caller_idx ON calls (business_id, caller);

ALTER TABLE users ADD COLUMN IF NOT EXISTS phone text;
ALTER TABLE users DROP CONSTRAINT IF EXISTS users_phone_check;
ALTER TABLE users ADD CONSTRAINT users_phone_check CHECK (phone ~ '^\+?[0-9]{2,15}$');

CREATE TABLE IF NOT EXISTS do_not_call (
    business_id uuid NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    phone       text NOT NULL,
    reason      text,
    created_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (business_id, phone)
);
CREATE TABLE IF NOT EXISTS closed_days (
    business_id uuid NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    day         date NOT NULL,
    note        text NOT NULL DEFAULT '',
    PRIMARY KEY (business_id, day)
);
ALTER TABLE do_not_call ENABLE ROW LEVEL SECURITY;
ALTER TABLE do_not_call FORCE ROW LEVEL SECURITY;
ALTER TABLE closed_days ENABLE ROW LEVEL SECURITY;
ALTER TABLE closed_days FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON do_not_call;
CREATE POLICY tenant_isolation ON do_not_call
    USING (business_id = current_business_id()) WITH CHECK (business_id = current_business_id());
DROP POLICY IF EXISTS tenant_isolation ON closed_days;
CREATE POLICY tenant_isolation ON closed_days
    USING (business_id = current_business_id()) WITH CHECK (business_id = current_business_id());
GRANT SELECT, INSERT, UPDATE, DELETE ON do_not_call, closed_days TO app_user;

-- Campaign calls skip the do-not-call list and holidays (the date is a new argument).
DROP FUNCTION IF EXISTS claim_due_contact(time);
CREATE OR REPLACE FUNCTION claim_due_contact(p_local_time time, p_local_date date)
RETURNS TABLE (contact_id uuid, business_id uuid, phone text, asterisk_id text,
               max_concurrent_calls int)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
#variable_conflict use_column
BEGIN
    UPDATE campaign_contacts SET status = 'pending', updated_at = now()
     WHERE status = 'calling' AND updated_at < now() - interval '5 minutes';
    UPDATE campaign_contacts SET status = 'done', result = COALESCE(result, 'call interrupted'),
           updated_at = now()
     WHERE status = 'answered' AND updated_at < now() - interval '30 minutes';
    UPDATE campaign_contacts cc SET status = 'do_not_call', updated_at = now(),
           result = COALESCE(cc.result || ' · ', '') || 'On your do-not-call list'
     WHERE cc.status = 'pending' AND EXISTS (
           SELECT 1 FROM do_not_call d WHERE d.business_id = cc.business_id AND d.phone = cc.phone);
    UPDATE campaigns cp SET status = 'finished'
     WHERE cp.status = 'running' AND NOT EXISTS (
           SELECT 1 FROM campaign_contacts x
            WHERE x.campaign_id = cp.id AND x.status IN ('pending', 'calling', 'answered'));

    RETURN QUERY
    WITH next AS (
        SELECT cc.id
          FROM campaign_contacts cc JOIN campaigns cp ON cp.id = cc.campaign_id
         WHERE cc.status = 'pending' AND cc.next_attempt_at <= now()
           AND cp.status = 'running'
           AND p_local_time >= cp.window_start AND p_local_time < cp.window_end
           AND ((cp.window_start = '00:00' AND cp.window_end >= '23:59')
                OR NOT EXISTS (SELECT 1 FROM closed_days h
                                WHERE h.business_id = cp.business_id AND h.day = p_local_date))
           AND (SELECT count(*) FROM campaign_contacts x
                 WHERE x.campaign_id = cp.id AND x.status IN ('calling', 'answered')) < cp.max_parallel
         ORDER BY cc.next_attempt_at
         LIMIT 1
         FOR UPDATE OF cc SKIP LOCKED
    )
    UPDATE campaign_contacts cc
       SET status = 'calling', attempts = cc.attempts + 1,
           asterisk_id = gen_random_uuid()::text, updated_at = now()
      FROM next, businesses b
     WHERE cc.id = next.id AND b.id = cc.business_id
    RETURNING cc.id, cc.business_id, cc.phone, cc.asterisk_id, b.max_concurrent_calls;
END
$$;
REVOKE ALL ON FUNCTION claim_due_contact(time, date) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION claim_due_contact(time, date) TO app_user;

CREATE OR REPLACE FUNCTION close_stale_calls(p_ai_minutes int)
RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE ai int; manual int;
BEGIN
    UPDATE calls SET outcome = COALESCE(outcome, 'ended_unknown'), ended_at = now()
     WHERE ended_at IS NULL AND direction <> 'manual'
       AND started_at < now() - make_interval(mins => p_ai_minutes);
    GET DIAGNOSTICS ai = ROW_COUNT;
    UPDATE calls SET outcome = 'manual_unknown', ended_at = now()
     WHERE outcome IS NULL AND direction = 'manual' AND started_at < now() - interval '65 minutes';
    GET DIAGNOSTICS manual = ROW_COUNT;
    RETURN ai + manual;
END
$$;
REVOKE ALL ON FUNCTION close_stale_calls(int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION close_stale_calls(int) TO app_user;

-- Sessions now also return the login's own phone.
DROP FUNCTION IF EXISTS auth_session(text);
CREATE FUNCTION auth_session(p_token_hash text)
RETURNS TABLE (user_id uuid, email text, role text, business_id uuid, csrf text, phone text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    SELECT u.id, u.email, u.role, COALESCE(u.business_id, s.acting_business_id), s.csrf, u.phone
    FROM sessions s JOIN users u ON u.id = s.user_id
    WHERE s.token_hash = p_token_hash AND s.expires_at > now()
$$;
REVOKE ALL ON FUNCTION auth_session(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_session(text) TO app_user;

CREATE OR REPLACE FUNCTION auth_set_phone(p_user uuid, p_phone text)
RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = public AS $$
    UPDATE users SET phone = NULLIF(p_phone, '') WHERE id = p_user;
$$;
REVOKE ALL ON FUNCTION auth_set_phone(uuid, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_set_phone(uuid, text) TO app_user;

CREATE OR REPLACE FUNCTION staff_business(p_phone text)
RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    SELECT CASE WHEN count(DISTINCT b) = 1 THEN (array_agg(b))[1] END
    FROM (SELECT business_id AS b FROM users WHERE phone = p_phone AND business_id IS NOT NULL
          UNION ALL
          SELECT business_id FROM agents WHERE transfer_number = p_phone) x
$$;
REVOKE ALL ON FUNCTION staff_business(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION staff_business(text) TO app_user;

COMMIT;
