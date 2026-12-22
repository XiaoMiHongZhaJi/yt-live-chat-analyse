"""全局统一配置。

所有路径、开关、常量都放在这里，业务代码不出现魔法值。
支持用环境变量覆盖，方便本地 / 服务器部署时无需改代码：

    YLC_DATA_DIR        数据文件目录（默认项目根目录下的 data/）
    YLC_JWT_SECRET      JWT 签名密钥
    YLC_YOUTUBE_API_KEY YouTube Data API v3 Key
    YLC_PROXY           代理地址（如 http://127.0.0.1:7890）
    YLC_COOKIE_PATH     chat_downloader 使用的 cookies 文件
    YLC_LOG_LEVEL       日志级别
    YLC_LOG_DIR         日志目录（默认项目根目录下的 log/）
    YLC_LOG_TO_DB       是否把请求日志写入 log_entity 表（默认 1）
"""

import os
from pathlib import Path

# ========================= 路径 =========================
BASE_DIR = Path(__file__).resolve().parent                # 项目根目录
DATA_DIR = Path(os.getenv("YLC_DATA_DIR", str(BASE_DIR / "data")))
SQL_DIR = BASE_DIR / "sql"
STATIC_DIR = BASE_DIR / "static"
UPLOAD_DIR = Path(os.getenv("YLC_UPLOAD_DIR", str(BASE_DIR / "uploads")))
BULLET_DIR = Path(os.getenv("YLC_BULLET_DIR", str(BASE_DIR / "bullet" / "ass")))
LOG_DIR = Path(os.getenv("YLC_LOG_DIR", str(BASE_DIR / "log")))

# ========================= 数据库 =========================
# 与 Java 版 Constant.DEFAULT_YEAR 对应：2026 年的数据放在主库
DEFAULT_YEAR = "2026"
DEFAULT_SCHEMA = "main"                                   # 主库的内部标识
DB_PREFIX = "yt_live_chat_analyse"                        # 文件名前缀

# 与前端 js/public.js 的 schemaList 保持一致
SCHEMA_LIST = ["2026", "2025", "2024", "2023", "2022", "2021", "et"]

# 连接参数
DB_TIMEOUT = 30                                           # 锁等待秒数
DB_BUSY_TIMEOUT_MS = 10_000                               # PRAGMA busy_timeout
DB_JOURNAL_MODE = "WAL"                                   # 读写并发的关键配置
DB_SYNCHRONOUS = "NORMAL"                                 # 兼顾安全与性能

# ========================= 服务 =========================
HOST = os.getenv("YLC_HOST", "0.0.0.0")
PORT = int(os.getenv("YLC_PORT", "80"))
DEBUG = os.getenv("YLC_DEBUG", "0") == "1"
LOG_LEVEL = os.getenv("YLC_LOG_LEVEL", "INFO")

# 日志落盘：按天轮转，保留天数与响应片段长度对齐 Java 版（200 字符）
LOG_FILE_NAME = "access.log"
LOG_RETENTION_DAYS = 30
LOG_MAX_CONTENT_LENGTH = 200
LOG_TO_DB = os.getenv("YLC_LOG_TO_DB", "1") == "1"   # 是否写入 log_entity 表

# ========================= 鉴权 =========================
JWT_SECRET = os.getenv("YLC_JWT_SECRET", "please-change-this-jwt-secret-key-in-production")
JWT_EXPIRES_IN_SECONDS = 2592000                          # 30 天，与 Java 版一致
JWT_ALGORITHM = "HS256"
AUTH_WHITELIST = {"/api/auth/login", "/api/auth/captcha"}
ADMIN_USERNAMES = {"admin"}                               # 拥有管理员权限的用户名
BENNY_USERNAMES = {"admin", "benny"}                      # 直播列表查询权限

# ========================= 业务常量（对应 Java Constant） =========================
MAX_PAGE_SIZE = 100
BATCH_IMPORT_SIZE = 500
ANALYSE_CHAT_COUNT = 40
ANALYSE_MESSAGE_LENGTH = 10
ANALYSE_MERGE_LENGTH = 2
ANALYSE_MERGE_WORD_PROPORTION = 60
ANALYSE_MERGE_WORD = {
    "哈": "哈哈哈", "美": "美美美", "大": "大大大", "是": "是是是",
    "啊": "啊啊啊啊啊", "？": "？？？", "?": "？？？",
}
DOWNLOAD_FAILURE_RETRY_COUNT = 2

# 弹幕文件生成方案（前端弹框可临时覆盖，这里是不传参数时的默认值）
#   old_ass = 旧方案 ASS；new_ass = 新方案 ASS；new_srt = 新方案 SRT
BULLET_SCHEME = os.getenv("YLC_BULLET_SCHEME", "new_ass")
BULLET_SCHEMES = ("old_ass", "new_ass", "new_srt")

# 直播状态
LIVE_STATUS_PREVIEW = "0"
LIVE_STATUS_LIVE = "1"
LIVE_STATUS_DONE = "2"
LIVE_STATUS_DISABLE = "4"

# 弹幕下载状态
DOWNLOAD_STATUS_NONE = "0"
DOWNLOAD_STATUS_DOWNLOADING = "1"
DOWNLOAD_STATUS_DONE = "2"
DOWNLOAD_STATUS_FAILURE = "4"

# ========================= 外部服务 =========================
YOUTUBE_API_KEY = os.getenv("YLC_YOUTUBE_API_KEY", "")
YOUTUBE_API_SERVICE_NAME = "youtube"
YOUTUBE_API_VERSION = "v3"
PROXY = os.getenv("YLC_PROXY", "")
COOKIE_PATH = os.getenv("YLC_COOKIE_PATH", "")


def db_path(schema: str = DEFAULT_SCHEMA) -> Path:
    """根据 schema 返回对应的 SQLite 文件路径。

    Java 版用动态数据源切换数据库：
      - schema=2026（或带年份前缀） -> 主库 yt_live_chat_analyse
      - schema=2025                 -> yt_live_chat_analyse_2025
      - schema=et                   -> yt_live_chat_analyse_et
    这里把同样的规则映射为文件名。
    """
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if schema in (DEFAULT_SCHEMA, "", DEFAULT_YEAR):
        filename = f"{DB_PREFIX}.sqlite3"
    else:
        filename = f"{DB_PREFIX}_{schema}.sqlite3"
    return DATA_DIR / filename


def ensure_dirs() -> None:
    """启动前创建所有会用到的目录。"""
    for directory in (DATA_DIR, SQL_DIR, UPLOAD_DIR, BULLET_DIR, LOG_DIR):
        directory.mkdir(parents=True, exist_ok=True)
