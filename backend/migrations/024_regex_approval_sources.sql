-- Preserve historical administrator requests and distinguish Agent-originated OA requests.
ALTER TABLE regex_grant_requests
  ALTER COLUMN requested_by DROP NOT NULL,
  ADD COLUMN reason text,
  ADD COLUMN oa_token_id text REFERENCES execution_tokens (id),
  ADD COLUMN oa_chat_id text,
  ADD COLUMN oa_message_id text,
  ADD CONSTRAINT regex_grant_request_origin CHECK (
    (requested_by IS NOT NULL AND oa_token_id IS NULL AND oa_chat_id IS NULL AND oa_message_id IS NULL)
    OR (requested_by IS NULL AND oa_token_id IS NOT NULL AND oa_chat_id IS NOT NULL
        AND oa_message_id IS NOT NULL AND reason IS NOT NULL AND operation = 'set_pattern')
  );

CREATE UNIQUE INDEX regex_grant_agent_message ON regex_grant_requests (app_id, tenant_key, oa_message_id)
  WHERE oa_message_id IS NOT NULL;
CREATE INDEX regex_grant_approval_list ON regex_grant_requests (created_at DESC, id DESC);
