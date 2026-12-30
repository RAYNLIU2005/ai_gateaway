ALTER TABLE gateway_apps
  ADD COLUMN category text NOT NULL DEFAULT '未分类';

ALTER TABLE gateway_apps
  ADD CONSTRAINT gateway_apps_category_length CHECK (length(category) BETWEEN 1 AND 100);
