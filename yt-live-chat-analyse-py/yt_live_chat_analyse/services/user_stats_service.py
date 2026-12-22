"""用户统计服务：活跃用户排行、个人画像、发言词云。

与项目其他服务保持一致：
  - 底层仍按年份分库（config.SCHEMA_LIST），跨年查询在这里合并；
  - 返回的 dict 用下划线列名，响应阶段由 CamelCaseJSONProvider 统一转驼峰；
  - 弹幕统计只算 blocked = 0 的记录，和弹幕列表行为一致。
"""

import re
from collections import Counter
from datetime import datetime, timedelta

import config
from ..db.repository import query_all, query_one

# ---------------- 词云分词（不引入额外依赖） ----------------
_EMOTE_RE = re.compile(r":([A-Za-z0-9_\-+]+):")
_LATIN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_']*")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
_URL_RE = re.compile(r"https?://\S+")

# 常见语气词 / 代词，词云里没有统计价值
_STOPWORDS = {
    "的", "了", "啊", "吧", "呢", "哦", "噢", "哈", "呀", "啦", "嘛", "吗", "是", "我", "你", "他", "她", "它",
    "们", "这", "那", "就", "都", "也", "很", "还", "有", "在", "和", "与", "不", "没", "被", "把", "给", "对",
    "一个", "什么", "怎么", "这样", "那样", "可以", "自己", "我们", "你们", "他们", "现在", "已经", "因为",
    "不是", "就是", "没有", "还是", "这么", "那么", "这个", "那个", "一样", "所以", "但是", "然后",
    "觉得", "感觉", "知道", "时候", "真的", "开始", "大家", "一起", "可能", "其实",
    "the", "and", "for", "you", "are", "not", "with", "this", "that", "have", "lol", "www", "com",
}


def _schema_key(schema: str) -> str:
    """把前端年份（如 2026）归一化成本地 schema 标识（main）。"""
    return config.DEFAULT_SCHEMA if schema in (config.DEFAULT_YEAR, "main", "") else schema


def _available_schemas() -> list:
    """返回当前实际存在的年度库标识。"""
    result = []
    for schema in config.SCHEMA_LIST:
        key = _schema_key(schema)
        if key not in result and config.db_path(key).exists():
            result.append(key)
    return result or [config.DEFAULT_SCHEMA]


def _schemas_for_range(start_date: str, end_date: str) -> list:
    """按日期范围挑选需要跨库查询的年度库，避免每次都扫全部库。"""
    try:
        start_year = int(str(start_date)[:4])
        end_year = int(str(end_date)[:4])
    except (TypeError, ValueError):
        return _available_schemas()

    result = []
    for schema in config.SCHEMA_LIST:
        if schema == "et":
            if start_year <= 2020:
                key = _schema_key(schema)
                if key not in result and config.db_path(key).exists():
                    result.append(key)
            continue
        if not schema[:4].isdigit():
            continue
        year = int(schema[:4])
        if start_year <= year <= end_year:
            key = _schema_key(schema)
            if key not in result and config.db_path(key).exists():
                result.append(key)
    return result or _available_schemas()


def _date_bounds(start_date: str, end_date: str):
    """把 YYYY-MM-DD 转成 live_date 的 [起点, 终点) 区间，可直接走索引。"""
    try:
        start = datetime.strptime(str(start_date)[:10], "%Y-%m-%d")
        end = datetime.strptime(str(end_date)[:10], "%Y-%m-%d")
    except (TypeError, ValueError):
        return None
    if end < start:
        start, end = end, start
    return start.strftime("%Y-%m-%d"), (end + timedelta(days=1)).strftime("%Y-%m-%d")


def _latest_author_detail(author_id: str, schemas: list) -> dict:
    """取该用户在指定库里最近一条弹幕的昵称和头像。"""
    best = None
    sql = (
        "SELECT author_name, author_image, timestamp FROM live_chat_data "
        "WHERE author_id = ? AND blocked = 0 "
        "ORDER BY timestamp DESC, id DESC LIMIT 1"
    )
    for schema in schemas:
        row = query_one(sql, (author_id,), schema=schema)
        if row and (best is None or (row.get("timestamp") or 0) > (best.get("timestamp") or 0)):
            best = row
    return best or {}


