CREATE TABLE gateway.object_usage_counts (
  schema text NOT NULL,
  object_name text NOT NULL,
  usage_count bigint NOT NULL CHECK (usage_count > 0),
  PRIMARY KEY (schema, object_name)
);

-- Keep counter writes behind the finalization transition; the runtime can only read the table.
CREATE FUNCTION gateway.count_successful_object_usage() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  INSERT INTO gateway.object_usage_counts AS counts (schema, object_name, usage_count)
  SELECT DISTINCT g.schema, g.object_name, 1
  FROM jsonb_array_elements_text(NEW.grant_ids) AS refs(grant_id)
  JOIN gateway.object_grants AS g ON g.id = refs.grant_id
  ORDER BY g.schema, g.object_name
  ON CONFLICT (schema, object_name) DO UPDATE SET usage_count = counts.usage_count + 1;
  RETURN NULL;
END;
$$;
REVOKE ALL ON FUNCTION gateway.count_successful_object_usage() FROM PUBLIC;

-- Install before backfill so finalization writes wait for the backfill transaction to commit.
CREATE TRIGGER count_successful_object_usage
AFTER UPDATE OF status ON gateway.sql_requests
FOR EACH ROW WHEN (OLD.status = 'executing' AND NEW.status = 'succeeded')
EXECUTE FUNCTION gateway.count_successful_object_usage();

INSERT INTO gateway.object_usage_counts (schema, object_name, usage_count)
SELECT g.schema, g.object_name, count(DISTINCT r.request_id)
FROM gateway.sql_requests AS r
CROSS JOIN LATERAL jsonb_array_elements_text(r.grant_ids) AS refs(grant_id)
JOIN gateway.object_grants AS g ON g.id = refs.grant_id
WHERE r.status = 'succeeded'
GROUP BY g.schema, g.object_name;
