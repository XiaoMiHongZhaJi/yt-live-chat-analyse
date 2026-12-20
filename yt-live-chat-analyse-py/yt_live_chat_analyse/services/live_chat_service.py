"""弹幕服务：录像弹幕 / 直播弹幕的查询、导入、统计与屏蔽处理。"""

import json
import re
from datetime import datetime

import config
from ..db.repository import (execute, insert, message_search, normalize_payload,
                             query_all, query_one)

# 从头像地址里提取 YouTube 用户 id（对应 Java 的 regex）
_AUTHOR_ID_RE = re.compile(r".*/([^/]+?)~.*")


def _author_name_clause(author_name: str):
    """处理 '最新昵称「历史昵称」' 这种前端传参格式。"""
    if not author_name:
        return "1 = 1", ()
    index = author_name.find("「")
    if index > -1:
        last_name = author_name[:index]
        first_name = author_name[index + 1:-1]
        return "(t.author_name LIKE ? OR t.author_name LIKE ?)", (f"%{last_name}%", f"%{first_name}%")
    return "t.author_name LIKE ?", (f"%{author_name}%",)


def select_list(live_date: str = "", author_name: str = "", message: str = "",
                is_asc: bool = True, table: str = "live_chat_data") -> list:
    """按条件查询弹幕。table 为 live_chat_data 或 living_chat_data。"""
    clauses = ["t.blocked = 0"]
    params = []

    if live_date:
        clauses.append("t.live_date LIKE ?")
        params.append(f"{live_date}%")

    name_clause, name_params = _author_name_clause(author_name)
    clauses.append(name_clause)
    params.extend(name_params)

    search_clause, search_params = message_search(table, message)
    clauses.append(search_clause)
    params.extend(search_params)

    sql = (
        f"SELECT t.* FROM {table} t WHERE {' AND '.join(clauses)} "
        f"ORDER BY t.timestamp {'ASC' if is_asc else 'DESC'}"
    )
    return query_all(sql, tuple(params))


def select_count(live_date: str, table: str = "live_chat_data") -> int:
    return query_one(
        f"SELECT COUNT(*) AS total FROM {table} WHERE live_date LIKE ? AND blocked = 0",
        (f"{live_date}%",),
    )["total"]


def select_start_timestamp(live_date: str) -> int | None:
    """取第一条有效弹幕，反推开播时间戳（对应 Java 的 selectStartTimestamp）。"""
    row = query_one(
        "SELECT timestamp, time_in_seconds FROM live_chat_data "
        "WHERE live_date = ? AND time_in_seconds > 0 ORDER BY id LIMIT 1",
        (live_date,),
    )
    if not row or not row["time_in_seconds"]:
        return None
    return int(row["timestamp"] - float(row["time_in_seconds"]) * 1_000_000)


def select_detail(live_date: str, chat_id: int, limit: int) -> list:
    """按 id 取前后各半页的弹幕，对应 Java 的 selectLiveChatDetail。"""
    start_id = int(chat_id or 0) - limit // 2
    end_id = start_id + limit
    clauses = ["id >= ?", "id < ?"]
    params = [start_id, end_id]
    if live_date:
        clauses.append("live_date LIKE ?")
        params.append(f"{live_date}%")
    return query_all(
        f"SELECT * FROM live_chat_data WHERE {' AND '.join(clauses)} "
        f"ORDER BY id ASC LIMIT ?",
        tuple(params) + (limit,),
    )


def get_author_id(image_url: str) -> str | None:
    match = _AUTHOR_ID_RE.match(image_url or "")
    return match.group(1) if match else None


def add_live_chat(data: dict) -> None:
    """新增单条弹幕。"""
    data = normalize_payload("live_chat_data", data)
    if not data.get("live_date"):
        data["live_date"] = datetime.now().strftime("%Y-%m-%d")
    if data.get("author_image") and not data.get("author_id"):
        data["author_id"] = get_author_id(data["author_image"])
    insert("live_chat_data", data, ignore=True)


