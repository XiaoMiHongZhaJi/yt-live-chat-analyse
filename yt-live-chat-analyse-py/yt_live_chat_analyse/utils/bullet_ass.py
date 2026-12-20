"""生成 ASS 弹幕文件（移植 Java 的 BulletAssUtil）。

返回结构与 Java 保持一致：[日志文本, 文件名, ASS 文件内容]。
"""

import re

import config
from .date_util import get_datetime, second_to_string

TYPE_SCROLL = "Scroll"
TYPE_BOTTOM = "Bottom"
TYPE_TOP = "Top"
SCREEN_WIDTH = 1280
SCREEN_HEIGHT = 720
FONT_COLOR_WHITE = "ffffff"
FONT_COLOR_BLUE = "f1845e"
FONT_COLOR_RED = "0000c7"

# 特殊用户：置顶 / 底部弹幕（原样保留 Java 里的名单）
SPEC_TYPE = {}
for _name in (
    "AMX002S", "amx002s", "WS0124", "Circle莫年", "孤独时代的微醺", "1秒1卡",
    "孤獨時代的一分一秒", "我发超可爱呢", "瀧角散", "李友辰",
    "TouHaoFaChui 头号发吹", "头号发吹", "小米轰炸姬", "可乐加味精",
    "娜边的发发", "萌萌發", "阿銀立", "阿銀", "一只偷子", "赵迪奥",
    "台主真是太强乐", "robin罗宾", "放映室检票员", "村西透", "旅行_",
    "旅行_带着王总去旅行", "带着小德去旅行",
):
    SPEC_TYPE[_name] = TYPE_TOP
for _name in ("呱呱", "呱呱盒子", "拥抱", "萝菽菽", "萝菽菽_", "seaLLee", "陈一发儿"):
    SPEC_TYPE[_name] = TYPE_BOTTOM

_ESCAPE = re.compile(r"[&<>\x00-\x19]")


def _load_emotes() -> dict:
    """从数据库读取可用的表情映射：name -> emotesId。"""
    from ..db.repository import query_all

    rows = query_all(
        "SELECT name, emotes_id FROM emotes_data "
        "WHERE name IS NOT NULL AND in_use = 1 AND is_custom_emoji = 0"
    )
    return {row["name"]: row["emotes_id"] for row in rows}


def _emote_message(message: str, emotes: dict) -> str:
    """把 :emoji: 形式的消息替换为表情 id。"""
    index = message.find(":")
    if index == -1:
        return message

    result = [message[:index]]
    remain = message[index:]
    end_index = remain.find(":", 1)
    last_emote = None
    while end_index > 2:
        key = remain[1:end_index]
        emote = emotes.get(key)
        if not emote:
            if key != last_emote:
                result.append(f"[{key}]")
                last_emote = key
        else:
            result.append(emote)
            last_emote = None

        remain = remain[end_index + 1:]
        start_index = remain.find(":")
        if start_index > 0:
            result.append(remain[:start_index])
            remain = remain[start_index:]
        end_index = remain.find(":", 1)

    result.append(remain)
    return "".join(result)


def build_ass(chat_list: list, start_timestamp: int, config_obj: dict) -> list:
    """根据弹幕列表生成 ASS 内容。

    config_obj 字段：duringSecond / bulletBlock / fontSize / lineSpace / offset / blocked
    """
    during_second = int(config_obj.get("duringSecond", 15))
    bullet_block = max(1, int(config_obj.get("bulletBlock", 3)))
    font_size = int(config_obj.get("fontSize", 25))
    line_space = int(config_obj.get("lineSpace", 5))
    offset = int(config_obj.get("offset", 0))
    blocked = bool(config_obj.get("blocked", False))
    speed = SCREEN_WIDTH * 4 / during_second

    if not chat_list:
        return ["", "", ""]

    max_timestamp = chat_list[-1]["timestamp"]
    if start_timestamp is None or start_timestamp > max_timestamp:
        start_timestamp = max_timestamp
    filename = get_datetime(start_timestamp) + ".ass"
    if offset:
        filename = get_datetime(start_timestamp) + f"_{offset}.ass"
        start_timestamp += offset * 1_000_000
    if during_second <= 5:
        during_second = 5

    head_path = config.STATIC_DIR / "assets" / "head.ass"
    with open(head_path, "r", encoding="utf-8") as f:
        head = f.read()
    head = head.replace("{title}", filename).replace("{font_size}", str(font_size))

    emotes = _load_emotes()
    lines = [head]
    log = []
    current_height = 0
    cycle_index = 0
    lose_count = 0
    last_cycle_second = 0.0
    block_lose_count = 0

    for chat in chat_list:
        second = (chat["timestamp"] - start_timestamp) / 1_000_000
        block_second = during_second // bullet_block if blocked else 0
        if second < -60:
            continue
        if second < 0:
            second = 0
        elif block_second > 0:
            second = int(second / block_second) * block_second

        author_name = _ESCAPE.sub("_", chat.get("author_name") or "")
        message = chat.get("message") or ""
        if message:
            message = _ESCAPE.sub("_", message)
            if chat.get("emotes_count"):
                message = _emote_message(message, emotes)
            message = "：" + message

        bullet_type = TYPE_SCROLL
        font_color = FONT_COLOR_WHITE
        spec = SPEC_TYPE.get(author_name)
        if spec:
            bullet_type = spec
            font_color = FONT_COLOR_BLUE if spec == TYPE_BOTTOM else FONT_COLOR_RED

        sc_amount = chat.get("sc_amount")
        if sc_amount:
            author_name = f"({sc_amount}){author_name}"
            font_color = FONT_COLOR_BLUE
            sc_info = chat.get("sc_info") or ""
            if "#" in sc_info:
                index = sc_info.index("#")
                chars = list(sc_info[index + 1:index + 7])
                if len(chars) == 6:
                    # BGR -> RBG
                    font_color = "".join([chars[4], chars[5], chars[2], chars[3], chars[0], chars[1]])

        if not author_name:
            continue
        message = author_name + message

        bullet_cycle_second = block_second if block_second > 0 else during_second // bullet_block
        if second - last_cycle_second >= bullet_cycle_second:
            last_cycle_second = second
            current_height = 0
            cycle_index += 1

        if current_height > SCREEN_HEIGHT:
            log.append(f"\n{second_to_string(int(second))} 弹幕密度过高，已丢弃：{message}")
            lose_count += 1
            block_lose_count += 1
            continue

        line_height = current_height + (15 if cycle_index % 2 == 1 else 0)
        lines.append(
            f"Dialogue: 2,{second_to_string(int(second))},"
            f"{second_to_string(int(second + during_second))},{bullet_type},,0,0,0,,"
            f"{{\\move({SCREEN_WIDTH}, {line_height}, -{int(speed)}, {line_height})"
            f"\\c&H{font_color}&}}{message}"
        )
        current_height += font_size + line_space

    if lose_count:
        log.insert(0, f"弹幕总条数：{len(chat_list)} 丢弃条数：{lose_count}")
    lines.append("")
    return ["".join(log), filename, "\n".join(lines)]
