"""验证码：生成 SVG 并转成 data URI。

用 SVG 而不是 PNG 的原因：零依赖（不需要 Pillow），前端 <img src="..."> 可直接显示。
"""

import base64
import random


def make_svg_captcha(code: str, width: int = 100, height: int = 40) -> str:
    """生成带干扰线的 SVG 图片，返回可直接放在 img src 里的 data URI。"""
    chars = []
    for index, char in enumerate(code):
        x = 12 + index * 22
        y = 26 + random.randint(-4, 4)
        color = random.choice(["#333", "#1e6fd9", "#c0392b", "#2c7a4b"])
        rotate = random.randint(-18, 18)
        chars.append(
            f'<text x="{x}" y="{y}" font-size="20" font-family="Arial" '
            f'fill="{color}" transform="rotate({rotate} {x} {y})">{char}</text>'
        )

    lines = "".join(
        f'<line x1="{random.randint(0, width)}" y1="{random.randint(0, height)}" '
        f'x2="{random.randint(0, width)}" y2="{random.randint(0, height)}" '
        f'stroke="#bbb" stroke-width="1"/>'
        for _ in range(4)
    )

    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}">'
        f'<rect width="100%" height="100%" fill="#f5f5f5"/>{lines}{"".join(chars)}</svg>'
    )
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode("ascii")
