ALTER TABLE execution_tokens ADD COLUMN deleted_at timestamptz;
ALTER TABLE execution_tokens ADD CONSTRAINT deleted_token_revoked
  CHECK (deleted_at IS NULL OR revoked_at IS NOT NULL);
