"""Тёмная тема: цвета в стилях готовой страницы переворачиваются по яркости. Выбор хранится в cookie."""
import colorsys
import re

from flask import redirect, request

HEX = re.compile(r"(#|%23)([0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{4}|[0-9a-fA-F]{3})(?![0-9a-zA-Z_-])")
RGB = re.compile(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(?:,\s*([\d.]+)\s*)?\)")
WORD = re.compile(r"(:\s*)(white|black)\b")
STYLES = re.compile(r"(<style[^>]*>)(.*?)(</style>)", re.S)
INLINE = re.compile(r'(\sstyle=")([^"]*)(")')

# выбранная часть ползунка в темноте светлее дорожки, а не темнее
PILLS = ("<style>:root{color-scheme:dark}.dsw:before,.tabseg.big:before{background:#3a3a3a!important}"
         "@media(max-width:820px){.tabs:before{background:#3a3a3a!important}}</style>")


def flip(r, g, b, alpha=1.0):
    """Белый становится почти чёрным, чёрный почти белым, оттенок остаётся. Тени не трогаем."""
    h, light, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
    if alpha < 1 and light < .5:
        return r, g, b
    light = .07 + (1 - light) * .87
    return tuple(round(c * 255) for c in colorsys.hls_to_rgb(h, light, s))


def _hex(m):
    v = m.group(2)
    if len(v) < 6:
        v = "".join(c * 2 for c in v)
    alpha = v[6:]
    out = flip(*(int(v[i:i + 2], 16) for i in (0, 2, 4)), int(alpha, 16) / 255 if alpha else 1.0)
    return m.group(1) + "%02x%02x%02x" % out + alpha


def _rgb(m):
    alpha = m.group(4)
    out = flip(*(int(m.group(i)) for i in (1, 2, 3)), float(alpha) if alpha else 1.0)
    return ("rgba(%d,%d,%d,%s)" % (*out, alpha)) if alpha else "rgb(%d,%d,%d)" % out


def css(text):
    text = text.replace("stroke='white'", "stroke='black'")  # галочка на светлом квадрате
    text = WORD.sub(lambda m: m.group(1) + ("#fff" if m.group(2) == "white" else "#000"), text)
    return RGB.sub(_rgb, HEX.sub(_hex, text))


def darken(html):
    for rx in (STYLES, INLINE):
        html = rx.sub(lambda m: m.group(1) + css(m.group(2)) + m.group(3), html)
    html = html.replace('name="theme-color" content="#ffffff"', 'name="theme-color" content="#121212"')
    html = html.replace('name="color-scheme" content="light"', 'name="color-scheme" content="dark"')
    return html.replace("</head>", PILLS + "</head>", 1)


def register(app):
    @app.get("/theme/<name>")
    def set_theme(name):
        resp = redirect("/menu")
        resp.set_cookie("theme", "dark" if name == "dark" else "light", max_age=60 * 60 * 24 * 365, samesite="Lax")
        return resp

    @app.after_request
    def paint(resp):
        if request.cookies.get("theme") == "dark" and resp.mimetype == "text/html" and not resp.direct_passthrough:
            resp.set_data(darken(resp.get_data(as_text=True)))
        return resp
