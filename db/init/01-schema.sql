-- Voice agent platform: multi-tenant schema (one row set per business).
-- Every tenant table carries business_id and is protected by Row-Level Security:
-- the app sets `app.business_id` per transaction and can only see that business's rows.

CREATE TABLE businesses (
    id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name                 text NOT NULL,
    plan                 text NOT NULL DEFAULT 'pilot',
    max_concurrent_calls int  NOT NULL DEFAULT 2 CHECK (max_concurrent_calls > 0),
    -- Alerts for new messages and bookings (see app/voiceagent/notify.py).
    notify_email         text CHECK (notify_email ~ '^[^@\s]+@[^@\s]+\.[^@\s]+$'),
    notify_webhook       text CHECK (notify_webhook ~ '^https://'),
    created_at           timestamptz NOT NULL DEFAULT now()
);

-- Call flows drawn in the dashboard's flow builder (see app/voiceagent/flow.py). A business can
-- save many: one may answer incoming calls (agents.flow_id), others are used by campaigns
-- (campaigns.flow_id).
CREATE TABLE flows (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    name        text NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
    data        jsonb NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (business_id, id)        -- lets other tables require a flow of the same business
);

-- One AI receptionist configuration. A business can have several (e.g. sales, support).
CREATE TABLE agents (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id     uuid NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    name            text NOT NULL,
    language        text NOT NULL DEFAULT 'ta',
    greeting        text NOT NULL,          -- spoken immediately when the call connects
    instructions    text NOT NULL,          -- business facts + how the agent should behave
    voice           text NOT NULL DEFAULT 'ta_IN-google-medium',
    voice_speaker   int,                    -- speaker id for multi-speaker voices
    transfer_number text CHECK (transfer_number ~ '^\+?[0-9]{2,15}$'),  -- human fallback
    -- Optional keypad menu, spoken instead of the greeting. Example:
    -- {"menu": "...press 1 for booking, 2 for the owner...",
    --  "options": {"1": {"say": "...", "note": "Caller wants a booking"},
    --              "2": {"say": "Connecting you...", "transfer": "1002"}}}
    ivr             jsonb,
    -- Optional call flow for incoming calls. When flow_on is true, incoming calls follow it
    -- instead of the greeting and keypad menu.
    flow_id         uuid,
    flow_on         boolean NOT NULL DEFAULT false,
    created_at      timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT agents_flow_fk FOREIGN KEY (business_id, flow_id)
        REFERENCES flows (business_id, id) ON DELETE SET NULL (flow_id)
);

-- Anything that can be booked: a technician visit, a table, a stylist, a doctor, a site visit...
-- hours: opening slots per weekday, e.g. {"mon": [["10:00","13:00"],["14:00","18:00"]], "sun": []}
CREATE TABLE resources (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id  uuid NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    name         text NOT NULL,
    slot_minutes int  NOT NULL DEFAULT 60 CHECK (slot_minutes BETWEEN 5 AND 480),
    capacity     int  NOT NULL DEFAULT 1 CHECK (capacity > 0),   -- bookings allowed per slot
    hours        jsonb NOT NULL DEFAULT '{}'::jsonb,
    active       boolean NOT NULL DEFAULT true,
    created_at   timestamptz NOT NULL DEFAULT now()
);

-- Which incoming number reaches which business and agent.
CREATE TABLE phone_numbers (
    number      text PRIMARY KEY,           -- as Asterisk sees it: '100' (test) or '+914412345678'
    business_id uuid NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    agent_id    uuid NOT NULL REFERENCES agents(id) ON DELETE CASCADE
);

CREATE TABLE calls (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    agent_id    uuid REFERENCES agents(id) ON DELETE SET NULL,
    -- manual = a person called the customer with the dashboard's Call button (no AI)
    direction   text NOT NULL DEFAULT 'inbound'
                CONSTRAINT calls_direction_check CHECK (direction IN ('inbound', 'outbound', 'manual')),
    number      text,                       -- business number that was called
    caller      text,                       -- customer's number
    asterisk_id text,
    started_at  timestamptz NOT NULL DEFAULT now(),
    ended_at    timestamptz,
    outcome     text,                       -- e.g. completed, message_taken, busy, timeout
    message     jsonb,                      -- filled by the take_message tool
    answers     jsonb,                      -- answers to a call flow's questions [{"label", "answer"}]
    transcript  jsonb NOT NULL DEFAULT '[]'::jsonb,
    notes       text,                       -- written by staff in the dashboard
    done_at     timestamptz                 -- a message that staff marked as dealt with
);

