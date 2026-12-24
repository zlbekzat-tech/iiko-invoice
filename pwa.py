"""Установка на экран «Домой»: манифест и иконки приложения."""
import io
import json

from flask import Response
from PIL import Image, ImageDraw


def register(app):
    @app.get("/manifest.webmanifest")
    def manifest():
        data = {"name": "COSTERA", "short_name": "COSTERA", "start_url": "/", "scope": "/",
                "display": "standalone", "background_color": "#ffffff", "theme_color": "#ffffff",
                "icons": [{"src": "/icon-192.png?v=2", "sizes": "192x192", "type": "image/png"},
                          {"src": "/icon-512.png?v=2", "sizes": "512x512", "type": "image/png"}]}
        return Response(json.dumps(data, ensure_ascii=False), mimetype="application/manifest+json")


    _icons = {}


    def make_icon(size):
        s = size * 4  # рисуем крупнее и уменьшаем: края получаются гладкими
        img = Image.new("RGB", (s, s), "#141414")
        d = ImageDraw.Draw(img)
        k = s / 160
        for shape in (((34, 29), (80, 55.5), (126, 29), (126, 50), (80, 76.5), (34, 50)),  # крышка-стрелка вниз
                      ((36, 66), (76, 89), (76, 131), (36, 108)),  # левая грань куба
                      ((124, 66), (84, 89), (84, 131), (124, 108))):  # правая грань
            d.polygon([(x * k, y * k) for x, y in shape], fill="#ffffff")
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


