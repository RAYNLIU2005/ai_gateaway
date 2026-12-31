-- Preserve catalog view dependencies, revision, timestamp trigger and existing values.
ALTER TABLE catalog_settings RENAME TO settings;
ALTER TABLE settings ADD COLUMN options jsonb NOT NULL DEFAULT '{}'
  CHECK (jsonb_typeof(options) = 'object' AND octet_length(options::text) <= 65536);
