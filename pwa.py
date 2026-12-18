"""Установка на экран «Домой»: манифест и иконки приложения."""
import io
import json

from flask import Response
from PIL import Image, ImageDraw


def register(app):
    @app.get("/manifest.webmanifest")
    def manifest():
        data = {"name": "COSTERA", "short_name": "COSTERA", "start_url": "/", "scope": "/",
                "display": "standalone", "background_color": "#102536", "theme_color": "#102536",
                "icons": [{"src": "/icon-192.png", "sizes": "192x192", "type": "image/png"},
                          {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png"}]}
        return Response(json.dumps(data, ensure_ascii=False), mimetype="application/manifest+json")


    _icons = {}


    def make_icon(size):
        s = size * 4  # рисуем крупнее и уменьшаем: края получаются гладкими
        img = Image.new("RGB", (s, s), "#102536")
        d = ImageDraw.Draw(img)
        pw, ph = int(s * 0.46), int(s * 0.58)
        x0, y0 = (s - pw) // 2, int(s * 0.17)
        d.rounded_rectangle([x0, y0, x0 + pw, y0 + ph], radius=int(s * 0.04), fill="white")
        for k in range(3):
            y = y0 + int(ph * (0.18 + 0.17 * k))
            d.rounded_rectangle([x0 + int(pw * 0.14), y, x0 + int(pw * 0.86), y + int(s * 0.028)],
                                radius=int(s * 0.012), fill="#9bbbe6")
        r = int(s * 0.16)
        cx, cy = x0 + pw - int(s * 0.02), y0 + ph
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill="#2e9e5b", outline="white", width=int(s * 0.015))
        d.line([(cx - r * 0.5, cy + r * 0.05), (cx - r * 0.1, cy + r * 0.45), (cx + r * 0.55, cy - r * 0.4)],
               fill="white", width=int(s * 0.03), joint="curve")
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