def query_active_users(start_date: str, end_date: str, limit: int = 10) -> list:
    """按 author_id 分组统计指定日期范围内的发言次数，返回发言最多的前 N 人。

    日期范围可以跨年：按年份拆分到对应的 SQLite 文件查询后在内存里合并。
    """
    bounds = _date_bounds(start_date, end_date)
    if bounds is None:
        return []
    limit = min(max(1, int(limit or 10)), 50)
    schemas = _schemas_for_range(start_date, end_date)
    sql = (
        "SELECT author_id, COUNT(*) AS message_count, MAX(timestamp) AS last_timestamp "
        "FROM live_chat_data WHERE blocked = 0 AND author_id IS NOT NULL AND author_id != '' "
        "AND live_date >= ? AND live_date < ? GROUP BY author_id"
    )

    merged = {}
    for schema in schemas:
        for row in query_all(sql, bounds, schema=schema):
            author_id = row["author_id"]
            item = merged.get(author_id)
            if item is None:
                merged[author_id] = dict(row)
            else:
                item["message_count"] += row["message_count"]
                if (row.get("last_timestamp") or 0) > (item.get("last_timestamp") or 0):
                    item["last_timestamp"] = row["last_timestamp"]

    ordered = sorted(
        merged.values(),
        key=lambda item: (-item["message_count"], -(item.get("last_timestamp") or 0)),
    )[:limit]

    result = []
    for item in ordered:
        detail = _latest_author_detail(item["author_id"], schemas)
        result.append({
            "author_id": item["author_id"],
            "author_name": detail.get("author_name") or item["author_id"],
            "author_image": detail.get("author_image"),
            "message_count": item["message_count"],
        })
    return result


def query_author_by_date(author_id: str, start_date: str, end_date: str) -> list:
    """某个用户指定范围内的按直播日期统计，附带直播地址用于跳转。"""
    bounds = _date_bounds(start_date, end_date)
    if not author_id or bounds is None:
        return []
    sql = (
        "SELECT substr(t.live_date, 1, 10) AS live_date, COUNT(*) AS message_count, "
        "MAX(i.url) AS url FROM live_chat_data t "
        "LEFT JOIN live_info i ON substr(i.live_date, 1, 10) = substr(t.live_date, 1, 10) "
        "WHERE t.author_id = ? AND t.blocked = 0 AND t.live_date >= ? AND t.live_date < ? "
        "GROUP BY substr(t.live_date, 1, 10) ORDER BY live_date ASC"
    )
    merged = {}
    for schema in _schemas_for_range(start_date, end_date):
        for row in query_all(sql, (author_id, *bounds), schema=schema):
            live_date = row["live_date"]
            item = merged.get(live_date)
            if item is None:
                merged[live_date] = dict(row)
            else:
                item["message_count"] += row["message_count"]
                item["url"] = item.get("url") or row.get("url")
    return [merged[key] for key in sorted(merged)]


def name_suggestions(keyword: str = "", limit: int = 10, schema: str = config.DEFAULT_SCHEMA) -> list:
    """用户名下拉：无关键词时给本年度发言最多的前 N 人，有关键词时跨库实时搜索。"""
    limit = min(max(1, int(limit or 10)), 50)
    keyword = (keyword or "").strip()
    if keyword:
        sql = (
            "SELECT last_author_name AS author_name, MAX(message_count) AS message_count "
            "FROM author_info WHERE blocked = 0 AND "
            "(last_author_name LIKE ? OR all_author_names LIKE ?) "
            "GROUP BY last_author_name ORDER BY message_count DESC LIMIT ?"
        )
        rows = []
        for db in _available_schemas():
            rows.extend(query_all(sql, (f"%{keyword}%", f"%{keyword}%", limit), schema=db))
    else:
        # 本年度前 10；如果该库还没有 author_info，退回全部年度库里找
        rows = query_all(
            "SELECT last_author_name AS author_name, message_count FROM author_info "
            "WHERE blocked = 0 AND last_author_name IS NOT NULL AND last_author_name != '' "
            "ORDER BY message_count DESC LIMIT ?",
            (limit,),
            schema=_schema_key(schema),
        )
        if not rows:
            rows = query_all(
                "SELECT last_author_name AS author_name, MAX(message_count) AS message_count "
                "FROM author_info WHERE blocked = 0 AND last_author_name IS NOT NULL "
                "GROUP BY last_author_name ORDER BY message_count DESC LIMIT ?",
                (limit,),
            )

    # 同一个昵称可能出现在多个年度库，按昵称去重
    merged = {}
    for row in rows:
        name = row.get("author_name")
        if not name:
            continue
        old = merged.get(name)
        if old is None or (row.get("message_count") or 0) > (old.get("message_count") or 0):
            merged[name] = {"author_name": name, "message_count": row.get("message_count") or 0}
    return sorted(merged.values(), key=lambda item: (-item["message_count"], item["author_name"]))[:limit]


def authors_by_name(author_name: str) -> list:
    """按昵称查所有可能的 author_id（重名确认用）。"""
    author_name = (author_name or "").strip()
    if not author_name:
        return []
    chat_sql = (
        "SELECT author_id, COUNT(*) AS message_count, "
        "GROUP_CONCAT(DISTINCT author_name) AS author_names "
        "FROM live_chat_data WHERE author_name = ? AND author_id IS NOT NULL AND author_id != '' "
        "GROUP BY author_id"
    )
    info_sql = (
        "SELECT author_id, MAX(message_count) AS message_count, "
        "MAX(last_author_name) AS author_names FROM author_info "
        "WHERE (last_author_name = ? OR first_author_name = ?) AND author_id IS NOT NULL "
        "GROUP BY author_id"
    )

    merged = {}
    for schema in _available_schemas():
        for row in query_all(chat_sql, (author_name,), schema=schema):
            _merge_author(merged, row, "chat")
        for row in query_all(info_sql, (author_name, author_name), schema=schema):
            _merge_author(merged, row, "info")

    result = []
    for item in merged.values():
        item.pop("_chat_count", None)
        names = [name.strip() for name in (item.get("author_names") or "").replace("|", ",").split(",") if name.strip()]
        if author_name not in names:
            names.insert(0, author_name)
        result.append({
            "author_id": item["author_id"],
            "author_names": ", ".join(dict.fromkeys(names)),
            "message_count": item["message_count"],
        })
    return sorted(result, key=lambda item: (-item["message_count"], item["author_id"]))


