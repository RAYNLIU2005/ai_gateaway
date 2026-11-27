-- Freeze registry and grant writes while retiring pre-existing orphan grants.
LOCK TABLE gateway.approved_objects, gateway.object_grants IN SHARE ROW EXCLUSIVE MODE;

WITH revoked AS (
  UPDATE gateway.object_grants AS g SET revoked_at = statement_timestamp()
  WHERE g.revoked_at IS NULL AND NOT EXISTS (
    SELECT 1 FROM gateway.approved_objects AS o
    WHERE o.schema = g.schema AND o.object_name = g.object_name
  )
  RETURNING g.id, g.subject_type, g.subject_id, g.app_id, g.tenant_key, g.schema, g.object_name
)
INSERT INTO gateway.audit_events (actor, action, resource, details)
SELECT 'system:migration', 'grant.revoked', id,
       jsonb_build_object('reason', 'object_unregistered', 'subject_type', subject_type,
                          'subject_id', subject_id, 'app_id', app_id, 'tenant_key', tenant_key,
                          'schema', schema, 'object_name', object_name)
FROM revoked;

-- Only active grants reference the registry. The FK also serializes concurrent
-- grant writes with removal and prevents an active grant for a missing object.
ALTER TABLE gateway.object_grants
  ADD COLUMN active_object_schema text GENERATED ALWAYS AS (
    CASE WHEN revoked_at IS NULL THEN schema END
  ) STORED,
  ADD CONSTRAINT active_grant_registered_object_fk
    FOREIGN KEY (active_object_schema, object_name)
    REFERENCES gateway.approved_objects (schema, object_name);
CREATE INDEX object_grants_active_registry_key
  ON gateway.object_grants (active_object_schema, object_name)
  WHERE active_object_schema IS NOT NULL;

CREATE FUNCTION gateway.revoke_grants_on_object_removal()
RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
  WITH revoked AS (
    UPDATE gateway.object_grants AS g SET revoked_at = statement_timestamp()
    WHERE g.schema = OLD.schema AND g.object_name = OLD.object_name AND g.revoked_at IS NULL
    RETURNING g.id, g.subject_type, g.subject_id, g.app_id, g.tenant_key
  )
  INSERT INTO gateway.audit_events (actor, action, resource, details)
  SELECT 'db:' || session_user, 'grant.revoked', id,
         jsonb_build_object('reason', 'object_unregistered', 'subject_type', subject_type,
                            'subject_id', subject_id, 'app_id', app_id, 'tenant_key', tenant_key,
                            'schema', OLD.schema, 'object_name', OLD.object_name)
  FROM revoked;
  RETURN OLD;
END;
$$;
REVOKE ALL ON FUNCTION gateway.revoke_grants_on_object_removal() FROM PUBLIC;

CREATE TRIGGER revoke_grants_before_object_removal
BEFORE DELETE ON gateway.approved_objects FOR EACH ROW
EXECUTE FUNCTION gateway.revoke_grants_on_object_removal();
