-- Object grants are shared by Feishu subject and object, not by application.
LOCK TABLE gateway.object_grants, gateway.regex_grant_sources IN ACCESS EXCLUSIVE MODE;

-- Preserve one active grant per subject/object while moving regex sources to it.
-- Keep the migration usable by the management role, which is not granted TEMP.
WITH ranked AS (
  SELECT id,
         first_value(id) OVER (
           PARTITION BY subject_type, subject_id, schema, object_name
           ORDER BY manual_source DESC, created_at, id
         ) AS canonical_id
  FROM gateway.object_grants
  WHERE revoked_at IS NULL
)
UPDATE gateway.regex_grant_sources AS source
SET grant_id = ranked.canonical_id
FROM ranked
WHERE source.grant_id = ranked.id AND ranked.id <> ranked.canonical_id;

WITH ranked AS (
  SELECT id,
         first_value(id) OVER (
           PARTITION BY subject_type, subject_id, schema, object_name
           ORDER BY manual_source DESC, created_at, id
         ) AS canonical_id
  FROM gateway.object_grants
  WHERE revoked_at IS NULL
)
UPDATE gateway.object_grants AS canonical
SET manual_source = EXISTS (
        SELECT 1
        FROM ranked
        JOIN gateway.object_grants AS source ON source.id = ranked.id
        WHERE ranked.canonical_id = canonical.id AND source.manual_source
    ),
    approval_id = COALESCE(
        canonical.approval_id,
        (
            SELECT source.approval_id
            FROM ranked
            JOIN gateway.object_grants AS source ON source.id = ranked.id
            WHERE ranked.canonical_id = canonical.id AND source.approval_id IS NOT NULL
            ORDER BY source.created_at, source.id
            LIMIT 1
        )
    )
WHERE canonical.id IN (SELECT canonical_id FROM ranked);

WITH ranked AS (
  SELECT id,
         first_value(id) OVER (
           PARTITION BY subject_type, subject_id, schema, object_name
           ORDER BY manual_source DESC, created_at, id
         ) AS canonical_id
  FROM gateway.object_grants
  WHERE revoked_at IS NULL
)
DELETE FROM gateway.object_grants AS duplicate
USING ranked
WHERE duplicate.id = ranked.id AND ranked.id <> ranked.canonical_id;

DROP INDEX gateway.one_active_object_grant;
ALTER TABLE gateway.object_grants DROP COLUMN app_id;
CREATE UNIQUE INDEX one_active_object_grant ON gateway.object_grants (
  subject_type, subject_id, schema, object_name
) WHERE revoked_at IS NULL;

CREATE OR REPLACE FUNCTION gateway.revoke_grants_on_object_removal()
RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
  WITH revoked AS (
    UPDATE gateway.object_grants AS g SET revoked_at = statement_timestamp()
    WHERE g.schema = OLD.schema AND g.object_name = OLD.object_name AND g.revoked_at IS NULL
    RETURNING g.id, g.subject_type, g.subject_id
  )
  INSERT INTO gateway.audit_events (actor, action, resource, details)
  SELECT 'db:' || session_user, 'grant.revoked', id,
         jsonb_build_object('reason', 'object_unregistered', 'subject_type', subject_type,
                            'subject_id', subject_id,
                            'tenant_key', (SELECT tenant_key FROM gateway.tenant_binding),
                            'schema', OLD.schema, 'object_name', OLD.object_name)
  FROM revoked;
  RETURN OLD;
END;
$$;
