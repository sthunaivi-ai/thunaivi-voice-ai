#!/bin/bash
# Creates the restricted database user the app and dashboard connect as.
# It is not the table owner, so Row-Level Security always applies to it.
set -euo pipefail

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
     -v app_pw="$APP_DB_PASSWORD" <<'SQL'
CREATE ROLE app_user LOGIN PASSWORD :'app_pw';
GRANT USAGE ON SCHEMA public TO app_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO app_user;
-- Logins are reached only through the auth_* functions, never directly.
REVOKE ALL ON users, sessions FROM app_user;
GRANT EXECUTE ON FUNCTION resolve_number(text) TO app_user;
GRANT EXECUTE ON FUNCTION current_business_id() TO app_user;
GRANT EXECUTE ON FUNCTION claim_due_contact(time, date), close_stale_calls(int) TO app_user;
GRANT EXECUTE ON FUNCTION auth_user_by_email(text), auth_start_session(uuid,text,text,int),
    auth_session(text), auth_end_session(text), auth_set_password(uuid,text),
    auth_create_user(uuid,text,text,text), auth_act_as(text,uuid), admin_businesses(),
    auth_set_phone(uuid,text), staff_business(text) TO app_user;
SQL
