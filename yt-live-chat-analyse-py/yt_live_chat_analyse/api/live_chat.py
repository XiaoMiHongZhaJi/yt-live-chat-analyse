"""弹幕接口 /api/liveChat/*，对应 Java 的 LiveChatController。"""

import json

from flask import Blueprint, jsonify, request

import config
from ..auth.decorators import require_admin, require_auth
from ..common.result import fail, listing, ok
from ..db.repository import paginate
from ..services import emotes_service, live_chat_service

bp = Blueprint("live_chat", __name__, url_prefix="/api/liveChat")


def _values():
    return request.values


@bp.route("/addLiveChat", methods=["GET", "POST"])
@require_admin
def add_live_chat():
    if request.is_json:
        data = request.get_json(silent=True) or {}
    else:
        data = dict(_values())
    if not data.get("message"):
        return jsonify(ok("empty"))
    live_chat_service.add_live_chat(data)
    return jsonify(ok("success"))


@bp.route("/addLiveChatJson", methods=["GET", "POST"])
@require_admin
def add_live_chat_json():
    file = request.files.get("file")
    if not file or not file.filename or not file.filename.endswith(".json"):
        return jsonify(fail("只能导入json文件"))
    try:
        records = json.loads(file.read().decode("utf-8"))
    except Exception:
        return jsonify(fail("读取失败"))

    total, count = live_chat_service.import_from_chat_downloader(
        records, _values().get("liveDate") or ""
    )
    return jsonify(ok(f"导入完成，导入弹幕数：{count}"))


@bp.route("/queryList", methods=["GET", "POST"])
@require_auth
def query_list():
    live_date = _values().get("liveDate") or ""
    author_name = _values().get("authorName") or ""
    message = _values().get("message") or ""
    live_status = _values().get("liveStatus")
    page = _values().get("page", type=int) or 1
    limit = _values().get("limit", type=int) or 20

    # Java 逻辑：已结束（或未指定状态）时先查录像弹幕，查不到再查直播弹幕
    if live_status is None or live_status == config.LIVE_STATUS_DONE:
        rows, total = paginate(
            "SELECT t.* FROM live_chat_data t WHERE t.blocked = 0 "
            "AND t.live_date LIKE ? AND t.author_name LIKE ? AND t.message LIKE ? "
            "ORDER BY t.timestamp DESC",
            "SELECT COUNT(*) AS total FROM live_chat_data t WHERE t.blocked = 0 "
            "AND t.live_date LIKE ? AND t.author_name LIKE ? AND t.message LIKE ?",
            (f"{live_date}%", f"%{author_name}%", f"%{message}%"),
            page, limit, max_limit=config.MAX_PAGE_SIZE,
        )
        if rows:
            return jsonify(listing(rows, total))

    rows, total = paginate(
        "SELECT t.* FROM living_chat_data t WHERE t.blocked = 0 "
        "AND t.live_date LIKE ? AND t.author_name LIKE ? AND t.message LIKE ? "
        "ORDER BY t.timestamp ASC",
        "SELECT COUNT(*) AS total FROM living_chat_data t WHERE t.blocked = 0 "
        "AND t.live_date LIKE ? AND t.author_name LIKE ? AND t.message LIKE ?",
        (f"{live_date}%", f"%{author_name}%", f"%{message}%"),
        page, limit, max_limit=config.MAX_PAGE_SIZE,
    )
    return jsonify(listing(rows, total))


@bp.route("/queryLiveChatDetail", methods=["GET", "POST"])
@require_auth
def query_live_chat_detail():
    rows = live_chat_service.select_detail(
        _values().get("liveDate") or "",
        _values().get("id", type=int) or 0,
        _values().get("limit", type=int) or 20,
    )
    return jsonify(listing(rows))


@bp.route("/queryEmotes", methods=["GET", "POST"])
@require_auth
def query_emotes():
    return jsonify(emotes_service.select_all())
