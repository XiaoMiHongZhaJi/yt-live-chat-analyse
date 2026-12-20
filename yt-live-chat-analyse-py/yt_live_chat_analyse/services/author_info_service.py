"""用户信息统计服务（对应 Java 的 AuthorInfoService）。"""

from ..db.repository import keyword_like, query_all, query_one


def query_list_by_selector(author_name: str) -> list:
    """作者下拉框：最多 5 条，按最近发言时间倒序。"""
    clauses = ["blocked = 0"]
    params = []
    if author_name:
        # 前端可能传 '昵称「历史昵称」'，只取「前面的部分
        index = author_name.find("「")
        keyword = author_name[:index] if index > -1 else author_name
        clauses.append("(last_author_name LIKE ? OR all_author_names LIKE ?)")
        params.extend([f"%{keyword}%", f"%{keyword}%"])

    return query_all(
        "SELECT author_id, first_author_name, last_author_name, all_author_names, author_image "
        f"FROM author_info WHERE {' AND '.join(clauses)} "
        "ORDER BY last_timestamp DESC LIMIT 5",
        tuple(params),
    )


def select_list(last_author_name: str) -> list:
    """作者列表：先按最近昵称搜，搜不到再按历史昵称搜。"""
    clause, params = keyword_like("last_author_name", last_author_name) if last_author_name else ("1 = 1", ())
    rows = query_all(
        f"SELECT * FROM author_info WHERE {clause} AND blocked = 0 ORDER BY last_author_name DESC",
        params,
    )
    if rows:
        return rows
    clause, params = keyword_like("all_author_names", last_author_name) if last_author_name else ("1 = 1", ())
    return query_all(
        f"SELECT * FROM author_info WHERE {clause} AND blocked = 0 ORDER BY last_author_name DESC",
        params,
    )


def query_author_info(author_id: str) -> dict | None:
    return query_one("SELECT * FROM author_info WHERE author_id = ?", (author_id,))
