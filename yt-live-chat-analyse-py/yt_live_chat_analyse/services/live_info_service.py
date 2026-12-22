"""直播信息服务：直播信息维护、弹幕下载、ASS 弹幕文件生成。"""

import logging
import threading
from datetime import datetime
from pathlib import Path

import config
from ..db.repository import (execute, insert, query_all, query_one, update)
from ..integrations import chat_downloader, youtube_api
from ..utils import date_util
from ..utils.bullet_ass import build_ass
from . import live_chat_service

logger = logging.getLogger(__name__)


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")


# ---------------------------- 查询 ----------------------------

def query_list_by_selector(srt_count: int = 0) -> list:
    sql = (
        "SELECT id, live_date, title, url, live_status, download_status, start_timestamp "
        "FROM live_info WHERE live_status != ? "
    )
    params = [config.LIVE_STATUS_DISABLE]
    if srt_count and srt_count > 0:
        sql += "AND srt_count > 0 "
    sql += "ORDER BY live_date DESC"
    return query_all(sql, tuple(params))


def query_list_by_ids(ids: str) -> list:
    rows = query_all(
        "SELECT * FROM live_info WHERE live_status != ? ORDER BY live_date DESC",
        (config.LIVE_STATUS_DISABLE,),
    )
    if ids:
        wanted = {int(value) for value in ids.split(",") if value.strip().isdigit()}
        rows = [row for row in rows if row["id"] in wanted]

    # 对应 Java 的定时更新：顺手补上弹幕数量
    for row in rows:
        data = {}
        if row["live_status"] == config.LIVE_STATUS_DONE:
            if row["live_chat_count"] is None:
                data["live_chat_count"] = live_chat_service.select_count(row["live_date"])
        else:
            data["living_chat_count"] = live_chat_service.select_count(
                row["live_date"], "living_chat_data"
            )
        if data:
            update("live_info", data, "id = ?", (row["id"],))
            row.update(data)
    return rows


def select_one(live_date: str = "", url: str = "", record_id: int = None) -> dict | None:
    clauses = []
    params = []
    if record_id is not None:
        clauses.append("id = ?")
        params.append(record_id)
    else:
        if live_date:
            clauses.append("live_date = ?")
            params.append(live_date)
        if url:
            clauses.append("url = ?")
            params.append(url)
    if not clauses:
        return None
    where = " AND ".join(clauses)
    return query_one(
        f"SELECT * FROM live_info WHERE {where} ORDER BY live_date DESC LIMIT 1",
        tuple(params),
    )


def select_list() -> list:
    return query_all(
        "SELECT id, live_date, title, url, live_status, download_status, view_count, "
        "like_count, srt_count, live_chat_count, living_chat_count, platform, start_timestamp "
        "FROM live_info WHERE live_status != ? ORDER BY live_date DESC",
        (config.LIVE_STATUS_DISABLE,),
    )


def query_lastest_live_info() -> dict | None:
    return query_one("SELECT * FROM live_info ORDER BY live_date DESC LIMIT 1")


def query_latest_log(url: str = "", live_date: str = "") -> dict | None:
    if url:
        return query_one("SELECT * FROM live_info_log WHERE url = ? ORDER BY id DESC LIMIT 1", (url,))
    return query_one("SELECT * FROM live_info_log WHERE live_date = ? ORDER BY id DESC LIMIT 1", (live_date,))


def update_by_id(data: dict) -> int:
    data = dict(data)
    record_id = data.pop("id")
    data["update_time"] = _now()
    return update("live_info", data, "id = ?", (record_id,))


def update_by_date(data: dict) -> int:
    data = dict(data)
    live_date = data.pop("live_date")
    data["update_time"] = _now()
    return update("live_info", data, "live_date = ?", (live_date,))


def update_by_url(data: dict) -> int:
    data = dict(data)
    url = data.pop("url")
    data["update_time"] = _now()
    return update("live_info", data, "url = ?", (url,))


# ---------------------------- 新增直播 ----------------------------

