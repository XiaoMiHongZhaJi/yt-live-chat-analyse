-- ============================================================
-- SQLite 建表语句（对应 Java 项目 sql/create_database_pg.sql）
--
-- 说明：
-- 1. 每个年度 SQLite 文件（yt_live_chat_analyse[_年份].sqlite3）都执行本文件，
--    即每个库拥有完全相同的表结构；这与 Java 动态数据源的行为保持一致。
-- 2. 类型映射：
--      bigserial          -> INTEGER PRIMARY KEY AUTOINCREMENT
--      varchar(n) / text  -> TEXT
--      bigint / integer   -> INTEGER
--      smallint / boolean -> INTEGER（0/1，boolean 用 CHECK 约束）
--      numeric(11,3)      -> REAL
--      timestamp          -> TEXT（统一存 'YYYY-MM-DD HH:MM:SS.ffffff'）
-- 3. 时间戳在 Java 项目里是 16 位微秒整数，SQLite 用 INTEGER 可完整保存（< 2^63）。
-- ============================================================

-- ---------------------------- 用户信息统计 ----------------------------
CREATE TABLE IF NOT EXISTS author_info (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    author_id           TEXT    NOT NULL,   -- 用户 id
    first_live_date     TEXT,               -- 首次发言所在的直播日期
    first_author_name   TEXT,               -- 首次发言时的名称
    first_message       TEXT,               -- 首次发言的内容
    first_time_text     TEXT,               -- 首次发言的时间文本
    first_timestamp     INTEGER,            -- 首次发言的时间戳（微秒）
    last_live_date      TEXT,               -- 最近一次发言所在的直播日期
    last_author_name    TEXT,               -- 最近一次发言时的名称
    last_message        TEXT,               -- 最近一次发言的内容
    last_time_text      TEXT,               -- 最近一次发言的时间文本
    last_timestamp      INTEGER,            -- 最近一次发言的时间戳（微秒）
    author_image        TEXT,               -- 用户头像
    message_count       INTEGER,            -- 用户总发言次数
    all_author_names    TEXT,               -- 所有历史名称，逗号分隔
    author_name_count   INTEGER,            -- 历史名称个数
    update_time         TEXT,               -- 最后更新时间
    blocked             INTEGER NOT NULL DEFAULT 0 -- 是否屏蔽：0 正常 1 消息屏蔽 2 昵称屏蔽 4 删除
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_author_id ON author_info(author_id);
CREATE INDEX IF NOT EXISTS idx_author_last_ts ON author_info(last_timestamp DESC);

-- ---------------------------- 屏蔽词 ----------------------------
CREATE TABLE IF NOT EXISTS blocked_keywords (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    keywords     TEXT    NOT NULL,                  -- 屏蔽词关键字
    blocked_type INTEGER DEFAULT 0,                 -- -1 不启用 0 消息和用户名 1 仅消息 2 仅用户名
    update_time  TEXT    DEFAULT (strftime('%Y-%m-%d %H:%M:%f', 'now'))
);

-- ---------------------------- 颜文字 / 表情 ----------------------------
CREATE TABLE IF NOT EXISTS emotes_data (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    emotes_id       TEXT,                               -- 颜文字 id
    images          TEXT,                               -- 颜文字图片
    is_custom_emoji INTEGER DEFAULT 0 CHECK (is_custom_emoji IN (0, 1)), -- 是否 yt 自定义表情
    name            TEXT,                               -- 颜文字名称
    in_use          INTEGER DEFAULT 0 CHECK (in_use IN (0, 1))
);
CREATE INDEX IF NOT EXISTS idx_emotes_name ON emotes_data(name);

-- ---------------------------- 热门弹幕统计（分析结果缓存） ----------------------------
CREATE TABLE IF NOT EXISTS hot_list (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    live_date        TEXT,
    interval_seconds INTEGER,
    count            INTEGER,
    total_count      INTEGER,
    start_timestamp  INTEGER,
    start_second     INTEGER,
    start_time       TEXT,
    end_time         TEXT,
    messages         TEXT               -- JSON 数组字符串
);
CREATE INDEX IF NOT EXISTS idx_hot_list_query ON hot_list(live_date, interval_seconds, id);

-- ---------------------------- 录像弹幕（千万级主表） ----------------------------
-- 去重语义与 Java 一致：insertNotExists 按 timestamp 判重。
-- 用 UNIQUE 索引代替 Java 的 EXISTS 子查询，插入时可直接 INSERT ... ON CONFLICT DO NOTHING。
CREATE TABLE IF NOT EXISTS live_chat_data (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    live_date       TEXT,
    author_image    TEXT,
    author_name     TEXT,
    author_id       TEXT,
    message         TEXT,
    sc_info         TEXT,               -- Super Chat 信息
    sc_amount       TEXT,               -- Super Chat 金额
    time_in_seconds REAL,               -- 发送秒数（原 numeric(11,3)）
    time_text       TEXT,               -- 发送时刻
    timestamp       INTEGER,            -- 16 位微秒时间戳
    emotes_count    INTEGER DEFAULT 0,
    blocked         INTEGER DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_live_chat_timestamp ON live_chat_data(timestamp);
CREATE INDEX IF NOT EXISTS idx_live_chat_date_ts ON live_chat_data(live_date, timestamp);
CREATE INDEX IF NOT EXISTS idx_live_chat_author_id ON live_chat_data(author_id);
CREATE INDEX IF NOT EXISTS idx_live_chat_author_name ON live_chat_data(author_name);
CREATE INDEX IF NOT EXISTS idx_live_chat_blocked ON live_chat_data(blocked);

-- ---------------------------- 直播弹幕（直播过程中的实时弹幕） ----------------------------
CREATE TABLE IF NOT EXISTS living_chat_data (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    live_date       TEXT,
    author_image    TEXT,
    author_name     TEXT,
    author_id       TEXT,
    message         TEXT,
    sc_info         TEXT,
    sc_amount       TEXT,
    time_in_seconds REAL,
    time_text       TEXT,
    timestamp       INTEGER,
    emotes_count    INTEGER DEFAULT 0,
    blocked         INTEGER DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_living_chat_timestamp ON living_chat_data(timestamp);
CREATE INDEX IF NOT EXISTS idx_living_chat_date_ts ON living_chat_data(live_date, timestamp);
CREATE INDEX IF NOT EXISTS idx_living_chat_author_id ON living_chat_data(author_id);
CREATE INDEX IF NOT EXISTS idx_living_chat_author_name ON living_chat_data(author_name);
CREATE INDEX IF NOT EXISTS idx_living_chat_blocked ON living_chat_data(blocked);

-- ---------------------------- 直播信息 ----------------------------
CREATE TABLE IF NOT EXISTS live_info (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    live_date         TEXT,
    url               TEXT,
    title             TEXT,
    img               TEXT,
    timeline          TEXT,              -- 时间线
    summary           TEXT,              -- AI 总结
    mind_map          TEXT,              -- AI 思维导图
    comment_count     INTEGER,
    view_count        INTEGER,
    like_count        TEXT,
    live_chat_count   INTEGER,           -- 录像弹幕数
    living_chat_count INTEGER,           -- 直播弹幕数
    srt_count         INTEGER,           -- 字幕数
    platform          TEXT,              -- y: YouTube, t: Twitch
    start_timestamp   INTEGER,           -- 开播时间戳（微秒）
    duration_time     TEXT,
    live_status       TEXT DEFAULT '0',  -- 0 预告 1 直播中 2 结束 4 删除
    download_status   TEXT DEFAULT '0',  -- 0 未下载 1 下载中 2 已下载 4 失败
    update_time       TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_live_info_date ON live_info(live_date);
CREATE INDEX IF NOT EXISTS idx_live_info_url ON live_info(url);

-- ---------------------------- 直播信息变化日志 ----------------------------
CREATE TABLE IF NOT EXISTS live_info_log (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    live_date         TEXT,
    url               TEXT,
    title             TEXT,
    view_count        INTEGER,
    living_view_count INTEGER,
    like_count        TEXT,
    living_chat_count INTEGER,
    platform          TEXT,
    update_timestamp  INTEGER,
    live_status       TEXT DEFAULT '0',
    update_time       TEXT
);
CREATE INDEX IF NOT EXISTS idx_live_info_log_url ON live_info_log(url, id DESC);

-- ---------------------------- 视频信息 ----------------------------
CREATE TABLE IF NOT EXISTS video_info (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    author_id        TEXT,
    publish_date     TEXT,
    url              TEXT,
    title            TEXT,
    img              TEXT,
    view_count       INTEGER,
    like_count       TEXT,
    platform         TEXT,
    duration_time    TEXT,
    update_time      TEXT,
    comment_count    INTEGER,
    down_song_status TEXT DEFAULT '0'
);

-- ---------------------------- 字幕 ----------------------------
CREATE TABLE IF NOT EXISTS srt_data (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    live_date  TEXT,
    serial     INTEGER,
    start_time TEXT,
    end_time   TEXT,
    content    TEXT
);
CREATE INDEX IF NOT EXISTS idx_srt_date_serial ON srt_data(live_date, serial);

-- ---------------------------- 用户（登录鉴权，固定存主库） ----------------------------
CREATE TABLE IF NOT EXISTS user_entity (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         TEXT NOT NULL,
    user_name       TEXT NOT NULL,
    password        TEXT NOT NULL,       -- bcrypt 哈希，兼容原 Java 数据
    status          TEXT DEFAULT '1',    -- 1 正常 0 禁用 4 删除
    create_time     TEXT DEFAULT (strftime('%Y-%m-%d %H:%M:%f', 'now')),
    update_time     TEXT,
    last_login_time TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_user_name ON user_entity(user_name);

-- ---------------------------- 访问日志 ----------------------------
CREATE TABLE IF NOT EXISTS log_entity (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id        TEXT,
    user_name      TEXT,
    ip             TEXT,
    method         TEXT,
    url            TEXT,
    params         TEXT,
    return_count   INTEGER,
    return_content TEXT,
    spend_time     INTEGER,
    create_time    TEXT DEFAULT (strftime('%Y-%m-%d %H:%M:%f', 'now'))
);
