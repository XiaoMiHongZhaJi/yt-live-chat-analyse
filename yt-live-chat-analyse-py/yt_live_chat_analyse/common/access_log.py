"""访问日志：对齐 Java 的 LoggingFilter。

记录内容：IP、用户、请求方法、URL、参数、返回条数、响应片段、耗时。
输出两个地方：
  1. log/access.log —— 按天轮转，由 logging_config.py 配置
  2. 主库 log_entity 表 —— 可用 YLC_LOG_TO_DB=0 关闭

密码 / 验证码 / token 等敏感字段一律脱敏，不记明文。
"""

import json
from time import perf_counter
from typing import Any, Dict, Optional, Tuple

from flask import Flask, g, request

import config

# 这些参数不记录明文（统一转小写比对）
_SENSITIVE_KEYS = {"password", "newpassword", "captcha", "token", "authorization", "cookie"}


def _client_ip() -> str:
    """与 Java LoggingFilter.getIpAddress 一致，优先取代理头。"""
    for name in ("X-Forwarded-For", "Proxy-Client-IP", "WL-Proxy-Client-IP", "HTTP_CLIENT_IP"):
        value = request.headers.get(name)
        if value:
            return value.split(",")[0].strip()[:45]
    return (request.remote_addr or "unknown")[:45]


def _current_user() -> Dict[str, Any]:
    """取当前用户：优先用鉴权装饰器解析好的，否则自己从请求头解析。"""
    user = getattr(g, "current_user", None)
    if isinstance(user, dict):
        return user

    header = request.headers.get("Authorization", "")
    if not header.lower().startswith("bearer "):
        return {}
    try:
        from ..auth.jwt_util import parse_token
        return parse_token(header[7:].strip()) or {}
    except Exception:
        return {}


def _masked_params() -> str:
    """收集 query / form / json 参数，敏感值替换为 ***。"""
    params: Dict[str, Any] = {key: request.values.get(key) for key in request.values}
    if request.is_json:
        body = request.get_json(silent=True)
        if isinstance(body, dict):
            params.update(body)

    safe = {
        key: ("***" if str(key).lower() in _SENSITIVE_KEYS else value)
        for key, value in params.items()
    }
    try:
        return json.dumps(safe, ensure_ascii=False)
    except Exception:
        return str(safe)


def _return_info(response) -> Tuple[Optional[int], str]:
    """返回 (返回条数, 响应片段)。

    流式响应（如 send_file 下载 ASS）不读取内容，避免破坏下载流。
    """
    if response.is_streamed:
        return None, "[streamed]"

    try:
        raw = response.get_data(as_text=True)
    except Exception as e:
        return None, str(e)

    count = None
    try:
        payload = response.get_json(silent=True)
        if isinstance(payload, list):
            count = len(payload)
        elif isinstance(payload, dict):
            data = payload.get("data")
            count = len(data) if isinstance(data, list) else 1
    except Exception:
        pass

    # 登录接口的 msg 是 token，整段脱敏
    if request.path == "/api/auth/login":
        raw = "***"

    # 响应体可能含换行（如 ASS 文件），替换掉以保证一行一条日志
    content = raw[:config.LOG_MAX_CONTENT_LENGTH].replace("\r", " ").replace("\n", " ")
    return count, content


def register_access_log(app: Flask) -> None:
    @app.before_request
    def _start_timer():
        g._request_start = perf_counter()

    @app.after_request
    def _write_access_log(response):
        if response.is_streamed and request.method == "GET":
            return response

        start = getattr(g, "_request_start", None)
        cost_ms = int((perf_counter() - start) * 1000) if start is not None else 0

        count, content = _return_info(response)
        user = _current_user()
        user_id = user.get("userId") or ""
        user_name = user.get("userName") or ""
        ip = _client_ip()
        params = _masked_params()

        # 1) 写文件（handler 由 configure_logging 配置）
        app.logger.info(
            "ip=%s user=%s/%s %s %s -> %s count=%s %dms params=%s resp=%s",
            ip, user_id, user_name, request.method, request.path,
            response.status_code, count, cost_ms, params, content,
        )

        # 2) 写主库 log_entity，失败不能影响正常响应
        if config.LOG_TO_DB:
            try:
                from ..db.manager import get_main_db
                conn = get_main_db()
                conn.execute(
                    "INSERT INTO log_entity "
                    "(user_id, user_name, ip, method, url, params, return_count, return_content, spend_time) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (user_id, user_name, ip, request.method, request.path, params,
                     count, content, cost_ms),
                )
                conn.commit()
            except Exception as exc:
                app.logger.warning("请求日志写入数据库失败: %s", exc)

        return response
