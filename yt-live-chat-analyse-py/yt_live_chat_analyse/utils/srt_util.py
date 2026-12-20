"""SRT 字幕文件解析（移植 Java 的 SrtUtil）。"""

from typing import List, Tuple


def parse_srt(content: str) -> Tuple[List[dict], str]:
    """解析 SRT 文本，返回 (字幕列表, 错误信息)。

    SRT 每 3 行一条：序号 / 开始时间 --> 结束时间 / 内容。
    """
    lines = content.replace("\r\n", "\n").split("\n")
    items: List[dict] = []
    error = ""
    index = 0
    while index < len(lines):
        number = lines[index].strip()
        index += 1
        if not number:
            continue
        try:
            serial = int(number)
            time_line = lines[index].strip()
            text = lines[index + 1].strip()
            index += 2
            start_time, end_time = time_line.split("-->")
            items.append({
                "serial": serial,
                "start_time": start_time.strip(),
                "end_time": end_time.strip(),
                "content": text,
            })
        except (ValueError, IndexError) as exc:
            error = f"第 {index} 行解析失败：{exc}"
            break
    return items, error
