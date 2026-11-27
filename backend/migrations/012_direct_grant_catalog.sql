-- Use the same eligibility for discovery/picking and for saving a direct grant.
CREATE VIEW direct_grant_catalog AS
SELECT c.*,
       CASE
         WHEN c.kind NOT IN ('table', 'view')
           OR c.schema COLLATE "C" !~ '^[a-z_][a-z0-9_]{0,62}$'
           OR c.object_name COLLATE "C" !~ '^[a-z_][a-z0-9_]{0,62}$'
           OR starts_with(c.schema, 'pg_') OR c.schema = 'information_schema'
           THEN 'unsupported'
         WHEN c.registered THEN 'registered'
         ELSE 'review_required'
       END AS direct_grant_state
FROM gateway.object_catalog AS c;

-- Do not grant the management runtime INSERT on the registry itself.
CREATE FUNCTION register_catalog_object(target_schema text, target_name text)
RETURNS text
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
AS $$
  INSERT INTO gateway.approved_objects (schema, object_name, kind)
  SELECT c.schema, c.object_name, c.kind
  FROM gateway.direct_grant_catalog AS c
  WHERE c.schema = target_schema AND c.object_name = target_name
    AND c.direct_grant_state = 'review_required'
  ON CONFLICT (schema, object_name) DO NOTHING
  RETURNING kind;
$$;
REVOKE ALL ON FUNCTION register_catalog_object(text, text) FROM PUBLIC;
