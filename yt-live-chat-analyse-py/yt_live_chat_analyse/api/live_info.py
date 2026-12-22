"""直播信息接口 /api/liveInfo/*，对应 Java 的 LiveInfoController。"""

from flask import Blueprint, Response, jsonify, request, send_file

import config
from ..auth.decorators import require_admin, require_auth, require_live_list
from ..common.result import fail, listing, ok
from ..db.repository import normalize_payload, paginate
from ..services import live_chat_service, live_info_service, srt_service
from ..utils.date_util import prev_date

bp = Blueprint("live_info", __name__, url_prefix="/api/liveInfo")


def _values():
    return request.values


@bp.route("/addLiveInfo", methods=["GET", "POST"])
@require_admin
def add_live_info():
    data = {
        "live_date": _values().get("liveDate"),
        "url": _values().get("url"),
        "title": _values().get("title"),
        "img": _values().get("img"),
        "timeline": _values().get("timeline"),
        "summary": _values().get("summary"),
        "mind_map": _values().get("mindMap"),
        "view_count": _values().get("viewCount", type=int),
        "like_count": _values().get("likeCount"),
        "live_status": _values().get("liveStatus"),
        "start_timestamp": _values().get("startTimestamp", type=int),
        "duration_time": _values().get("durationTime"),
    }
    # 驼峰 -> 下划线；空值不写库，避免覆盖已有信息
    data = normalize_payload("live_info", data)
    data = {key: value for key, value in data.items() if value is not None}
    down_live_chat = str(_values().get("downLiveChat", "false")).lower() == "true"
    get_live_info = str(_values().get("getLiveInfo", "false")).lower() == "true"

    # 从 json 文件导入（对应 Java 的 importJsonFile 分支）
    file = request.files.get("file")
    if not data.get("url") and file and file.filename and file.filename.endswith("json"):
        import json
        records = json.loads(file.read().decode("utf-8"))
        total, count = live_chat_service.import_from_chat_downloader(
            records, data.get("live_date") or config.DEFAULT_YEAR
        )
        return jsonify(ok(f"{data.get('live_date')} json数据总条数：{total}。导入条数：{count}"))

    if not data.get("url"):
        return jsonify(fail("url不能为空"))

    result = live_info_service.add_live_info(data, down_live_chat, get_live_info)
    return jsonify(ok(result))


