"""接口冒烟测试：验证登录、按年路由、主要列表接口可用。

    python scripts/smoke_test.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# 让测试自包含：确保库表 / 测试数据 / 管理员账号存在，避免依赖手动初始化
sys.path.insert(0, str(Path(__file__).resolve().parent))
import init_db

init_db.create_databases()
init_db.import_test_data()

from app import app

client = app.test_client()

# 1. 登录
resp = client.post("/api/auth/login", data={"userName": "admin", "password": "admin123"})
assert resp.status_code == 200 and resp.json["code"] == 200, resp.json
token = resp.json["msg"]
print("[OK] 登录成功，拿到 token")

headers = {"Authorization": f"Bearer {token}", "X-Schema": "2026"}

# 2. 主库（2026）接口
checks = [
    ("GET", "/api/liveInfo/queryListBySelector", None),
    ("GET", "/api/liveInfo/queryLiveInfo?liveDate=2026-08-29", None),
    ("GET", "/api/liveInfo/queryList?page=1&limit=10", None),
    ("GET", "/api/liveChat/queryList?liveDate=2026-08-24&page=1&limit=10", None),
    ("GET", "/api/liveChat/queryEmotes", None),
    ("GET", "/api/authorInfo/queryListBySelector", None),
    ("GET", "/api/analyse/queryHotList?liveDate=2026-12-19&intervalMinutes=5", None),
    ("GET", "/api/srtInfo/queryList?liveDate=2026", None),
    ("GET", "/api/userStats/queryActiveUsers?startDate=2026-12-01&endDate=2026-12-31&limit=10", None),
    ("GET", "/api/userStats/queryNameSuggestions", None),
]
for method, path, body in checks:
    response = client.open(path, method=method, headers=headers, data=body)
    assert response.status_code == 200, (path, response.status_code, response.data[:200])
    body = response.json
    summary = f"code={body.get('code')}" if isinstance(body, dict) else f"list({len(body)})"
    print(f"[OK] {path} -> {summary}")

# 2.5 返回字段必须是驼峰（前端按驼峰取值，对齐 Java 版）
response = client.get("/api/liveInfo/queryList?page=1&limit=5", headers=headers)
row = response.json["data"][0]
for camel, snake in (("liveDate", "live_date"), ("viewCount", "view_count"),
                     ("liveChatCount", "live_chat_count"), ("startTimestamp", "start_timestamp")):
    assert camel in row and snake not in row, (camel, snake, row)
print("[OK] liveInfo 列表返回字段为驼峰")

response = client.get("/api/auth/queryList?page=1&limit=5", headers=headers)
row = response.json["data"][0]
for camel, snake in (("userId", "user_id"), ("userName", "user_name"),
                     ("lastLoginTime", "last_login_time")):
    assert camel in row and snake not in row, (camel, snake, row)
print("[OK] auth 列表返回字段为驼峰")

response = client.get("/api/liveChat/queryList?liveDate=2026-08-24&page=1&limit=5", headers=headers)
row = response.json["data"][0]
assert "authorName" in row and "author_name" not in row, row
print("[OK] liveChat 列表返回字段为驼峰")

# 裸 dict 返回（非 Result 结构）同样要转驼峰
response = client.get("/api/liveInfo/queryLiveInfo?liveDate=2026-08-29", headers=headers)
assert "liveDate" in response.json and "live_date" not in response.json, response.json
print("[OK] 裸 dict 返回字段为驼峰")

# 3. 按年路由：2025 库里的字幕数据
headers_2025 = {"Authorization": f"Bearer {token}", "X-Schema": "2025"}
response = client.get("/api/srtInfo/queryList", headers=headers_2025)
assert response.status_code == 200 and response.json["count"] >= 1, response.json
print(f"[OK] X-Schema=2025 路由正确，字幕条数={response.json['count']}")

# 4. 写操作：新增一条弹幕
response = client.post(
    "/api/liveChat/addLiveChat",
    headers=headers,
    json={"liveDate": "2026-08-24", "authorName": "冒烟测试", "message": "晚上好", "timestamp": 1787576341999999},
)
assert response.status_code == 200 and response.json["msg"] == "success", response.json
print("[OK] addLiveChat 写入成功")

# 4.5 用户统计：临时造几条数据验证按 author_id 分组 / 按日期统计 / 重名确认 / 词云
import sqlite3
import config
from urllib.parse import quote

test_author_id = "UCsmokeuserstats00001"
test_author_name = "统计冒烟用户"
test_date = "2026-12-20"
conn = sqlite3.connect(config.db_path())
try:
    conn.execute("DELETE FROM live_chat_data WHERE author_id = ?", (test_author_id,))
    conn.execute("DELETE FROM author_info WHERE author_id = ?", (test_author_id,))
    for index, message in enumerate(("晚上好美美美", "晚上好美美美", "美美美来了")):
        conn.execute(
            "INSERT INTO live_chat_data (live_date, author_name, author_id, message, "
            "time_text, timestamp, blocked) VALUES (?, ?, ?, ?, ?, ?, 0)",
            (test_date, test_author_name, test_author_id, message, "20:00",
             1798000000000001 + index),
        )
    conn.execute(
        "INSERT INTO author_info (author_id, last_author_name, all_author_names, "
        "message_count, last_timestamp, blocked) VALUES (?, ?, ?, 3, 1798000000000003, 0)",
        (test_author_id, test_author_name, test_author_name),
    )
    conn.commit()

    resp = client.get(
        "/api/userStats/queryActiveUsers?startDate=2026-12-20&endDate=2026-12-20&limit=50",
        headers=headers,
    )
    active = [row for row in resp.json["data"] if row["authorId"] == test_author_id]
    assert active and active[0]["messageCount"] == 3, resp.json
    print("[OK] queryActiveUsers 按 authorId 分组统计正确")

    resp = client.get(
        "/api/userStats/queryAuthorByDate?authorId=" + test_author_id +
        "&startDate=2026-12-01&endDate=2026-12-31", headers=headers,
    )
    row = next(row for row in resp.json["data"] if row["liveDate"] == test_date)
    assert row["messageCount"] == 3, resp.json
    print("[OK] queryAuthorByDate 按直播日期统计正确")

    resp = client.get("/api/userStats/queryNameSuggestions?keyword=" + quote(test_author_name),
                      headers=headers)
    assert any(row["authorName"] == test_author_name for row in resp.json["data"]), resp.json
    print("[OK] queryNameSuggestions 实时搜索正确")

    resp = client.get("/api/userStats/queryAuthorsByName?authorName=" + quote(test_author_name),
                      headers=headers)
    assert len(resp.json["data"]) == 1 and resp.json["data"][0]["authorId"] == test_author_id, resp.json
    print("[OK] queryAuthorsByName 重名确认数据正确")

    resp = client.get("/api/userStats/queryAuthorMessages?authorId=" + test_author_id +
                      "&page=1&limit=2", headers=headers)
    assert resp.json["count"] == 3 and len(resp.json["data"]) == 2, resp.json
    assert resp.json["data"][0]["liveDate"] == test_date, resp.json
    print("[OK] queryAuthorMessages 倒序分页正确")

    resp = client.get("/api/userStats/queryWordCloud?authorId=" + test_author_id, headers=headers)
    words = {row["name"] for row in resp.json["data"]}
    assert "美美美" in words and "晚上好" in words, resp.json
    print("[OK] queryWordCloud 中文短语统计正确")
finally:
    conn.execute("DELETE FROM live_chat_data WHERE author_id = ?", (test_author_id,))
    conn.execute("DELETE FROM author_info WHERE author_id = ?", (test_author_id,))
    conn.commit()
    conn.close()

# 5. 三种方案生成 + 默认方案
for scheme, ext in (("old_ass", ".ass"), ("new_ass", ".ass"), ("new_srt", ".srt")):
    response = client.get(
        f"/api/liveInfo/downloadBullet?liveDate=2026-08-24&startTimestamp=1787576341249867&scheme={scheme}",
        headers=headers,
    )
    assert response.status_code == 200 and response.json["code"] == 200, response.json
    data = response.json["data"]
    assert len(data) == 3 and data[1].endswith(ext) and len(data[2]) > 100, data[:2]
    print(f"[OK] {scheme} 生成成功：{data[1]} ({len(data[2])} 字符)")

# 默认方案 = 新方案 ASS
response = client.get(
    "/api/liveInfo/downloadBullet?liveDate=2026-08-24&startTimestamp=1787576341249867",
    headers=headers,
)
assert response.json["data"][1].endswith(".ass"), response.json
assert "新方案" in response.json["data"][0], response.json
print("[OK] 默认方案为新方案 ASS")

# 5.5 downloadBulletFile 同步支持方案
response = client.get(
    "/api/liveInfo/downloadBulletFile?liveDate=2026-08-24&startTimestamp=1787576341249867&scheme=new_srt",
    headers=headers,
)
assert response.status_code == 200, (response.status_code, response.data[:200])
assert ".srt" in response.headers.get("Content-Disposition", ""), response.headers.get("Content-Disposition")
print("[OK] downloadBulletFile 支持新方案 SRT")

# 6. 未登录应返回 401
response = client.get("/api/liveInfo/queryList")
assert response.status_code == 401, response.status_code
print("[OK] 未登录拦截正常")

# 7. 访问日志：文件落盘 + 写库 + 敏感信息脱敏
import sqlite3
import config

log_file = config.LOG_DIR / config.LOG_FILE_NAME
assert log_file.exists(), f"日志文件不存在: {log_file}"
content = log_file.read_text(encoding="utf-8")
assert "/api/liveInfo/queryList" in content, content[-500:]
print(f"[OK] 访问日志已写入文件: {log_file}")

conn = sqlite3.connect(config.db_path())
row = conn.execute("SELECT COUNT(*) FROM log_entity").fetchone()
assert row[0] > 0, "log_entity 没有记录请求"
leaked = conn.execute(
    "SELECT COUNT(*) FROM log_entity WHERE params LIKE '%admin123%' OR return_content LIKE '%admin123%'"
).fetchone()[0]
assert leaked == 0, "日志里泄露了明文密码"
conn.close()
print(f"[OK] log_entity 已记录 {row[0]} 条请求，密码已脱敏")

print("\n全部冒烟测试通过。")
