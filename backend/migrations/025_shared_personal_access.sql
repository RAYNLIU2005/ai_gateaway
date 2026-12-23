-- Empty on upgrade. Only the migration owner can provision verified bindings.
CREATE TABLE feishu_user_mapping (
  app_id text NOT NULL CHECK (app_id <> ''),
  open_id text NOT NULL CHECK (open_id <> ''),
  union_id text NOT NULL CHECK (union_id ~ '^on_[A-Za-z0-9_-]+$'),
  subject_type text GENERATED ALWAYS AS ('person'::text) STORED,
  is_canonical boolean NOT NULL DEFAULT false,
  verified_at timestamptz NOT NULL DEFAULT now(),
  disabled_at timestamptz,
  PRIMARY KEY (app_id, open_id),
  FOREIGN KEY (subject_type, open_id)
    REFERENCES feishu_subjects (subject_type, subject_id)
);
CREATE UNIQUE INDEX feishu_user_mapping_one_canonical
  ON feishu_user_mapping (union_id) WHERE is_canonical;
CREATE INDEX feishu_user_mapping_union_id ON feishu_user_mapping (union_id);

REVOKE ALL ON feishu_user_mapping FROM PUBLIC;