-- Numbers that asked not to be called. No campaign calls them, and the Call button refuses.
CREATE TABLE do_not_call (
    business_id uuid NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    phone       text NOT NULL,              -- normalized, e.g. +919876543210
    reason      text,
    created_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (business_id, phone)
);

-- Holidays: days the business is closed. No bookings, call flows take the "closed" path, the AI
-- is told, and campaigns do not call (except test calls).
CREATE TABLE closed_days (
    business_id uuid NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    day         date NOT NULL,
    note        text NOT NULL DEFAULT '',   -- e.g. Pongal
    PRIMARY KEY (business_id, day)
);

-- Generic bookings: appointments, tables, site visits, service slots...
CREATE TABLE bookings (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id    uuid NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    resource_id    uuid NOT NULL REFERENCES resources(id) ON DELETE CASCADE,
    call_id        uuid REFERENCES calls(id) ON DELETE SET NULL,
    customer_name  text,
    customer_phone text,
    starts_at      timestamptz NOT NULL,
    ends_at        timestamptz NOT NULL CHECK (ends_at > starts_at),
    notes          text,
    status         text NOT NULL DEFAULT 'confirmed' CHECK (status IN ('confirmed', 'cancelled')),
    created_at     timestamptz NOT NULL DEFAULT now()
);

-- Outbound calling: a list of people for the AI to call, with one goal
-- (e.g. "remind about AC service due", "confirm tomorrow's booking").
CREATE TABLE campaigns (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id   uuid NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    agent_id      uuid NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    name          text NOT NULL,
    goal          text NOT NULL,             -- what the AI should achieve, in English
    opening       text NOT NULL,             -- first sentence; {name} = contact's name
    status        text NOT NULL DEFAULT 'paused' CHECK (status IN ('paused', 'running', 'finished')),
    max_parallel  int  NOT NULL DEFAULT 1 CHECK (max_parallel > 0),
    window_start  time NOT NULL DEFAULT '10:00',   -- only call between these local times
    window_end    time NOT NULL DEFAULT '19:00',
    max_attempts  int  NOT NULL DEFAULT 2 CHECK (max_attempts BETWEEN 1 AND 5),
    retry_minutes int  NOT NULL DEFAULT 120 CHECK (retry_minutes >= 1),
    -- 'payment' = payment reminders: each contact has an amount and a due date, and is called
    -- on due date + each of pay_days (e.g. {-3,0,3}) until they pay or promise a date.
    kind          text NOT NULL DEFAULT 'general' CHECK (kind IN ('general', 'payment')),
    pay_days      int[] NOT NULL DEFAULT '{}',
    pay_how       text,                      -- how customers can pay; told to the AI
    -- Optional: the calls follow this call flow instead of the goal + opening (general campaigns).
    flow_id       uuid,
    created_at    timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT campaigns_flow_fk FOREIGN KEY (business_id, flow_id)
        REFERENCES flows (business_id, id) ON DELETE RESTRICT,
    -- Dues calls only between 8 AM and 7 PM (RBI fair-practice rule), never without a schedule.
    CONSTRAINT campaigns_payment_rules
    CHECK (kind <> 'payment' OR (window_start >= '08:00' AND window_end <= '19:00'
                                 AND cardinality(pay_days) BETWEEN 1 AND 10))
);

