CREATE TABLE enterprise_users (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 issuer text NOT NULL, subject text NOT NULL, directory text NOT NULL, stable_id text NOT NULL,
 account text NOT NULL, display_name text NOT NULL, department text NOT NULL,
 directory_active boolean NOT NULL, enabled boolean NOT NULL DEFAULT true,
 login_after timestamptz NOT NULL DEFAULT '-infinity', verified_at timestamptz NOT NULL DEFAULT now(), version bigint NOT NULL DEFAULT 1,
 oa_identity text, UNIQUE(issuer,subject), UNIQUE(directory,stable_id), UNIQUE(oa_identity)
);
CREATE TABLE enterprise_instances (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), employee uuid NOT NULL REFERENCES enterprise_users,
 client text NOT NULL, session_ref text NOT NULL UNIQUE, external_ref text NOT NULL, web boolean NOT NULL,
 issued_at timestamptz NOT NULL DEFAULT now(), last_seen timestamptz NOT NULL DEFAULT now(),
 expires_at timestamptz NOT NULL, revoked_at timestamptz,
 compensated_at timestamptz, attempts int NOT NULL DEFAULT 0, retry_at timestamptz DEFAULT now()
);
CREATE INDEX enterprise_devices ON enterprise_instances(employee,web,issued_at DESC);
CREATE TABLE mcp_policy (
 singleton boolean PRIMARY KEY CHECK(singleton), enabled boolean NOT NULL DEFAULT false,
 tools text[] NOT NULL DEFAULT ARRAY['list_authorized_objects','describe_table','read_rows','query_sql'],
 version bigint NOT NULL DEFAULT 1, actor text, updated_at timestamptz NOT NULL DEFAULT now(),
 CHECK(tools <@ ARRAY['list_authorized_objects','describe_table','read_rows','query_sql'])
);
INSERT INTO mcp_policy(singleton) VALUES(true);

CREATE TABLE enterprise_visibility (
 source text NOT NULL, schema text NOT NULL, object_name text NOT NULL,
 generation uuid NOT NULL DEFAULT gen_random_uuid(), discoverable boolean NOT NULL DEFAULT false,
 PRIMARY KEY(source,schema,object_name),
 FOREIGN KEY (schema,object_name) REFERENCES approved_objects ON DELETE CASCADE
);
CREATE TABLE enterprise_applications (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), employee uuid NOT NULL REFERENCES enterprise_users,
 source text NOT NULL, schema text NOT NULL, object_name text NOT NULL, generation uuid NOT NULL,
 form jsonb NOT NULL, applicant text NOT NULL, template text NOT NULL, reason text NOT NULL CHECK(length(btrim(reason)) BETWEEN 1 AND 300),
 submission_key uuid NOT NULL, oa_id text UNIQUE, state text NOT NULL DEFAULT 'queued'
 CHECK(state IN ('queued','submitted','approved_pending_grant','effective','rejected','withdrawn','expired','review')),
 created_at timestamptz NOT NULL DEFAULT now(), decided_at timestamptz, effective_at timestamptz,
 attempts int NOT NULL DEFAULT 0, retry_at timestamptz DEFAULT now(), error_code text,
 UNIQUE(employee,submission_key)
);
CREATE UNIQUE INDEX enterprise_active_application ON enterprise_applications(employee,source,schema,object_name)
 WHERE state IN ('queued','submitted','approved_pending_grant','review');
CREATE TABLE enterprise_grants (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), employee uuid NOT NULL REFERENCES enterprise_users,
 source text NOT NULL, schema text NOT NULL, object_name text NOT NULL, generation uuid NOT NULL,
 application uuid UNIQUE REFERENCES enterprise_applications, actor text NOT NULL, reason text NOT NULL,
 valid_from timestamptz NOT NULL DEFAULT now(), valid_until timestamptz, revoked_at timestamptz,
 version bigint NOT NULL DEFAULT 1, CHECK(valid_until IS NULL OR valid_until>valid_from)
);
CREATE INDEX enterprise_access_lookup ON enterprise_grants(employee,source,schema,object_name) WHERE revoked_at IS NULL;
CREATE UNIQUE INDEX enterprise_direct ON enterprise_grants(employee,source,schema,object_name,generation)
 WHERE application IS NULL AND revoked_at IS NULL;
CREATE VIEW enterprise_access AS
 SELECT g.* FROM gateway.enterprise_grants g JOIN gateway.enterprise_visibility v
 USING(source,schema,object_name,generation)
 WHERE g.revoked_at IS NULL AND g.valid_from<=now() AND (g.valid_until IS NULL OR g.valid_until>now())
 AND lower(left(g.schema,3)) <> 'pg_' AND lower(g.schema) <> 'information_schema';

CREATE TABLE mcp_calls (
 id uuid PRIMARY KEY, employee uuid REFERENCES enterprise_users, authorization_id uuid REFERENCES enterprise_instances,
 actor_name text, department text, client text, tool text NOT NULL, trace_id text, policy_version bigint,
 created_at timestamptz NOT NULL DEFAULT now(), finished_at timestamptz,
 status text NOT NULL CHECK(status IN ('denied','executing','succeeded','failed','timed_out','cancelled')),
 error_code text, elapsed_ms integer
);
CREATE INDEX mcp_employee_time ON mcp_calls(employee,created_at DESC,id);
CREATE INDEX mcp_tool_time ON mcp_calls(tool,created_at DESC,id);
-- Keep the strong Feishu-only invariants and foreign keys on sql_requests.
CREATE TABLE enterprise_queries (
 id uuid PRIMARY KEY, call_id uuid NOT NULL REFERENCES mcp_calls, source text NOT NULL,
 objects text[] NOT NULL, basis uuid[] NOT NULL, fingerprint text,
 created_at timestamptz NOT NULL DEFAULT now(), finished_at timestamptz, elapsed_ms integer,
 status text NOT NULL CHECK(status IN ('denied','executing','succeeded','failed','timed_out','cancelled')),
 row_count integer, truncated boolean, error_code text
);
CREATE INDEX enterprise_call_queries ON enterprise_queries(call_id,created_at DESC,id);
CREATE INDEX enterprise_query_time ON enterprise_queries(created_at DESC,id);
CREATE TABLE enterprise_originals (
 id uuid PRIMARY KEY REFERENCES enterprise_queries, ciphertext bytea NOT NULL,
 expires_at timestamptz NOT NULL DEFAULT now()+interval '90 days'
);
CREATE FUNCTION gateway.purge_enterprise_originals() RETURNS void LANGUAGE sql SECURITY DEFINER
 SET search_path=pg_catalog,pg_temp AS $$
 DELETE FROM gateway.enterprise_originals WHERE expires_at <= statement_timestamp();
$$;
REVOKE ALL ON FUNCTION gateway.purge_enterprise_originals() FROM PUBLIC;
