# PostgreSQL → SQLite 数据迁移方案

## 1. 目标与约束

- 数据量：`live_chat_data` 约千万级，其它表从几十条到几十万条不等。
- 访问模式：前端每年一个 tab 页，查询几乎都带 `live_date` 或年份范围。
- 行为要求：接口返回结构、分页、排序、权限与 Java 版保持一致。
- 停机窗口：希望尽量短，最好能灰度切换并可回滚。

---

## 2. 方案选型

| 方案 | 做法 | 优点 | 缺点 | 结论 |
| --- | --- | --- | --- | --- |
| **A. 每年一个 SQLite 文件（推荐）** | 每个年份一个 `.sqlite3`，内含完整表结构；用 `X-Schema` 路由 | 与 Java 动态数据源一一对应；单文件可独立备份/归档；查询只扫当年数据 | 跨年查询需要多库合并 | ✅ 采用 |
| B. 单个 SQLite 文件 | 所有年份放一个库，靠索引区分 | 跨年查询简单 | 单文件过大，千万级索引维护慢，备份困难 | ❌ |
| C. ATTACH 多库 | 主库 ATTACH 年度库，用 `db.table` 查询 | 可跨库 JOIN | 连接管理复杂，写事务跨库风险高 | ❌ 作为备选 |
| D. DuckDB / Parquet | 列存分析 | 分析快 | 与 Flask 业务读写模型不匹配 | ❌ |

**最终方案**：主库（2026）+ 各年度库，每个库结构完全相同；登录用户表固定在主库。
这与现有 Java 版 `DynamicSchemaInterceptor` + `DynamicRoutingDataSource` 的行为完全对应，前端无需改动。

> 跨年统计需求（目前前端没有）：可以在应用层并行查询多个年度库后合并，
> 或用 `ATTACH` 只读打开多个库做 UNION，不影响主流程。

---

## 3. 表结构与类型映射

执行 `sql/schema.sql` 即可在任意年度库创建全部表。

| PostgreSQL | SQLite | 说明 |
| --- | --- | --- |
| `bigserial` | `INTEGER PRIMARY KEY AUTOINCREMENT` | SQLite 的 `INTEGER PRIMARY KEY` 即行号别名 |
| `varchar(n)` | `TEXT` | SQLite 不强制长度；长度由应用层保证 |
| `text` | `TEXT` | 直接对应 |
| `bigint` / `integer` | `INTEGER` | 16 位微秒时间戳在 64 位整数范围内 |
| `smallint` / `boolean` | `INTEGER` | boolean 用 `CHECK (col IN (0,1))` 约束 |
| `numeric(11,3)` | `REAL` | `time_in_seconds` 等小数 |
| `timestamp` | `TEXT` | 统一存 `YYYY-MM-DD HH:MM:SS.ffffff` |
| GIN 全文索引 | FTS5 虚拟表 + 触发器 | 见 `sql/schema_fts.sql` |

### 索引对照

| Java / PG 索引 | SQLite 索引 |
| --- | --- |
| `idx_17811_timestamp` | `uq_live_chat_timestamp`（升级为唯一，兼做去重） |
| `idx_17811_live_date` | `idx_live_chat_date_ts (live_date, timestamp)` |
| `idx_17811_author_name` / `author_id` | 同名普通索引 |
| `idx_17811_message` (GIN) | `live_chat_data_fts` (FTS5 trigram) |
| `uq_idx_author_id` | `uq_author_id` |

> 注意：原版 `insertNotExists` 用 `NOT EXISTS (timestamp = ?)` 判重，
> 全局唯一。SQLite 用 `UNIQUE(timestamp)` + `INSERT OR IGNORE` 实现同样语义，且更快。

---

## 4. 迁移步骤

### 4.1 准备

```bash
pip install -r requirements-dev.txt     # 含 psycopg2-binary
python scripts/init_db.py              # 先建好目标库结构
```

建议先对每个库做一次冷备份：

```bash
cp data/yt_live_chat_analyse.sqlite3 data/backup/
```

### 4.2 全量迁移

```bash
python scripts/migrate_from_pg.py \
  --dsn "host=127.0.0.1 port=5432 dbname=yt_live_chat_analyse user=root password=root" \
  --all-years --start-year 2021 --end-year 2026 \
  --batch 50000
```

脚本做了这些事：

1. PG 侧用 `COPY ... TO STDOUT WITH CSV HEADER` 流式导出（比逐行 INSERT 快一个数量级）；
2. 按 `live_date LIKE 'YYYY%'` 把年度表写入对应 SQLite 文件；
3. 小表（`live_info` / `author_info` / `emotes_data` 等）只写入主库一次；
4. SQLite 侧 `executemany` 批量写入，每 5 万行提交一次；
5. 导入期间 `synchronous=OFF`，结束后恢复 `NORMAL` 并 `ANALYZE`；
6. 用 `INSERT OR IGNORE` 自动丢弃重复时间戳，与 Java 版判重语义一致。

只迁移单一年份：

```bash
python scripts/migrate_from_pg.py --dsn "..." --year 2026
```

