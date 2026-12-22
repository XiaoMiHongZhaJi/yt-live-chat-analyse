"""弹幕转换核心（移植自 json_to_ass.py，保留原作者实现逻辑）。

支持两种数据源：
  1. JSON 文件路径 / HTTP(S) 链接 —— 参考代码原有能力，保留；
  2. 内存中的弹幕 dict 列表 —— 本项目 SQLite 查询结果，见 build_from_chat_list。

对外入口：
  - convert_json_to_ass / convert_json_to_srt：参考代码原接口；
  - build_from_chat_list：把本项目弹幕列表转成 [日志, 文件名, 内容]，
    返回结构与旧方案 build_ass 一致，接口层无需区分方案。
"""

import argparse
import json
import logging
import os
import re
import math
import unicodedata
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

# 初始化模块级 logger，方便外部程序统一接管日志处理器
logger = logging.getLogger("yt_chat_danmaku")
if not logger.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("[%(asctime)s] [%(levelname)s] %(message)s", "%Y-%m-%d %H:%M:%S"))
    logger.addHandler(_handler)
    logger.setLevel(logging.INFO)

# 四角位置别名映射，兼容中英文及缩写
CORNER_ALIASES = {
    "top-left": "top-left",
    "tl": "top-left",
    "left-top": "top-left",
    "左上": "top-left",
    "top-right": "top-right",
    "tr": "top-right",
    "right-top": "top-right",
    "右上": "top-right",
    "bottom-left": "bottom-left",
    "bl": "bottom-left",
    "left-bottom": "bottom-left",
    "左下": "bottom-left",
    "bottom-right": "bottom-right",
    "br": "bottom-right",
    "right-bottom": "bottom-right",
    "右下": "bottom-right",
}


@dataclass
class DanmakuConfig:
    """ASS飘屏弹幕与统计面板配置类"""

    play_res_x: int = 1280  # 视频横向分辨率
    play_res_y: int = 720  # 视频纵向分辨率
    font_name: str = "Microsoft YaHei"  # 弹幕字体名称
    font_size: int = 32  # 弹幕字体大小
    scroll_time: float = 15.0  # 弹幕飘过屏幕的总时长(秒)，越小越快
    scroll_speed: Optional[float] = None  # 可选：直接指定飘动速度(像素/秒)，设置后优先于 scroll_time
    line_spacing: int = 4  # 弹幕行间距(垂直间距，像素)
    danmaku_spacing: int = 24  # 同行前后弹幕最小水平间距(像素)
    top_margin_pct: float = 0.0  # 顶部留空百分比(0-100)
    bottom_margin_pct: float = 0.0  # 底部留空百分比(0-100)
    opacity: float = 0.85  # 不透明度(0.0-1.0 或 0-255，越大越不透明)
    outline: float = 1.5  # 描边宽度
    shadow: float = 0.5  # 阴影深度
    bold: bool = False  # 是否加粗
    hide_user: bool = False  # 是否隐藏用户名
    default_color: str = "#FFFFFF"  # 普通弹幕默认十六进制颜色
    drop_when_full: bool = True  # 所有轨道拥挤时会产生重叠时是否丢弃该条弹幕
    layer: int = 2  # ASS 弹幕图层
    enable_stat_table: bool = False  # 是否开启统计表(参考DanmakuFactory TABLE)
    enable_stat_histogram: bool = False  # 是否开启直方图(参考DanmakuFactory HISTOGRAM)
    stat_table_pos: str = "bottom-left"  # 统计表位置(四角)
    stat_histogram_pos: str = "bottom-right"  # 直方图位置(四角)
    histogram_bins: int = 40  # 直方图时间分桶数量


@dataclass
class ChatMessage:
    """标准化后的单条弹幕数据结构"""

    timestamp: float  # 标准化后的Unix时间戳(秒)
    raw_timestamp: int  # 原始timestamp字段值(用于去重)
    appear_time: float  # 相对于视频开始的出现时间(秒)
    author: str  # 用户名
    message: str  # 弹幕文本内容
    is_sc: bool = False  # 是否为SC付费弹幕
    sc_label: str = ""  # SC前缀标签，如 (SC 120USD)
    sc_amount: float = 0.0  # SC金额数值
    color_ass: str = "&Hffffff&"  # ASS格式颜色标签


def normalize_corner(pos: str) -> str:
    """标准化四角位置参数"""
    key = (pos or "top-left").strip().lower()
    if key not in CORNER_ALIASES:
        raise ValueError(f"不支持的四角位置: {pos}，可选: top-left, top-right, bottom-left, bottom-right")
    return CORNER_ALIASES[key]


def timestamp_to_seconds(ts: Union[int, float, str]) -> float:
    """将10位(秒)、13位(毫秒)、16位(微秒)、19位(纳秒)时间戳统一转换为秒"""
    val = float(ts)
    if val > 1e17:
        return val / 1e9
    if val > 1e14:
        return val / 1e6
    if val > 1e11:
        return val / 1e3
    return val


def parse_start_time(start_time: Union[str, int, float], ref_ts: Optional[float] = None) -> float:
    """解析多种格式的 start_time 为 Unix 时间戳(秒)"""
    if isinstance(start_time, (int, float)):
        s = str(int(start_time)) if float(start_time).is_integer() else str(start_time)
    else:
        s = str(start_time).strip()
    # 纯数字处理：10位/13位/16位时间戳 或 14位 yyyymmddhhmiss
    if re.fullmatch(r"\d+(\.\d+)?", s):
        int_part = s.split(".")[0]
        if len(int_part) == 14:
            dt = datetime.strptime(int_part, "%Y%m%d%H%M%S")
            return dt.timestamp()
        if len(int_part) in (10, 13, 16, 19):
            return timestamp_to_seconds(s)
        raise ValueError(f"无法识别的数字格式 start_time: {start_time}")
    # yyyy-mm-dd hh:mi:ss (支持 T 分隔及小数秒)
    m_full = re.fullmatch(r"(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2}(?:\.\d+)?)", s)
    if m_full:
        dt = datetime.fromisoformat(f"{m_full.group(1)} {m_full.group(2)}")
        return dt.timestamp()
    # mm-dd_hh-mi-ss (年度取第一个json文件timestamp的年度)
    m_md = re.fullmatch(r"(\d{2})-(\d{2})_(\d{2})-(\d{2})-(\d{2})", s)
    if m_md:
        if ref_ts is None:
            raise ValueError("使用 mm-dd_hh-mi-ss 格式时，JSON文件中必须包含有效的 timestamp 以获取年份")
        ref_dt = datetime.fromtimestamp(ref_ts)
        dt = datetime(ref_dt.year, int(m_md.group(1)), int(m_md.group(2)), int(m_md.group(3)), int(m_md.group(4)), int(m_md.group(5)))
        return dt.timestamp()
    # hh:mi:ss (日期取第一个json文件timestamp的日期)
    m_hms = re.fullmatch(r"(\d{2}):(\d{2}):(\d{2}(?:\.\d+)?)", s)
    if m_hms:
        if ref_ts is None:
            raise ValueError("使用 hh:mi:ss 格式时，JSON文件中必须包含有效的 timestamp 以获取日期")
        ref_dt = datetime.fromtimestamp(ref_ts)
        sec_f = float(m_hms.group(3))
        sec_i = int(sec_f)
        micro = round((sec_f - sec_i) * 1_000_000)
        dt = datetime(ref_dt.year, ref_dt.month, ref_dt.day, int(m_hms.group(1)), int(m_hms.group(2)), sec_i, micro)
        return dt.timestamp()
    raise ValueError(f"不支持的 start_time 格式: {start_time}")


def color_to_ass(hex_color: Optional[str], default_ass: str = "&Hffffff&") -> str:
    """将 #RRGGBB 或 #RRGGBBAA 转换为 ASS 所需的 &HBBGGRR& 格式"""
    if not hex_color:
        return default_ass
    c = hex_color.strip().lstrip("#")
    if len(c) not in (6, 8) or not re.fullmatch(r"[0-9a-fA-F]+", c):
        return default_ass
    rr, gg, bb = c[0:2], c[2:4], c[4:6]
    return f"&H{bb}{gg}{rr}&"


