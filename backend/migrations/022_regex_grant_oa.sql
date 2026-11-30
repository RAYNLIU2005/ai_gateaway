CREATE TABLE regex_grant_requests (
  id text PRIMARY KEY CHECK (id ~ '^[a-f0-9]{32}$'),
  rule_id text NOT NULL REFERENCES regex_grant_rules (id),
  generation bigint NOT NULL,
  operation text NOT NULL CHECK (operation IN ('set_pattern', 'restore')),
  pattern text NOT NULL,
  object_name text,
  tenant_key text NOT NULL,
  app_id text NOT NULL,
  requested_by text NOT NULL REFERENCES administrators (id),
  status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected', 'canceled', 'deleted', 'blocked')),
  oa_definition_code text NOT NULL,
  oa_applicant_open_id text NOT NULL,
  oa_form jsonb NOT NULL,
  oa_instance_code text,
  oa_error text,
  oa_next_attempt_at timestamptz DEFAULT statement_timestamp(),
  oa_attempt integer NOT NULL DEFAULT 0,
  created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  decided_at timestamptz,
  CHECK ((operation = 'restore') = (object_name IS NOT NULL))
);
CREATE UNIQUE INDEX regex_grant_one_pending ON regex_grant_requests (rule_id) WHERE status = 'pending';
CREATE INDEX regex_grant_due ON regex_grant_requests (app_id, oa_next_attempt_at) WHERE status = 'pending';
CREATE INDEX regex_grant_history ON regex_grant_requests (rule_id, created_at DESC, id DESC);
