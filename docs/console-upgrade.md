# 控制台升级与历史核对

适用基线为 dev 的 eeb9e97。这里的版本号表示 backend/migrations 文件名，不代表生产库实际状态。控制台此次没有新增 DDL。升级前先查询真实管理库的 schema_migrations，不能仅根据镜像名、仓库分支或最大编号判断。

## 1. 可恢复范围

| 内容 | 处理方式 | 不能据此推断 |
|---|---|---|
| 历史请求量、状态、耗时、错误码 | 直接查询 sql_requests，P50 / P95 只纳入非空耗时 | 历史未采集的分段耗时、完整校验路径 |
| 应用与主体 | 按 app_id、群 chat_id、私聊 sender_union_id 关联当前目录。保留未知项 | 当时的名称、分类、成员和实际可用权限 |
| 历史私聊 | 快照为空时，仅在详情用相同请求、资源、令牌且唯一的审计 union_id 补显 | 不覆盖姓名、原始身份或从当前 open_id 映射反推历史 |
| 数据对象 | grant_ids 对应的授权记录，按请求和对象去重。保留已撤销的历史引用 | 缺失引用、被拒绝 SQL 的完整表清单 |
| 群内触发人 | 039 按应用、群、open_id 聚合最早与最晚时间。修复工具再要求租户匹配 | 全量群成员、未触发请求的人员 |
| SQL 原文 | 留存期内使用原密钥，经所有者审计读取 | 过期原文、未保存的结果行、消息正文、绑定参数 |

历史身份排名只使用已有身份快照，不把审计补显混入聚合。已放行包含执行中、失败、超时和取消。各对象请求数相加可能超过总请求量。历史补齐不创建审批、令牌或有效授权。

## 2. 核实版本和环境

- 039 已应用且历史完整时，先验证即可。无需重复跑历史 SQL。Compose 中 migration 会按 schema_migrations 跳过已执行版本。
- 035 至 038 使用备份副本逐步演练。036 引入默认分类，037 登记分类，038 将 catalog_settings 原地更名并增加 options，039 新增群触发人聚合及两个可空身份字段。旧记录空值符合预期。不要手工重建 settings。
- 更老版本或迁移断档必须先做专项演练。018/020 涉及租户绑定，028/029 会合并重复授权、切换身份键并删除重复行，035 移除旧排除表。保留完整备份及旧表导出，检查原授权 ID 到保留 ID 的对应关系、审批引用和排除语义。逐主体比对有效权限，差异未确认前停止。工具对此类版本主动报错，不能靠手填迁移历史解决。
- 核对管理库实例、库名、schema、租户与生产当前值。旧部署可能为 gateway，新默认 public，不能混用。保留原 GATEWAY_SOURCE_ID、LDAP 配置、证书、网关密钥及旧镜像摘要。GATEWAY_SQL_ORIGINAL_KEY 与 GATEWAY_FEISHU_APP_SECRET_KEY 需在独立的受控密钥库备份并测试可解密。备份角色权限和服务配置，不把凭证放入命令行、Git 或日志。

## 3. 备份与恢复演练

在仓库根目录使用 Bash，安装 backend 锁定依赖及兼容的 PostgreSQL 客户端。用受保护的 pg_service.conf 和口令文件预设两个服务，管理库和隔离演练空库分别配置 dbname，启用规定的 TLS 校验。以下变量由部署环境提供。先演练，正式切换时重新停写并做最终备份。停写包括所有后端实例、定时任务、审批轮询及目录同步，排空执行中请求，暂缓 Agent 发送。演练副本隔离外网、业务数据库和真实飞书，禁用外部副作用。

```bash
set -euo pipefail
umask 077
: "${PGSERVICE:?指定源管理库服务}" "${RESTORE_SERVICE:?指定独立空库服务}"
: "${GATEWAY_MANAGEMENT_DB_NAME:?}" "${GATEWAY_MANAGEMENT_DB_SCHEMA:?}"
: "${GATEWAY_FEISHU_TENANT_KEY:?}" "${RESTORE_DB:?}" "${BACKUP_DIR:?受控加密目录}"
test "$RESTORE_SERVICE" != "$PGSERVICE"
test "$RESTORE_DB" != "$GATEWAY_MANAGEMENT_DB_NAME"
export PGSERVICE GATEWAY_MANAGEMENT_DB_NAME GATEWAY_MANAGEMENT_DB_SCHEMA GATEWAY_FEISHU_TENANT_KEY
guard() { backend/.venv/bin/python scripts/history-guard.py "$@"; }
guard inspect
release_dir=$(mktemp -d "$BACKUP_DIR/gateway.XXXXXXXX")
guard snapshot --manifest "$release_dir/before.json"
pg_dump --dbname="service=$PGSERVICE" --format=custom --file="$release_dir/management.dump"
pg_restore --list "$release_dir/management.dump" > "$release_dir/archive.list"
(cd "$release_dir" && sha256sum management.dump before.json > SHA256SUMS && sha256sum -c SHA256SUMS)
(
  export PGSERVICE="$RESTORE_SERVICE" GATEWAY_MANAGEMENT_DB_NAME="$RESTORE_DB"
  test "$(psql -XAt -d "service=$PGSERVICE" -c 'select current_database()')" = "$RESTORE_DB"
  test "$(psql -XAt -d "service=$PGSERVICE" -c "select count(*) from pg_class where relkind in ('r','p') and relnamespace::regnamespace::text not in ('pg_catalog','information_schema')")" = 0
  pg_restore --single-transaction --exit-on-error --dbname="service=$PGSERVICE" "$release_dir/management.dump"
  guard verify --manifest "$release_dir/before.json"
)
```