def import_from_chat_downloader(records: list, live_date: str) -> tuple:
    """导入 chat_downloader 生成的 JSON 数组，返回 (总条数, 入库条数)。

    字段映射对应 Java 的 JsonUtil.getLiveChat。
    """
    batch = []
    for item in records:
        author = item.get("author") or {}
        images = author.get("images") or []
        message = item.get("message") or ""
        emotes = item.get("emotes") or []

        row = {
            "live_date": live_date,
            "time_text": item.get("time_text"),
            "timestamp": item.get("timestamp"),
            "time_in_seconds": item.get("time_in_seconds"),
            "author_name": author.get("display_name") or author.get("name"),
            "author_id": author.get("id"),
            "author_image": images[0].get("url") if images else None,
            "message": message[:600],
            "emotes_count": len(emotes),
        }
        if row["message"]:
            batch.append(tuple(row.values()))

        # 顺便把表情去重入库（对应 Java 的 insertNotExists）
        for emote in emotes:
            emote_images = emote.get("images") or []
            execute(
                "INSERT OR IGNORE INTO emotes_data (emotes_id, images, is_custom_emoji, name, in_use) "
                "VALUES (?, ?, ?, ?, 1)",
                (
                    emote.get("id"),
                    emote_images[0].get("url") if emote_images else None,
                    1 if emote.get("is_custom_emoji") else 0,
                    (emote.get("name") or "").replace(":", ""),
                ),
            )

        if len(batch) >= config.BATCH_IMPORT_SIZE:
            _flush(batch)
            batch = []
    if batch:
        _flush(batch)

    count = select_count(live_date)
    return len(records), count


def _flush(batch: list) -> None:
    columns = (
        "live_date, time_text, timestamp, time_in_seconds, author_name, "
        "author_id, author_image, message, emotes_count"
    )
    sql = f"INSERT OR IGNORE INTO live_chat_data ({columns}) VALUES ({', '.join('?' * 9)})"
    from ..db.repository import executemany
    executemany(sql, batch)


def sync_living_to_record(live_date: str) -> int:
    """把直播弹幕里不重复的记录同步到录像弹幕表（对应 asyncLivingChatData）。"""
    cursor = execute(
        "INSERT INTO live_chat_data "
        "(live_date, author_image, author_name, author_id, message, sc_info, sc_amount, "
        "time_in_seconds, time_text, timestamp, emotes_count) "
        "SELECT live_date, author_image, author_name, author_id, message, sc_info, sc_amount, "
        "time_in_seconds, time_text, timestamp, emotes_count "
        "FROM living_chat_data t WHERE t.live_date LIKE ? "
        "AND NOT EXISTS (SELECT 1 FROM live_chat_data r WHERE r.timestamp = t.timestamp) "
        "ORDER BY t.timestamp",
        (f"{live_date}%",),
    )
    return cursor.rowcount


def update_blocked(live_date: str) -> int:
    """根据屏蔽词更新 blocked 字段，对应 Java 的 AuthorInfoMapper 6 条 UPDATE。"""
    total = 0
    statements = [
        ("UPDATE author_info SET blocked = 2 WHERE "
         "EXISTS (SELECT 1 FROM blocked_keywords k WHERE k.blocked_type != 1 AND "
         "(author_info.first_author_name LIKE '%' || k.keywords || '%' "
         " OR author_info.last_author_name LIKE '%' || k.keywords || '%' "
         " OR author_info.all_author_names LIKE '%' || k.keywords || '%'))", ()),
        ("UPDATE author_info SET blocked = 1 WHERE "
         "EXISTS (SELECT 1 FROM blocked_keywords k WHERE k.blocked_type != 2 AND "
         "(author_info.first_message LIKE '%' || k.keywords || '%' "
         " OR author_info.last_message LIKE '%' || k.keywords || '%'))", ()),
        ("UPDATE live_chat_data SET blocked = 2 WHERE live_date LIKE ? AND "
         "EXISTS (SELECT 1 FROM blocked_keywords k WHERE k.blocked_type != 1 AND "
         "live_chat_data.author_name LIKE '%' || k.keywords || '%')", (f"{live_date}%",)),
        ("UPDATE live_chat_data SET blocked = 1 WHERE live_date LIKE ? AND "
         "EXISTS (SELECT 1 FROM blocked_keywords k WHERE k.blocked_type != 2 AND "
         "live_chat_data.message LIKE '%' || k.keywords || '%')", (f"{live_date}%",)),
        ("UPDATE living_chat_data SET blocked = 2 WHERE live_date LIKE ? AND "
         "EXISTS (SELECT 1 FROM blocked_keywords k WHERE k.blocked_type != 1 AND "
         "living_chat_data.author_name LIKE '%' || k.keywords || '%')", (f"{live_date}%",)),
        ("UPDATE living_chat_data SET blocked = 1 WHERE live_date LIKE ? AND "
         "EXISTS (SELECT 1 FROM blocked_keywords k WHERE k.blocked_type != 2 AND "
         "living_chat_data.message LIKE '%' || k.keywords || '%')", (f"{live_date}%",)),
    ]
    for sql, params in statements:
        total += execute(sql, params).rowcount
    return total


