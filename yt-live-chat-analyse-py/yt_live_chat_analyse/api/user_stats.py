"""用户统计接口 /api/userStats/*。

- queryActiveUsers    活跃用户排行（按 author_id 分组，跨年度库合并）
- queryAuthorByDate   某个用户在时间范围内按直播日期的发言统计
- queryNameSuggestions 用户名下拉联想
- queryAuthorsByName  按昵称查所有可能的 author_id（处理重名）
- queryAuthorMessages 某个 author_id 的全部发言（分页）
- queryWordCloud      某个 author_id 的发言词云
"""

from flask import Blueprint, jsonify, request

from ..auth.decorators import require_auth
from ..common.result import listing
from ..db.manager import resolve_schema
from ..services import user_stats_service

bp = Blueprint("user_stats", __name__, url_prefix="/api/userStats")


def _values():
    return request.values


@bp.route("/queryActiveUsers", methods=["GET", "POST"])
@require_auth
def query_active_users():
    rows = user_stats_service.query_active_users(
        _values().get("startDate") or "",
        _values().get("endDate") or "",
        _values().get("limit", type=int) or 10,
    )
    return jsonify(listing(rows))


@bp.route("/queryAuthorByDate", methods=["GET", "POST"])
@require_auth
def query_author_by_date():
    rows = user_stats_service.query_author_by_date(
        _values().get("authorId") or "",
        _values().get("startDate") or "",
        _values().get("endDate") or "",
    )
    return jsonify(listing(rows))


@bp.route("/queryNameSuggestions", methods=["GET", "POST"])
@require_auth
def query_name_suggestions():
    rows = user_stats_service.name_suggestions(
        _values().get("keyword") or "",
        _values().get("limit", type=int) or 10,
        resolve_schema(),
    )
    return jsonify(listing(rows))


@bp.route("/queryAuthorsByName", methods=["GET", "POST"])
@require_auth
def query_authors_by_name():
    return jsonify(listing(user_stats_service.authors_by_name(
        _values().get("authorName") or ""
    )))


@bp.route("/queryAuthorMessages", methods=["GET", "POST"])
@require_auth
def query_author_messages():
    rows, total = user_stats_service.author_messages(
        _values().get("authorId") or "",
        _values().get("page", type=int) or 1,
        _values().get("limit", type=int) or 20,
    )
    return jsonify(listing(rows, total))


@bp.route("/queryWordCloud", methods=["GET", "POST"])
@require_auth
def query_word_cloud():
    return jsonify(listing(user_stats_service.query_word_cloud(
        _values().get("authorId") or "",
        _values().get("limit", type=int) or 100,
    )))
