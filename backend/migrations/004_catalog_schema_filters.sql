CREATE TABLE catalog_settings (
  id integer PRIMARY KEY CHECK (id = 1),
  excluded_schemas text[] NOT NULL,
  excluded_prefixes text[] NOT NULL,
  revision bigint NOT NULL CHECK (revision > 0)
);
INSERT INTO catalog_settings (id, excluded_schemas, excluded_prefixes, revision)
VALUES (1, ARRAY['public', 'staging'], ARRAY['dev_'], 1);

-- A rule change remains due even if an older scan commits after the save.
ALTER TABLE catalog_sync_state ADD COLUMN attempted_rules_revision bigint NOT NULL DEFAULT 0;

CREATE OR REPLACE VIEW object_catalog AS
SELECT COALESCE(d.schema, a.schema) AS schema,
       COALESCE(d.object_name, a.object_name) AS object_name,
       COALESCE(d.kind, a.kind) AS kind,
       a.schema IS NOT NULL AS registered,
       d.schema IS NOT NULL AS discovered
FROM gateway.catalog_objects AS d
FULL JOIN gateway.approved_objects AS a USING (schema, object_name)
CROSS JOIN gateway.catalog_settings AS settings
WHERE settings.id = 1
  AND NOT (COALESCE(d.schema, a.schema) = ANY(settings.excluded_schemas))
  AND NOT EXISTS (
    SELECT 1 FROM unnest(settings.excluded_prefixes) AS rule(prefix)
    WHERE starts_with(COALESCE(d.schema, a.schema), rule.prefix)
  );
