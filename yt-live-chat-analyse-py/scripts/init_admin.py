import sys
from pathlib import Path
import bcrypt
import sqlite3

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config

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