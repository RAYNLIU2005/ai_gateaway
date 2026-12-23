CREATE TABLE gateway_apps (
  app_id text PRIMARY KEY,
  tenant_key text NOT NULL,
  display_name text NOT NULL CHECK (length(display_name) BETWEEN 1 AND 100),
  source_id text NOT NULL,
  status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'enabled', 'disabled', 'revoked')),
  enabled_capabilities text[] NOT NULL DEFAULT '{}'
    CHECK (enabled_capabilities <@ ARRAY['list_tables', 'query_sql', 'metadata_read']::text[]),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  created_by text NOT NULL REFERENCES administrators (id),
  updated_by text NOT NULL REFERENCES administrators (id)
);
REVOKE ALL ON gateway_apps FROM PUBLIC;