def add_live_info(data: dict, down_live_chat: bool = False,
                  get_live_info: bool = False) -> str:
    """新增直播信息，返回 '新增成功' / '更新成功' 等提示。"""
    url = data.get("url") or ""
    data["platform"] = "y" if "you" in url else "t"

    if get_live_info and data["platform"] == "y":
        info = youtube_api.get_video_info(url) or {}
        add_live_info_log(url, info)
        if info.get("view_count") is not None:
            data["view_count"] = info["view_count"]
        if info.get("like_count"):
            data["like_count"] = info["like_count"]
        if not data.get("title"):
            data["title"] = info.get("title")
        if not data.get("live_status"):
            data["live_status"] = info.get("live_status")
        if not data.get("live_date"):
            data["live_date"] = info.get("live_date")
        if data.get("start_timestamp") is None and data.get("live_status") == config.LIVE_STATUS_LIVE:
            data["start_timestamp"] = info.get("start_timestamp")

    if not data.get("live_date"):
        suffix = "_t" if data["platform"] == "t" else ""
        if "luoshushu" in url:
            suffix = "_l"
        data["live_date"] = date_util.now_date() + suffix

    if not data.get("title"):
        separator = "=" if data["platform"] == "y" else "/"
        data["title"] = url.split(separator)[-1]

    live_date = data["live_date"]
    existing = query_one(
        "SELECT COUNT(*) AS total FROM live_info WHERE url = ? AND live_status != ?",
        (url, config.LIVE_STATUS_DISABLE),
    )["total"]
    if existing:
        update_by_url(data)
        return "更新成功"

    # 同一天不允许重名，重复则加 _01、_02 后缀（最多 10 次）
    for attempt in range(10):
        count = query_one(
            "SELECT COUNT(*) AS total FROM live_info WHERE live_date = ? AND live_status != ?",
            (live_date, config.LIVE_STATUS_DISABLE),
        )["total"]
        if count == 0:
            break
        live_date = f"{data['live_date']}_0{attempt + 1}"
        data["live_date"] = live_date
    else:
        return "Title 已存在，尝试次数过多"

    insert("live_info", data)
    if down_live_chat:
        download_chat_data(data)
    return "新增成功"


def add_live_info_log(url: str, info: dict) -> None:
    """记录一次直播信息快照。"""
    insert("live_info_log", {
        "url": url,
        "title": info.get("title"),
        "live_date": info.get("live_date"),
        "live_status": info.get("live_status"),
        "like_count": info.get("like_count"),
        "view_count": info.get("view_count"),
        "living_view_count": info.get("view_count"),
        "platform": "y" if "youtube" in url else "t",
        "update_timestamp": date_util.now_timestamp(),
        "update_time": _now(),
    })


def get_live_info(url: str, cookie: str = "") -> dict:
    """对应 Java 的 CurlUtil.getLiveInfo，但改用 YouTube API。

    返回键名保持 Java 版一致，前端不用改。
    """
    info = youtube_api.get_video_info(url)
    if not info:
        return {}
    start = info.get("start_timestamp")
    return {
        "title": info.get("title") or "",
        "viewCount": str(info.get("view_count") or ""),
        "likeCount": str(info.get("like_count") or ""),
        "commentCount": str(info.get("comment_count") or ""),
        "videoDurationTime": info.get("duration_time") or "",
        "liveStatus": info.get("live_status") or "",
        "liveDate": date_util.get_datetime(start)[:10] if start else "",
        "startTimestamp": str(start or ""),
    }


# ---------------------------- 弹幕下载 ----------------------------

