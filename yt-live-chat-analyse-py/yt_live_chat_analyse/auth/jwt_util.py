"""JWT 生成与解析（对应 Java 的 JwtService）。"""

from datetime import datetime, timedelta, timezone

import jwt

import config


def generate_token(user_id: str, user_name: str) -> str:
    """生成 token，claim 名称与 Java 版保持一致：userId / userName。"""
    now = datetime.now(timezone.utc)
    payload = {
        "userId": user_id,
        "userName": user_name,
        "iat": now,
        "exp": now + timedelta(seconds=config.JWT_EXPIRES_IN_SECONDS),
    }
    return jwt.encode(payload, config.JWT_SECRET, algorithm=config.JWT_ALGORITHM)


def parse_token(token: str) -> dict:
    """解析并校验 token，失败时抛出 jwt.PyJWTError。"""
    return jwt.decode(token, config.JWT_SECRET, algorithms=[config.JWT_ALGORITHM])
