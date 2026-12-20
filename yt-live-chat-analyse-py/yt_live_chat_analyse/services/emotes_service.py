"""表情服务（对应 Java 的 EmotesDataService）。"""

from ..db.repository import execute, query_all


def select_all() -> list:
    """前端展示用的表情列表。"""
    return query_all(
        "SELECT * FROM emotes_data WHERE name IS NOT NULL AND in_use = 1"
    )


def select_emoji() -> list:
    """ASS 弹幕替换用的 Unicode 表情（排除 yt 自定义图片表情）。"""
    return query_all(
        "SELECT * FROM emotes_data WHERE name IS NOT NULL AND in_use = 1 "
        "AND is_custom_emoji = 0"
    )


def insert_not_exists(data: dict) -> int:
    return execute(
        "INSERT OR IGNORE INTO emotes_data (emotes_id, images, is_custom_emoji, name, in_use) "
        "VALUES (?, ?, ?, ?, 1)",
        (
            data.get("emotes_id"), data.get("images"),
            1 if data.get("is_custom_emoji") else 0, data.get("name"),
        ),
    ).rowcount
