"""全局异常处理：保证任何异常都返回统一 JSON 结构，而不是 Flask 默认 HTML。"""

from flask import Flask, jsonify, request
from werkzeug.exceptions import HTTPException

from .result import fail


class ApiError(Exception):
    """业务异常，可指定返回码。"""

    def __init__(self, message: str, code: int = 500):
        super().__init__(message)
        self.message = message
        self.code = code


def register_error_handlers(app: Flask) -> None:
    @app.errorhandler(ApiError)
    def handle_api_error(error: ApiError):
        return jsonify(fail(error.message, error.code)), error.code

    @app.errorhandler(HTTPException)
    def handle_http_error(error: HTTPException):
        # 401 保留给业务层的登录校验，这里 HTTP 层统一用 500 包装
        return jsonify(fail(error.description or "请求失败", error.code)), error.code

    @app.errorhandler(Exception)
    def handle_unexpected(error: Exception):
        app.logger.exception("未捕获异常: %s %s", request.method, request.path)
        return jsonify(fail("服务器内部错误")), 500