def download_chat_data(data: dict) -> None:
    """按直播状态启动后台下载线程。"""
    record = select_one(
        live_date=data.get("live_date", ""),
        url=data.get("url", ""),
        record_id=data.get("id"),
    )
    if not record:
        return
    if record["platform"] == "y" and record["download_status"] == config.DOWNLOAD_STATUS_DOWNLOADING:
        logger.info("%s 已在下载中", record["url"])
        return

    schema = record.get("schema") or config.DEFAULT_SCHEMA
    # 路由由请求头决定，后台线程要显式记住当前库
    from ..db.manager import resolve_schema
    schema = resolve_schema() if _in_request() else schema

    if record["platform"] == "t":
        threading.Thread(
            target=_twitch_download_task,
            args=(record, schema), daemon=True,
        ).start()
    elif record["live_status"] == config.LIVE_STATUS_DONE:
        threading.Thread(
            target=_record_download_task,
            args=(record, schema), daemon=True,
        ).start()
    else:
        threading.Thread(
            target=_live_download_task,
            args=(record, schema), daemon=True,
        ).start()


def _in_request() -> bool:
    from flask import has_request_context
    return has_request_context()


def _record_download_task(record: dict, schema: str) -> None:
    """录像弹幕下载：下载 -> 入库 -> 同步 -> 统计 -> 屏蔽。"""
    from ..db.manager import set_thread_schema
    set_thread_schema(schema)
    try:
        update_by_id({"id": record["id"], "download_status": config.DOWNLOAD_STATUS_DOWNLOADING})
        messages = chat_downloader.download_messages(
            record["url"], proxy=config.PROXY, cookie=config.COOKIE_PATH,
        )
        total, count = live_chat_service.import_from_chat_downloader(
            messages, record["live_date"],
        )
        if count == 0:
            update_by_id({"id": record["id"], "download_status": config.DOWNLOAD_STATUS_FAILURE})
            logger.error("%s 下载弹幕失败，条数为 0", record["live_date"])
            return

        synced = live_chat_service.sync_living_to_record(record["live_date"])
        updated_authors = live_chat_service.update_author_info(record["live_date"])
        blocked = live_chat_service.update_blocked(record["live_date"])
        start_timestamp = live_chat_service.select_start_timestamp(record["live_date"])

        update_by_id({
            "id": record["id"],
            "live_chat_count": count,
            "living_chat_count": live_chat_service.select_count(record["live_date"]),
            "start_timestamp": start_timestamp,
            "download_status": config.DOWNLOAD_STATUS_DONE,
        })
        logger.info(
            "%s 下载完成：导入 %d 条，同步 %d 条，更新用户 %d 条，屏蔽 %d 条",
            record["live_date"], count, synced, updated_authors, blocked,
        )
    except Exception:
        logger.exception("%s 下载弹幕异常", record["live_date"])
        update_by_id({"id": record["id"], "download_status": config.DOWNLOAD_STATUS_FAILURE})
    finally:
        from ..db.manager import close_thread_connections
        close_thread_connections()


def _live_download_task(record: dict, schema: str) -> None:
    """直播中的弹幕：分段下载直到直播结束（最多重试 N 次）。"""
    from ..db.manager import close_thread_connections, set_thread_schema
    set_thread_schema(schema)

    try:
        update_by_id({"id": record["id"], "download_status": config.DOWNLOAD_STATUS_DOWNLOADING})
        for attempt in range(config.DOWNLOAD_FAILURE_RETRY_COUNT):
            messages = chat_downloader.download_messages(
                record["url"], proxy=config.PROXY, cookie=config.COOKIE_PATH,
            )
            live_chat_service.import_from_chat_downloader(messages, record["live_date"])
            info = youtube_api.get_video_info(record["url"]) or {}
            new_status = info.get("live_status") or ""
            data = {
                "id": record["id"],
                "live_status": new_status,
                "living_chat_count": live_chat_service.select_count(
                    record["live_date"], "living_chat_data"
                ),
            }
            add_live_info_log(record["url"], info)
            if not new_status:
                data["download_status"] = config.DOWNLOAD_STATUS_NONE
                update_by_id(data)
                break
            if new_status == config.LIVE_STATUS_DONE:
                data.update({
                    "view_count": info.get("view_count"),
                    "like_count": info.get("like_count"),
                    "duration_time": info.get("duration_time"),
                    "download_status": config.DOWNLOAD_STATUS_DONE,
                })
                update_by_id(data)
                break
            logger.warning("直播仍在继续，第 %d 次重试：%s", attempt + 1, record["url"])
    except Exception:
        logger.exception("直播弹幕下载异常：%s", record["url"])
    finally:
        close_thread_connections()


