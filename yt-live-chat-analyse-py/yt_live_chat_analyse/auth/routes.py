"""认证接口 /api/auth/*。

注意：Java 的 DynamicSchemaInterceptor 排除了 /api/auth，
因此这些接口固定使用主库，不受前端 X-Schema 影响。
"""

import random
import string
import uuid
from collections import defaultdict
from datetime import datetime

import bcrypt
from flask import Blueprint, jsonify, request, session

import config
from ..common.result import fail, listing, ok, unauthorized
from ..db.manager import get_main_db
from ..db.repository import execute, paginate, query_all, query_one, update
from ..utils.captcha import make_svg_captcha
from .decorators import require_admin
from .jwt_util import generate_token

bp = Blueprint("auth", __name__, url_prefix="/api/auth")

# 同一 IP 连续登录失败超过 2 次后需要验证码，行为与 Java 版一致
_login_fail_map = defaultdict(int)


def _client_ip() -> str:
    return request.headers.get("X-Forwarded-For", request.remote_addr or "unknown").split(",")[0].strip()


@bp.route("/captcha", methods=["GET", "POST"])
def captcha():
    code = "".join(random.choices(string.ascii_lowercase + string.digits, k=4))
    session["captcha"] = code.lower()
    return jsonify(ok(make_svg_captcha(code)))


@bp.route("/login", methods=["POST", "GET"])
def login():
    data = request.values
    user_name = (data.get("userName") or "").strip()
    password = data.get("password") or ""
    captcha = (data.get("captcha") or "").strip()
    ip = _client_ip()
    fail_count = _login_fail_map[ip]

    if fail_count > 2:
        if not captcha:
            return jsonify(unauthorized("请输入验证码", fail_count))
        if captcha.lower() != session.get("captcha", ""):
            session["captcha"] = ""
            return jsonify(unauthorized("验证码错误", fail_count))

    if not user_name or not password:
        _login_fail_map[ip] += 1
        return jsonify(unauthorized("用户名或密码不能为空", _login_fail_map[ip]))

    user = query_one(
        "SELECT * FROM user_entity WHERE user_name = ? AND status != '4' LIMIT 1",
        (user_name,), schema=config.DEFAULT_SCHEMA,
    )

    password_ok = False
    if user:
        stored = user["password"].encode("utf-8")
        try:
            password_ok = bcrypt.checkpw(password.encode("utf-8"), stored)
        except ValueError:
            # 老数据可能不是 bcrypt 哈希，兼容明文比对一次
            password_ok = stored.decode("utf-8") == password

    if not password_ok:
        _login_fail_map[ip] += 1
        return jsonify(unauthorized("用户名或密码错误", _login_fail_map[ip]))

    _login_fail_map.pop(ip, None)
    token = generate_token(user["user_id"], user["user_name"])
    execute(
        "UPDATE user_entity SET last_login_time = ? WHERE id = ?",
        (_now(), user["id"]), schema=config.DEFAULT_SCHEMA,
    )
    return jsonify(ok(token))


@bp.route("/queryList", methods=["GET", "POST"])
@require_admin
def query_list():
    page = int(request.values.get("page", 1))
    limit = int(request.values.get("limit", 20))
    rows, total = paginate(
        "SELECT id, user_id, user_name, status, create_time, update_time, last_login_time "
        "FROM user_entity WHERE status != '4' ORDER BY id ASC",
        "SELECT COUNT(*) AS total FROM user_entity WHERE status != '4'",
        (), page, limit, schema=config.DEFAULT_SCHEMA,
    )
    return jsonify(listing(rows, total))


@bp.route("/createUser", methods=["POST", "GET"])
@require_admin
def create_user():
    user_name = (request.values.get("userName") or "").strip()
    if not user_name:
        return jsonify(fail("用户名不能为空"))
    if query_one("SELECT 1 FROM user_entity WHERE user_name = ?", (user_name,),
                 schema=config.DEFAULT_SCHEMA):
        return jsonify(fail("用户名已存在"))

    password = request.values.get("password") or str(random.randint(10000000, 99999999))
    hashed = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
    execute(
        "INSERT INTO user_entity (user_id, user_name, password, status, create_time) "
        "VALUES (?, ?, ?, '1', ?)",
        (uuid.uuid4().hex[:8], user_name, hashed, _now()),
        schema=config.DEFAULT_SCHEMA,
    )
    return jsonify(ok(password))


@bp.route("/updateUserInfo", methods=["POST", "GET"])
@require_admin
def update_user_info():
    user_id = request.values.get("userId")
    user_name = request.values.get("userName")
    status = request.values.get("status")
    password = request.values.get("password")

    if not user_id:
        return jsonify(fail("userId 不能为空"))

    data = {"update_time": _now()}
    if user_name is not None:
        data["user_name"] = user_name
    if status is not None:
        data["status"] = str(status)
    if password:
        data["password"] = bcrypt.hashpw(
            password.encode("utf-8"), bcrypt.gensalt()
        ).decode("utf-8")

    affected = update("user_entity", data, "user_id = ?", (user_id,),
                      schema=config.DEFAULT_SCHEMA)
    return jsonify(ok("success")) if affected else jsonify(fail("用户不存在"))


@bp.route("/changePassword", methods=["POST", "GET"])
def change_password():
    # Java 版只校验登录态，不限制具体用户
    token = request.headers.get("Authorization", "")[7:].strip()
    if not token:
        return jsonify(unauthorized("用户验证失败")), 401

    from .jwt_util import parse_token
    try:
        claims = parse_token(token)
    except Exception:
        return jsonify(unauthorized("用户验证失败")), 401

    new_password = (request.values.get("newPassword") or "").strip()
    if not new_password:
        return jsonify(fail("新密码不能为空"))

    hashed = bcrypt.hashpw(new_password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
    execute(
        "UPDATE user_entity SET password = ?, update_time = ? WHERE user_id = ?",
        (hashed, _now(), claims["userId"]),
        schema=config.DEFAULT_SCHEMA,
    )
    return jsonify(ok("success"))


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")