def update_author_info(live_date: str) -> int:
    """按直播日期汇总用户信息，对应 Java 的 updateAuthorInfo（PostgreSQL CTE）。"""
    # SQLite 没有 DISTINCT ON，用两条查询分别取第一条 / 最后一条，再用一条查询汇总
    first_rows = query_all(
        "SELECT author_id, author_name, message, time_text, timestamp, live_date "
        "FROM live_chat_data WHERE author_id IN "
        "(SELECT DISTINCT author_id FROM live_chat_data WHERE live_date LIKE ? AND author_id IS NOT NULL) "
        "ORDER BY author_id, timestamp ASC",
        (f"{live_date}%",),
    )
    last_rows = query_all(
        "SELECT author_id, author_name, message, time_text, timestamp, live_date, author_image "
        "FROM live_chat_data WHERE author_id IN "
        "(SELECT DISTINCT author_id FROM live_chat_data WHERE live_date LIKE ? AND author_id IS NOT NULL) "
        "ORDER BY author_id, timestamp DESC",
        (f"{live_date}%",),
    )
    count_rows = query_all(
        "SELECT author_id, COUNT(*) AS message_count, "
        "GROUP_CONCAT(DISTINCT author_name) AS all_author_names, "
        "COUNT(DISTINCT author_name) AS author_name_count "
        "FROM live_chat_data WHERE live_date LIKE ? AND author_id IS NOT NULL GROUP BY author_id",
        (f"{live_date}%",),
    )

    first_map = {}
    for row in first_rows:
        first_map.setdefault(row["author_id"], row)
    last_map = {}
    for row in last_rows:
        last_map.setdefault(row["author_id"], row)

    now_text = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")
    updated = 0
    for row in count_rows:
        author_id = row["author_id"]
        first = first_map.get(author_id, {})
        last = last_map.get(author_id, {})
        data = {
            "message_count": row["message_count"],
            "all_author_names": (row["all_author_names"] or "").replace(",", ", "),
            "author_name_count": row["author_name_count"],
            "author_image": last.get("author_image"),
            "first_live_date": first.get("live_date"),
            "first_author_name": first.get("author_name"),
            "first_message": first.get("message"),
            "first_time_text": first.get("time_text"),
            "first_timestamp": first.get("timestamp"),
            "last_live_date": last.get("live_date"),
            "last_author_name": last.get("author_name"),
            "last_message": last.get("message"),
            "last_time_text": last.get("time_text"),
            "last_timestamp": last.get("timestamp"),
            "update_time": now_text,
        }
        if query_one("SELECT 1 FROM author_info WHERE author_id = ?", (author_id,)):
            sets = ", ".join(f"{key} = ?" for key in data)
            execute(f"UPDATE author_info SET {sets} WHERE author_id = ?",
                    tuple(data.values()) + (author_id,))
        else:
            insert("author_info", {"author_id": author_id, **data})
        updated += 1
    return updated


def delete_by_live_date(live_date: str) -> int:
    return execute("DELETE FROM live_chat_data WHERE live_date = ?", (live_date,)).rowcount


def export_json(live_date: str) -> list:
    """导出弹幕为前端简化结构（对应 Java 的 getJsonString）。"""
    rows = select_list(live_date=live_date, is_asc=True)
    return [
        {
            "authorImage": row["author_image"],
            "authorName": row["author_name"],
            "emotesCount": row["emotes_count"],
            "message": row["message"],
            "timeText": row["time_text"],
            "timeInSeconds": row["time_in_seconds"],
        }
        for row in rows
    ]
