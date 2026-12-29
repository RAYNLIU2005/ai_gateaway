ALTER TABLE regex_grant_rules ALTER COLUMN app_id DROP NOT NULL;

-- Preserve all existing exclusions for future subject rules without changing OA scopes.
-- The exclusion primary key is non-null; an empty ID cannot identify a Feishu app.
INSERT INTO regex_grant_exclusions (subject_type, subject_id, app_id, schema, object_name, created_at)
SELECT subject_type, subject_id, '', schema, object_name, min(created_at)
FROM regex_grant_exclusions
GROUP BY subject_type, subject_id, schema, object_name
ON CONFLICT DO NOTHING;
