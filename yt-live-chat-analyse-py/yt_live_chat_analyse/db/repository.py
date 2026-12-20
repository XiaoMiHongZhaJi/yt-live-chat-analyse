"""通用 SQL 封装。

把 MyBatis-Plus 的 QueryWrapper 常用能力抽成几个小函数：
  - 参数全部用 ? 绑定，杜绝 SQL 注入
  - 关键词搜索优先用 FTS5，索引不存在或关键词太短时自动降级 LIKE
  - 分页统一返回 (列表, 总数)
"""

import re
import sqlite3
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .manager import get_db

# 允许出现在 ORDER BY 里的列名白名单（防止注入）
_SAFE_COLUMNS = re.compile(r"^[a-z_][a-z0-9_]*$")


def rows_to_dict(rows: Iterable[sqlite3.Row]) -> List[dict]:
    """sqlite3.Row -> dict，便于 jsonify 输出。"""
    return [dict(row) for row in rows]


def query_all(sql: str, params: Tuple = (), schema: str = None) -> List[dict]:
    conn = get_db(schema)
    return rows_to_dict(conn.execute(sql, params).fetchall())


def query_one(sql: str, params: Tuple = (), schema: str = None) -> Optional[dict]:
    conn = get_db(schema)
    row = conn.execute(sql, params).fetchone()
    return dict(row) if row is not None else None


def execute(sql: str, params: Tuple = (), schema: str = None) -> sqlite3.Cursor:
    """执行写操作。调用方如需原子性请用 transaction()。"""
    conn = get_db(schema)
    return conn.execute(sql, params)


def executemany(sql: str, seq: Iterable[Tuple], schema: str = None) -> sqlite3.Cursor:
    conn = get_db(schema)
    return conn.executemany(sql, seq)


def insert(table: str, data: Dict[str, Any], schema: str = None,
           ignore: bool = False) -> int:
    """插入一行并返回自增 id。ignore=True 时冲突则跳过（用于按时间戳去重）。"""
    columns = list(data.keys())
    placeholders = ", ".join("?" for _ in columns)
    action = "INSERT OR IGNORE" if ignore else "INSERT"
    sql = f"{action} INTO {table} ({', '.join(columns)}) VALUES ({placeholders})"
    cursor = execute(sql, tuple(data[c] for c in columns), schema=schema)
    return cursor.lastrowid


def update(table: str, data: Dict[str, Any], where: str,
           params: Tuple = (), schema: str = None) -> int:
    """按条件更新。where 由调用方写死，只能包含列名和 ? 占位符。"""
    sets = ", ".join(f"{key} = ?" for key in data)
    sql = f"UPDATE {table} SET {sets} WHERE {where}"
    cursor = execute(sql, tuple(data.values()) + tuple(params), schema=schema)
    return cursor.rowcount


def paginate(sql: str, count_sql: str, params: Tuple, page: int, limit: int,
             schema: str = None, max_limit: int = 100) -> Tuple[List[dict], int]:
    """分页查询，返回 (当前页数据, 总条数)。"""
    page = max(1, int(page or 1))
    limit = min(max(1, int(limit or 20)), max_limit)
    offset = (page - 1) * limit

    total = query_one(count_sql, params, schema=schema)["total"]
    rows = query_all(f"{sql} LIMIT ? OFFSET ?", params + (limit, offset), schema=schema)
    return rows, total


def keyword_like(column: str, keyword: str) -> Tuple[str, Tuple]:
    """对应 Java WrapperUtil.keyWordsLike：
       空格分隔 = AND，竖线 |  = OR。
       返回 (SQL 片段, 参数)。
    """
    conditions: List[str] = []
    params: List[str] = []

    def add_or(token: str) -> None:
        words = [w.strip() for w in token.split("|") if w.strip()]
        if not words:
            return
        conditions.append("(" + " OR ".join(f"{column} LIKE ?" for _ in words) + ")")
        params.extend(f"%{w}%" for w in words)

    for token in keyword.split():
        if "|" in token:
            add_or(token)
        else:
            conditions.append(f"{column} LIKE ?")
            params.append(f"%{token}%")

    if not conditions:
        return "1 = 1", ()
    return " AND ".join(conditions), tuple(params)


def message_search(table: str, keyword: str, blocked: bool = True) -> Tuple[str, Tuple]:
    """弹幕关键词搜索。

    优先用 FTS5（trigram，支持中文子串）；如果 FTS 表不存在，
    或关键词不足 3 个字符（trigram 的限制），降级为 LIKE。
    """
    clauses: List[str] = []
    params: List[Any] = []

    if keyword:
        fts_table = f"{table}_fts"
        has_fts = query_one(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (fts_table,),
        )
        if has_fts and len(keyword) >= 3:
            # 双引号包成短语查询，避免空格 / 引号破坏 MATCH 语法
            phrase = '"' + keyword.replace('"', '""') + '"'
            clauses.append(
                f"t.id IN (SELECT rowid FROM {fts_table} WHERE {fts_table} MATCH ?)"
            )
            params.append(phrase)
        else:
            clauses.append("t.message LIKE ?")
            params.append(f"%{keyword}%")

    if blocked:
        clauses.append("t.blocked = 0")

    return (" AND ".join(clauses) if clauses else "1 = 1"), tuple(params)


_column_cache: Dict[str, set] = {}


def table_columns(table: str) -> set:
    """读取表的所有列名（带缓存）。"""
    if table not in _column_cache:
        _column_cache[table] = {
            row["name"] for row in query_all(f"PRAGMA table_info({table})")
        }
    return _column_cache[table]


def normalize_payload(table: str, data: Dict[str, Any]) -> Dict[str, Any]:
    """把前端传来的驼峰字段名转成数据库的下划线列名。

    Java 里由 MyBatis-Plus 自动完成（LiveInfo.liveDate -> live_date），
    Flask 没有 ORM，这里统一做一次转换并过滤掉表里不存在的字段。
    """
    result = {}
    for key, value in data.items():
        column = re.sub(r"(?<!^)(?=[A-Z])", "_", str(key)).lower()
        if column in table_columns(table):
            result[column] = value
    return result


def order_by(column: str, ascending: bool = True) -> str:
    """安全拼 ORDER BY。"""
    if not _SAFE_COLUMNS.match(column):
        raise ValueError(f"非法排序列: {column}")
    return f"{column} {'ASC' if ascending else 'DESC'}"
