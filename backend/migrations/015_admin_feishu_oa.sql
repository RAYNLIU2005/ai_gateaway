-- Leave historical manual requests unchanged. OA jobs have exactly one source.
ALTER TABLE approvals DROP CONSTRAINT approval_source;
ALTER TABLE approvals ADD CONSTRAINT approval_source CHECK (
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
        AND subject_type = 'person' AND oa_applicant_open_id = subject_id)
    )
  )
);
