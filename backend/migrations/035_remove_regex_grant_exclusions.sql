-- Regex rules now authorize every matching object in their scope.
-- Cancel legacy restore requests and force active rules through the next snapshot.
UPDATE regex_grant_requests
SET status = 'canceled', decided_at = statement_timestamp(), oa_next_attempt_at = NULL
WHERE operation = 'restore' AND status = 'pending';

UPDATE regex_grant_rules
SET last_snapshot_at = NULL
WHERE active_pattern IS NOT NULL OR approved_pattern IS NOT NULL;

DROP TABLE IF EXISTS regex_grant_exclusions;
