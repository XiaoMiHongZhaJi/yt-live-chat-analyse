
import os
import re
import logging
from datetime import datetime, timezone
from isodate import parse_duration

import psycopg2
from psycopg2.extras import RealDictCursor
from googleapiclient.discovery import build


# =========================
# 配置
# =========================

DB_CONFIG = {
    "host": "host",
    "port": 5432,
    "database": "yt_live_chat_analyse",
    "user": "root",
    "password": "root",
}

API_KEY = 'API_KEY'

YOUTUBE_API_SERVICE_NAME = "youtube"
YOUTUBE_API_VERSION = "v3"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)


# =========================
# YouTube API
# =========================

youtube = build(
    YOUTUBE_API_SERVICE_NAME,
    YOUTUBE_API_VERSION,
    developerKey=API_KEY
)


def extract_video_id(url):
    """从 YouTube URL 提取 Video ID"""

    if not url:
        return None

    patterns = [
        r"(?:youtube\.com/watch\?v=)([a-zA-Z0-9_-]{11})",
        r"(?:youtu\.be/)([a-zA-Z0-9_-]{11})",
        r"(?:youtube\.com/embed/)([a-zA-Z0-9_-]{11})",
        r"(?:youtube\.com/live/)([a-zA-Z0-9_-]{11})",
    ]

    for pattern in patterns:
        match = re.search(pattern, url)

        if match:
            return match.group(1)

    return None


def convert_timestamp(published_at):
    """
    ISO 8601 UTC 时间转换成 16 位微秒时间戳
    """

    dt = datetime.fromisoformat(
        published_at.replace("Z", "+00:00")
    )

    return int(dt.timestamp() * 1_000_000)


def convert_duration(duration):
    """
    PT1H2M30S -> 1:02:30
    """

    if not duration:
        return None

    total_seconds = int(parse_duration(duration).total_seconds())

    hours = total_seconds // 3600
    minutes = (total_seconds % 3600) // 60
    seconds = total_seconds % 60

    return f"{hours}:{minutes:02d}:{seconds:02d}"


def get_video_info(video_id):

    response = youtube.videos().list(
        part=(
            "snippet,"
            "statistics,"
            "contentDetails,"
            "status,"
            "liveStreamingDetails"
        ),
        id=video_id
    ).execute()

    if not response.get("items"):
        logging.warning("未找到视频: %s", video_id)
        return None

    video = response["items"][0]

    snippet = video.get("snippet", {})
    statistics = video.get("statistics", {})
    content_details = video.get("contentDetails", {})
    live_details = video.get("liveStreamingDetails", {})

    # 获取封面，按优先级选择
    thumbnails = snippet.get("thumbnails", {})

    img = None

    for size in ["maxres", "standard", "high", "medium", "default"]:
        if thumbnails.get(size):
            img = thumbnails[size].get("url")
            break

    # 获取直播状态
    live_status = snippet.get("liveBroadcastContent")

    # 获取发布时间
    published_at = live_details.get("actualStartTime")

    info = {
        "title": snippet.get("title"),

        "start_timestamp": (
            convert_timestamp(published_at)
            if published_at else None
        ),

        "img": img,

        "view_count": statistics.get("viewCount"),

        "like_count": statistics.get("likeCount"),

        "comment_count": statistics.get("commentCount"),

        "duration_time": convert_duration(
            content_details.get("duration")
        ),

        "live_status": live_status,

        # 扩展字段，暂时只获取，不更新原表

        "actual_end_time": live_details.get("actualEndTime"),

        "scheduled_start_time": live_details.get("scheduledStartTime"),

        "concurrent_viewers": live_details.get("concurrentViewers"),

        "active_live_chat_id": live_details.get("activeLiveChatId"),
    }

    return info


# =========================
# PostgreSQL 更新
# =========================

def update_live_info(conn, live_id, info):

    sql = """
          UPDATE live_info
          SET
              title = COALESCE(%s, title),
              start_timestamp = COALESCE(%s, start_timestamp),
              img = COALESCE(%s, img),
              view_count = COALESCE(%s, view_count),
              like_count = COALESCE(%s, like_count),
              comment_count = COALESCE(%s, comment_count),
              duration_time = COALESCE(%s, duration_time),
              live_status = COALESCE(%s, live_status),
              platform = 'y',
              update_time = NOW()
          WHERE id = %s \
          """

    with conn.cursor() as cursor:

        cursor.execute(
            sql,
            (
                info["title"],
                info["start_timestamp"],
                info["img"],
                info["view_count"],
                info["like_count"],
                info["comment_count"],
                info["duration_time"],
                info["live_status"],
                live_id
            )
        )

    conn.commit()


# =========================
# 主程序
# =========================

def main():

    if not API_KEY:
        raise RuntimeError("请配置 YOUTUBE_API_KEY 环境变量")

    conn = psycopg2.connect(**DB_CONFIG)

    try:

        with conn.cursor(cursor_factory=RealDictCursor) as cursor:

            cursor.execute("""
                           SELECT id, url
                           FROM live_info
                           WHERE url like '%youtube%'
                           ORDER BY id
                           """)

            records = cursor.fetchall()

        logging.info("共查询到 %s 条 YouTube 记录", len(records))

        success = 0
        failed = 0

        for record in records:

            live_id = record["id"]
            url = record["url"]

            video_id = extract_video_id(url)

            if not video_id:
                logging.warning(
                    "无法提取 Video ID: id=%s, url=%s",
                    live_id,
                    url
                )
                failed += 1
                continue

            try:

                info = get_video_info(video_id)

                if not info:
                    failed += 1
                    continue

                update_live_info(
                    conn,
                    live_id,
                    info
                )

                success += 1

                logging.info(
                    "更新成功 id=%s video_id=%s title=%s",
                    live_id,
                    video_id,
                    info["title"]
                )

            except Exception as e:

                conn.rollback()

                failed += 1

                logging.exception(
                    "更新失败 id=%s video_id=%s: %s",
                    live_id,
                    video_id,
                    e
                )

        logging.info(
            "任务完成：成功 %s 条，失败 %s 条",
            success,
            failed
        )

    finally:
        conn.close()


if __name__ == "__main__":
    main()