def _twitch_download_task(record: dict, schema: str) -> None:
    from ..db.manager import close_thread_connections, set_thread_schema
    set_thread_schema(schema)

    try:
        update_by_id({"id": record["id"], "download_status": config.DOWNLOAD_STATUS_DOWNLOADING})
        messages = chat_downloader.download_messages(
            record["url"], proxy=config.PROXY, cookie=config.COOKIE_PATH,
        )
        live_chat_service.import_from_chat_downloader(messages, record["live_date"])
        update_by_id({
            "id": record["id"],
            "living_chat_count": live_chat_service.select_count(
                record["live_date"], "living_chat_data"
            ),
            "live_status": config.LIVE_STATUS_DONE,
            "download_status": config.DOWNLOAD_STATUS_DONE,
        })
    except Exception:
        logger.exception("Twitch 弹幕下载异常：%s", record["url"])
    finally:
        close_thread_connections()


def download_live_chat_sync(record: dict) -> int | None:
    """同步下载录像弹幕并完成入库统计，返回开播时间戳。

    与 Java 的 downloadLiveChat 一致：downloadBullet 在发现弹幕未下载时
    会先同步下载一次，再生成弹幕文件。
    """
    try:
        update_by_id({"id": record["id"], "download_status": config.DOWNLOAD_STATUS_DOWNLOADING})
        messages = chat_downloader.download_messages(
            record["url"], proxy=config.PROXY, cookie=config.COOKIE_PATH,
        )
        _, count = live_chat_service.import_from_chat_downloader(messages, record["live_date"])
        if count == 0:
            update_by_id({"id": record["id"], "download_status": config.DOWNLOAD_STATUS_FAILURE})
            return None

        live_chat_service.sync_living_to_record(record["live_date"])
        live_chat_service.update_author_info(record["live_date"])
        live_chat_service.update_blocked(record["live_date"])
        start_timestamp = live_chat_service.select_start_timestamp(record["live_date"])

        update_by_id({
            "id": record["id"],
            "live_chat_count": count,
            "living_chat_count": live_chat_service.select_count(record["live_date"]),
            "start_timestamp": start_timestamp,
            "download_status": config.DOWNLOAD_STATUS_DONE,
        })
        return start_timestamp
    except Exception:
        logger.exception("同步下载弹幕失败：%s", record["live_date"])
        update_by_id({"id": record["id"], "download_status": config.DOWNLOAD_STATUS_FAILURE})
        return None


def get_live_chat_data(live_date: str) -> list:
    """优先取录像弹幕，没有则取直播弹幕。"""
    rows = live_chat_service.select_list(live_date=live_date, is_asc=True)
    if not rows:
        rows = live_chat_service.select_list(
            live_date=live_date, is_asc=True, table="living_chat_data"
        )
    return rows


def get_bullet_file(content: str, filename: str) -> Path:
    """把本次生成的内容写入文件并返回路径。

    必须覆盖写入：不同方案（旧/新 ASS）可能生成同名文件，
    若沿用「不存在才写」会下载到上一次的旧内容。
    """
    config.BULLET_DIR.mkdir(parents=True, exist_ok=True)
    path = config.BULLET_DIR / filename
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    return path


def build_bullet(chat_list: list, start_timestamp: int, config_obj: dict) -> list:
    """按方案生成弹幕文件，返回 [日志文本, 文件名, 内容]。

    old_ass 走旧实现；new_ass / new_srt 走移植自 json_to_ass.py 的新实现。
    三种方案返回结构一致，接口层无需区分。
    """
    scheme = config_obj.get("scheme") or config.BULLET_SCHEME
    if scheme == "old_ass":
        return build_ass(chat_list, start_timestamp, config_obj)

    from ..utils.danmaku_converter import build_from_chat_list
    return build_from_chat_list(chat_list, start_timestamp, scheme, config_obj)
