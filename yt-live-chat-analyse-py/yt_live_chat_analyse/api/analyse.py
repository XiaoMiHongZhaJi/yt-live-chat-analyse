"""弹幕分析接口 /api/analyse/*，对应 Java 的 AnalyseController。"""

from flask import Blueprint, jsonify, request

from ..auth.decorators import require_auth
from ..common.result import listing, ok
from ..services import analyse_service

bp = Blueprint("analyse", __name__, url_prefix="/api/analyse")


@bp.route("/queryHotList", methods=["GET", "POST"])
@require_auth
def query_hot_list():
    live_date = request.values.get("liveDate") or ""
    if not live_date:
        return jsonify(ok())
    rows = analyse_service.query_hot_list(
        live_date,
        request.values.get("intervalMinutes", type=int) or 1,
        request.values.get("keyword") or "",
    )
    # Java 的 new Result<>(hotList) 对应 code=0 的列表返回
    return jsonify(listing(rows))


@bp.route("/queryHotListDetail", methods=["GET", "POST"])
@require_auth
def query_hot_list_detail():
    rows = analyse_service.query_hot_list_detail(
        request.values.get("liveDate") or "",
        request.values.get("startTimestamp", type=int) or 0,
        request.values.get("intervalMinutes", type=int) or 1,
    )
    return jsonify(listing(rows))
