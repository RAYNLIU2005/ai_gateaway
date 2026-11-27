-- Add nullable columns before setting defaults so upgrades do not invent history.
CREATE FUNCTION gateway.stamp_record_updated_at() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
  NEW.updated_at := clock_timestamp();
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
    EXECUTE format('ALTER TABLE gateway.%I ADD COLUMN updated_at timestamptz', record_table);
    EXECUTE format(
      'ALTER TABLE gateway.%I ALTER COLUMN updated_at SET DEFAULT clock_timestamp()', record_table
    );
    IF record_table NOT IN ('approvals', 'object_grants') THEN
      EXECUTE format(
        'CREATE TRIGGER stamp_updated_at BEFORE UPDATE ON gateway.%I FOR EACH ROW '
        'WHEN (OLD.* IS DISTINCT FROM NEW.*) EXECUTE FUNCTION gateway.stamp_record_updated_at()',
        record_table
      );
    END IF;
  END LOOP;
END;
$$;

-- A worker lease, retry count or next poll time alone is not an approval change.
CREATE TRIGGER stamp_updated_at BEFORE UPDATE ON gateway.approvals FOR EACH ROW
WHEN (
  ROW(OLD.status, OLD.decided_by, OLD.decision_reason, OLD.decided_at,
      OLD.oa_status, OLD.oa_instance_code, OLD.oa_error)
  IS DISTINCT FROM
  ROW(NEW.status, NEW.decided_by, NEW.decision_reason, NEW.decided_at,
      NEW.oa_status, NEW.oa_instance_code, NEW.oa_error)
) EXECUTE FUNCTION gateway.stamp_record_updated_at();

-- Generated FK keys are evaluated after BEFORE triggers; track the mutable source value.
CREATE TRIGGER stamp_updated_at BEFORE UPDATE ON gateway.object_grants FOR EACH ROW
WHEN (OLD.revoked_at IS DISTINCT FROM NEW.revoked_at)
EXECUTE FUNCTION gateway.stamp_record_updated_at();
