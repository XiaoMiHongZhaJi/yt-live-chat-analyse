"""登录与权限装饰器（对应 Java 的 JwtAuthenticationFilter + @PreAuthorize）。"""

from functools import wraps

from flask import g, jsonify, request

import config
from ..common.result import unauthorized
from .jwt_util import parse_token


def _load_current_user():
    """从 Authorization: Bearer xxx 解析当前用户，返回 None 表示未登录。"""
    header = request.headers.get("Authorization", "")
    if not header.lower().startswith("bearer "):
        return None
    token = header[7:].strip()
    if not token:
        return None
    try:
        return parse_token(token)
    except Exception:
        return None


def require_auth(view_func):
    """要求已登录。未登录返回 HTTP 401（前端据此清除本地登录态）。"""

    @wraps(view_func)
    def wrapper(*args, **kwargs):
        user = _load_current_user()
        if user is None:
            return jsonify(unauthorized("请先登录")), 401
        g.current_user = user
        return view_func(*args, **kwargs)

    return wrapper


def require_admin(view_func):
    """要求管理员权限，对应 @PreAuthorize("principal.userName == 'admin'")。"""

    @wraps(view_func)
    @require_auth
    def wrapper(*args, **kwargs):
        if g.current_user.get("userName") not in config.ADMIN_USERNAMES:
            return jsonify(unauthorized("没有操作权限")), 401
        return view_func(*args, **kwargs)

    return wrapper


def require_live_list(view_func):
    """直播列表查询权限：admin 或 benny。"""

    @wraps(view_func)
    @require_auth
    def wrapper(*args, **kwargs):
        if g.current_user.get("userName") not in config.BENNY_USERNAMES:
            return jsonify(unauthorized("没有操作权限")), 401
        return view_func(*args, **kwargs)

    return wrapper
