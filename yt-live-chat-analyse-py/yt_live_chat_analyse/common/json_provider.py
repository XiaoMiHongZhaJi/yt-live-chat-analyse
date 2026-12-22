"""统一 JSON 序列化：数据库下划线字段名 -> 前端驼峰字段名。

背景：
    Java 版 MyBatis-Plus 开启了 map-underscore-to-camel-case，
    数据库列 live_date 返回给前端时自动变成 liveDate。
    Flask 没有 ORM，sqlite3.Row 转出来的 dict 是下划线，
    如果直接 jsonify 前端就会拿到 live_date，导致表格列取不到值。

做法：
    自定义 Flask 的 JSONProvider：
      1. 在所有 jsonify 输出前递归转换 key（下划线 -> 驼峰）；
      2. 关闭 ensure_ascii，让中文直接输出，而不是转义成 \\uXXXX。
    好处是只需配置一次，所有接口（包括后续新增的）自动生效；
    内部代码仍然用下划线读数据库，不受影响。

注意：
    只转换 dict 的 key，不转换 value；已经是驼峰的 key 保持不变。
    外层 Result 的 code / msg / count / data 本身没有下划线，不受影响。
"""

import re
from typing import Any

from flask.json.provider import DefaultJSONProvider

# 下划线 + 后一个小写字母或数字 -> 大写字母。例：live_date -> liveDate，srt_count -> srtCount
_UNDERSCORE_PATTERN = re.compile(r"_([a-z0-9])")


def camelize_key(key: str) -> str:
    """把单个下划线字段名转成驼峰。"""
    return _UNDERSCORE_PATTERN.sub(lambda match: match.group(1).upper(), key)


def camelize(obj: Any) -> Any:
    """递归转换 dict 的 key；list/tuple 里的元素同样处理，其他值原样返回。"""
    if isinstance(obj, dict):
        return {camelize_key(str(key)): camelize(value) for key, value in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [camelize(item) for item in obj]
    return obj


class CamelCaseJSONProvider(DefaultJSONProvider):
    """全局响应序列化器：字段名转驼峰 + 中文不转义。

    只覆盖 response()，不覆盖 dumps()，这样 Flask session 的序列化
    不受字段转换影响。ensure_ascii=False 是类属性，会同时让 dumps 输出
    中文，但 session 里只存验证码，不受影响。
    """

    # Flask 默认是 True，会把中文转成 \\uXXXX；关掉后直接输出中文
    ensure_ascii = False

    def response(self, *args, **kwargs):
        # jsonify 可能用位置参数（jsonify(data, 200)）或关键字参数（jsonify(data=data)）
        if args:
            args = (camelize(args[0]),) + args[1:]
        else:
            for key, value in kwargs.items():
                if key not in ("status", "headers"):
                    kwargs[key] = camelize(value)
        return super().response(*args, **kwargs)
