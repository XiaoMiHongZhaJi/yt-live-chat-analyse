"""Flask 应用入口（应用工厂模式）。

用法：
    from yt_live_chat_analyse import create_app
    app = create_app()
    app.run()
"""

from flask import Flask

import config
from .common.errors import register_error_handlers
from .common.json_provider import CamelCaseJSONProvider
from .common.logging_config import configure_logging
from .db.manager import close_all_connections


def create_app() -> Flask:
    """创建并配置 Flask 应用。"""
    config.ensure_dirs()

    # static_folder 指向拷贝过来的原前端静态目录（HTML 本次不迁移，原样保留）
    app = Flask(__name__, static_folder=str(config.STATIC_DIR), static_url_path="")

    # 加载 config.py 中所有大写变量到 app.config
    app.config.from_object(config)

    # 所有接口返回统一把下划线字段名转成驼峰，对齐原 Java/前端约定
    # （放在 config 之后，保证 JSON 相关配置已生效）
    app.json = CamelCaseJSONProvider(app)

    # 日志：控制台 + 按天轮转文件，访问日志和异常堆栈都会落盘
    configure_logging(app)

    # JWT 与 Flask session（验证码用）共用一个密钥
    app.secret_key = config.JWT_SECRET

    # 注册各接口蓝图
    from .api.live_info import bp as live_info_bp
    from .api.live_chat import bp as live_chat_bp
    from .api.author_info import bp as author_info_bp
    from .api.srt_info import bp as srt_info_bp
    from .api.analyse import bp as analyse_bp
    from .api.user_stats import bp as user_stats_bp
    from .auth.routes import bp as auth_bp

    for blueprint in (
        auth_bp, live_info_bp, live_chat_bp,
        author_info_bp, srt_info_bp, analyse_bp, user_stats_bp,
    ):
        app.register_blueprint(blueprint)

    register_error_handlers(app)
    app.teardown_appcontext(close_all_connections)

    # 注册访问日志（可选，行为对齐 Java 的 LoggingFilter）
    from .common.access_log import register_access_log
    register_access_log(app)

    @app.get("/")
    def index():
        return app.send_static_file("index.html")

    return app