CREATE TABLE campaign_contacts (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id     uuid NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    campaign_id     uuid NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    phone           text NOT NULL,
    name            text,
    details         text,                    -- e.g. "AC serviced on 10 June"; given to the AI
    status          text NOT NULL DEFAULT 'pending' CHECK (status IN
                        ('pending', 'calling', 'answered', 'done', 'no_answer', 'failed', 'do_not_call')),
    attempts        int  NOT NULL DEFAULT 0,
    next_attempt_at timestamptz NOT NULL DEFAULT now(),
    asterisk_id     text,                    -- id of the latest call attempt
    call_id         uuid REFERENCES calls(id) ON DELETE SET NULL,
    result          text,                    -- short summary saved by the AI
    -- payment campaigns only
    amount          numeric(12,2) CHECK (amount > 0),
    due_date        date,
    stage           int  NOT NULL DEFAULT 1, -- which entry of the campaign's pay_days is next
    pay_status      text CHECK (pay_status IN ('paid', 'promised', 'cannot_pay', 'dispute', 'not_available')),
    promise_date    date,
    updated_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (campaign_id, phone)
);

CREATE INDEX ON agents (business_id);
CREATE INDEX ON campaigns (business_id);
CREATE INDEX ON campaign_contacts (status, next_attempt_at);
CREATE INDEX ON campaign_contacts (campaign_id);
CREATE INDEX ON resources (business_id);
CREATE INDEX ON phone_numbers (business_id);
CREATE INDEX ON calls (business_id, started_at DESC);
CREATE INDEX ON calls (asterisk_id);
CREATE INDEX ON calls (business_id, caller);
CREATE INDEX ON bookings (resource_id, starts_at);
CREATE INDEX ON bookings (business_id, customer_phone);

-- ---------------------------------------------------------------------------
-- Row-Level Security
-- ---------------------------------------------------------------------------
CREATE FUNCTION current_business_id() RETURNS uuid
LANGUAGE sql STABLE AS $$
    SELECT NULLIF(current_setting('app.business_id', true), '')::uuid
$$;

ALTER TABLE businesses    ENABLE ROW LEVEL SECURITY;
ALTER TABLE flows         ENABLE ROW LEVEL SECURITY;
ALTER TABLE flows         FORCE ROW LEVEL SECURITY;
ALTER TABLE agents        ENABLE ROW LEVEL SECURITY;
ALTER TABLE resources     ENABLE ROW LEVEL SECURITY;
ALTER TABLE phone_numbers ENABLE ROW LEVEL SECURITY;
ALTER TABLE calls         ENABLE ROW LEVEL SECURITY;
ALTER TABLE bookings      ENABLE ROW LEVEL SECURITY;
ALTER TABLE campaigns     ENABLE ROW LEVEL SECURITY;
ALTER TABLE campaign_contacts ENABLE ROW LEVEL SECURITY;
ALTER TABLE do_not_call   ENABLE ROW LEVEL SECURITY;
ALTER TABLE closed_days   ENABLE ROW LEVEL SECURITY;

ALTER TABLE do_not_call   FORCE ROW LEVEL SECURITY;
ALTER TABLE closed_days   FORCE ROW LEVEL SECURITY;
ALTER TABLE campaigns     FORCE ROW LEVEL SECURITY;
ALTER TABLE campaign_contacts FORCE ROW LEVEL SECURITY;
ALTER TABLE businesses    FORCE ROW LEVEL SECURITY;
ALTER TABLE agents        FORCE ROW LEVEL SECURITY;
ALTER TABLE resources     FORCE ROW LEVEL SECURITY;
ALTER TABLE phone_numbers FORCE ROW LEVEL SECURITY;
ALTER TABLE calls         FORCE ROW LEVEL SECURITY;
ALTER TABLE bookings      FORCE ROW LEVEL SECURITY;

CREATE POLICY tenant_isolation ON businesses
    USING (id = current_business_id()) WITH CHECK (id = current_business_id());
CREATE POLICY tenant_isolation ON flows
    USING (business_id = current_business_id()) WITH CHECK (business_id = current_business_id());
CREATE POLICY tenant_isolation ON agents
    USING (business_id = current_business_id()) WITH CHECK (business_id = current_business_id());
CREATE POLICY tenant_isolation ON resources
    USING (business_id = current_business_id()) WITH CHECK (business_id = current_business_id());
CREATE POLICY tenant_isolation ON phone_numbers
    USING (business_id = current_business_id()) WITH CHECK (business_id = current_business_id());
CREATE POLICY tenant_isolation ON calls
    USING (business_id = current_business_id()) WITH CHECK (business_id = current_business_id());
