-- Personal sharing is keyed directly by union_id. The old canonical marker
-- was only needed for the removed primary-App authorization model.
DROP INDEX IF EXISTS gateway.feishu_user_mapping_one_canonical;
ALTER TABLE gateway.feishu_user_mapping DROP COLUMN IF EXISTS is_canonical;
