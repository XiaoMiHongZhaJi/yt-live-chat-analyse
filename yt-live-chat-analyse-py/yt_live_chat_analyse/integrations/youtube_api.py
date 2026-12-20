"""YouTube 视频信息：由 curl 抓网页改为官方 Data API v3。

参考项目根目录 python/google-api-update-liveinfo.py 改写，
把 PostgreSQL 更新部分换成了 SQLite（由调用方负责写库）。
"""

import logging
import re
from datetime import datetime

from isodate import parse_duration
from googleapiclient.discovery import build

import config

logger = logging.getLogger(__name__)

_VIDEO_ID_PATTERNS = [
    r"(?:youtube\.com/watch\?v=)([a-zA-Z0-9_-]{11})",
    r"(?:youtu\.be/)([a-zA-Z0-9_-]{11})",
    r"(?:youtube\.com/embed/)([a-zA-Z0-9_-]{11})",
    r"(?:youtube\.com/live/)([a-zA-Z0-9_-]{11})",
]


def extract_video_id(url: str) -> str | None:
    """从各种 YouTube URL 中提取 11 位视频 ID。"""
    if not url:
        return None
    for pattern in _VIDEO_ID_PATTERNS:
        match = re.search(pattern, url)
        if match:
            return match.group(1)
    return None


def convert_timestamp(published_at: str) -> int | None:
    """ISO 8601 UTC 时间 -> 16 位微秒时间戳。"""
    if not published_at:
        return None
    dt = datetime.fromisoformat(published_at.replace("Z", "+00:00"))
    return int(dt.timestamp() * 1_000_000)


def convert_duration(duration: str) -> str | None:
    """ISO 8601 时长 PT1H2M30S -> 1:02:30。"""
    if not duration:
        return None
    total = int(parse_duration(duration).total_seconds())
    hours, remainder = divmod(total, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}"


def _get_service():
    if not config.YOUTUBE_API_KEY:
        raise RuntimeError("请配置环境变量 YLC_YOUTUBE_API_KEY")
    return build(
        config.YOUTUBE_API_SERVICE_NAME,
        config.YOUTUBE_API_VERSION,
        developerKey=config.YOUTUBE_API_KEY,
    )


def get_video_info(url_or_id: str) -> dict | None:
    """获取视频信息，返回字段与 live_info 表一一对应。"""
    video_id = extract_video_id(url_or_id) or url_or_id
    youtube = _get_service()
    response = youtube.videos().list(
        part="snippet,statistics,contentDetails,status,liveStreamingDetails",
        id=video_id,
    ).execute()

    items = response.get("items") or []
    if not items:
        logger.warning("未找到视频: %s", video_id)
        return None

    video = items[0]
    snippet = video.get("snippet", {})
    statistics = video.get("statistics", {})
    details = video.get("contentDetails", {})
    live = video.get("liveStreamingDetails", {})

    # 封面按清晰度从高到低选
    thumbnails = snippet.get("thumbnails", {})
    img = next(
        (thumbnails[size]["url"] for size in ("maxres", "standard", "high", "medium", "default")
         if thumbnails.get(size)),
        None,
    )

    live_status = snippet.get("liveBroadcastContent")
    status_map = {"live": config.LIVE_STATUS_LIVE, "upcoming": config.LIVE_STATUS_PREVIEW}
    # YouTube API 的 liveBroadcastContent 取值：live / upcoming / none
    mapped_status = status_map.get(live_status, config.LIVE_STATUS_DONE if live_status == "none" else live_status)

    return {
        "title": snippet.get("title"),
        "img": img,
        "view_count": int(statistics["viewCount"]) if statistics.get("viewCount") else None,
        "like_count": statistics.get("likeCount"),
        "comment_count": statistics.get("commentCount"),
        "duration_time": convert_duration(details.get("duration")),
        "live_status": mapped_status,
        "start_timestamp": convert_timestamp(live.get("actualStartTime")),
        # 以下为扩展字段，仅供后续使用，不写回 live_info
        "actual_end_time": live.get("actualEndTime"),
        "scheduled_start_time": live.get("scheduledStartTime"),
        "concurrent_viewers": live.get("concurrentViewers"),
        "active_live_chat_id": live.get("activeLiveChatId"),
    }


def update_live_info_from_api(live_id: int, schema: str = config.DEFAULT_SCHEMA) -> dict | None:
    """从 API 获取信息并更新指定的 live_info 记录（COALESCE 语义：空值不覆盖旧值）。"""
    from ..db.repository import execute, query_one

    record = query_one("SELECT url FROM live_info WHERE id = ?", (live_id,), schema=schema)
    if not record:
        return None

    info = get_video_info(record["url"])
    if not info:
        return None

    fields = {
        "title": info.get("title"),
        "start_timestamp": info.get("start_timestamp"),
        "img": info.get("img"),
        "view_count": info.get("view_count"),
        "like_count": info.get("like_count"),
        "comment_count": info.get("comment_count"),
        "duration_time": info.get("duration_time"),
        "live_status": info.get("live_status"),
        "platform": "y",
        "update_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f"),
    }
    # COALESCE：只更新非空字段
    sets = ", ".join(f"{key} = COALESCE(?, {key})" for key in fields)
    execute(f"UPDATE live_info SET {sets} WHERE id = ?",
            tuple(fields.values()) + (live_id,), schema=schema)
    return info
