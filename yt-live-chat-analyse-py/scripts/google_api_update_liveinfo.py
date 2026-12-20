"""批量补全直播信息（替代原 python/google-api-update-liveinfo.py）。

原脚本从 PostgreSQL 读取 live_info，用 curl 抓 YouTube 页面；
这里改为从 SQLite 读取，用官方 Data API v3 获取信息并写回。

用法：
    export YLC_YOUTUBE_API_KEY=你的key
    python scripts/google_api_update_liveinfo.py --schema 2026 --limit 100
"""

import argparse
import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config
from yt_live_chat_analyse.integrations.youtube_api import update_live_info_from_api

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


def main() -> None:
    parser = argparse.ArgumentParser(description="用 YouTube API 补全直播信息")
    parser.add_argument("--schema", default=config.DEFAULT_SCHEMA, help="要更新的库，如 2026 / et")
    parser.add_argument("--limit", type=int, default=0, help="最多处理多少条，0 表示全部")
    parser.add_argument("--sleep", type=float, default=0.1, help="每条请求间隔秒数，避免触发配额")
    args = parser.parse_args()

    import sqlite3
    conn = sqlite3.connect(str(config.db_path(args.schema)), timeout=config.DB_TIMEOUT)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT id, url FROM live_info WHERE url LIKE '%youtube%' ORDER BY id"
    ).fetchall()
    if args.limit:
        rows = rows[:args.limit]
    conn.close()

    logger.info("共 %d 条 YouTube 记录待更新", len(rows))
    success = failed = 0
    for row in rows:
        try:
            info = update_live_info_from_api(row["id"], schema=args.schema)
            if info:
                success += 1
                logger.info("更新成功 id=%s title=%s", row["id"], info.get("title"))
            else:
                failed += 1
        except Exception as exc:
            failed += 1
            logger.exception("更新失败 id=%s: %s", row["id"], exc)
        time.sleep(args.sleep)

    logger.info("任务完成：成功 %d 条，失败 %d 条", success, failed)


if __name__ == "__main__":
    main()
