"""Установка на экран «Домой»: манифест и иконки приложения."""
import io
import json
import re

from flask import Response
from PIL import Image, ImageChops, ImageDraw

import ui


# Вид телефона на компьютере: тот же сайт в окне шириной с iPhone, поэтому работает мобильное оформление
PHONE = """<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>COSTERA</title><link rel="icon" type="image/png" href="/icon-192.png?v=3"><style>
html,body{margin:0;height:100%;overflow:hidden;background:#ececec;font:14px -apple-system,"Segoe UI",sans-serif}
.back{position:fixed;left:16px;top:14px;color:#333}
.box{height:100%;display:flex;align-items:center;justify-content:center}
.phone{width:390px;height:844px;flex:none;border:12px solid #111;border-radius:54px;overflow:hidden;background:#fff}
iframe{width:390px;height:844px;border:0;display:block}
</style></head><body><a class="back" href="/desk">← Обычный вид</a>
<div class="box"><div class="phone" id="phone"><iframe id="screen" src="/desk" title="COSTERA"></iframe></div></div>
<script>
var p=document.getElementById('phone'),f=document.getElementById('screen');
function fit(){p.style.zoom=Math.min(1,(innerHeight-32)/868);}
fit();addEventListener('resize',fit);
f.addEventListener('load',function(){var d=f.contentDocument;if(!d)return;  // полоса прокрутки не должна сужать экран
var s=d.createElement('style');s.textContent='html{scrollbar-width:none}::-webkit-scrollbar{display:none}';d.head.appendChild(s);});
</script></body></html>"""


def register(app):
    @app.get("/phone")
    def phone():
        return PHONE

    @app.get("/manifest.webmanifest")
    def manifest():
        data = {"name": "COSTERA", "short_name": "COSTERA", "start_url": "/", "scope": "/",
                "display": "standalone", "background_color": "#ffffff", "theme_color": "#ffffff",
                "icons": [{"src": "/icon-192.png?v=3", "sizes": "192x192", "type": "image/png"},
                          {"src": "/icon-512.png?v=3", "sizes": "512x512", "type": "image/png"}]}
        return Response(json.dumps(data, ensure_ascii=False), mimetype="application/manifest+json")


    _icons = {}


    def letters():
        """Контуры надписи COSTERA из ui.WORDMARK (команды M, L, H, V, Q, Z) - списками точек."""
        out, pts, x, y = [], [], 0.0, 0.0
        for cmd, args in re.findall(r"([MLHVQZ])([^MLHVQZ]*)", re.search(r' d="([^"]+)"', ui.WORDMARK).group(1)):
            n = [float(v) for v in re.findall(r"-?[\d.]+", args)]
            if cmd in "ML":
                pts += zip(n[::2], n[1::2])  # после M и L может идти сразу несколько точек
                x, y = n[-2:]
            elif cmd in "HV":
                x, y = (n[-1], y) if cmd == "H" else (x, n[-1])
                pts.append((x, y))
            elif cmd == "Q":
                cx, cy, ex, ey = n
                pts += [((1 - t) ** 2 * x + 2 * (1 - t) * t * cx + t * t * ex,
                         (1 - t) ** 2 * y + 2 * (1 - t) * t * cy + t * t * ey) for t in (i / 12 for i in range(1, 13))]
                x, y = ex, ey
            else:
                out.append(pts)
                pts = []
        return out

    def make_icon(size):
        s = size * 4  # рисуем крупнее и уменьшаем: края получаются гладкими
        k = s * 0.825 / 208.7  # надпись занимает 82,5% ширины и стоит по центру
        left, top = (s - 208.7 * k) / 2, (s - 29 * k) / 2
        mask = Image.new("1", (s, s), 0)
        for shape in letters():
            one = Image.new("1", (s, s), 0)
            ImageDraw.Draw(one).polygon([((x - 1.3) * k + left, (y + 0.5) * k + top) for x, y in shape], fill=1)
            mask = ImageChops.logical_xor(mask, one)  # внутренние контуры (O, R, A) остаются дырками
        img = Image.new("RGB", (s, s), "#141414")
        img.paste("#ffffff", (0, 0), mask)
        out = io.BytesIO()
        img.resize((size, size), Image.LANCZOS).save(out, "PNG")
        return out.getvalue()


    @app.get("/icon-<int:size>.png")
    def icon(size):
        size = min(max(size, 48), 1024)
        if size not in _icons:
            _icons[size] = make_icon(size)
        return Response(_icons[size], mimetype="image/png", headers={"Cache-Control": "public, max-age=86400"})


    @app.get("/apple-touch-icon.png")
    def apple_icon():
        return icon(180)


