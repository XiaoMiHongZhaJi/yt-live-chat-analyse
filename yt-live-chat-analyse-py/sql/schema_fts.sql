-- ============================================================
-- 可选：弹幕全文检索（FTS5）
--
-- 背景：Java 项目里 message 用了 PostgreSQL 的 GIN 全文索引，
--       SQLite 对应方案是 FTS5。这里使用 trigram 分词器，
--       支持中文子串搜索（如 '晚上好'），等价于 LIKE '%晚上好%'。
--
-- 使用建议：
--   1) 大批量导入数据之前不要建 FTS 表/触发器，导入完成后再执行本文件；
--   2) 执行后运行一次 rebuild（见文件末尾）建立索引；
--   3) 之后由触发器自动维护，业务代码无需改动。
--
-- 注意：trigram 分词要求查询词至少 3 个字符；少于 3 个字符时
--       代码会自动降级为 LIKE 查询（见 db/repository.py）。
-- ============================================================

CREATE VIRTUAL TABLE IF NOT EXISTS live_chat_data_fts USING fts5(
    message,
    content='live_chat_data',
    content_rowid='id',
    tokenize='trigram'
);

CREATE VIRTUAL TABLE IF NOT EXISTS living_chat_data_fts USING fts5(
    message,
    content='living_chat_data',
    content_rowid='id',
    tokenize='trigram'
);

-- 同步触发器：新增
CREATE TRIGGER IF NOT EXISTS trg_live_chat_ai AFTER INSERT ON live_chat_data BEGIN
    INSERT INTO live_chat_data_fts(rowid, message) VALUES (new.id, new.message);
END;
CREATE TRIGGER IF NOT EXISTS trg_living_chat_ai AFTER INSERT ON living_chat_data BEGIN
    INSERT INTO living_chat_data_fts(rowid, message) VALUES (new.id, new.message);
END;

-- 同步触发器：删除
CREATE TRIGGER IF NOT EXISTS trg_live_chat_ad AFTER DELETE ON live_chat_data BEGIN
    INSERT INTO live_chat_data_fts(live_chat_data_fts, rowid, message) VALUES ('delete', old.id, old.message);
END;
CREATE TRIGGER IF NOT EXISTS trg_living_chat_ad AFTER DELETE ON living_chat_data BEGIN
    INSERT INTO living_chat_data_fts(living_chat_data_fts, rowid, message) VALUES ('delete', old.id, old.message);
END;

-- 同步触发器：更新
CREATE TRIGGER IF NOT EXISTS trg_live_chat_au AFTER UPDATE ON live_chat_data BEGIN
    INSERT INTO live_chat_data_fts(live_chat_data_fts, rowid, message) VALUES ('delete', old.id, old.message);
    INSERT INTO live_chat_data_fts(rowid, message) VALUES (new.id, new.message);
END;
CREATE TRIGGER IF NOT EXISTS trg_living_chat_au AFTER UPDATE ON living_chat_data BEGIN
    INSERT INTO living_chat_data_fts(living_chat_data_fts, rowid, message) VALUES ('delete', old.id, old.message);
    INSERT INTO living_chat_data_fts(rowid, message) VALUES (new.id, new.message);
END;

-- 首次建表后执行一次（重建全文索引）
INSERT INTO live_chat_data_fts(live_chat_data_fts) VALUES ('rebuild');
INSERT INTO living_chat_data_fts(living_chat_data_fts) VALUES ('rebuild');
