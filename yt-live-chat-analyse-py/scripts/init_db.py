"""初始化 SQLite 数据库：建表 + 导入测试数据 + 创建默认管理员。

用法：
    python scripts/init_db.py            # 初始化所有年度库并导入测试数据
    python scripts/init_db.py --fts      # 额外建立 FTS5 全文索引（千万级数据请先导入后建）
    python scripts/init_db.py --reset    # 先删除已有 sqlite 文件再重建（危险：会丢数据）

说明：
    - 每个年度库都是完整表结构，与 Java 动态数据源行为一致
    - 测试数据按 sql/test_data.sql 中的 `-- @schema=年份` 注释分发到对应库
"""

import argparse
import re
import sqlite3
import sys
from pathlib import Path

import bcrypt

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config

SCHEMA_MARK = re.compile(r"--\s*@schema=(\w+)")


def _exec_file(conn: sqlite3.Connection, path: Path) -> None:
    with open(path, "r", encoding="utf-8") as f:
        conn.executescript(f.read())


def _parse_test_data(path: Path):
    """按 @schema 注释把 INSERT 语句分组。"""
    groups = {}
    current = config.DEFAULT_SCHEMA
    buffer = ""

    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        marker = SCHEMA_MARK.match(stripped)
        if marker:
            if buffer.strip():
                groups.setdefault(current, []).append(buffer.strip())
                buffer = ""
            current = marker.group(1)
            continue
        if not stripped or stripped.startswith("--"):
            continue
        buffer += line + "\n"
        if stripped.endswith(";"):
            groups.setdefault(current, []).append(buffer.strip())
            buffer = ""

    if buffer.strip():
        groups.setdefault(current, []).append(buffer.strip())
    return groups


def create_databases(with_fts: bool = False) -> None:
    config.ensure_dirs()
    schema_sql = config.SQL_DIR / "schema.sql"
    fts_sql = config.SQL_DIR / "schema_fts.sql"

    # 主库 + 所有年度库（2026 即主库，去重避免重复建表）
    schemas = [config.DEFAULT_SCHEMA] + [s for s in config.SCHEMA_LIST if s != config.DEFAULT_YEAR]
    for schema in schemas:
        path = config.db_path(schema)
        conn = sqlite3.connect(str(path), timeout=config.DB_TIMEOUT)
        try:
            conn.execute(f"PRAGMA journal_mode={config.DB_JOURNAL_MODE}")
            _exec_file(conn, schema_sql)
            if with_fts:
                _exec_file(conn, fts_sql)
            print(f"[建表] {path.name}")
        finally:
            conn.close()


def import_test_data() -> None:
    test_file = config.SQL_DIR / "test_data.sql"
    groups = _parse_test_data(test_file)

    for schema, statements in groups.items():
        path = config.db_path(schema)
        conn = sqlite3.connect(str(path), timeout=config.DB_TIMEOUT)
        try:
            for sql in statements:
                try:
                    conn.execute(sql)
                except sqlite3.IntegrityError as exc:
                    # 重复执行初始化脚本时忽略唯一键冲突
                    print(f"  [跳过] {exc}")
            conn.commit()
            print(f"[测试数据] {path.name}: {len(statements)} 条")
        finally:
            conn.close()

    # 默认管理员：admin / admin123，仅在主库创建
    password = "admin123"
    hashed = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
    conn = sqlite3.connect(str(config.db_path(config.DEFAULT_SCHEMA)))
    try:
        conn.execute(
            "INSERT OR IGNORE INTO user_entity (user_id, user_name, password, status, create_time) "
            "VALUES (?, ?, ?, '1', strftime('%Y-%m-%d %H:%M:%f', 'now'))",
            ("00000001", "admin", hashed),
        )
        conn.commit()
    finally:
        conn.close()
    print(f"[管理员] admin / {password}（生产环境请立即修改）")


def reset_databases() -> None:
    schemas = [config.DEFAULT_SCHEMA] + config.SCHEMA_LIST
    for schema in schemas:
        path = config.db_path(schema)
        for suffix in ("", "-wal", "-shm"):
            candidate = Path(str(path) + suffix)
            if candidate.exists():
                candidate.unlink()
    print("[重置] 已删除所有 sqlite 文件")


def main() -> None:
    parser = argparse.ArgumentParser(description="初始化 SQLite 数据库")
    parser.add_argument("--fts", action="store_true", help="同时建立 FTS5 全文索引")
    parser.add_argument("--reset", action="store_true", help="先删除已有数据库文件")
    args = parser.parse_args()

    if args.reset:
        reset_databases()
    create_databases(with_fts=args.fts)
    import_test_data()
    print("\n完成。启动服务：python app.py")


if __name__ == "__main__":
    main()