def _do_download_bullet():
    """生成 ASS 弹幕内容，返回 JSON Response（downloadBullet 与 downloadBulletFile 复用）。"""
    live_date = (_values().get("liveDate") or "").strip()
    start_time = (_values().get("startTime") or "").strip()
    start_timestamp = _values().get("startTimestamp", type=int)

    if len(live_date) < 10:
        if not start_time:
            latest = live_info_service.query_lastest_live_info()
            if not latest or not latest.get("live_date"):
                return jsonify(fail("传入的 liveDate 有误，正确的格式为：2023-01-01"))
            live_date = latest["live_date"]
            start_timestamp = latest["start_timestamp"]
        else:
            if ":" in start_time[:3]:
                return jsonify(fail("传入的 startTime 有误，正确的格式为：2023-01-01 20:40:00"))
            if start_time.startswith("202") and start_time[4:5] == "-":
                live_date = start_time[:10]
            elif start_time.startswith("2") and start_time[2:3] == "-":
                live_date = "20" + start_time[:8]
            elif start_time[0] in "01" and start_time[2:3] == "-":
                live_date = prev_date(live_date, 0)[:5] + start_time[:5]
            else:
                return jsonify(fail("传入的 startTime 有误，正确的格式为：2023-01-01 20:40:00"))

    if not start_timestamp:
        if not start_time:
            record = live_info_service.select_one(live_date=live_date)
            if record:
                start_timestamp = record.get("start_timestamp")
                if (record.get("download_status") == config.DOWNLOAD_STATUS_NONE
                        or not record.get("live_chat_count")):
                    start_timestamp = live_info_service.download_live_chat_sync(record)
                    if not start_timestamp:
                        return jsonify(fail("获取不到最新弹幕"))
                elif record.get("download_status") == config.DOWNLOAD_STATUS_DOWNLOADING:
                    return jsonify(fail("弹幕下载中，请稍后再试"))
                elif record.get("download_status") == config.DOWNLOAD_STATUS_FAILURE:
                    return jsonify(fail("弹幕获取状态为失败"))
        elif start_time.startswith("1") and start_time.isdigit():
            start_timestamp = int(start_time.ljust(16, "0"))
        else:
            start_timestamp = _parse_start_time(start_time, live_date)

    chat_list = live_info_service.get_live_chat_data(live_date)
    if not chat_list:
        return jsonify(fail("所选日期无弹幕数据"))
    if not start_timestamp:
        start_timestamp = chat_list[0]["timestamp"]

    # 生成方案：前端可传 scheme 临时切换；不传则用 config 里的默认（新方案 ASS）
    scheme = (_values().get("scheme") or "").strip()
    if scheme not in config.BULLET_SCHEMES:
        # 兼容旧前端的 fileType 参数
        file_type = (_values().get("fileType") or "").strip().lower()
        scheme = "new_srt" if file_type == "srt" else config.BULLET_SCHEME

    # 统计表 / 直方图：由位置下拉框控制，选中"关闭"(off)即关闭，其余位置均开启
    # 同时兼容旧前端单独传 statTable / statHistogram 布尔参数的场景
    stat_table_pos = (_values().get("statTablePos") or "bottom-left").strip()
    stat_histogram_pos = (_values().get("statHistogramPos") or "top-left").strip()
    stat_table_on = stat_table_pos not in ("off", "none", "false") and (
        str(_values().get("statTable", "true")).lower() != "false"
    )
    stat_histogram_on = stat_histogram_pos not in ("off", "none", "false") and (
        str(_values().get("statHistogram", "true")).lower() != "false"
    )

    bullet_config = {
        "scheme": scheme,
        # ---- 旧方案(ass) ----
        "duringSecond": _values().get("duringSecond", type=int) or 15,
        "bulletBlock": _values().get("bulletBlock", type=int) or 3,
        "fontSize": _values().get("fontSize", type=int) or 25,
        "lineSpace": _values().get("lineSpace", type=int) or 5,
        "offset": _values().get("offset", type=int) or 0,
        "blocked": str(_values().get("blocked", "false")).lower() == "true",
        # ---- 新方案(ass) ----
        "playRes": _values().get("playRes") or "1280x720",
        "fontName": _values().get("fontName") or "Microsoft YaHei",
        "scrollTime": _values().get("scrollTime", type=float) or 15,
        "scrollSpeed": _values().get("scrollSpeed", type=float),
        "lineSpacing": _values().get("lineSpacing", type=int),
        "danmakuSpacing": _values().get("danmakuSpacing", type=int),
        "topMarginPct": _values().get("topMarginPct", type=float),
        "bottomMarginPct": _values().get("bottomMarginPct", type=float),
        "opacity": _values().get("opacity", type=float),
        "outline": _values().get("outline", type=float),
        "shadow": _values().get("shadow", type=float),
        "bold": str(_values().get("bold", "false")).lower() == "true",
        "hideUser": str(_values().get("hideUser", "false")).lower() == "true",
        "defaultColor": _values().get("defaultColor") or "#FFFFFF",
        "allowOverlap": str(_values().get("allowOverlap", "false")).lower() == "true",
        "statTable": stat_table_on,
        "statHistogram": stat_histogram_on,
        "statTablePos": stat_table_pos,
        "statHistogramPos": stat_histogram_pos,
        # ---- 新方案(srt) ----
        "srtInterval": _values().get("srtInterval", type=float) or 15,
        "srtMode": _values().get("srtMode") or "duration",
    }
    result = live_info_service.build_bullet(chat_list, start_timestamp, bullet_config)
    label = {"old_ass": "ass", "new_ass": "ass", "new_srt": "srt"}[scheme]
    return jsonify(ok(f"生成{label}文件成功", result))


def _parse_start_time(start_time: str, live_date: str) -> int:
    from ..utils.date_util import get_timestamp
    if start_time.startswith("202"):
        return get_timestamp(start_time)
    if ":" in start_time[:3] and len(start_time) <= 8:
        return get_timestamp(live_date + start_time)
    return get_timestamp(start_time)


@bp.route("/downloadBullet", methods=["GET", "POST"])
@require_admin
def download_bullet():
    return _do_download_bullet()


@bp.route("/downloadBulletFile", methods=["GET", "POST"])
@require_auth
def download_bullet_file():
    result = _do_download_bullet().get_json()
    if result.get("code") != 200 or not result.get("data"):
        return Response(result.get("msg", "生成失败"), status=500, mimetype="text/plain; charset=utf-8")

    data = result["data"]
    if len(data) < 3:
        return Response(str(data[0]), status=500, mimetype="text/plain; charset=utf-8")

    filename = data[1]
    path = live_info_service.get_bullet_file(data[2], filename)
    return send_file(path, as_attachment=True, download_name=filename)


@bp.route("/queryListBySelector", methods=["GET", "POST"])
@require_auth
def query_list_by_selector():
    return jsonify(live_info_service.query_list_by_selector(
        srt_count=_values().get("srtCount", type=int) or 0
    ))