def _merge_author(merged: dict, row: dict, source: str) -> None:
    """合并同一个 author_id 的数据。

    live_chat_data 是逐年分库的，同一作者跨年要累加；
    author_info 是汇总表，与弹幕表重复时只取较大的值，避免重复计数。
    """
    author_id = row["author_id"]
    old = merged.get(author_id)
    if old is None:
        item = dict(row)
        item["_chat_count"] = item["message_count"] if source == "chat" else 0
        merged[author_id] = item
        return
    if source == "chat":
        old["message_count"] += row.get("message_count") or 0
        old["_chat_count"] += row.get("message_count") or 0
    elif row.get("message_count", 0) > old.get("_chat_count", 0):
        old["message_count"] = row["message_count"]
    names = f"{old.get('author_names') or ''},{row.get('author_names') or ''}"
    old["author_names"] = names


def author_messages(author_id: str, page: int = 1, limit: int = 20) -> tuple:
    """查询某个 author_id 的全部发言（跨库），按时间从新到旧分页。"""
    if not author_id:
        return [], 0
    page = max(1, int(page or 1))
    limit = min(max(1, int(limit or 20)), config.MAX_PAGE_SIZE)
    schemas = _available_schemas()
    sql = (
        "SELECT t.id, t.live_date, t.author_name, t.author_id, t.message, t.time_text, "
        "t.emotes_count, t.sc_info, t.sc_amount, t.timestamp, "
        "(SELECT i.url FROM live_info i WHERE "
        "substr(i.live_date, 1, 10) = substr(t.live_date, 1, 10) LIMIT 1) AS url "
        "FROM live_chat_data t WHERE t.author_id = ? AND t.blocked = 0 "
        "ORDER BY t.timestamp DESC, t.id DESC LIMIT ?"
    )
    count_sql = "SELECT COUNT(*) AS total FROM live_chat_data WHERE author_id = ? AND blocked = 0"

    rows = []
    total = 0
    for schema in schemas:
        row = query_one(count_sql, (author_id,), schema=schema)
        total += row["total"] if row else 0
        rows.extend(query_all(sql, (author_id, page * limit), schema=schema))

    rows.sort(key=lambda item: (-(item.get("timestamp") or 0), -(item.get("id") or 0)))
    return rows[(page - 1) * limit: page * limit], total


def _word_tokens(message: str) -> set:
    """从一条弹幕里提取可统计的词：表情、英文单词、中文 2~4 字片段。"""
    text = _URL_RE.sub(" ", message or "")
    tokens = [f":{emote}:" for emote in _EMOTE_RE.findall(text)]
    text = _EMOTE_RE.sub(" ", text)

    for word in _LATIN_RE.findall(text):
        word = word.lower()
        if len(word) >= 2 and word not in _STOPWORDS:
            tokens.append(word)

    for run in _CJK_RE.findall(text):
        if len(run) == 1:
            if run not in _STOPWORDS:
                tokens.append(run)
            continue
        for size in (2, 3, 4):
            for index in range(len(run) - size + 1):
                token = run[index:index + size]
                if token not in _STOPWORDS:
                    tokens.append(token)
    return set(tokens)


def query_word_cloud(author_id: str, limit: int = 100) -> list:
    """按用户发言内容生成词云数据 [{name, count}]。"""
    if not author_id:
        return []
    limit = min(max(1, int(limit or 100)), 200)
    counter = Counter()
    for schema in _available_schemas():
        for row in query_all(
            "SELECT message FROM live_chat_data WHERE author_id = ? AND blocked = 0",
            (author_id,),
            schema=schema,
        ):
            counter.update(_word_tokens(row.get("message") or ""))

    # 长词覆盖了短词且出现次数接近时，只保留长词（如 "晚上好" 优先于 "晚上"）
    candidates = sorted(counter.items(), key=lambda item: (-item[1], item[0]))[:limit * 3]
    result = []
    for word, count in candidates:
        # 只有长词出现次数严格更多时才淘汰短词，避免 "晚上好" 被 "晚上好美" 这类噪声吞掉
        covered = any(
            other != word and len(other) > len(word) and word in other and other_count > count
            for other, other_count in candidates
        )
        if not covered:
            result.append({"name": word, "count": count})
        if len(result) >= limit:
            break
    return result
