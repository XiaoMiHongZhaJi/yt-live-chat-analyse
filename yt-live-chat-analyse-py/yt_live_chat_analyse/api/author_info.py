"""用户信息接口 /api/authorInfo/*，对应 Java 的 AuthorInfoController。"""

from flask import Blueprint, jsonify, request

from ..auth.decorators import require_auth
from ..common.result import listing
from ..db.repository import paginate
from ..services import author_info_service

bp = Blueprint("author_info", __name__, url_prefix="/api/authorInfo")


@bp.route("/queryListBySelector", methods=["GET", "POST"])
@require_auth
def query_list_by_selector():
    return jsonify(author_info_service.query_list_by_selector(
        request.values.get("authorName") or ""
    ))


@bp.route("/queryList", methods=["GET", "POST"])
@require_auth
def query_list():
    name = request.values.get("lastAuthorName") or ""
    rows, total = paginate(
        "SELECT * FROM author_info WHERE blocked = 0 ORDER BY last_author_name DESC",
        "SELECT COUNT(*) AS total FROM author_info WHERE blocked = 0",
        (),
        request.values.get("page", type=int) or 1,
        request.values.get("limit", type=int) or 20,
    )
    # Java 版用 WrapperUtil.keyWordsLike 过滤，这里用同样的规则重查
    if name:
        from ..db.repository import keyword_like
        clause, params = keyword_like("last_author_name", name)
        rows, total = paginate(
            f"SELECT * FROM author_info WHERE {clause} AND blocked = 0 ORDER BY last_author_name DESC",
            f"SELECT COUNT(*) AS total FROM author_info WHERE {clause} AND blocked = 0",
            params,
            request.values.get("page", type=int) or 1,
            request.values.get("limit", type=int) or 20,
        )
        if not rows:
            clause, params = keyword_like("all_author_names", name)
            rows, total = paginate(
                f"SELECT * FROM author_info WHERE {clause} AND blocked = 0 ORDER BY last_author_name DESC",
                f"SELECT COUNT(*) AS total FROM author_info WHERE {clause} AND blocked = 0",
                params,
                request.values.get("page", type=int) or 1,
                request.values.get("limit", type=int) or 20,
            )
    return jsonify(listing(rows, total))


@bp.route("/queryAuthorInfo", methods=["GET", "POST"])
@require_auth
def query_author_info():
    return jsonify(author_info_service.query_author_info(
        request.values.get("authorId") or ""
    ))
