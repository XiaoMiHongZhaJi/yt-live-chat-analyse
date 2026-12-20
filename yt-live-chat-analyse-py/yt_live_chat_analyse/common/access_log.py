"""访问日志：记录每个请求的耗时，行为对齐 Java 的 LoggingFilter。"""

from time import perf_counter

from flask import Flask, g, request


def register_access_log(app: Flask) -> None:
    @app.before_request
    def _start_timer():
        g._request_start = perf_counter()

    @app.after_request
    def _write_access_log(response):
        start = getattr(g, "_request_start", None)
        if start is not None:
            cost_ms = int((perf_counter() - start) * 1000)
            app.logger.info(
                "%s %s -> %s (%dms)",
                request.method, request.path, response.status_code, cost_ms,
            )
        return response
