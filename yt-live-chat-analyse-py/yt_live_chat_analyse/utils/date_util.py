"""时间工具（移植 Java 的 DateUtil）。

本项目所有时间戳都是 16 位微秒级（如 1787576341249867），
比常见的秒 / 毫秒时间戳多 1000 / 1000000 倍，转换时要特别注意。
"""

import re
from datetime import datetime, timedelta, timezone

CN_TZ = timezone(timedelta(hours=8))


def now() -> datetime:
    return datetime.now(CN_TZ)


def now_date() -> str:
    """今天，格式 yyyy-MM-dd（北京时间）。"""
    return now().strftime("%Y-%m-%d")


def now_datetime() -> str:
    """当前时间，格式 yyyy-MM-dd_HH-mm-ss，用作文件名。"""
    return now().strftime("%Y-%m-%d_%H-%M-%S")


def now_timestamp() -> int:
    """当前微秒时间戳。"""
    return int(now().timestamp() * 1_000_000)


def get_timestamp(date_time: str) -> int:
    """把各种格式的时间字符串转成 16 位微秒时间戳。

    支持：
        2025-09-23 20:42:40 / 25-09-23 20:42:40 / 09-23 20:42:40
        20250923204240      / 250923204240      / 0923204240
    """
    if not date_time or len(date_time) < 10:
        return 0

    clean = date_time.strip()
    if clean.isdigit():
        # 纯数字：补全年份
        if clean.startswith("2") and not clean.startswith("202"):
            clean = "20" + clean
        elif clean[0] in "01" and len(clean) == 10:
            clean = now_date()[:4] + clean
        fmt = "%Y%m%d%H%M%S"
        dt = datetime.strptime(clean[:14], fmt).replace(tzinfo=CN_TZ)
    else:
        # 带符号的时间：补全年份并提取时区
        if clean.startswith("2") and "-" in clean[:3]:
            clean = "20" + clean
        elif clean[0] in "01" and clean[2] == "-":
            clean = now_date()[:5] + clean

        tz = CN_TZ
        plus_index = clean.find("+")
        if plus_index >= 0:
            try:
                hours = int(clean[plus_index + 1:plus_index + 3])
                tz = timezone(timedelta(hours=hours))
            except ValueError:
                pass
        digits = re.sub(r"[^0-9]", "", clean)[:14]
        if len(digits) < 14:
            return 0
        dt = datetime.strptime(digits, "%Y%m%d%H%M%S").replace(tzinfo=tz)

    return int(dt.timestamp() * 1_000_000)


def get_datetime(timestamp: int | str | None) -> str | None:
    """微秒 / 毫秒 / 秒时间戳转字符串 yyyy-MM-dd_HH-mm-ss。"""
    if timestamp is None:
        return None
    value = str(timestamp)
    length = len(value)
    if length == 10:
        seconds = int(value)
    elif length == 13:
        seconds = int(value) / 1000
    elif length > 13:
        seconds = int(value[:13]) / 1000
    else:
        return None
    return datetime.fromtimestamp(seconds, CN_TZ).strftime("%Y-%m-%d_%H-%M-%S")


def second_to_string(seconds: int | float) -> str:
    """秒数转 ASS 时间格式：秒 -> '0:05'，带小时 -> '1:02:03'。"""
    negative = seconds < 0
    seconds = abs(seconds)
    if isinstance(seconds, int):
        minutes, sec = divmod(seconds, 60)
        text = f"{minutes}:{sec:02d}"
    else:
        minutes = int(seconds) // 60
        sec = seconds % 60
        text = f"{minutes}:{sec:05.2f}"
    hours, minutes = divmod(minutes, 60)
    if hours:
        text = f"{hours}:{minutes:02d}:{text}" if isinstance(seconds, float) else f"{hours}:{minutes:02d}:{sec:02d}"
    return f"-{text}" if negative else text


def prev_date(live_date: str, days: int = 7) -> str:
    """取 N 天前的日期，对应 Java 的 queryPrevLiveInfo。"""
    try:
        base = datetime.strptime(live_date[:10], "%Y-%m-%d")
    except (ValueError, TypeError):
        base = now().replace(tzinfo=None)
    return (base - timedelta(days=days)).strftime("%Y-%m-%d")