CREATE POLICY tenant_isolation ON bookings
    USING (business_id = current_business_id()) WITH CHECK (business_id = current_business_id());
CREATE POLICY tenant_isolation ON campaigns
    USING (business_id = current_business_id()) WITH CHECK (business_id = current_business_id());
CREATE POLICY tenant_isolation ON campaign_contacts
    USING (business_id = current_business_id()) WITH CHECK (business_id = current_business_id());
CREATE POLICY tenant_isolation ON do_not_call
    USING (business_id = current_business_id()) WITH CHECK (business_id = current_business_id());
CREATE POLICY tenant_isolation ON closed_days
    USING (business_id = current_business_id()) WITH CHECK (business_id = current_business_id());

-- The only cross-tenant lookup: which business owns the number that was dialled.
-- Runs as the table owner (bypasses RLS) and returns nothing but the two ids.
CREATE FUNCTION resolve_number(p_number text)
RETURNS TABLE (business_id uuid, agent_id uuid, max_concurrent_calls int)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    SELECT p.business_id, p.agent_id, b.max_concurrent_calls
    FROM phone_numbers p JOIN businesses b ON b.id = p.business_id
    WHERE p.number = p_number
$$;
REVOKE ALL ON FUNCTION resolve_number(text) FROM PUBLIC;

-- The outbound dialer's only cross-tenant step: take the next contact that is due, from any
-- business's running campaign, inside its calling hours and parallel limit. Marks it 'calling'
-- and returns only what is needed to place the call. Never calls a number on the business's
-- do-not-call list, and not on its holidays (test calls, which run all day, still go out).
CREATE FUNCTION claim_due_contact(p_local_time time, p_local_date date)
RETURNS TABLE (contact_id uuid, business_id uuid, phone text, asterisk_id text,
               max_concurrent_calls int)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
#variable_conflict use_column
BEGIN
    -- Recover from an app restart: attempts stuck mid-dial go back to the queue,
    -- calls stuck "answered" long after the call time limit are closed.
    UPDATE campaign_contacts SET status = 'pending', updated_at = now()
     WHERE status = 'calling' AND updated_at < now() - interval '5 minutes';
    UPDATE campaign_contacts SET status = 'done', result = COALESCE(result, 'call interrupted'),
           updated_at = now()
     WHERE status = 'answered' AND updated_at < now() - interval '30 minutes';
    -- Numbers put on the do-not-call list after the campaign was made.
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

-- Calls whose end was never reported (the app or Asterisk restarted during the call) would show
-- "In progress" for ever. Close them once they are surely over: AI calls after the call time
-- limit, calls made by a person after 1 hour (their limit) plus ringing time.
CREATE FUNCTION close_stale_calls(p_ai_minutes int)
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

-- ---------------------------------------------------------------------------
-- Dashboard logins
-- ---------------------------------------------------------------------------
-- The app's database user gets no direct access to these two tables (see 02-app-user.sh):
-- it can only use the auth_* functions below, so password hashes are never readable.
CREATE TABLE users (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id   uuid REFERENCES businesses(id) ON DELETE CASCADE,   -- NULL = platform admin
    email         text NOT NULL UNIQUE CHECK (email = lower(email)),
    password_hash text NOT NULL,
    role          text NOT NULL CHECK (role IN ('owner', 'admin')),
    -- This person's own phone (softphone 1003 or a mobile): the dashboard's Call button rings it.
    -- Empty = the business's staff number.
    phone         text CHECK (phone ~ '^\+?[0-9]{2,15}$'),
    created_at    timestamptz NOT NULL DEFAULT now(),
    CHECK ((role = 'admin') = (business_id IS NULL))
);

CREATE TABLE sessions (
    token_hash         text PRIMARY KEY,         -- sha256 of the cookie value
    user_id            uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    csrf               text NOT NULL,
    expires_at         timestamptz NOT NULL,
    acting_business_id uuid REFERENCES businesses(id) ON DELETE SET NULL  -- admin viewing a business
);
CREATE INDEX ON sessions (user_id);

