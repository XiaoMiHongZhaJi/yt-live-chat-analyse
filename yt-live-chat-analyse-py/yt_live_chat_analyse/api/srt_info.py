"""字幕接口 /api/srtInfo/*，对应 Java 的 SrtDataController。"""

from flask import Blueprint, jsonify, request

from ..auth.decorators import require_auth
from ..common.result import listing
from ..db.repository import paginate
from ..services import srt_service

bp = Blueprint("srt_info", __name__, url_prefix="/api/srtInfo")


@bp.route("/queryList", methods=["GET", "POST"])
@require_auth
def query_list():
    live_date = request.values.get("liveDate") or ""
    content = request.values.get("content") or ""
    serial = request.values.get("serial", type=int) or 0
    rows = srt_service.select_list(live_date, content, serial)
    total = len(rows)

    page = request.values.get("page", type=int) or 1
    limit = request.values.get("limit", type=int) or 20
    start = (page - 1) * limit
    return jsonify(listing(rows[start:start + limit], total))


@bp.route("/querySrtDetail", methods=["GET", "POST"])
@require_auth
def query_srt_detail():
    rows = srt_service.select_detail(
        request.values.get("liveDate") or "",
        request.values.get("serial", type=int) or 0,
        request.values.get("limit", type=int) or 20,
    )
    return jsonify(listing(rows))
