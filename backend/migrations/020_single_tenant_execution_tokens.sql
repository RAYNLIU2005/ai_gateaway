-- Prevent old writers from adding a token between validation and dropping the column.
LOCK TABLE gateway.execution_tokens IN ACCESS EXCLUSIVE MODE;

DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM gateway.execution_tokens AS t
    WHERE t.tenant_key IS DISTINCT FROM (SELECT tenant_key FROM gateway.tenant_binding)
  ) THEN
    RAISE EXCEPTION 'Execution tokens contain records outside the bound tenant';
  END IF;
END;
$$;

ALTER TABLE gateway.execution_tokens DROP COLUMN tenant_key;
