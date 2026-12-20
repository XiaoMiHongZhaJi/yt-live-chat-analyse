"""统一响应结构。

完全对齐 Java 版 Result 类的字段：code / msg / count / data。
注意 Java 版存在两种 code 语义，这里如实保留，保证前端不用改：

  * 普通接口（返回提示信息）   -> code = 200
  * 列表 / 分页接口（layui 表格） -> code = 0，data 为数组，count 为总条数
  * 失败                       -> code = 500 / 401
"""

from typing import Any, Optional


def ok(msg: str = "", data: Any = None, count: Optional[int] = None) -> dict:
    """成功并返回提示信息（code=200），对应 Java 的 new Result<>("xxx")。

    注意第一个位置参数是 msg（不是 data），因为 Java 里前端读取的是 result.msg
    （登录 token、验证码图片、操作提示都放在 msg 里）。
    """
    result = {"code": 200, "msg": msg, "count": 0, "data": data}
    if count is not None:
        result["count"] = count
    return result


def listing(data: list, count: Optional[int] = None) -> dict:
    """列表 / 分页返回（code=0），对应 Java 的 new Result<>(PageInfo)。"""
    return {
        "code": 0,
        "msg": "",
        "count": count if count is not None else len(data),
        "data": data,
    }


def fail(msg: str, code: int = 500, count: int = 0) -> dict:
    """失败返回，对应 Java 的 new Result<>(500, "xxx")。"""
    return {"code": code, "msg": msg, "count": count, "data": None}


def unauthorized(msg: str = "登录状态已失效", fail_count: int = 0) -> dict:
    """登录 / 权限失败（code=401）。"""
    return fail(msg, code=401, count=fail_count)
