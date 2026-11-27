ALTER TABLE approvals
  ALTER COLUMN requested_by DROP NOT NULL,
  ADD COLUMN oa_token_id text REFERENCES execution_tokens(id),
  ADD COLUMN oa_applicant_open_id text,
  ADD COLUMN oa_chat_id text,
  ADD COLUMN oa_message_id text,
  ADD COLUMN oa_definition_code text,
  ADD COLUMN oa_form jsonb,
  ADD COLUMN oa_instance_code text UNIQUE,
  ADD COLUMN oa_status text CHECK (oa_status IN (
    'queued', 'pending', 'approved', 'rejected', 'canceled', 'deleted', 'blocked'
  )),
  ADD COLUMN oa_error text,
  ADD COLUMN oa_next_attempt_at timestamptz,
  ADD COLUMN oa_attempt bigint NOT NULL DEFAULT 0,
  ADD CONSTRAINT approval_source CHECK (
    (requested_by IS NOT NULL AND oa_token_id IS NULL AND oa_status IS NULL)
    OR (requested_by IS NULL AND decided_by IS NULL AND oa_token_id IS NOT NULL
      AND oa_applicant_open_id IS NOT NULL AND oa_chat_id IS NOT NULL
      AND oa_message_id IS NOT NULL AND oa_definition_code IS NOT NULL
      AND oa_form IS NOT NULL AND jsonb_typeof(oa_form) = 'array' AND oa_status IS NOT NULL)
  );

CREATE UNIQUE INDEX oa_approval_message ON approvals (app_id, tenant_key, oa_message_id)
  WHERE oa_token_id IS NOT NULL;
CREATE INDEX oa_approval_due ON approvals (app_id, tenant_key, oa_next_attempt_at)
  WHERE oa_next_attempt_at IS NOT NULL;
