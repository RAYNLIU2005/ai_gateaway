-- Personal Feishu subjects use union_id as the stable subject key.
-- Application-scoped open_id remains in feishu_user_mapping.
ALTER TABLE approvals DROP CONSTRAINT approval_source;

DO $$
BEGIN
  IF EXISTS (
    SELECT 1
    FROM feishu_user_mapping
    GROUP BY app_id, open_id
    HAVING count(DISTINCT union_id) > 1
  ) THEN
    RAISE EXCEPTION 'Cannot migrate a personal subject with conflicting Union IDs';
  END IF;

  IF EXISTS (
    SELECT 1
    FROM feishu_user_mapping
    GROUP BY open_id
    HAVING count(DISTINCT union_id) > 1
  ) THEN
    RAISE EXCEPTION 'Cannot migrate shared legacy subjects with conflicting Union IDs';
  END IF;

  IF EXISTS (
    SELECT 1
    FROM feishu_user_mapping
    GROUP BY app_id, union_id
    HAVING count(*) > 1
  ) THEN
    RAISE EXCEPTION 'Cannot migrate duplicate Union ID bindings in one app';
  END IF;

  IF EXISTS (
    SELECT 1
    FROM (
      SELECT g.subject_type, g.app_id, g.schema, g.object_name,
             COALESCE(m.union_id, g.subject_id) AS effective_subject_id,
             count(*) AS grant_count
      FROM object_grants AS g
      LEFT JOIN feishu_user_mapping AS m
        ON m.app_id = g.app_id AND m.open_id = g.subject_id
      WHERE g.subject_type = 'person' AND g.revoked_at IS NULL
      GROUP BY g.subject_type, g.app_id, g.schema, g.object_name,
               COALESCE(m.union_id, g.subject_id)
      HAVING count(*) > 1
    ) AS duplicates
  ) THEN
    RAISE EXCEPTION 'Cannot merge duplicate active personal grants';
  END IF;

  IF EXISTS (
    SELECT 1
    FROM (
      SELECT e.app_id, e.schema, e.object_name,
             COALESCE(m.union_id, e.subject_id) AS effective_subject_id,
             count(*) AS exclusion_count
      FROM regex_grant_exclusions AS e
      LEFT JOIN feishu_user_mapping AS m
        ON m.app_id = e.app_id AND m.open_id = e.subject_id
      WHERE e.subject_type = 'person'
      GROUP BY e.app_id, e.schema, e.object_name,
               COALESCE(m.union_id, e.subject_id)
      HAVING count(*) > 1
    ) AS duplicates
  ) THEN
    RAISE EXCEPTION 'Cannot merge duplicate personal regex exclusions';
  END IF;
END $$;

DO $$
DECLARE
  constraint_name text;
BEGIN
  SELECT c.conname
  INTO constraint_name
  FROM pg_constraint AS c
  WHERE c.conrelid = 'feishu_user_mapping'::regclass
    AND c.confrelid = 'feishu_subjects'::regclass
  LIMIT 1;
  IF constraint_name IS NOT NULL THEN
    EXECUTE format('ALTER TABLE feishu_user_mapping DROP CONSTRAINT %I', constraint_name);
  END IF;
END $$;

INSERT INTO feishu_subjects (subject_type, subject_id, name)
SELECT 'person', m.union_id, COALESCE(s.name, m.union_id)
FROM (
  SELECT DISTINCT ON (union_id) union_id, open_id
  FROM feishu_user_mapping
  ORDER BY union_id, app_id, open_id
) AS m
LEFT JOIN feishu_subjects AS s
  ON s.subject_type = 'person' AND s.subject_id = m.open_id
ON CONFLICT (subject_type, subject_id) DO NOTHING;

UPDATE approvals AS a
SET subject_id = m.union_id
FROM feishu_user_mapping AS m
WHERE a.subject_type = 'person'
  AND a.app_id = m.app_id
  AND a.subject_id = m.open_id;

UPDATE object_grants AS g
SET subject_id = m.union_id
FROM feishu_user_mapping AS m
WHERE g.subject_type = 'person'
  AND g.app_id = m.app_id
  AND g.subject_id = m.open_id;

UPDATE regex_grant_rules AS r
SET subject_id = m.union_id
FROM feishu_user_mapping AS m
WHERE r.subject_type = 'person'
  AND r.app_id = m.app_id
  AND r.subject_id = m.open_id;

UPDATE regex_grant_exclusions AS e
SET subject_id = m.union_id
FROM feishu_user_mapping AS m
WHERE e.subject_type = 'person'
  AND e.app_id = m.app_id
  AND e.subject_id = m.open_id;

DELETE FROM feishu_subjects AS s
USING feishu_user_mapping AS m
WHERE s.subject_type = 'person'
  AND s.subject_id = m.open_id
  AND m.open_id <> m.union_id;

ALTER TABLE feishu_user_mapping
  ADD CONSTRAINT feishu_user_mapping_union_subject_fk
  FOREIGN KEY (subject_type, union_id)
  REFERENCES feishu_subjects (subject_type, subject_id);

CREATE UNIQUE INDEX feishu_user_mapping_one_app_union
  ON feishu_user_mapping (app_id, union_id);

ALTER TABLE approvals
  ADD CONSTRAINT approval_source CHECK (
    (oa_status IS NULL AND requested_by IS NOT NULL AND oa_token_id IS NULL
      AND oa_applicant_open_id IS NULL AND oa_chat_id IS NULL AND oa_message_id IS NULL
      AND oa_definition_code IS NULL AND oa_form IS NULL AND oa_instance_code IS NULL
      AND oa_next_attempt_at IS NULL AND oa_error IS NULL AND oa_attempt = 0)
    OR (oa_status IS NOT NULL AND decided_by IS NULL AND oa_applicant_open_id IS NOT NULL
      AND oa_definition_code IS NOT NULL AND oa_form IS NOT NULL AND jsonb_typeof(oa_form) = 'array'
      AND (
        (requested_by IS NULL AND oa_token_id IS NOT NULL
          AND oa_chat_id IS NOT NULL AND oa_message_id IS NOT NULL)
        OR (requested_by IS NOT NULL AND oa_token_id IS NULL
          AND oa_chat_id IS NULL AND oa_message_id IS NULL
          AND subject_type = 'person')
      )
    )
  );