@bp.route("/queryListById", methods=["GET", "POST"])
@require_auth
def query_list_by_id():
    return jsonify(live_info_service.query_list_by_ids(_values().get("ids") or ""))


@bp.route("/queryList", methods=["GET", "POST"])
@require_live_list
def query_list():
    rows, total = paginate(
        "SELECT id, live_date, title, url, live_status, download_status, view_count, "
        "like_count, srt_count, live_chat_count, living_chat_count, platform, start_timestamp "
        "FROM live_info WHERE live_status != ? ORDER BY live_date DESC",
        "SELECT COUNT(*) AS total FROM live_info WHERE live_status != ?",
        (config.LIVE_STATUS_DISABLE,),
        _values().get("page", type=int) or 1,
        _values().get("limit", type=int) or 20,
        max_limit=config.MAX_PAGE_SIZE,
    )
    return jsonify(listing(rows, total))


@bp.route("/queryPrevLiveInfo", methods=["GET", "POST"])
@require_auth
def query_prev_live_info():
    return prev_date(_values().get("liveDate") or "", 7)


@bp.route("/queryLiveInfo", methods=["GET", "POST"])
@require_auth
def query_live_info():
    return jsonify(live_info_service.select_one(
        live_date=_values().get("liveDate") or "",
        url=_values().get("url") or "",
        record_id=_values().get("id", type=int),
    ))


@bp.route("/updateLiveInfo", methods=["GET", "POST"])
@require_admin
def update_live_info():
    live_date = _values().get("liveDate")
    if not live_date:
        raise ValueError("更新失败：liveDate 不能为空")

    data = normalize_payload("live_info", {
        key: _values().get(key) for key in (
            "url", "title", "img", "timeline", "summary", "mindMap", "viewCount",
            "likeCount", "liveStatus", "downloadStatus", "startTimestamp",
            "durationTime", "srtCount", "liveChatCount", "livingChatCount",
        )
    })
    data = {key: value for key, value in data.items() if value is not None}
    data["live_date"] = live_date

    record_id = _values().get("id", type=int)
    if record_id is None:
        return jsonify(live_info_service.update_by_date(data))

    if "live_chat_count" not in data:
        data["live_chat_count"] = live_chat_service.select_count(live_date)
    if "living_chat_count" not in data:
        data["living_chat_count"] = live_chat_service.select_count(live_date, "living_chat_data")

    data["id"] = record_id
    return jsonify(live_info_service.update_by_id(data))


@bp.route("/getLiveInfo", methods=["GET", "POST"])
@require_auth
def get_live_info():
    return jsonify(live_info_service.get_live_info(
        _values().get("url") or "", _values().get("cookie") or ""
    ))


@bp.route("/downloadChatData", methods=["GET", "POST"])
@require_admin
def download_chat_data():
    live_info_service.download_chat_data({
        "id": _values().get("id", type=int),
        "url": _values().get("url"),
        "live_date": _values().get("liveDate"),
        "platform": _values().get("platform"),
        "live_status": _values().get("liveStatus"),
    })
    return jsonify(ok("下载完成"))


@bp.route("/importSrt", methods=["GET", "POST"])
@require_admin
def import_srt():
    file = request.files.get("file")
    if not file or not file.filename or not file.filename.endswith(".srt"):
        return jsonify(fail("只能导入srt文件"))

    live_date = _values().get("liveDate") or ""
    error = srt_service.import_srt(live_date, file.read().decode("utf-8", errors="replace"))
    count = srt_service.select_count(live_date)
    live_info_service.update_by_date({"live_date": live_date, "srt_count": count})
    if error:
        return jsonify(ok(f"导入部分出错，当前字幕条数：{count}\n错误位置：{error}"))
    return jsonify(ok(f"导入完成，当前字幕条数：{count}"))


@bp.route("/stopDownload", methods=["GET", "POST"])
@require_admin
def stop_download():
    # Python 版是进程内调用，没有独立 cmd 进程；直接更新下载状态为完成
    live_info_service.update_by_id({
        "id": _values().get("id", type=int),
        "download_status": config.DOWNLOAD_STATUS_DONE,
    })
    return jsonify(ok("未在下载，已更新状态"))


@bp.route("/queryImgUrl", methods=["GET", "POST"])
@require_auth
def query_img_url():
    import requests
    original_url = _values().get("originalUrl")
    if not original_url:
        return ""
    try:
        response = requests.get(
            original_url,
            headers={"User-Agent": "Mozilla/5.0"},
            allow_redirects=False,
            timeout=15,
            proxies={"http": config.PROXY, "https": config.PROXY} if config.PROXY else None,
        )
        if response.is_redirect:
            return response.headers.get("Location", original_url)
        return original_url
    except Exception:
        return "error"
