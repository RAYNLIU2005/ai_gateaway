ALTER TABLE gateway.object_grants ADD COLUMN explicitly_revoked boolean NOT NULL DEFAULT false;
ALTER TABLE gateway.regex_grant_rules ADD COLUMN last_sync_error text;
