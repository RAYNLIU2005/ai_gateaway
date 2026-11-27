-- Generate timestamps before insertion and ignore values supplied by writers on update.
CREATE OR REPLACE FUNCTION gateway.stamp_record_updated_at() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
DECLARE
  record_changed boolean;
BEGIN
  IF TG_OP = 'INSERT' THEN
    NEW.updated_at := clock_timestamp();
    RETURN NEW;
  END IF;

  NEW.updated_at := OLD.updated_at;
  IF TG_TABLE_NAME = 'approvals' THEN
    -- A worker lease, retry count or next poll time alone is not an approval change.
    record_changed :=
      ROW(OLD.status, OLD.decided_by, OLD.decision_reason, OLD.decided_at,
          OLD.oa_status, OLD.oa_instance_code, OLD.oa_error)
      IS DISTINCT FROM
      ROW(NEW.status, NEW.decided_by, NEW.decision_reason, NEW.decided_at,
          NEW.oa_status, NEW.oa_instance_code, NEW.oa_error);
  ELSIF TG_TABLE_NAME = 'object_grants' THEN
    -- Generated FK keys are evaluated after BEFORE triggers; compare the mutable source value.
    record_changed := OLD.revoked_at IS DISTINCT FROM NEW.revoked_at;
  ELSE
    record_changed := OLD IS DISTINCT FROM NEW;
  END IF;

  IF record_changed THEN
    NEW.updated_at := clock_timestamp();
  END IF;
  RETURN NEW;
END;
$$;

DO $$
DECLARE
  record_table text;
BEGIN
  FOREACH record_table IN ARRAY ARRAY[
    'administrators', 'execution_tokens', 'feishu_subjects', 'approvals',
    'object_grants', 'sql_requests', 'catalog_settings', 'catalog_sync_state',
    'login_rate_limits'
  ] LOOP
    EXECUTE format('DROP TRIGGER stamp_updated_at ON gateway.%I', record_table);
    EXECUTE format(
      'CREATE TRIGGER stamp_updated_at BEFORE INSERT OR UPDATE ON gateway.%I '
      'FOR EACH ROW EXECUTE FUNCTION gateway.stamp_record_updated_at()', record_table
    );
    EXECUTE format('ALTER TABLE gateway.%I ALTER COLUMN updated_at DROP DEFAULT', record_table);
  END LOOP;
END;
$$;
