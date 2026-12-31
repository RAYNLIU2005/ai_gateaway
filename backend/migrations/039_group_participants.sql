CREATE TABLE feishu_group_participants (
  app_id text NOT NULL, chat_id text NOT NULL, open_id text NOT NULL,
  union_id text, name text, checked_at timestamptz,
  first_seen_at timestamptz NOT NULL DEFAULT now(),
  last_seen_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (app_id, chat_id, open_id)
);
CREATE INDEX participants_chat ON feishu_group_participants(chat_id,last_seen_at DESC);
INSERT INTO feishu_group_participants(app_id,chat_id,open_id,first_seen_at,last_seen_at)
SELECT app_id,chat_id,sender_open_id,min(created_at),max(created_at)
FROM sql_requests WHERE chat_type='group' AND app_id IS NOT NULL
  AND chat_id IS NOT NULL AND sender_open_id IS NOT NULL AND token_id IS NOT NULL
  AND (status <> 'denied' OR error_code IN ('object_not_granted','unsupported_sql'))
GROUP BY app_id,chat_id,sender_open_id;
ALTER TABLE sql_requests ADD COLUMN sender_name text, ADD COLUMN sender_union_id text;