### 4.3 建立全文索引

**千万级数据务必在导入完成后再建 FTS**，否则每条插入都要更新虚拟表，导入速度会大幅下降。

导入完成后执行：

```bash
python scripts/init_db.py --fts
```

该脚本会创建 FTS5 虚拟表、同步触发器，并执行一次 `rebuild`。
业务代码会自动检测 FTS 表是否存在：存在且关键词 ≥ 3 字符时用 `MATCH`，否则自动降级 `LIKE`。

### 4.4 校验

```bash
# 对比行数（PG）
psql -c "SELECT count(*) FROM live_chat_data WHERE live_date LIKE '2026%'"

# 对比行数（SQLite）
python -c "import sqlite3; print(sqlite3.connect('data/yt_live_chat_analyse.sqlite3').execute('select count(*) from live_chat_data').fetchone()[0])"
```

抽样对比内容：

```sql
-- 两边各取同一 timestamp 的记录，比较 message / author_name / timestamp
SELECT id, live_date, author_name, message, timestamp
FROM live_chat_data WHERE live_date = '2026-08-24' ORDER BY timestamp LIMIT 20;
```

接口层对比：用同一组参数分别请求 Java 版和 Flask 版，对比 `code / count / data` 的条数与关键字段。

### 4.5 灰度切换

建议顺序：

1. **只读镜像阶段**：Flask 指向迁移后的 SQLite，PG 仍是主库；定时增量同步。
2. **双跑阶段**：两个服务同时对外（内部），对比接口返回差异。
3. **只读切流**：先把查询类接口切到 Flask，写操作仍走 Java。
4. **全量切流**：确认一周无差异后切换全部流量。
5. **保留回滚**：PG 库和 Java 服务至少保留一个月。

---

## 5. 增量同步

全量迁移后，PG 每天仍可能有新数据。推荐按天增量：

```bash
python scripts/migrate_from_pg.py --dsn "..." --year 2026 --batch 10000
```

由于使用 `INSERT OR IGNORE`，重复执行不会产生重复数据，可放心用定时任务（如每天凌晨 3 点）调用。
新年份开始时的处理：

1. 在 `config.py` 的 `SCHEMA_LIST` 加入新年份；
2. 前端 `js/public.js` 的 `schemaList` 加入新年份；
3. 执行 `python scripts/init_db.py` 建新库；
4. 用 `--year 新年份` 迁移该年数据。

---

## 6. 性能预估与优化建议

| 项目 | 预估 |
| --- | --- |
| 千万条弹幕 SQLite 文件 | 约 2~4 GB（取决于消息长度） |
| 单条按 `timestamp` 查询 | 毫秒级（唯一索引） |
| 按 `live_date` + 时间范围分页 | 毫秒级（复合索引） |
| 关键词模糊搜索 | FTS5 毫秒级；降级 LIKE 时可能秒级 |
| 全量导入（千万级） | 约 10~30 分钟（SSD，取决于 PG 读取速度） |

进一步优化建议：

1. **深分页**：`OFFSET` 很大时会变慢，可改用基于 `timestamp` 的游标分页（`WHERE timestamp > ?`）。
2. **冷热分离**：老旧年份库可压缩归档，只在需要时 `ATTACH` 只读打开。
3. **定期 `VACUUM`**：删除大量数据后执行，回收空间。
4. **备份**：WAL 模式下建议用 `sqlite3 .backup` 在线备份，不要直接拷贝正在写入的库文件。

---

## 7. 风险与注意事项

| 风险 | 说明 / 处理 |
| --- | --- |
| 时间戳精度 | 16 位微秒整数，SQLite `INTEGER` 可完整保存（上限 9.22e18），不要转 `REAL` |
| `varchar(0)` | PG 里 `platform` / `live_status` 声明为 `varchar(0)`，实际存 1 字符；SQLite 用 `TEXT` 无此问题 |
| 布尔值 | PG `true/false` 迁移时转成 `1/0` |
| 重复数据 | 源库若存在相同 `timestamp` 的多条记录，迁移会丢弃后者；可先运行 `sql/delete_chat_data_duplicates.sql` 清理 |
| 密码哈希 | 原库是 bcrypt `$2a$` 格式，Flask 版用 `bcrypt.checkpw` 兼容，无需重置密码 |
| JWT | 原 token 由 JJWT 签发，PyJWT 不互通；上线后所有用户需重新登录一次 |
| FTS 与导入顺序 | 先导入后建 FTS，否则导入极慢 |
| 并发写 | SQLite 同一时刻只有一个写者；已配置 `busy_timeout` 与 WAL，批量导入建议避开业务高峰 |

---

## 8. 回滚

1. 停止 Flask 服务，流量切回 Java / PostgreSQL。
2. SQLite 文件是只读镜像，不需要反向同步。
3. 如需保留切换期间在 Flask 上产生的新数据，可用 `scripts/migrate_from_pg.py` 的逆向逻辑
   （SQLite → PG，按 `timestamp` 增量）回写，或人工导出新增记录。
