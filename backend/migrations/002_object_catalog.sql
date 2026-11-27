-- Discovered metadata is deliberately separate from reviewed objects and grants.
CREATE TABLE catalog_objects (
  schema text NOT NULL,
  object_name text NOT NULL,
  kind text NOT NULL CHECK (kind IN ('table', 'partitioned_table', 'view', 'materialized_view', 'foreign_table')),
  PRIMARY KEY (schema, object_name)
);

CREATE TABLE catalog_sync_state (
  id integer PRIMARY KEY CHECK (id = 1),
  last_attempt_at timestamptz,
  last_success_at timestamptz,
  status text NOT NULL CHECK (status IN ('pending', 'ok', 'failed'))
);
INSERT INTO catalog_sync_state (id, status) VALUES (1, 'pending');

CREATE VIEW object_catalog AS
SELECT COALESCE(d.schema, a.schema) AS schema,
       COALESCE(d.object_name, a.object_name) AS object_name,
       COALESCE(d.kind, a.kind) AS kind,
       a.schema IS NOT NULL AS registered,
       d.schema IS NOT NULL AS discovered
FROM gateway.catalog_objects AS d
FULL JOIN gateway.approved_objects AS a USING (schema, object_name);
