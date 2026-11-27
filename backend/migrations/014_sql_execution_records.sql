ALTER TABLE gateway.sql_requests
  ADD COLUMN column_count integer CHECK (column_count >= 0),
  ADD COLUMN truncated boolean;

CREATE TABLE gateway.sql_request_originals (
  request_id text PRIMARY KEY REFERENCES gateway.sql_requests(request_id),
  ciphertext bytea NOT NULL,
  expires_at timestamptz NOT NULL DEFAULT (now() + interval '2160 hours')
);
CREATE INDEX sql_request_originals_expiry ON gateway.sql_request_originals (expires_at);

-- The runtime can purge expired originals but cannot rewrite or delete unexpired originals.
CREATE FUNCTION gateway.purge_expired_sql_originals() RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  DELETE FROM gateway.sql_request_originals WHERE expires_at <= statement_timestamp();
$$;
REVOKE ALL ON FUNCTION gateway.purge_expired_sql_originals() FROM PUBLIC;
