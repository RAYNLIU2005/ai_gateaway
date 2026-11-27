CREATE TABLE feishu_subjects (
  subject_type text NOT NULL CHECK (subject_type IN ('group', 'person')),
  subject_id text NOT NULL,
  name text NOT NULL,
  PRIMARY KEY (subject_type, subject_id)
);

INSERT INTO feishu_subjects (subject_type, subject_id, name)
SELECT 'group', chat_id, name FROM (
  SELECT DISTINCT ON (chat_id) chat_id, name FROM chat_groups
  ORDER BY chat_id, enabled DESC, app_id, tenant_key, id
) AS old_groups;

INSERT INTO feishu_subjects (subject_type, subject_id, name)
SELECT subject_type, subject_id, subject_id FROM (
  SELECT subject_type, subject_id FROM approvals
  UNION
  SELECT subject_type, subject_id FROM object_grants
) AS historical_subjects
ON CONFLICT (subject_type, subject_id) DO NOTHING;

WITH revoked AS (
  UPDATE object_grants AS g SET revoked_at = now()
  WHERE g.subject_type = 'group' AND g.revoked_at IS NULL AND NOT EXISTS (
    SELECT 1 FROM chat_groups AS c WHERE c.enabled AND c.app_id = g.app_id
      AND c.tenant_key = g.tenant_key AND c.chat_id = g.subject_id
  )
  RETURNING g.id, g.approval_id
)
INSERT INTO audit_events (actor, action, resource, details)
SELECT 'system:migration', 'grant.revoked', id,
       jsonb_build_object('approval_id', approval_id, 'reason', 'legacy_group_not_enabled')
FROM revoked;

ALTER TABLE approvals ADD CONSTRAINT approvals_feishu_subject_fk
  FOREIGN KEY (subject_type, subject_id) REFERENCES feishu_subjects (subject_type, subject_id);
ALTER TABLE object_grants ADD CONSTRAINT grants_feishu_subject_fk
  FOREIGN KEY (subject_type, subject_id) REFERENCES feishu_subjects (subject_type, subject_id);

DROP TABLE chat_groups;