CREATE FUNCTION auth_user_by_email(p_email text)
RETURNS TABLE (user_id uuid, password_hash text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    SELECT id, password_hash FROM users WHERE email = lower(p_email)
$$;

CREATE FUNCTION auth_start_session(p_user uuid, p_token_hash text, p_csrf text, p_hours int)
RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = public AS $$
    DELETE FROM sessions WHERE expires_at < now();
    INSERT INTO sessions (token_hash, user_id, csrf, expires_at)
    VALUES (p_token_hash, p_user, p_csrf, now() + make_interval(hours => p_hours));
$$;

-- business_id = the business this session works on: the owner's own business, or the
-- business an admin chose to open (NULL = admin overview).
CREATE FUNCTION auth_session(p_token_hash text)
RETURNS TABLE (user_id uuid, email text, role text, business_id uuid, csrf text, phone text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    SELECT u.id, u.email, u.role, COALESCE(u.business_id, s.acting_business_id), s.csrf, u.phone
    FROM sessions s JOIN users u ON u.id = s.user_id
    WHERE s.token_hash = p_token_hash AND s.expires_at > now()
$$;

CREATE FUNCTION auth_set_phone(p_user uuid, p_phone text)
RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = public AS $$
    UPDATE users SET phone = NULLIF(p_phone, '') WHERE id = p_user;
$$;

-- A staff phone dialled out (0 + number on a softphone): which business is it? Only when the
-- phone belongs to exactly one business (a login's phone or a business's staff number).
CREATE FUNCTION staff_business(p_phone text)
RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    SELECT CASE WHEN count(DISTINCT b) = 1 THEN (array_agg(b))[1] END
    FROM (SELECT business_id AS b FROM users WHERE phone = p_phone AND business_id IS NOT NULL
          UNION ALL
          SELECT business_id FROM agents WHERE transfer_number = p_phone) x
$$;

CREATE FUNCTION auth_end_session(p_token_hash text)
RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = public AS $$
    DELETE FROM sessions WHERE token_hash = p_token_hash;
$$;

-- Changing a password logs the user out everywhere.
CREATE FUNCTION auth_set_password(p_user uuid, p_hash text)
RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = public AS $$
    UPDATE users SET password_hash = p_hash WHERE id = p_user;
    DELETE FROM sessions WHERE user_id = p_user;
$$;

CREATE FUNCTION auth_create_user(p_business uuid, p_email text, p_hash text, p_role text)
RETURNS uuid LANGUAGE sql SECURITY DEFINER SET search_path = public AS $$
    INSERT INTO users (business_id, email, password_hash, role)
    VALUES (p_business, lower(p_email), p_hash, p_role) RETURNING id
$$;

-- Only works for admin sessions.
CREATE FUNCTION auth_act_as(p_token_hash text, p_business uuid)
RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = public AS $$
    UPDATE sessions s SET acting_business_id = p_business
    FROM users u WHERE u.id = s.user_id AND u.role = 'admin' AND s.token_hash = p_token_hash;
$$;

-- Admin overview of all businesses (the app checks the caller is an admin).
CREATE FUNCTION admin_businesses()
RETURNS TABLE (id uuid, name text, plan text, max_concurrent_calls int,
               numbers text, owners text, calls_7d bigint)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    SELECT b.id, b.name, b.plan, b.max_concurrent_calls,
           (SELECT string_agg(p.number, ', ' ORDER BY p.number) FROM phone_numbers p WHERE p.business_id = b.id),
           (SELECT string_agg(u.email, ', ' ORDER BY u.email) FROM users u WHERE u.business_id = b.id),
           (SELECT count(*) FROM calls c WHERE c.business_id = b.id AND c.started_at > now() - interval '7 days')
    FROM businesses b ORDER BY b.name
$$;

DO $$
DECLARE f text;
BEGIN
    FOREACH f IN ARRAY ARRAY['auth_user_by_email(text)', 'auth_start_session(uuid,text,text,int)',
        'auth_session(text)', 'auth_end_session(text)', 'auth_set_password(uuid,text)',
        'auth_create_user(uuid,text,text,text)', 'auth_act_as(text,uuid)', 'admin_businesses()',
        'auth_set_phone(uuid,text)', 'staff_business(text)']
    LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC', f);
    END LOOP;
END $$;
