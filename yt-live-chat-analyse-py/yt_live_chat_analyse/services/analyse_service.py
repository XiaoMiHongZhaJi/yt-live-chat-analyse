"""弹幕热度分析服务（对应 Java 的 AnalyseService）。

原理：把一场直播按 N 分钟切成若干区间，统计每个区间里重复出现的弹幕，
合并相似刷屏内容，生成 hot_list。结果可以缓存到 hot_list 表。
"""

import re

import config
from ..db.repository import executemany, query_all
from ..utils.date_util import second_to_string
from . import live_chat_service, live_info_service

# 去掉标点、空白和语气词（对应 Java 的 replaceAll(" |啊|阿|吧|\\pP|\\pS","")）
_NOISE_RE = re.compile(r"[ 啊阿吧]|[^\w\u4e00-\u9fff]", re.UNICODE)


def _proportion(message: str, char: str) -> int:
    """某个字符在字符串中出现的百分比（对应 MessageUtil.getProportion）。"""
    if not message or not char:
        return 0
    return message.count(char) * 100 // len(message)


def _build_hot_list(start_second: int, interval_seconds: int, chat_list: list) -> dict:
    """把一段时间内的弹幕汇总成一条 hot_list 记录。"""
    hot = {
        "start_second": start_second,
        "start_time": second_to_string(start_second),
        "end_time": second_to_string(start_second + interval_seconds),
        "count": len(chat_list),
    }

    spec_words = {value: 0 for value in config.ANALYSE_MERGE_WORD.values()}
    messages_map = {}

    for chat in chat_list:
        message = chat.get("message") or ""
        if not message:
            continue

        # 刷屏词（如 ？？？）单独统计，不参与后续合并
        is_spec = False
        for key, value in config.ANALYSE_MERGE_WORD.items():
            if _proportion(message, key) >= config.ANALYSE_MERGE_WORD_PROPORTION:
                spec_words[value] += 1
                is_spec = True
                break
        if is_spec:
            continue

        if not chat.get("emotes_count"):
            message = _NOISE_RE.sub("", message)

        existing = messages_map.get(message)
        if existing is None:
            messages_map[message] = {**chat, "count": 1}
        else:
            existing["count"] += 1

    # 合并相似弹幕：短句是长句的子串且占比超过阈值时，计数合并
    for message, data in list(messages_map.items()):
        if not message or len(message) < config.ANALYSE_MERGE_LENGTH:
            continue
        if data.get("count") is None:
            continue
        for other, other_data in messages_map.items():
            if not other or len(other) < config.ANALYSE_MERGE_LENGTH:
                continue
            other = other.replace(" ", "")
            if other == message or other_data.get("count") is None:
                continue
            if other in message and len(other) * 100 // len(message) > config.ANALYSE_MERGE_WORD_PROPORTION:
                data["count"] += other_data["count"]
                other_data["count"] = None
                break
            if message in other and len(message) * 100 // len(other) > config.ANALYSE_MERGE_WORD_PROPORTION:
                other_data["count"] += data["count"]
                data["count"] = None
                break

    messages = []
    for message, data in messages_map.items():
        if data.get("count") is None or not message:
            continue
        if (len(message) > config.ANALYSE_MESSAGE_LENGTH
                and ":" not in message and " " not in message):
            message = message[:config.ANALYSE_MESSAGE_LENGTH] + "..."
        messages.append([message, data["count"], data.get("emotes_count") or 0])

    for word, count in spec_words.items():
        if count > 0:
            messages.append([word, count, 0])

    messages.sort(key=lambda item: item[1], reverse=True)
    hot["messages"] = messages[:config.ANALYSE_CHAT_COUNT]
    return hot


def query_hot_list(live_date: str, interval_minutes: int = 1, keyword: str = "") -> list:
    """查询（并按需生成）某天直播的热点弹幕。"""
    if not live_date:
        return []
    interval_minutes = max(1, int(interval_minutes or 1))
    interval_seconds = interval_minutes * 60

    # 无关键词时优先读缓存
    if not keyword:
        cached = query_all(
            "SELECT * FROM hot_list WHERE live_date = ? AND interval_seconds = ? ORDER BY id ASC",
            (live_date, interval_seconds),
        )
        if cached:
            return cached

    live_info = live_info_service.select_one(live_date=live_date)
    if not live_info:
        return []

    all_chats = live_chat_service.select_list(
        live_date=live_date, message=keyword, is_asc=True
    )
    if not all_chats:
        all_chats = live_chat_service.select_list(
            live_date=live_date, message=keyword, is_asc=True, table="living_chat_data"
        )
    if not all_chats:
        return []

    start_timestamp = live_info.get("start_timestamp") or all_chats[0]["timestamp"]
    result = []
    current = []
    start_second = 0
    total_count = 0

    for chat in all_chats:
        elapsed = (chat["timestamp"] - start_timestamp) / 1_000_000
        if elapsed < 0:
            continue
        if elapsed > start_second + interval_seconds:
            start_second += interval_seconds
            if current:
                hot = _build_hot_list(start_second, interval_seconds, current)
                total_count += len(current)
                hot["total_count"] = total_count
                hot["start_timestamp"] = current[0]["timestamp"]
                hot["interval_seconds"] = interval_seconds
                hot["live_date"] = live_date
                result.append(hot)
                current = []
        current.append(chat)

    # 缓存生成结果（仅完整录像，且无关键词）
    need_cache = (
        not keyword and result
        and live_info.get("live_status") == config.LIVE_STATUS_DONE
        and live_info.get("download_status") == config.DOWNLOAD_STATUS_DONE
    )
    if need_cache:
        import json
        executemany(
            "INSERT INTO hot_list (live_date, interval_seconds, count, total_count, "
            "start_timestamp, start_second, start_time, end_time, messages) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    item["live_date"], item["interval_seconds"], item["count"],
                    item["total_count"], item["start_timestamp"], item["start_second"],
                    item["start_time"], item["end_time"], json.dumps(item["messages"], ensure_ascii=False),
                )
                for item in result
            ],
        )

    return result


def query_hot_list_detail(live_date: str, start_timestamp: int, interval_minutes: int) -> list:
    """查询某个热点区间内的原始弹幕。"""
    end_timestamp = int(start_timestamp) + int(interval_minutes) * 60 * 1_000_000
    sql = (
        "SELECT * FROM live_chat_data WHERE live_date LIKE ? "
        "AND timestamp >= ? AND timestamp < ? ORDER BY timestamp ASC"
    )
    params = (f"{live_date}%", start_timestamp, end_timestamp)
    rows = query_all(sql, params)
    if rows:
        return rows
    return query_all(sql.replace("live_chat_data", "living_chat_data"), params)
