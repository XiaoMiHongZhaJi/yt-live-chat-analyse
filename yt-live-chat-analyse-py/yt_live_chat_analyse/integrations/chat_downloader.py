"""弹幕下载：由 Java 的 cmd 调用改为 Python import 直接调用。

Java 原做法：
    python -m chat_downloader --proxy xxx --cookies xxx --output output/xxx.json <url>

Python 新做法：
    from chat_downloader import ChatDownloader
    downloader = ChatDownloader()
    for message in downloader.get_chat(url): ...

的好处：
    - 不需要拼命令行、不受 shell 转义影响
    - 可以直接拿到结构化的 message 对象，省掉中间 JSON 文件（也可以按需落盘）
"""

import json
import logging
from pathlib import Path
from typing import List

import config

logger = logging.getLogger(__name__)


def _to_dict(message) -> dict:
    """chat_downloader 的 message 对象转普通 dict，兼容不同版本。"""
    for method in ("to_json", "to_dict"):
        func = getattr(message, method, None)
        if callable(func):
            try:
                result = func()
                if isinstance(result, str):
                    return json.loads(result)
                return dict(result)
            except Exception:
                pass
    try:
        return dict(message)
    except Exception:
        return {}


def download_messages(url: str, proxy: str = "", cookie: str = "",
                      max_messages: int = 0) -> List[dict]:
    """直接调用 chat_downloader 拉取弹幕，返回消息字典列表。"""
    from chat_downloader import ChatDownloader

    options = {}
    if proxy:
        options["proxy"] = proxy
    if cookie:
        options["cookies"] = cookie
    if max_messages:
        options["max_messages"] = max_messages

    downloader = ChatDownloader()
    messages = []
    for message in downloader.get_chat(url, **options):
        item = _to_dict(message)
        if item:
            messages.append(item)
    logger.info("chat_downloader 完成：%s 共 %d 条", url, len(messages))
    return messages


def download_to_file(url: str, live_date: str, proxy: str = "",
                     cookie: str = "") -> Path:
    """下载弹幕并写入 output/ 下的 JSON 文件，兼容原来的导入流程。"""
    messages = download_messages(url, proxy=proxy, cookie=cookie)
    output_dir = config.BASE_DIR / "output"
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"{live_date}.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(messages, f, ensure_ascii=False)
    return path


def stop_download() -> str:
    """停止下载：Python 版是进程内调用，没有独立 cmd 进程可 kill。"""
    return "未发现运行中的 chat_downloader 进程"