def _get_sc_fallback_color(amount: float) -> str:
    """当JSON中缺少背景色时，根据SC金额映射对应的YouTube SC颜色"""
    if amount >= 100:
        return "#e62117"
    if amount >= 50:
        return "#c2185b"
    if amount >= 20:
        return "#e65100"
    if amount >= 10:
        return "#ffb300"
    if amount >= 5:
        return "#00bfa5"
    if amount >= 2:
        return "#00b8d4"
    return "#1565c0"


def _escape_ass_text(text: str) -> str:
    """转义ASS文本中的换行符与花括号，避免破坏ASS控制标签"""
    return text.replace("\r\n", " ").replace("\n", " ").replace("\r", " ").replace("{", "｛").replace("}", "｝")


def estimate_text_width(text: str, font_size: int) -> float:
    """根据字符东亚宽度属性估算文本渲染像素宽度"""
    width = 0.0
    for ch in text:
        ea = unicodedata.east_asian_width(ch)
        if ea in ("W", "F"):
            width += font_size * 1.0
        elif ch in "il1.,:;|!'` ":
            width += font_size * 0.36
        elif ch.isupper() or ch in "WM@#%&":
            width += font_size * 0.68
        else:
            width += font_size * 0.54
    return width * 1.02 + font_size * 0.2


def format_ass_time(seconds: float) -> str:
    """格式化秒数为 ASS 时间格式 H:MM:SS.CC"""
    cs = max(0, round(seconds * 100))
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, c = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{c:02d}"


def format_srt_time(seconds: float) -> str:
    """格式化秒数为 SRT 时间格式 HH:MM:SS,mmm"""
    ms = max(0, round(seconds * 1000))
    h, rem = divmod(ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, mmm = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{mmm:03d}"


def load_json_source(source: str, timeout: int = 30) -> List[Dict[str, Any]]:
    """读取单个本地JSON文件路径或HTTP(S)链接，兼容标准JSON数组与NDJSON格式"""
    if source.startswith(("http://", "https://")):
        logger.info("正在从URL加载弹幕数据: %s", source)
        req = urllib.request.Request(source, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw_text = resp.read().decode("utf-8")
    else:
        if not os.path.exists(source):
            raise FileNotFoundError(f"找不到JSON文件: {source}")
        logger.info("正在从本地加载弹幕文件: %s", source)
        with open(source, "r", encoding="utf-8") as f:
            raw_text = f.read()
    stripped = raw_text.strip()
    if not stripped:
        logger.warning("数据源为空: %s", source)
        return []
    try:
        data = json.loads(stripped)
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)]
        if isinstance(data, dict):
            for key in ("messages", "items", "data", "chats"):
                if isinstance(data.get(key), list):
                    return [item for item in data[key] if isinstance(item, dict)]
            return [data]
    except json.JSONDecodeError:
        # 回退尝试逐行解析 NDJSON 格式
        items = []
        for idx, line in enumerate(stripped.splitlines(), 1):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    items.append(obj)
            except json.JSONDecodeError as err:
                logger.warning("解析 %s 第 %d 行失败，已跳过: %s", source, idx, err)
        return items
    return []


def _items_from_source(src: Any) -> List[Dict[str, Any]]:
    """兼容文件路径、URL、内存 dict 及内存 dict 列表四种数据源。"""
    if isinstance(src, dict):
        return [src]
    if isinstance(src, (list, tuple)):
        return [item for item in src if isinstance(item, dict)]
    return load_json_source(src)


