CREATE TABLE gateway_app_categories (
  name text PRIMARY KEY CHECK (length(name) BETWEEN 1 AND 100),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  created_by text REFERENCES administrators (id),
  updated_by text REFERENCES administrators (id)
);
REVOKE ALL ON gateway_app_categories FROM PUBLIC;

CREATE TRIGGER stamp_updated_at BEFORE INSERT OR UPDATE ON gateway_app_categories
FOR EACH ROW EXECUTE FUNCTION gateway.stamp_record_updated_at();

INSERT INTO gateway_app_categories (name)
VALUES ('未分类')
ON CONFLICT (name) DO NOTHING;

INSERT INTO gateway_app_categories (name)
SELECT DISTINCT category
FROM gateway_apps
WHERE category <> '未分类'
ON CONFLICT (name) DO NOTHING;

ALTER TABLE gateway_apps
  ADD CONSTRAINT gateway_apps_category_reference
  FOREIGN KEY (category) REFERENCES gateway_app_categories (name) ON UPDATE CASCADE;
