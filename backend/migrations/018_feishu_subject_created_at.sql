ALTER TABLE gateway.feishu_subjects ADD COLUMN created_at timestamptz;

-- Only registration audits with the exact subject key prove when a legacy row was created.
-- This backfill is not an edit to the subject and must not alter updated_at.
ALTER TABLE gateway.feishu_subjects DISABLE TRIGGER stamp_updated_at;
WITH registrations AS (
  SELECT details->>'subject_type' AS subject_type, resource AS subject_id,
         min(created_at) AS created_at
  FROM gateway.audit_events
  WHERE action = 'feishu_subject.created'
  GROUP BY details->>'subject_type', resource
)
UPDATE gateway.feishu_subjects AS s SET created_at = r.created_at
FROM registrations AS r
WHERE s.subject_type = r.subject_type AND s.subject_id = r.subject_id;
ALTER TABLE gateway.feishu_subjects ENABLE TRIGGER stamp_updated_at;

CREATE FUNCTION gateway.stamp_feishu_subject_created_at() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    NEW.created_at := clock_timestamp();
  ELSE
    NEW.created_at := OLD.created_at;
  END IF;
  RETURN NEW;
END;
$$;

-- Fires alphabetically before stamp_updated_at compares the row on UPDATE.
CREATE TRIGGER stamp_created_at BEFORE INSERT OR UPDATE ON gateway.feishu_subjects
FOR EACH ROW EXECUTE FUNCTION gateway.stamp_feishu_subject_created_at();
