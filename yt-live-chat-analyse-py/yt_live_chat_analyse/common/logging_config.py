"""日志配置：控制台 + 按天轮转文件。

Flask 默认 logger 只把 WARNING 以上输出到 stderr，INFO 级访问日志不会落盘。
这里显式配置 handler，让访问日志和异常堆栈都写入 log/access.log。
"""

import logging
from logging.handlers import TimedRotatingFileHandler

from flask import Flask

import config


def configure_logging(app: Flask) -> None:
    """给 app.logger 配置输出目标，应在注册蓝图前调用。"""
    logger = app.logger
    level = getattr(logging, str(config.LOG_LEVEL).upper(), logging.INFO)
    logger.setLevel(level)

    # create_app 可能被多次调用（如测试），先清掉旧 handler 避免重复输出
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()

    formatter = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # 文件：按天轮转，保留 N 天
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)
    file_handler = TimedRotatingFileHandler(
        filename=str(config.LOG_DIR / config.LOG_FILE_NAME),
        when="midnight",
        interval=1,
        backupCount=config.LOG_RETENTION_DAYS,
        encoding="utf-8",
    )
    file_handler.setLevel(level)
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    # 控制台：方便本地调试
    console_handler = logging.StreamHandler()
    console_handler.setLevel(level)
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    # 不向 root logger 传播，避免同一条日志被输出两次
    logger.propagate = False
