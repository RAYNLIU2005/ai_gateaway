CREATE TABLE administrators (
  id text PRIMARY KEY,
  directory_id text NOT NULL,
  entry_uuid text NOT NULL,
  username text NOT NULL,
  role text NOT NULL CHECK (role IN ('owner', 'operator', 'approver', 'auditor')),
  enabled boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(),
  last_login_at timestamptz,
  UNIQUE (directory_id, entry_uuid)
);

CREATE TABLE admin_sessions (
  token_hash text PRIMARY KEY,
  administrator_id text NOT NULL REFERENCES administrators(id),
  csrf_token text NOT NULL,
  expires_at timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX admin_sessions_administrator ON admin_sessions (administrator_id);
CREATE INDEX admin_sessions_expires ON admin_sessions (expires_at);

CREATE TABLE login_rate_limits (
  bucket text PRIMARY KEY,
  count integer NOT NULL CHECK (count > 0),
  expires_at timestamptz NOT NULL
);
CREATE INDEX login_rate_limits_expires ON login_rate_limits (expires_at);

CREATE TABLE execution_tokens (
  id text PRIMARY KEY,
  token_hash text NOT NULL UNIQUE,
  name text NOT NULL,
  app_id text NOT NULL,
  tenant_key text NOT NULL,
  created_by text NOT NULL REFERENCES administrators(id),
  expires_at timestamptz NOT NULL,
  revoked_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE chat_groups (
  id text PRIMARY KEY,
  app_id text NOT NULL,
  tenant_key text NOT NULL,
  chat_id text NOT NULL,
  name text NOT NULL,
  enabled boolean NOT NULL DEFAULT false,
  UNIQUE (app_id, tenant_key, chat_id)
);

CREATE TABLE approved_objects (
  schema text NOT NULL,
  object_name text NOT NULL,
  kind text NOT NULL CHECK (kind IN ('table', 'view')),
  PRIMARY KEY (schema, object_name)
);

CREATE TABLE approvals (
  id text PRIMARY KEY,
  subject_type text NOT NULL CHECK (subject_type IN ('group', 'person')),
  app_id text NOT NULL,
  tenant_key text NOT NULL,
  subject_id text NOT NULL,
  objects jsonb NOT NULL CHECK (jsonb_typeof(objects) = 'array'),
  reason text NOT NULL,
  status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
  requested_by text NOT NULL REFERENCES administrators(id),
  decided_by text REFERENCES administrators(id),
  decision_reason text,
  created_at timestamptz NOT NULL DEFAULT now(),
  decided_at timestamptz,
  CHECK (decided_by IS NULL OR decided_by <> requested_by)
);

CREATE TABLE object_grants (
  id text PRIMARY KEY,
  subject_type text NOT NULL CHECK (subject_type IN ('group', 'person')),
  app_id text NOT NULL,
  tenant_key text NOT NULL,
  subject_id text NOT NULL,
  schema text NOT NULL,
  object_name text NOT NULL,
  approval_id text NOT NULL REFERENCES approvals(id),
  created_at timestamptz NOT NULL DEFAULT now(),
  revoked_at timestamptz
);
CREATE UNIQUE INDEX one_active_object_grant ON object_grants (
  subject_type, app_id, tenant_key, subject_id, schema, object_name
) WHERE revoked_at IS NULL;

CREATE TABLE sql_requests (
  request_id text PRIMARY KEY,
  agent_name text,
  token_id text REFERENCES execution_tokens(id),
  app_id text,
  tenant_key text,
  chat_type text,
  chat_id text,
  sender_open_id text,
  message_id text,
  source_id text,
  grant_ids jsonb NOT NULL DEFAULT '[]'::jsonb,
  status text NOT NULL CHECK (status IN ('denied', 'executing', 'succeeded', 'failed', 'timed_out', 'cancelled')),
  error_code text,
  sql_fingerprint text,
  policy_version text,
  row_count integer,
  elapsed_ms integer,
  created_at timestamptz NOT NULL DEFAULT now(),
  finished_at timestamptz
);
CREATE INDEX sql_requests_order ON sql_requests (created_at DESC, request_id DESC);
CREATE INDEX sql_requests_scope ON sql_requests (app_id, tenant_key, chat_id, sender_open_id);

CREATE TABLE audit_events (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  request_id text,
  actor text NOT NULL,
  action text NOT NULL,
  resource text NOT NULL,
  details jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX audit_events_order ON audit_events (created_at DESC, id DESC);
CREATE INDEX audit_events_request ON audit_events (request_id);
