"""字幕服务（对应 Java 的 SrtDataService）。"""

from ..db.repository import execute, executemany, query_all, query_one
from ..utils.srt_util import parse_srt


def import_srt(live_date: str, content: str) -> str:
    """重新导入某一天的字幕：先删后插，返回错误信息（空串表示成功）。"""
    items, error = parse_srt(content)
    if items:
        execute("DELETE FROM srt_data WHERE live_date = ?", (live_date,))
        executemany(
            "INSERT INTO srt_data (live_date, serial, start_time, end_time, content) "
            "VALUES (?, ?, ?, ?, ?)",
            [
                (live_date, item["serial"], item["start_time"], item["end_time"], item["content"])
                for item in items
            ],
        )
    return error


def select_count(live_date: str) -> int:
    return query_one("SELECT COUNT(*) AS total FROM srt_data WHERE live_date = ?", (live_date,))["total"]


def select_list(live_date: str = "", content: str = "", serial: int = 0) -> list:
    clauses = []
    params = []
    if live_date:
        clauses.append("live_date LIKE ?")
        params.append(f"{live_date}%")
    if content:
        clauses.append("content LIKE ?")
        params.append(f"%{content}%")
    if serial and serial > 0:
        clauses.append("serial >= ?")
        params.append(serial)
    where = " AND ".join(clauses) if clauses else "1 = 1"
    return query_all(
        f"SELECT * FROM srt_data WHERE {where} ORDER BY live_date DESC, id ASC",
        tuple(params),
    )


def select_detail(live_date: str, serial: int, limit: int) -> list:
    start_serial = int(serial or 0) - limit // 2
    end_serial = int(serial or 0) + limit // 2
    clauses = ["serial >= ?", "serial < ?"]
    params = [start_serial, end_serial]
    if live_date:
        clauses.append("live_date LIKE ?")
        params.append(f"{live_date}%")
    return query_all(
        f"SELECT * FROM srt_data WHERE {' AND '.join(clauses)} ORDER BY id ASC LIMIT ?",
        tuple(params) + (limit,),
    )
