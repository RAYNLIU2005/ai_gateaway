-- The tenant binding replaces the tenant column as the authorization boundary.
LOCK TABLE gateway.approved_objects IN SHARE ROW EXCLUSIVE MODE;
LOCK TABLE gateway.object_grants IN ACCESS EXCLUSIVE MODE;

CREATE TABLE gateway.tenant_binding (
  singleton boolean PRIMARY KEY CHECK (singleton),
  tenant_key text NOT NULL CHECK (tenant_key <> '')
);
INSERT INTO gateway.tenant_binding (singleton, tenant_key)
VALUES (true, current_setting('gateway.migration_tenant_key'));

DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM gateway.object_grants AS g
    WHERE g.tenant_key <> (SELECT tenant_key FROM gateway.tenant_binding)
  ) THEN
    RAISE EXCEPTION 'Object grants contain records outside the configured tenant';
  END IF;
END;
$$;

DROP INDEX gateway.one_active_object_grant;
ALTER TABLE gateway.object_grants DROP COLUMN tenant_key;
CREATE UNIQUE INDEX one_active_object_grant ON gateway.object_grants (
  subject_type, app_id, subject_id, schema, object_name
) WHERE revoked_at IS NULL;

CREATE OR REPLACE FUNCTION gateway.revoke_grants_on_object_removal()
RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
  WITH revoked AS (
    UPDATE gateway.object_grants AS g SET revoked_at = statement_timestamp()
    WHERE g.schema = OLD.schema AND g.object_name = OLD.object_name AND g.revoked_at IS NULL
    RETURNING g.id, g.subject_type, g.subject_id, g.app_id
  )
  INSERT INTO gateway.audit_events (actor, action, resource, details)
  SELECT 'db:' || session_user, 'grant.revoked', id,
         jsonb_build_object('reason', 'object_unregistered', 'subject_type', subject_type,
                            'subject_id', subject_id, 'app_id', app_id,
                            'tenant_key', (SELECT tenant_key FROM gateway.tenant_binding),
                            'schema', OLD.schema, 'object_name', OLD.object_name)
  FROM revoked;
  RETURN OLD;
END;
$$;
