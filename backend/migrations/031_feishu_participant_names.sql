CREATE TABLE feishu_participant_names (
  app_id text NOT NULL REFERENCES gateway_apps(app_id),
  sender_open_id text NOT NULL,
  name text NOT NULL,
  refreshed_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (app_id, sender_open_id)
);