def load_and_merge_chats(
    sources: Union[str, Sequence[str]],
    start_time: Optional[Union[str, int, float]] = None,
    default_color: str = "#FFFFFF",
) -> Tuple[List[ChatMessage], Dict[str, Any]]:
    """加载、合并、按timestamp去重并计算每条弹幕的出现时间"""
    # 内存数据源整体当作一个源，避免被展开成多条
    if isinstance(sources, dict) or (
        isinstance(sources, (list, tuple)) and sources and isinstance(sources[0], dict)
    ):
        source_list = [sources]
    else:
        source_list = [sources] if isinstance(sources, str) else list(sources)
    if not source_list:
        raise ValueError("必须传入至少一个JSON文件路径或链接")
    per_source_items: List[List[Dict[str, Any]]] = []
    first_file_first_ts: Optional[float] = None
    ref_base_candidates: List[float] = []
    total_raw_count = 0
    for idx, src in enumerate(source_list):
        items = _items_from_source(src)
        total_raw_count += len(items)
        per_source_items.append(items)
        logger.info("数据源 [%d] 读取到 %d 条原始记录", idx + 1, len(items))
        for item in items:
            ts_val = item.get("timestamp")
            if ts_val is not None:
                ts_sec = timestamp_to_seconds(ts_val)
                if idx == 0 and first_file_first_ts is None:
                    first_file_first_ts = ts_sec
                if item.get("time_in_seconds") is not None:
                    ref_base_candidates.append(ts_sec - float(item["time_in_seconds"]))
    # 计算基准开始时间戳
    explicit_start_ts: Optional[float] = None
    if start_time is not None:
        explicit_start_ts = parse_start_time(start_time, ref_ts=first_file_first_ts)
        logger.info("使用用户传入的 start_time 作为最高优先级起始时间: %s (unix=%.3f)", start_time, explicit_start_ts)
    elif ref_base_candidates:
        ref_base_candidates.sort()
        ref_base_ts = ref_base_candidates[len(ref_base_candidates) // 2]
        logger.info("检测到 time_in_seconds，推算直播起始基准时间戳 unix=%.3f", ref_base_ts)
    else:
        ref_base_ts = first_file_first_ts
        if ref_base_ts is not None:
            logger.info("未传入 start_time 且无 time_in_seconds，取首个文件第一条 timestamp=%.3f 作为起始时间", ref_base_ts)
    # 合并并按 timestamp 唯一去重(保留带 time_in_seconds 的记录优先)
    dedup_map: Dict[Any, Dict[str, Any]] = {}
    fallback_items: List[Dict[str, Any]] = []
    duplicate_count = 0
    for items in per_source_items:
        for item in items:
            raw_ts = item.get("timestamp")
            if raw_ts is None:
                fallback_items.append(item)
                continue
            key = int(raw_ts) if isinstance(raw_ts, (int, float)) and float(raw_ts).is_integer() else str(raw_ts)
            if key in dedup_map:
                duplicate_count += 1
                if dedup_map[key].get("time_in_seconds") is None and item.get("time_in_seconds") is not None:
                    dedup_map[key] = item
            else:
                dedup_map[key] = item
    merged_items = list(dedup_map.values()) + fallback_items
    logger.info("多文件合并完成: 原始 %d 条, 去重 %d 条, 剩余 %d 条", total_raw_count, duplicate_count, len(merged_items))
    default_ass_color = color_to_ass(default_color, "&Hffffff&")
    valid_msgs: List[ChatMessage] = []
    ignored_negative = 0
    ignored_empty = 0
    for item in merged_items:
        raw_ts = item.get("timestamp")
        ts_sec = timestamp_to_seconds(raw_ts) if raw_ts is not None else 0.0
        has_tis = item.get("time_in_seconds") is not None
        # 按优先级计算 appear_time
        if explicit_start_ts is not None:
            appear = (ts_sec - explicit_start_ts) if raw_ts is not None else float(item["time_in_seconds"])
        elif has_tis:
            appear = float(item["time_in_seconds"])
        elif ref_base_ts is not None and raw_ts is not None:
            appear = ts_sec - ref_base_ts
        else:
            continue
        if appear < 0:
            ignored_negative += 1
            continue
        author_obj = item.get("author") or {}
        author_name = str(author_obj.get("name") or author_obj.get("display_name") or "").strip()
        msg_text = item.get("message")
        msg_str = "" if msg_text is None else str(msg_text)
        money = item.get("money")
        is_sc = isinstance(money, dict) and bool(money)
        sc_label = ""
        sc_amount = 0.0
        color_ass = default_ass_color
        if is_sc and money:
            amount_val = money.get("amount")
            currency = str(money.get("currency") or money.get("currency_symbol") or "").strip()
            if amount_val is not None:
                sc_amount = float(amount_val)
                amt_str = f"{int(sc_amount)}" if sc_amount.is_integer() else f"{sc_amount:g}"
                sc_label = f"(SC {amt_str}{currency})"
            else:
                sc_label = f"(SC {money.get('text', '')})"
            bg_hex = item.get("body_background_colour") or item.get("header_background_colour") or _get_sc_fallback_color(sc_amount)
            color_ass = color_to_ass(bg_hex, default_ass_color)
        if not author_name and not msg_str and not is_sc:
            ignored_empty += 1
            continue
        valid_msgs.append(
            ChatMessage(
                timestamp=ts_sec,
                raw_timestamp=int(raw_ts) if isinstance(raw_ts, (int, float)) else 0,
                appear_time=appear,
                author=author_name,
                message=msg_str,
                is_sc=is_sc,
                sc_label=sc_label,
                sc_amount=sc_amount,
                color_ass=color_ass,
            )
        )
    valid_msgs.sort(key=lambda m: (m.appear_time, m.timestamp))
    logger.info("有效弹幕 %d 条 (忽略负时间 %d 条, 空消息 %d 条)", len(valid_msgs), ignored_negative, ignored_empty)
    stats = {
        "raw_total": total_raw_count,
        "duplicates": duplicate_count,
        "ignored_negative": ignored_negative,
        "ignored_empty": ignored_empty,
        "valid_total": len(valid_msgs),
        "normal_count": sum(1 for m in valid_msgs if not m.is_sc),
        "sc_count": sum(1 for m in valid_msgs if m.is_sc),
    }
    return valid_msgs, stats


def _format_display_text(msg: ChatMessage, for_ass: bool = False, hide_user: bool = False) -> str:
    """拼接弹幕显示文本：SC前缀 + 用户名 + 冒号 + 消息内容"""
    prefix = f"{msg.sc_label} " if msg.is_sc and msg.sc_label else ""
    user_part = f"{prefix}{msg.author[1:] if msg.author.startswith('@') else msg.author}"
    clean_msg = _escape_ass_text(msg.message) if for_ass else msg.message.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    if hide_user:
        user_part = prefix.strip()  # 如果隐藏用户名，只保留SC前缀
    if user_part and clean_msg:
        return f"{user_part}：{clean_msg}"
    return user_part or clean_msg


def _calc_corner_origin(pos: str, box_w: int, box_h: int, res_x: int, res_y: int, margin: int = 20, offset_y: int = 0) -> Tuple[int, int]:
    """根据四角名称及面板尺寸计算左上角原点坐标"""
    corner = normalize_corner(pos)
    x = margin if "left" in corner else max(margin, res_x - box_w - margin)
    if "top" in corner:
        y = margin + offset_y
    else:
        y = max(margin, res_y - box_h - margin - offset_y)
    return x, y


def _build_dynamic_timeline_states(
    rendered_intervals: Sequence[Tuple[float, float, bool]],
    end_time: float,
) -> Tuple[List[Tuple[int, int, int, int]], int]:
    """通过扫描线计算各时间点(centisecond)的 (t_cs, 已输出数, 已输出SC数, 当前同屏数) 及最高同屏数"""
    end_cs = max(100, round(end_time * 100))
    deltas: Dict[int, Tuple[int, int, int]] = {}
    for s_t, e_t, is_sc in rendered_intervals:
        s_cs = max(0, round(s_t * 100))
        e_cs = max(s_cs + 1, round(e_t * 100))
        d_emit, d_sc, d_cur = deltas.get(s_cs, (0, 0, 0))
        deltas[s_cs] = (d_emit + 1, d_sc + (1 if is_sc else 0), d_cur + 1)
        d_emit_e, d_sc_e, d_cur_e = deltas.get(e_cs, (0, 0, 0))
        deltas[e_cs] = (d_emit_e, d_sc_e, d_cur_e - 1)
    deltas.setdefault(0, (0, 0, 0))
    sorted_t = sorted(deltas.keys())
    states: List[Tuple[int, int, int, int]] = []
    emitted = 0
    emitted_sc = 0
    current = 0
    max_concurrent = 1
    for t_cs in sorted_t:
        d_emit, d_sc, d_cur = deltas[t_cs]
        emitted += d_emit
        emitted_sc += d_sc
        current = max(0, current + d_cur)
        if current > max_concurrent:
            max_concurrent = current
        states.append((t_cs, emitted, emitted_sc, current))
    if states[-1][0] < end_cs:
        states.append((end_cs, emitted, emitted_sc, 0))
    # 若状态变化过于密集(>6000条)，按0.5秒采样以控制ASS文件体积并保持最高同屏数精确
    if len(states) > 6000:
        sampled: List[Tuple[int, int, int, int]] = [states[0]]
        last_t = states[0][0]
        for st in states[1:-1]:
            if st[0] - last_t >= 50:
                sampled.append(st)
                last_t = st[0]
        sampled.append(states[-1])
        states = sampled
    return states, max_concurrent


def build_stat_table_events(
    stats: Dict[str, Any],
    rendered_intervals: Sequence[Tuple[float, float, bool]],
    end_time: float,
    cfg: DanmakuConfig,
    offset_y: int = 0,
) -> Tuple[List[str], int]:
    """生成ASS统计表格事件：弹幕数量、SC弹幕、弹幕进度、视频进度、当前数量、拥挤程度"""
    font_sz = max(14, round(cfg.play_res_y * 0.022))
    row_h = round(font_sz * 1.45)
    col1_w = round(font_sz * 5.8)
    col2_w = round(font_sz * 7.2)
    box_w = col1_w + col2_w
    row_labels = ["统计项目", "弹幕数量", "SC 弹幕", "弹幕进度", "视频进度", "当前数量", "拥挤程度"]
    box_h = row_h * len(row_labels)
    x0, y0 = _calc_corner_origin(cfg.stat_table_pos, box_w, box_h, cfg.play_res_x, cfg.play_res_y, margin=18, offset_y=offset_y)
    total_dur = max(1.0, end_time)
    t_start = format_ass_time(0.0)
    t_end = format_ass_time(total_dur)
    events: List[str] = []
    # 绘制表格半透明底框与1px分割线
    bg_draw = f"m 0 0 l {box_w} 0 l {box_w} {box_h} l 0 {box_h}"
    events.append(f"Dialogue: 9,{t_start},{t_end},Stat,,0,0,0,,{{\\an7\\pos({x0},{y0})\\bord1\\shad0\\1c&H222222&\\1a&H45&\\3c&HCCCCCC&\\p1}}{bg_draw}{{\\p0}}")
    grid_parts = [f"m {col1_w} 0 l {col1_w + 1} 0 l {col1_w + 1} {box_h} l {col1_w} {box_h}"]
    for i in range(1, len(row_labels)):
        ry = i * row_h
        grid_parts.append(f"m 0 {ry} l {box_w} {ry} l {box_w} {ry + 1} l 0 {ry + 1}")
    events.append(f"Dialogue: 10,{t_start},{t_end},Stat,,0,0,0,,{{\\an7\\pos({x0},{y0})\\bord0\\shad0\\1c&H888888&\\p1}}{' '.join(grid_parts)}{{\\p0}}")
    pad_x = max(6, round(font_sz * 0.35))
    pad_y = max(2, round((row_h - font_sz) / 2))
    # 左侧固定项目名与表头
    for i, label in enumerate(row_labels):
        ry = y0 + i * row_h + pad_y
        bold_tag = "\\b1\\c&H00E5FF&" if i == 0 else "\\b0\\c&HFFFFFF&"
        events.append(f"Dialogue: 11,{t_start},{t_end},Stat,,0,0,0,,{{\\an7\\pos({x0 + pad_x},{ry})\\fs{font_sz}{bold_tag}\\bord1\\shad0}}{label}")
    events.append(f"Dialogue: 11,{t_start},{t_end},Stat,,0,0,0,,{{\\an7\\pos({x0 + col1_w + pad_x},{y0 + pad_y})\\fs{font_sz}\\b1\\c&H00E5FF&\\bord1\\shad0}}数值")
    # 动态生成各指标分时段数值
    states, max_concurrent = _build_dynamic_timeline_states(rendered_intervals, total_dur)
    total_danmaku = int(stats.get("valid_total", 0))
    total_sc = int(stats.get("sc_count", 0))
    val_x = x0 + col1_w + pad_x
    y_dm_cnt = y0 + 1 * row_h + pad_y
    y_sc_cnt = y0 + 2 * row_h + pad_y
    y_dm_pct = y0 + 3 * row_h + pad_y
    y_vid_pct = y0 + 4 * row_h + pad_y
    y_cur_cnt = y0 + 5 * row_h + pad_y
    y_crowd = y0 + 6 * row_h + pad_y
    # 1. 弹幕数量 / SC弹幕 / 弹幕进度 (随已输出数变化更新)
    emit_s, emit_v, emit_sc_v = states[0][0], states[0][1], states[0][2]
    for idx in range(1, len(states)):
        t_cs, n_em, n_sc, _ = states[idx]
        if (n_em != emit_v or n_sc != emit_sc_v) or idx == len(states) - 1:
            if t_cs > emit_s:
                s_str, e_str = format_ass_time(emit_s / 100.0), format_ass_time(t_cs / 100.0)
                dm_pct = (emit_v / total_danmaku * 100.0) if total_danmaku > 0 else 0.0
                events.append(f"Dialogue: 11,{s_str},{e_str},Stat,,0,0,0,,{{\\an7\\pos({val_x},{y_dm_cnt})\\fs{font_sz}\\c&HFFFFFF&\\bord1\\shad0}}{emit_v} / {total_danmaku}")
                events.append(f"Dialogue: 11,{s_str},{e_str},Stat,,0,0,0,,{{\\an7\\pos({val_x},{y_sc_cnt})\\fs{font_sz}\\c&HFFFFFF&\\bord1\\shad0}}{emit_sc_v} / {total_sc}")
                events.append(f"Dialogue: 11,{s_str},{e_str},Stat,,0,0,0,,{{\\an7\\pos({val_x},{y_dm_pct})\\fs{font_sz}\\c&HFFFFFF&\\bord1\\shad0}}{dm_pct:.1f}%")
            emit_s, emit_v, emit_sc_v = t_cs, n_em, n_sc
    # 2. 视频进度 (按 0.1% 步长更新，最多1000条)
    last_vid_s = format_ass_time(0.0)
    for k in range(1000):
        next_t = total_dur * ((k + 1) / 1000.0)
        next_s = format_ass_time(next_t)
        if next_s != last_vid_s:
            pct_val = k / 10.0
            events.append(f"Dialogue: 11,{last_vid_s},{next_s},Stat,,0,0,0,,{{\\an7\\pos({val_x},{y_vid_pct})\\fs{font_sz}\\c&HFFFFFF&\\bord1\\shad0}}{pct_val:.1f}%")
            last_vid_s = next_s
    # 3. 当前数量 / 拥挤程度 (随同屏数量变化更新)
    cur_s, cur_v = states[0][0], states[0][3]
    for idx in range(1, len(states)):
        t_cs, _, _, n_cur = states[idx]
        if n_cur != cur_v or idx == len(states) - 1:
            if t_cs > cur_s:
                s_str, e_str = format_ass_time(cur_s / 100.0), format_ass_time(t_cs / 100.0)
                crowd_pct = (cur_v / max_concurrent) * 100.0
                events.append(f"Dialogue: 11,{s_str},{e_str},Stat,,0,0,0,,{{\\an7\\pos({val_x},{y_cur_cnt})\\fs{font_sz}\\c&HFFFFFF&\\bord1\\shad0}}{cur_v} / {max_concurrent}")
                events.append(f"Dialogue: 11,{s_str},{e_str},Stat,,0,0,0,,{{\\an7\\pos({val_x},{y_crowd})\\fs{font_sz}\\c&HFFFFFF&\\bord1\\shad0}}{crowd_pct:.1f}%")
            cur_s, cur_v = t_cs, n_cur
    return events, box_h


def _build_dynamic_timeline_states0(
    rendered_intervals: Sequence[Tuple[float, float]],
    end_time: float,
) -> Tuple[List[Tuple[int, int, int]], int]:
    """通过扫描线计算各时间点(centisecond)的 (t_cs, 已输出数, 当前同屏数) 及最高同屏数"""
    end_cs = max(100, round(end_time * 100))
    deltas: Dict[int, Tuple[int, int]] = {}
    for s_t, e_t in rendered_intervals:
        s_cs = max(0, round(s_t * 100))
        e_cs = max(s_cs + 1, round(e_t * 100))
        d_emit, d_cur = deltas.get(s_cs, (0, 0))
        deltas[s_cs] = (d_emit + 1, d_cur + 1)
        d_emit_e, d_cur_e = deltas.get(e_cs, (0, 0))
        deltas[e_cs] = (d_emit_e, d_cur_e - 1)
    deltas.setdefault(0, (0, 0))
    sorted_t = sorted(deltas.keys())
    states: List[Tuple[int, int, int]] = []
    emitted = 0
    current = 0
    max_concurrent = 1
    for t_cs in sorted_t:
        d_emit, d_cur = deltas[t_cs]
        emitted += d_emit
        current = max(0, current + d_cur)
        if current > max_concurrent:
            max_concurrent = current
        states.append((t_cs, emitted, current))
    if states[-1][0] < end_cs:
        states.append((end_cs, emitted, 0))
    # 若状态变化过于密集(>6000条)，按0.5秒采样以控制ASS文件体积并保持最高同屏数精确
    if len(states) > 6000:
        sampled: List[Tuple[int, int, int]] = [states[0]]
        last_t = states[0][0]
        for st in states[1:-1]:
            if st[0] - last_t >= 50:
                sampled.append(st)
                last_t = st[0]
        sampled.append(states[-1])
        states = sampled
    return states, max_concurrent


def build_stat_table_events0(
    stats: Dict[str, Any],
    rendered_intervals: Sequence[Tuple[float, float, bool]],
    end_time: float,
    cfg: DanmakuConfig,
    offset_y: int = 0,
) -> Tuple[List[str], int]:
    """生成ASS统计表格事件：弹幕总数、SC弹幕、已输出、待输出、当前数量、拥挤程度"""
    font_sz = max(14, round(cfg.play_res_y * 0.022))
    row_h = round(font_sz * 1.45)
    col1_w = round(font_sz * 6.5)
    col2_w = round(font_sz * 5.0)
    box_w = col1_w + col2_w
    row_labels = ["统计项目", "弹幕总数", "SC 弹幕", "已输出", "待输出", "当前数量", "拥挤程度"]
    box_h = row_h * len(row_labels)
    x0, y0 = _calc_corner_origin(cfg.stat_table_pos, box_w, box_h, cfg.play_res_x, cfg.play_res_y, margin=18, offset_y=offset_y)
    t_start = format_ass_time(0.0)
    t_end = format_ass_time(max(1.0, end_time))
    events: List[str] = []
    # 绘制表格半透明底框与网格线
    bg_draw = f"m 0 0 l {box_w} 0 l {box_w} {box_h} l 0 {box_h}"
    events.append(f"Dialogue: 9,{t_start},{t_end},Stat,,0,0,0,,{{\\an7\\pos({x0},{y0})\\bord1\\shad0\\1c&H222222&\\1a&H45&\\3c&HCCCCCC&\\p1}}{bg_draw}{{\\p0}}")

    # grid_parts = [f"m {col1_w} 0 l {col1_w} {box_h}"]
    # for i in range(1, len(row_labels)):
    #     ry = i * row_h
    #     grid_parts.append(f"m 0 {ry} l {box_w} {ry}")

    grid_parts = [f"m {col1_w} 0 l {col1_w + 1} 0 l {col1_w + 1} {box_h} l {col1_w} {box_h}"]
    for i in range(1, len(row_labels)):
        ry = i * row_h
        grid_parts.append(f"m 0 {ry} l {box_w} {ry} l {box_w} {ry + 1} l 0 {ry + 1}")

    events.append(f"Dialogue: 10,{t_start},{t_end},Stat,,0,0,0,,{{\\an7\\pos({x0},{y0})\\bord0\\shad0\\1c&H888888&\\p1}}{' '.join(grid_parts)}{{\\p0}}")
    pad_x = max(6, round(font_sz * 0.35))
    pad_y = max(2, round((row_h - font_sz) / 2))
    # 左侧固定项目名与静态总数行
    static_rows = {0: "数值", 1: str(stats.get("valid_total", 0)), 2: str(stats.get("sc_count", 0))}
    for i, label in enumerate(row_labels):
        ry = y0 + i * row_h + pad_y
        bold_tag = "\\b1\\c&H00E5FF&" if i == 0 else "\\b0\\c&HFFFFFF&"
        events.append(f"Dialogue: 11,{t_start},{t_end},Stat,,0,0,0,,{{\\an7\\pos({x0 + pad_x},{ry})\\fs{font_sz}{bold_tag}\\bord1\\shad0}}{label}")
        if i in static_rows:
            events.append(f"Dialogue: 11,{t_start},{t_end},Stat,,0,0,0,,{{\\an7\\pos({x0 + col1_w + pad_x},{ry})\\fs{font_sz}{bold_tag}\\bord1\\shad0}}{static_rows[i]}")
    # 动态生成 已输出/待输出 与 当前数量/拥挤程度 的分时段事件
    states, max_concurrent = _build_dynamic_timeline_states(rendered_intervals, end_time)
    rendered_total = len(rendered_intervals)
    val_x = x0 + col1_w + pad_x
    y_emitted = y0 + 3 * row_h + pad_y
    y_pending = y0 + 4 * row_h + pad_y
    y_current = y0 + 5 * row_h + pad_y
    y_crowd = y0 + 6 * row_h + pad_y
    # 合并相同已输出值的连续区间
    emit_s, emit_val = states[0][0], states[0][1]
    for idx in range(1, len(states)):
        t_cs, em_v, _, _ = states[idx]
        if em_v != emit_val or idx == len(states) - 1:
            if t_cs > emit_s:
                s_str, e_str = format_ass_time(emit_s / 100.0), format_ass_time(t_cs / 100.0)
                pending_val = max(0, rendered_total - emit_val)
                events.append(f"Dialogue: 11,{s_str},{e_str},Stat,,0,0,0,,{{\\an7\\pos({val_x},{y_emitted})\\fs{font_sz}\\c&HFFFFFF&\\bord1\\shad0}}{emit_val}")
                events.append(f"Dialogue: 11,{s_str},{e_str},Stat,,0,0,0,,{{\\an7\\pos({val_x},{y_pending})\\fs{font_sz}\\c&HFFFFFF&\\bord1\\shad0}}{pending_val}")
            emit_s, emit_val = t_cs, em_v
    # 合并相同当前同屏数量的连续区间
    cur_s, cur_val = states[0][0], states[0][2]
    for idx in range(1, len(states)):
        t_cs, _, c_v, _ = states[idx]
        if c_v != cur_val or idx == len(states) - 1:
            if t_cs > cur_s:
                s_str, e_str = format_ass_time(cur_s / 100.0), format_ass_time(t_cs / 100.0)
                crowd_pct = (cur_val / max_concurrent) * 100.0
                events.append(f"Dialogue: 11,{s_str},{e_str},Stat,,0,0,0,,{{\\an7\\pos({val_x},{y_current})\\fs{font_sz}\\c&HFFFFFF&\\bord1\\shad0}}{cur_val}")
                events.append(f"Dialogue: 11,{s_str},{e_str},Stat,,0,0,0,,{{\\an7\\pos({val_x},{y_crowd})\\fs{font_sz}\\c&HFFFFFF&\\bord1\\shad0}}{crowd_pct:.1f}%")
            cur_s, cur_val = t_cs, c_v
    return events, box_h


def build_stat_histogram_events(
    messages: Sequence[ChatMessage],
    end_time: float,
    cfg: DanmakuConfig,
    offset_y: int = 0,
) -> Tuple[List[str], int]:
    """生成ASS直方图事件：每分钟一根柱子，完整高度竖线每分钟扫过已播放部分且扫过背景偏红"""
    box_w = max(260, round(cfg.play_res_x * 0.28))
    box_h = max(110, round(cfg.play_res_y * 0.17))
    font_sz = max(12, round(cfg.play_res_y * 0.017))
    x0, y0 = _calc_corner_origin(cfg.stat_histogram_pos, box_w, box_h, cfg.play_res_x, cfg.play_res_y, margin=18, offset_y=offset_y)
    max_msg_t = max((m.appear_time for m in messages), default=0.0)
    total_dur = max(60.0, end_time, max_msg_t)
    t_start = format_ass_time(0.0)
    t_end = format_ass_time(total_dur)
    # 每分钟作为一个统计柱子
    num_minutes = max(1, math.ceil(total_dur / 60.0))
    counts = [0] * num_minutes
    sc_counts = [0] * num_minutes
    for m in messages:
        b = min(num_minutes - 1, max(0, int(m.appear_time // 60.0)))
        counts[b] += 1
        if m.is_sc:
            sc_counts[b] += 1
    max_cnt = max(1, max(counts) if counts else 1)
    pad_l, pad_r, pad_t, pad_b = 34, 12, font_sz + 12, font_sz + 10
    plot_w = max(40, box_w - pad_l - pad_r)
    plot_h = max(30, box_h - pad_t - pad_b)
    axis_x, axis_y = x0 + pad_l, y0 + pad_t
    events: List[str] = []
    # Layer 9: 半透明暗色底板
    bg_draw = f"m 0 0 l {box_w} 0 l {box_w} {box_h} l 0 {box_h}"
    events.append(f"Dialogue: 9,{t_start},{t_end},Stat,,0,0,0,,{{\\an7\\pos({x0},{y0})\\bord1\\shad0\\1c&H222222&\\1a&H45&\\3c&HCCCCCC&\\p1}}{bg_draw}{{\\p0}}")
    # Layer 10 & 12: 每分钟更新一次扫过进度，已扫过区域背景偏红 + 完整高度红色竖线
    bar_step = plot_w / num_minutes
    for k in range(num_minutes):
        seg_start_s = k * 60.0
        if seg_start_s >= total_dur:
            break
        seg_end_s = total_dur if k == num_minutes - 1 else min(total_dur, (k + 1) * 60.0)
        seg_s_str = format_ass_time(seg_start_s)
        seg_e_str = format_ass_time(seg_end_s)
        sweep_w = min(plot_w, max(1, round((k + 1) * bar_step)))
        red_bg = f"m 0 0 l {sweep_w} 0 l {sweep_w} {plot_h} l 0 {plot_h}"
        events.append(f"Dialogue: 10,{seg_s_str},{seg_e_str},Stat,,0,0,0,,{{\\an7\\pos({axis_x},{axis_y})\\bord0\\shad0\\1c&HC0CBFF&\\1a&H95&\\p1}}{red_bg}{{\\p0}}")
        # line_x = axis_x + sweep_w - 1
        # sweep_line = f"m 0 0 l 2 0 l 2 {plot_h} l 0 {plot_h}"
        # events.append(f"Dialogue: 12,{seg_s_str},{seg_e_str},Stat,,0,0,0,,{{\\an7\\pos({line_x},{axis_y})\\bord0\\shad0\\1c&HB6C1FF&\\p1}}{sweep_line}{{\\p0}}")
    # Layer 11: 每分钟柱状图与坐标轴(位于偏红背景之上、竖线之下)
    normal_bars: List[str] = []
    peak_bars: List[str] = []
    for i, cnt in enumerate(counts):
        if cnt <= 0:
            continue
        bh = max(1, round(cnt / max_cnt * plot_h))
        bx1 = round(i * bar_step)
        bx2 = min(plot_w, max(bx1 + 1, round((i + 0.8) * bar_step)))
        by = plot_h - bh
        rect = f"m {bx1} {by} l {bx2} {by} l {bx2} {plot_h} l {bx1} {plot_h}"
        if sc_counts[i] > 0:
            peak_bars.append(rect)
        else:
            normal_bars.append(rect)
    if normal_bars:
        events.append(f"Dialogue: 11,{t_start},{t_end},Stat,,0,0,0,,{{\\an7\\pos({axis_x},{axis_y})\\bord0\\shad0\\1c&HFFCC33&\\p1}}{' '.join(normal_bars)}{{\\p0}}")
    if peak_bars:
        events.append(f"Dialogue: 11,{t_start},{t_end},Stat,,0,0,0,,{{\\an7\\pos({axis_x},{axis_y})\\bord0\\shad0\\1c&H0000FF&\\p1}}{' '.join(peak_bars)}{{\\p0}}")

    # axis_draw = f"m 0 0 l 0 {plot_h} l {plot_w} {plot_h}"
    # events.append(f"Dialogue: 11,{t_start},{t_end},Stat,,0,0,0,,{{\\an7\\pos({axis_x},{axis_y})\\bord1\\shad0\\1c&HAAAAAA&\\3c&HAAAAAA&\\p1}}{axis_draw}{{\\p0}}")

    axis_draw = f"m 0 0 l 1 0 l 1 {plot_h} l 0 {plot_h} m 0 {plot_h - 1} l {plot_w} {plot_h - 1} l {plot_w} {plot_h} l 0 {plot_h}"
    events.append(f"Dialogue: 11,{t_start},{t_end},Stat,,0,0,0,,{{\\an7\\pos({axis_x},{axis_y})\\bord0\\shad0\\1c&HAAAAAA&\\p1}}{axis_draw}{{\\p0}}")

    # Layer 12: 标题与坐标刻度文字
    events.append(f"Dialogue: 12,{t_start},{t_end},Stat,,0,0,0,,{{\\an7\\pos({x0 + 8},{y0 + 4})\\fs{font_sz}\\b1\\c&H00E5FF&\\bord1\\shad0}}弹幕直方图")
    events.append(f"Dialogue: 12,{t_start},{t_end},Stat,,0,0,0,,{{\\an7\\pos({x0 + 4},{y0 + pad_t - 4})\\fs{max(10, font_sz - 2)}\\c&HCCCCCC&\\bord0\\shad0}}{max_cnt}")
    events.append(f"Dialogue: 12,{t_start},{t_end},Stat,,0,0,0,,{{\\an7\\pos({x0 + 4},{y0 + pad_t + plot_h - font_sz})\\fs{max(10, font_sz - 2)}\\c&HCCCCCC&\\bord0\\shad0}}0")
    events.append(f"Dialogue: 12,{t_start},{t_end},Stat,,0,0,0,,{{\\an7\\pos({x0 + pad_l},{y0 + pad_t + plot_h + 2})\\fs{max(10, font_sz - 2)}\\c&HCCCCCC&\\bord0\\shad0}}0:00")
    events.append(f"Dialogue: 12,{t_start},{t_end},Stat,,0,0,0,,{{\\an9\\pos({x0 + box_w - pad_r},{y0 + pad_t + plot_h + 2})\\fs{max(10, font_sz - 2)}\\c&HCCCCCC&\\bord0\\shad0}}{format_ass_time(total_dur).split('.')[0]}")
    return events, box_h


def convert_json_to_ass(
    sources: Union[str, Sequence[str]],
    output_ass: Optional[str] = None,
    start_time: Optional[Union[str, int, float]] = None,
    config: Optional[DanmakuConfig] = None,
    **kwargs: Any,
) -> str:
    """将YouTube/Twitch chat_downloader JSON文件(或URL)转换为ASS飘屏弹幕文件"""
    cfg = config if config is not None else DanmakuConfig()
    for k, v in kwargs.items():
        if hasattr(cfg, k):
            setattr(cfg, k, v)
        else:
            logger.warning("忽略未知配置参数: %s", k)
    if cfg.top_margin_pct + cfg.bottom_margin_pct >= 100.0:
        raise ValueError("top_margin_pct 与 bottom_margin_pct 之和必须小于 100")
    messages, stats = load_and_merge_chats(sources, start_time=start_time, default_color=cfg.default_color)
    # 换算透明度(ASS中00为完全不透明，FF为完全透明)
    op_val = cfg.opacity / 255.0 if cfg.opacity > 1.0 else cfg.opacity
    op_val = min(1.0, max(0.0, op_val))
    ass_alpha = f"{round((1.0 - op_val) * 255):02X}"
    # 计算可用弹幕轨道区域(从上到下依次排列)
    y_start = round(cfg.play_res_y * (cfg.top_margin_pct / 100.0))
    y_end = round(cfg.play_res_y * (1.0 - cfg.bottom_margin_pct / 100.0))
    track_step = max(1, cfg.font_size + cfg.line_spacing)
    usable_h = max(cfg.font_size, y_end - y_start)
    num_tracks = max(1, usable_h // track_step)
    # 轨道状态记录: (开始时间, 文本像素长度, 速度px/s)
    track_state: List[Optional[Tuple[float, float, float]]] = [None] * num_tracks
    dialogue_lines: List[str] = []
    rendered_intervals: List[Tuple[float, float, bool]] = []
    dropped_overlap = 0
    max_end_time = 1.0
    for msg in messages:
        text_display = _format_display_text(msg, for_ass=True, hide_user=cfg.hide_user)
        text_w = estimate_text_width(text_display, cfg.font_size)
        total_dist = cfg.play_res_x + text_w
        if cfg.scroll_speed is not None and cfg.scroll_speed > 0:
            velocity = float(cfg.scroll_speed)
            dur = total_dist / velocity
        else:
            dur = max(0.5, float(cfg.scroll_time))
            velocity = total_dist / dur
        t_b = msg.appear_time
        chosen_track = -1
        best_fallback_track = 0
        best_clearance = float("-inf")
        # 按从上到下顺序寻找第一个不会重叠遮挡的轨道
        for idx in range(num_tracks):
            prev = track_state[idx]
            if prev is None:
                chosen_track = idx
                break
            t_a, l_a, v_a = prev
            dt = t_b - t_a
            # 条件1：t_b 时刻，前一条弹幕尾部必须已完全进入屏幕且留出水平间距
            head_gap = dt * v_a - (l_a + cfg.danmaku_spacing)
            if head_gap < 0:
                if head_gap > best_clearance:
                    best_clearance = head_gap
                    best_fallback_track = idx
                continue
            # 条件2：前一条弹幕完全离开左边界时，后一条弹幕头部不能追上它
            t_a_end = t_a + (cfg.play_res_x + l_a) / v_a
            tail_gap = (cfg.play_res_x - velocity * (t_a_end - t_b)) - cfg.danmaku_spacing
            if velocity > v_a and tail_gap < 0:
                if tail_gap > best_clearance:
                    best_clearance = tail_gap
                    best_fallback_track = idx
                continue
            chosen_track = idx
            break
        if chosen_track == -1:
            if cfg.drop_when_full:
                logger.warning(f"拥挤弹幕 {format_ass_time(t_b)} {msg.author}: {msg.message}")
                dropped_overlap += 1
                continue
            chosen_track = best_fallback_track
        track_state[chosen_track] = (t_b, text_w, velocity)
        pos_y = y_start + chosen_track * track_step
        x1 = cfg.play_res_x
        x2 = -round(text_w)
        end_t = t_b + dur
        if end_t > max_end_time:
            max_end_time = end_t
        rendered_intervals.append((t_b, end_t, msg.is_sc))
        dialogue_lines.append(f"Dialogue: {cfg.layer},{format_ass_time(t_b)},{format_ass_time(end_t)},Scroll,,0,0,0,," f"{{\\move({x1}, {pos_y}, {x2}, {pos_y})\\c{msg.color_ass}}}{text_display}")
    stats["dropped_overlap"] = dropped_overlap
    stats["rendered_count"] = len(dialogue_lines)
    if dropped_overlap > 0:
        logger.warning("开启防重叠丢弃，已跳过 %d 条拥挤弹幕", dropped_overlap)
    # 构建统计表与直方图事件(若处于同一角落则自动垂直错开)

    stat_events: List[str] = []
    hist_h = 0
    same_corner = cfg.enable_stat_table and cfg.enable_stat_histogram and (normalize_corner(cfg.stat_table_pos) == normalize_corner(cfg.stat_histogram_pos))
    if cfg.enable_stat_histogram:
        hist_ev, hist_h = build_stat_histogram_events(messages, max_end_time, cfg, offset_y=0)
        stat_events.extend(hist_ev)
    if cfg.enable_stat_table:
        table_offset = (hist_h + 12) if same_corner else 0
        tbl_ev, _ = build_stat_table_events(stats, rendered_intervals, max_end_time, cfg, offset_y=table_offset)
        stat_events.extend(tbl_ev)

    # 组装 ASS 文件头、样式和事件
    bold_flag = -1 if cfg.bold else 0
    stat_font_sz = max(14, round(cfg.play_res_y * 0.022))
    header_lines = [
        "[Script Info]",
        "Title: YouTube Chat Danmaku",
        "ScriptType: v4.00+",
        "Collisions: Normal",
        f"PlayResX: {cfg.play_res_x}",
        f"PlayResY: {cfg.play_res_y}",
        "Timer: 100.0000",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Scroll,{cfg.font_name},{cfg.font_size},&H{ass_alpha}FFFFFF,&H00FFFFFF,&H{ass_alpha}000000,&H00000000,{bold_flag},0,0,0,100,100,0,0,1,{cfg.outline},{cfg.shadow},7,0,0,0,1",
        f"Style: Stat,{cfg.font_name},{stat_font_sz},&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,1,0,7,0,0,0,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    ass_content = "\n".join(header_lines + stat_events + dialogue_lines) + "\n"
    if output_ass:
        out_dir = os.path.dirname(os.path.abspath(output_ass))
        if out_dir and not os.path.exists(out_dir):
            os.makedirs(out_dir, exist_ok=True)
        with open(output_ass, "w", encoding="utf-8-sig") as f:
            f.write(ass_content)
        logger.info("ASS弹幕文件生成成功: %s (共输出 %d 条飘屏弹幕)", output_ass, len(dialogue_lines))
    return ass_content


def convert_json_to_srt(
    sources: Union[str, Sequence[str]],
    output_srt: Optional[str] = None,
    start_time: Optional[Union[str, int, float]] = None,
    refresh_interval: float = 15.0,
    mode: str = "duration",
    hide_user: bool = False,
    group_threshold: float = 0.01,
) -> str:
    """
    将JSON弹幕转换为SRT字幕格式。
    :param refresh_interval: 刷新/持续时间间隔(秒)，默认15秒
    :param mode: 'duration' 表示相同时间弹幕聚合后显示 refresh_interval 秒(与示例格式一致)；
                 'interval' 表示每 refresh_interval 秒固定时间窗口刷新一次
    :param group_threshold: duration模式下同一条字幕聚合的时间误差阈值(秒)
    """
    if refresh_interval <= 0:
        raise ValueError("refresh_interval 必须大于 0")
    messages, _ = load_and_merge_chats(sources, start_time=start_time)
    blocks: List[Tuple[float, float, List[str]]] = []
    if mode == "interval":
        buckets: Dict[int, List[str]] = {}
        for msg in messages:
            bucket_idx = int(msg.appear_time // refresh_interval)
            buckets.setdefault(bucket_idx, []).append(_format_display_text(msg, for_ass=False, hide_user=hide_user))
        for b_idx in sorted(buckets.keys()):
            s_t = b_idx * refresh_interval
            e_t = s_t + refresh_interval
            blocks.append((s_t, e_t, buckets[b_idx]))
    elif mode == "duration":
        current_t: Optional[float] = None
        current_lines: List[str] = []
        for msg in messages:
            line = _format_display_text(msg, for_ass=False, hide_user=hide_user)
            if current_t is None:
                current_t = msg.appear_time
                current_lines = [line]
            elif abs(msg.appear_time - current_t) <= group_threshold:
                current_lines.append(line)
            else:
                blocks.append((current_t, current_t + refresh_interval, current_lines))
                current_t = msg.appear_time
                current_lines = [line]
        if current_t is not None and current_lines:
            blocks.append((current_t, current_t + refresh_interval, current_lines))
    else:
        raise ValueError(f"不支持的SRT模式: {mode}，可选 'duration' 或 'interval'")
    srt_parts: List[str] = []
    for idx, (s_t, e_t, lines) in enumerate(blocks, 1):
        srt_parts.append(f"{idx}\n{format_srt_time(s_t)} --> {format_srt_time(e_t)}\n" + "\n".join(lines))
    srt_content = "\n\n".join(srt_parts) + ("\n" if srt_parts else "")
    if output_srt:
        out_dir = os.path.dirname(os.path.abspath(output_srt))
        if out_dir and not os.path.exists(out_dir):
            os.makedirs(out_dir, exist_ok=True)
        with open(output_srt, "w", encoding="utf-8") as f:
            f.write(srt_content)
        logger.info("SRT弹幕文件生成成功: %s (共输出 %d 组字幕)", output_srt, len(blocks))
    return srt_content


def build_from_chat_list(
    chat_list: List[Dict[str, Any]],
    start_timestamp: Union[int, float],
    scheme: str = "new_ass",
    options: Optional[Dict[str, Any]] = None,
) -> List[str]:
    """把本项目的弹幕行（SQLite dict 列表）转成 ASS / SRT 文件三元组。

    返回 [日志文本, 文件名, 文件内容]，与旧方案 build_ass 的返回结构一致，
    接口层 downloadBullet / downloadBulletFile 无需区分方案。

    scheme: new_ass（新方案ASS） / new_srt（新方案SRT）
    """
    options = options or {}
    if not chat_list:
        return ["", "", ""]

    # 1) 项目字段 -> chat_downloader 风格 JSON，供参考代码直接使用
    items: List[Dict[str, Any]] = []
    for chat in chat_list:
        item: Dict[str, Any] = {
            "timestamp": chat.get("timestamp"),
            "author": {"name": chat.get("author_name") or ""},
            "message": chat.get("message") or "",
        }
        if chat.get("time_in_seconds") is not None:
            item["time_in_seconds"] = chat["time_in_seconds"]

        # SC 颜色：sc_info 形如 "HK$100.00 #e65100ff"
        sc_info = str(chat.get("sc_info") or "")
        if "#" in sc_info:
            hex_color = sc_info.split("#", 1)[1][:6]
            if re.fullmatch(r"[0-9a-fA-F]{6}", hex_color):
                item["body_background_colour"] = "#" + hex_color

        # SC 金额：sc_amount 形如 "HKD 100.0"
        sc_amount = str(chat.get("sc_amount") or "")
        money_match = re.match(r"^\s*([A-Za-z$€£¥]+)\s*([\d.]+)", sc_amount)
        if money_match:
            try:
                item["money"] = {
                    "amount": float(money_match.group(2)),
                    "currency": money_match.group(1),
                }
            except ValueError:
                pass
        items.append(item)

    # 2) 文件名沿用旧方案命名规则，扩展名随方案变化
    try:
        from .date_util import get_datetime
        base_name = get_datetime(start_timestamp)
    except Exception:
        base_name = str(start_timestamp)
    ext = "srt" if scheme == "new_srt" else "ass"
    filename = f"{base_name}.{ext}"
    offset = int(options.get("offset") or 0)
    if offset:
        filename = f"{base_name}_{offset}.{ext}"

    # 3) 生成内容。16 位微秒时间戳由 parse_start_time 自动换算为秒
    if scheme == "new_srt":
        content = convert_json_to_srt(
            items,
            start_time=start_timestamp,
            refresh_interval=float(options.get("srtInterval") or 15),
            mode=options.get("srtMode") or "duration",
            hide_user=bool(options.get("hideUser", False)),
        )
        log = f"新方案SRT字幕生成成功，共 {len(items)} 条弹幕"
    else:
        res = str(options.get("playRes") or "1280x720").lower().split("x")
        try:
            res_x, res_y = int(res[0]), int(res[1])
        except (ValueError, IndexError):
            res_x, res_y = 1280, 720

        cfg = DanmakuConfig(
            play_res_x=res_x,
            play_res_y=res_y,
            font_name=str(options.get("fontName") or "Microsoft YaHei"),
            font_size=int(options.get("fontSize") or 32),
            scroll_time=float(options.get("scrollTime") or 15),
            scroll_speed=float(options["scrollSpeed"]) if options.get("scrollSpeed") else None,
            line_spacing=int(options.get("lineSpacing") if options.get("lineSpacing") is not None else 4),
            danmaku_spacing=int(options.get("danmakuSpacing") if options.get("danmakuSpacing") is not None else 24),
            top_margin_pct=float(options.get("topMarginPct") or 0),
            bottom_margin_pct=float(options.get("bottomMarginPct") or 0),
            opacity=float(options.get("opacity") or 0.85),
            outline=float(options.get("outline") if options.get("outline") is not None else 1.5),
            shadow=float(options.get("shadow") if options.get("shadow") is not None else 0.5),
            bold=bool(options.get("bold", False)),
            hide_user=bool(options.get("hideUser", False)),
            default_color=str(options.get("defaultColor") or "#FFFFFF"),
            drop_when_full=not bool(options.get("allowOverlap", False)),
            enable_stat_table=bool(options.get("statTable", False)),
            enable_stat_histogram=bool(options.get("statHistogram", False)),
            stat_table_pos=str(options.get("statTablePos") or "bottom-left"),
            stat_histogram_pos=str(options.get("statHistogramPos") or "bottom-right"),
        )
        content = convert_json_to_ass(items, start_time=start_timestamp, config=cfg)
        log = f"新方案ASS弹幕生成成功，共 {len(items)} 条弹幕"

    return [log, filename, content]


class DanmakuConverter:
    """面向对象封装类，方便其他程序复用配置并多次调用转换"""

    def __init__(self, config: Optional[DanmakuConfig] = None):
        self.config = config or DanmakuConfig()

    def to_ass(self, sources: Union[str, Sequence[str]], output_ass: Optional[str] = None, start_time: Optional[Union[str, int, float]] = None, **kwargs: Any) -> str:
        return convert_json_to_ass(sources, output_ass=output_ass, start_time=start_time, config=self.config, **kwargs)

    def to_srt(self, sources: Union[str, Sequence[str]], output_srt: Optional[str] = None, start_time: Optional[Union[str, int, float]] = None, refresh_interval: float = 15.0, mode: str = "duration") -> str:
        return convert_json_to_srt(sources, output_srt=output_srt, start_time=start_time, refresh_interval=refresh_interval, mode=mode)


def _build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="YouTube/Twitch chat_downloader JSON 转 ASS飘屏弹幕 / SRT 工具")
    parser.add_argument("-i", "--input", nargs="+", required=True, help="输入JSON文件路径或HTTP(S)链接，支持多个")
    parser.add_argument("-o", "--output", help="输出文件路径 (.ass 或 .srt)")
    parser.add_argument("--format", choices=["ass", "srt"], default=None, help="强制指定输出格式，默认根据输出文件扩展名判断")
    parser.add_argument("--start-time", default=None, help="起始时间(支持10/13/16位时间戳, yyyy-mm-dd hh:mi:ss, yyyymmddhhmiss, mm-dd_hh-mi-ss, hh:mi:ss)")
    parser.add_argument("--res", default="1280x720", help="视频分辨率，如 1280x720 或 1920x1080")
    parser.add_argument("--font-name", default="Microsoft YaHei", help="字体名称")
    parser.add_argument("--font-size", type=int, default=32, help="字体大小")
    parser.add_argument("--scroll-time", type=float, default=15.0, help="弹幕飘过屏幕时间(秒)")
    parser.add_argument("--scroll-speed", type=float, default=None, help="弹幕飘动速度(像素/秒，设置后覆盖 scroll-time)")
    parser.add_argument("--line-spacing", type=int, default=4, help="垂直行间距(像素)")
    parser.add_argument("--danmaku-spacing", type=int, default=24, help="同行水平弹幕间距(像素)")
    parser.add_argument("--top-margin-pct", type=float, default=0.0, help="顶部留空百分比(0-100)")
    parser.add_argument("--bottom-margin-pct", type=float, default=0.0, help="底部留空百分比(0-100)")
    parser.add_argument("--opacity", type=float, default=0.85, help="不透明度(0.0-1.0 或 0-255)")
    parser.add_argument("--outline", type=float, default=1.5, help="描边宽度")
    parser.add_argument("--shadow", type=float, default=0.5, help="阴影深度")
    parser.add_argument("--hide-user", action="store_true", help="是否隐藏用户名")
    parser.add_argument("--bold", action="store_true", help="是否粗体")
    parser.add_argument("--allow-overlap", action="store_true", help="轨道满时允许回退重叠而非丢弃")
    parser.add_argument("--stat-table", action="store_true", help="开启ASS弹幕统计表")
    parser.add_argument("--stat-histogram", action="store_true", help="开启ASS弹幕分布直方图")
    parser.add_argument("--stat-table-pos", default="bottom-left", help="统计表位置(top-left/top-right/bottom-left/bottom-right)")
    parser.add_argument("--stat-histogram-pos", default="bottom-left", help="直方图位置(top-left/top-right/bottom-left/bottom-right)")
    parser.add_argument("--srt-interval", type=float, default=15.0, help="SRT刷新/持续时间(秒)")
    parser.add_argument("--srt-mode", choices=["duration", "interval"], default="duration", help="SRT生成模式")
    return parser


if __name__ == "__main__":
    args = _build_cli_parser().parse_args()
    if args.output:
        args.format = args.format or ("ass" if args.output.lower().endswith(".ass") else "srt")
        args.output = f"{args.output.rsplit('.', 1)[0]}.{args.format}"
    else:
        args.format = args.format or "ass"
        args.output = f"{args.input[0].rsplit('.', 1)[0]}.{args.format}"

    logger.info("输出格式: %s, 输出文件: %s", args.format.upper(), args.output)
    if args.format == "srt":
        convert_json_to_srt(
            sources=args.input,
            output_srt=args.output,
            start_time=args.start_time,
            refresh_interval=args.srt_interval,
            hide_user=args.hide_user,
            mode=args.srt_mode,
        )
    else:
        res_parts = args.res.lower().split("x")
        cfg = DanmakuConfig(
            play_res_x=int(res_parts[0]),
            play_res_y=int(res_parts[1]),
            font_name=args.font_name,
            font_size=args.font_size,
            scroll_time=args.scroll_time,
            scroll_speed=args.scroll_speed,
            line_spacing=args.line_spacing,
            danmaku_spacing=args.danmaku_spacing,
            top_margin_pct=args.top_margin_pct,
            bottom_margin_pct=args.bottom_margin_pct,
            opacity=args.opacity,
            outline=args.outline,
            shadow=args.shadow,
            hide_user=args.hide_user,
            bold=args.bold,
            drop_when_full=not args.allow_overlap,
            enable_stat_table=args.stat_table,
            enable_stat_histogram=args.stat_histogram,
            stat_table_pos=args.stat_table_pos,
            stat_histogram_pos=args.stat_histogram_pos,
        )
        convert_json_to_ass(sources=args.input, output_ass=args.output, start_time=args.start_time, config=cfg)