先在演练实例预建原有角色和必要扩展。pg_dump 是单库逻辑备份，无法替代角色、密钥、证书及持续 WAL 归档。保护并异地保存备份，遵守原文保留策略。verify 比对源版本已有业务表的旧列、行数和排序内容摘要，允许新增列及 settings 更名。039 基线覆盖 18 张表，不包含会话、速率限制、扫描缓存、索引及权限定义。摘要只适用于停写期间；大库需预估排序、磁盘与超时。不要在验证失败后继续切流。

## 4. 分阶段切换

在隔离副本将 Docker 运行配置明确指向副本，确认与 guard 的库、schema、租户一致。PGSERVICE 只控制核对工具，不能切换 Gateway 容器的数据库。正式环境使用相同的已验证镜像摘要和原生产数据库配置。仓库的标签发布脚本会直接重启整套服务，不能把它当作分阶段检查。以下是手工维护窗口路径，别与自动发布并行。保留原 Compose 项目名和环境文件路径。

```bash
gateway_compose() { docker compose -f compose.yaml -f compose.production.yaml "$@"; }
gateway_compose config --quiet
gateway_compose pull
# 正式窗口先停止旧栈写入并完成上节最终备份
gateway_compose stop frontend backend
# 确认已在停写后生成最终 before.json 与一致性备份，并验证可恢复性
gateway_compose run --rm --no-deps migration
guard inspect
guard verify --manifest "$release_dir/before.json"
guard snapshot --manifest "$release_dir/migrated.json"
guard repair
```

确认 pending 为空。repair 默认只读。候选数不为零时，先在副本核对，验证通过后才在正式维护窗口显式执行以下可选步骤。锁超时、租户不符、版本不符或修复后仍有缺口将停止。写入事务只插入缺失群触发人、扩展首次/末次时间，不覆盖姓名、union_id、授权和请求快照。

```bash
guard repair --apply
guard repair
guard snapshot --manifest "$release_dir/after.json"
```

第二次预览应为 (0, 0)。若修改了已有参与人表，migrated 与 after 仅允许 feishu_group_participants 的摘要变化。用下列检查确认，禁止用新快照覆盖原基线。

```bash
python3 - "$release_dir/migrated.json" "$release_dir/after.json" <<'PY'
import json,sys
old,new=[json.load(open(p))["tables"] for p in sys.argv[1:]]
# 跨版本新增列时，应对照迁移后、补齐前另存的快照
for name in old:
    if name == "feishu_group_participants":
        if new[name]["rows"] < old[name]["rows"]: raise SystemExit(name)
    elif old[name] != new[name]: raise SystemExit("核对迁移新增列或异常变更: "+name)
PY
```

启动前确认没有未解释差异。使用同一镜像复跑 migration 会跳过已登记版本。正式恢复流量前，检查 readyz、应用列表和令牌状态、群/私聊隔离、授权来源、审批状态、近期异常、旧审计和一条仍在有效期内的 SQL 原文。原文读取本身会生成审计，须放在静态比对之后。检查分析请求是否满足管理库超时限制。

```bash
gateway_compose up -d --no-build --pull never --wait --wait-timeout 150
gateway_compose ps -a
curl -fsS "http://127.0.0.1:${GATEWAY_HTTP_PORT:-8080}/readyz"
```

## 5. 回滚

- 保持入口关闭。已是 039 且无结构变化时优先回退前后端到上一组镜像摘要，保持原管理库和密钥。故障期间产生的新审计和授权不要删除。
- 发生不兼容迁移或核对失败时，保留现场库，恢复最终备份到另一个空库。还原角色、权限和密钥，再用 before.json 验证。切换旧版本配置前核对所有写入者。禁止原地清库、删卷、删迁移记录或反向执行未经验证的 SQL。
- 如已恢复流量，旧备份无法覆盖之后的新写入。先冻结写入并保全现场，使用已验证的时间点恢复和增量对账方案，核对审批外部状态与授权变更，禁止仅切回旧快照后丢弃新库。
