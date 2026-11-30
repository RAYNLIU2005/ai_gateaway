ALTER TABLE object_grants ADD COLUMN manual_source boolean NOT NULL DEFAULT true;

CREATE TABLE regex_grant_rules (
  id text PRIMARY KEY CHECK (id ~ '^[a-f0-9]{32}$'),
  subject_type text NOT NULL,
  subject_id text NOT NULL,
  app_id text NOT NULL,
  schema text NOT NULL,
  generation bigint NOT NULL DEFAULT 1,
  active_pattern text,
  active_generation bigint,
  approved_pattern text,
  last_snapshot_at timestamptz,
  last_sync_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  FOREIGN KEY (subject_type, subject_id) REFERENCES feishu_subjects (subject_type, subject_id)
);
CREATE INDEX regex_grant_subject ON regex_grant_rules (subject_type, subject_id, app_id, schema);

CREATE TABLE regex_grant_sources (
  rule_id text REFERENCES regex_grant_rules (id) ON DELETE CASCADE,
  object_name text,
  grant_id text NOT NULL REFERENCES object_grants (id) ON DELETE CASCADE,
  PRIMARY KEY (rule_id, object_name)
);
CREATE INDEX regex_grant_sources_by_grant ON regex_grant_sources (grant_id);

CREATE TABLE regex_grant_exclusions (
  subject_type text,
  subject_id text,
  app_id text,
  schema text,
  object_name text,
  created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  PRIMARY KEY (subject_type, subject_id, app_id, schema, object_name),
  FOREIGN KEY (subject_type, subject_id) REFERENCES feishu_subjects (subject_type, subject_id)
);
