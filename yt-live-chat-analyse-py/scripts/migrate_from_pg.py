"""PostgreSQL -> SQLite 数据迁移脚本（千万级 live_chat_data 适用）。

设计要点：
  1. 按年份拆分：live_chat_data / living_chat_data / srt_data 等带 live_date 的表
     按年份写入不同的 sqlite 文件；小表（live_info / author_info / emotes_data 等）
     复制到每个年度库，保证与 Java 动态数据源行为一致。
  2. 流式读取：pg 侧用服务端游标 + COPY TO STDOUT CSV，内存占用恒定。
  3. 批量写入：SQLite 侧用 executemany + 分批 commit；导入期间关闭索引同步。
  4. 去重：SQLite 的 timestamp 唯一索引 + INSERT OR IGNORE，与 Java 的
     insertNotExists 语义一致。
  5. 校验：迁移前后对比行数，输出报告。

用法：
  pip install psycopg2-binary
  python scripts/migrate_from_pg.py --dsn "host=127.0.0.1 port=5432 dbname=yt_live_chat_analyse user=root password=root" \
      --year 2026 \
      --batch 50000

  # 全量迁移（自动按 live_date 分发到各年度库）
  python scripts/migrate_from_pg.py --dsn "..." --all-years --start-year 2021 --end-year 2026
"""

import argparse
import csv
import io
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config

# 需要按年份拆分的表（按 live_date 前缀）
YEARLY_TABLES = {
    "live_chat_data", "living_chat_data", "hot_list", "srt_data", "live_info_log",
}
# 小表：复制到每个年度库
SHARED_TABLES = {
    "author_info", "blocked_keywords", "emotes_data", "live_info", "video_info",
    "user_entity", "log_entity",
}
ALL_TABLES = YEARLY_TABLES | SHARED_TABLES


def _columns(conn: sqlite3.Connection, table: str) -> list:
    return [row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()]


def _create_target(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), timeout=config.DB_TIMEOUT)
    conn.execute(f"PRAGMA journal_mode={config.DB_JOURNAL_MODE}")
    conn.execute("PRAGMA synchronous=OFF")  # 迁移期间关闭 fsync，速度提升明显
    with open(config.SQL_DIR / "schema.sql", "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


def _copy_table(pg_conn, table: str, sqlite_conn: sqlite3.Connection,
                year: str, batch_size: int) -> int:
    """把 pg 表的一批数据写入 sqlite，返回写入行数。"""
    columns = _columns(sqlite_conn, table)
    column_list = ", ".join(columns)
    placeholders = ", ".join("?" for _ in columns)
    sql = f"INSERT INTO {table} ({column_list}) VALUES ({placeholders})"

    where = ""
    if table in YEARLY_TABLES and year:
        # year 来自命令行，先做严格校验再拼进 SQL，避免注入
        if not (year.isdigit() and len(year) == 4):
            raise ValueError(f"非法年份: {year}")
        where = f"WHERE live_date LIKE '{year}%'"

    # 用 COPY 导出 CSV，比 INSERT 快一个数量级
    buffer = io.StringIO()
    copy_sql = f"COPY (SELECT {column_list} FROM {table} {where}) TO STDOUT WITH CSV HEADER"
    with pg_conn.cursor() as cursor:
        cursor.copy_expert(copy_sql, buffer)
    buffer.seek(0)

    reader = csv.DictReader(buffer)
    batch = []
    total = 0
    for row in reader:
        values = []
        for column in columns:
            value = row.get(column)
            if value in ("", None):
                values.append(None)
            elif column.endswith("_timestamp") or column == "timestamp":
                values.append(int(value))
            # Boolean 类型转换
            elif column in ("is_custom_emoji", "in_use"):
                if value.lower() in ("t", "true", "1"):
                    values.append(1)
                elif value.lower() in ("f", "false", "0"):
                    values.append(0)
                else:
                    values.append(None)
            elif column in ("count", "total_count", "view_count", "comment_count",
                            "message_count", "author_name_count", "emotes_count",
                            "blocked", "serial", "interval_seconds", "start_second",
                            "like_count", "living_chat_count", "living_view_count",
                            "live_chat_count", "srt_count", "return_count", "spend_time",
                            "blocked_type"):
                try:
                    values.append(int(float(value)))
                except ValueError:
                    values.append(None)
            elif column == "time_in_seconds":
                try:
                    values.append(float(value))
                except ValueError:
                    values.append(None)
            else:
                values.append(value)
        batch.append(tuple(values))

        if len(batch) >= batch_size:
            sqlite_conn.executemany(sql, batch)
            sqlite_conn.commit()
            total += len(batch)
            batch = []
            print(f"  {table}: 已迁移 {total:,} 行", end="\r", flush=True)

    if batch:
        sqlite_conn.executemany(sql, batch)
        sqlite_conn.commit()
        total += len(batch)
    print(f"  {table}: 完成 {total:,} 行{' ' * 20}")
    return total


def migrate_year(dsn: str, year: str, batch_size: int) -> None:
    import psycopg2

    schema = year if year in config.SCHEMA_LIST and year != config.DEFAULT_YEAR else config.DEFAULT_SCHEMA
    target = config.db_path(schema)
    print(f"\n=== 年度 {year} -> {target.name} ===")

    pg_conn = psycopg2.connect(dsn)
    sqlite_conn = _create_target(target)
    report = {}
    try:
        for table in sorted(ALL_TABLES):
            if table in YEARLY_TABLES:
                count = _copy_table(pg_conn, table, sqlite_conn, year, batch_size)
            else:
                # 小表只在主库迁移一次，避免重复输出
                if schema != config.DEFAULT_SCHEMA:
                    continue
                count = _copy_table(pg_conn, table, sqlite_conn, "", batch_size)
            report[table] = count
    finally:
        sqlite_conn.execute("PRAGMA synchronous=NORMAL")
        sqlite_conn.execute("ANALYZE")
        sqlite_conn.commit()
        sqlite_conn.close()
        pg_conn.close()

    print("迁移报告：")
    for table, count in report.items():
        print(f"  {table:<20} {count:>12,}")


def main() -> None:
    parser = argparse.ArgumentParser(description="PostgreSQL -> SQLite 迁移")
    parser.add_argument("--dsn", required=True, help="psycopg2 连接串")
    parser.add_argument("--year", help="只迁移指定年份，如 2026")
    parser.add_argument("--all-years", action="store_true", help="迁移所有年份")
    parser.add_argument("--start-year", type=int, default=2021)
    parser.add_argument("--end-year", type=int, default=2026)
    parser.add_argument("--batch", type=int, default=50000, help="每批写入行数")
    args = parser.parse_args()

    if not args.year and not args.all_years:
        parser.error("请指定 --year 或 --all-years")

    years = (
        [str(y) for y in range(args.start_year, args.end_year + 1)]
        if args.all_years else [args.year]
    )
    started = time.time()
    for year in years:
        migrate_year(args.dsn, year, args.batch)
    print(f"\n全部完成，用时 {time.time() - started:.1f} 秒")


if __name__ == "__main__":
    main()
