-- A Feishu app must not map two app-scoped open IDs to the same person.
CREATE UNIQUE INDEX feishu_user_mapping_app_union
  ON feishu_user_mapping (app_id, union_id);
