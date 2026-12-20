"""按年份路由的 SQLite 连接管理。

对应 Java 版 DynamicSchemaInterceptor + DynamicRoutingDataSource：
  - 前端每次请求都带 X-Schema 请求头（或 schema 参数）
  - Java 根据它切换 PostgreSQL 数据库；这里根据它切换 SQLite 文件
  - /api/auth 在 Java 中被排除，固定走主库；这里保持一致

连接放在 Flask 的 g 上，一次请求只连一次，请求结束自动关闭。
"""

import sqlite3
import threading
from typing import Dict

from flask import g, has_request_context, request

import config

# 后台下载线程没有 Flask 请求上下文，用 thread-local 保存连接
_thread_local = threading.local()


def resolve_schema() -> str:
    """解析当前请求应该访问哪个库，返回 main / 2025 / et 这样的标识。"""
    schema = request.headers.get("X-Schema") or request.args.get("schema") or ""
    schema = str(schema).strip()

    # 未指定 -> 主库
    if not schema:
        return config.DEFAULT_SCHEMA

    # 与 Java 一致：年份以默认年份开头（如 2026、2026-08-24）就走主库
    if schema.startswith(config.DEFAULT_YEAR):
        return config.DEFAULT_SCHEMA

    # 取年份前 4 位；'et' 这类非数字标识原样保留
    return schema[:4] if schema[:4].isdigit() else schema


def _ensure_schema(conn: sqlite3.Connection) -> None:
    """如果打开的是空的新库，自动建表，避免忘记初始化时直接报错。"""
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='live_info'"
    ).fetchone()
    if row is None:
        with open(config.SQL_DIR / "schema.sql", "r", encoding="utf-8") as f:
            conn.executescript(f.read())
        conn.commit()


def connect(schema: str = config.DEFAULT_SCHEMA) -> sqlite3.Connection:
    """新建一个 SQLite 连接。"""
    path = config.db_path(schema)
    path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(
        str(path),
        timeout=config.DB_TIMEOUT,
        # Flask 默认多线程，同一连接可能跨线程关闭，这里关闭检查
        check_same_thread=False,
    )
    conn.row_factory = sqlite3.Row

    # 性能三件套：WAL 允许读写并发，NORMAL 减少 fsync 次数，busy_timeout 避免并发写立刻报错
    conn.execute(f"PRAGMA journal_mode={config.DB_JOURNAL_MODE}")
    conn.execute(f"PRAGMA synchronous={config.DB_SYNCHRONOUS}")
    conn.execute(f"PRAGMA busy_timeout={config.DB_BUSY_TIMEOUT_MS}")
    _ensure_schema(conn)
    return conn


def get_db(schema: str = None) -> sqlite3.Connection:
    """获取当前请求的连接（带缓存）。不传 schema 时按请求头自动路由。

    后台线程没有请求上下文，自动改用 thread-local 连接，
    这样 services 层代码在请求和线程里都能直接复用。
    """
    if schema is None:
        if has_request_context():
            schema = resolve_schema()
        else:
            schema = getattr(_thread_local, "schema", config.DEFAULT_SCHEMA)

    if has_request_context():
        connections: Dict[str, sqlite3.Connection] = getattr(g, "_db_connections", None)
        if connections is None:
            connections = {}
            g._db_connections = connections
    else:
        connections = getattr(_thread_local, "connections", None)
        if connections is None:
            connections = {}
            _thread_local.connections = connections

    if schema not in connections:
        connections[schema] = connect(schema)
    return connections[schema]


def set_thread_schema(schema: str) -> None:
    """后台线程启动时设置它要操作的库，之后线程内所有 SQL 自动路由到该库。"""
    _thread_local.schema = schema


def close_thread_connections() -> None:
    """后台线程结束时调用，关闭该线程打开的连接。"""
    connections = getattr(_thread_local, "connections", {})
    for conn in connections.values():
        try:
            conn.close()
        except Exception:
            pass
    _thread_local.connections = {}


def get_main_db() -> sqlite3.Connection:
    """获取主库连接（登录、用户管理等接口使用，不受 X-Schema 影响）。"""
    return get_db(config.DEFAULT_SCHEMA)


def close_all_connections(exception=None) -> None:
    """请求结束时关闭本次请求打开的所有连接。"""
    connections: Dict[str, sqlite3.Connection] = getattr(g, "_db_connections", {})
    for conn in connections.values():
        try:
            conn.close()
        except Exception:
            pass
