#!/usr/bin/env python3
"""Веб-версия: фото накладной -> проверка в браузере -> приходная накладная в iiko Office.

Переменные окружения (задаются в настройках хостинга):
  APP_USER, APP_PASSWORD      логин/пароль для входа на страницу (обязательно!)
  ANTHROPIC_API_KEY           ключ Claude API
  IIKO_URL                    адрес сервера iiko Office, например https://name.example.ru:443/resto
  IIKO_LOGIN, IIKO_PASSWORD   пользователь iiko с правом создавать приходные накладные
  IIKO_STORE_ID               (необязательно) склад по умолчанию
  DATA_DIR                    (необязательно) папка для mapping.json и processed.json
  IIKO_VERIFY_SSL=0           если у сервера самоподписанный сертификат
"""
import difflib
import hashlib
import io
import json
import os
import secrets
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from pathlib import Path

from flask import Flask, Response, redirect, render_template_string, request, session
from PIL import Image, ImageDraw, ImageOps

try:  # фото с iPhone (HEIC)
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError:
    pass

import iiko_invoice as core

APP_USER = os.environ["APP_USER"]
APP_PASSWORD = os.environ["APP_PASSWORD"]
DATA_DIR = Path(os.getenv("DATA_DIR", "."))
DATA_DIR.mkdir(parents=True, exist_ok=True)
MAPPING_FILE = DATA_DIR / "mapping.json"
PROCESSED_FILE = DATA_DIR / "processed.json"

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 60 * 1024 * 1024


app.secret_key = os.getenv("SECRET_KEY") or hashlib.sha256(f"iiko|{APP_USER}|{APP_PASSWORD}".encode()).hexdigest()
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  SESSION_COOKIE_SECURE=os.getenv("INSECURE_COOKIES") != "1",
                  PERMANENT_SESSION_LIFETIME=timedelta(days=90))
PUBLIC = ("/login", "/manifest.webmanifest", "/apple-touch-icon.png", "/icon-", "/telegram/")  # telegram защищён секретом в адресе
FAILS = {}


@app.before_request
def require_login():
    if request.path.startswith(PUBLIC) or session.get("ok"):
        return None
    return redirect("/login")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        ip = request.headers.get("X-Forwarded-For", request.remote_addr or "").split(",")[0].strip()
        now = time.time()
        FAILS[ip] = [t for t in FAILS.get(ip, []) if now - t < 600]
        if len(FAILS[ip]) >= 5:
            return render_template_string(LOGIN, error="Слишком много попыток. Подождите 10 минут."), 429
        u, p = request.form.get("user", ""), request.form.get("password", "")
        user_ok = secrets.compare_digest(u.encode(), APP_USER.encode())
        pass_ok = secrets.compare_digest(p.encode(), APP_PASSWORD.encode())
        if user_ok and pass_ok:
            session.clear()
            session["ok"] = True
            session.permanent = True
            return redirect("/")
        FAILS[ip].append(now)
        return render_template_string(LOGIN, error="Неверный логин или пароль."), 401
    return render_template_string(LOGIN)


@app.get("/logout")
def logout():
    session.clear()
    return redirect("/login")


# ---------- установка на экран «Домой» (PWA) ----------
@app.get("/manifest.webmanifest")
def manifest():
    data = {"name": "Накладные iiko", "short_name": "Накладные", "start_url": "/", "scope": "/",
            "display": "standalone", "background_color": "#ffffff", "theme_color": "#1a6fd4",
            "icons": [{"src": "/icon-192.png", "sizes": "192x192", "type": "image/png"},
                      {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png"}]}
    return Response(json.dumps(data, ensure_ascii=False), mimetype="application/manifest+json")


_icons = {}


def make_icon(size):
    s = size * 4  # рисуем крупнее и уменьшаем: края получаются гладкими
    img = Image.new("RGB", (s, s), "#1a6fd4")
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


# ---------- справочники iiko (кэш на 10 минут) ----------
_cache = {"t": 0.0}


def lookups(force=False):
    if force or time.time() - _cache["t"] > 600:
        with core.Iiko() as iiko:
            suppliers = sorted(iiko.suppliers(), key=lambda s: s["name"].lower())
            products = sorted(iiko.products(), key=lambda p: p["name"].lower())
            stores = sorted(iiko.stores(), key=lambda s: (s[1] or "").lower())
        _cache.update(suppliers=suppliers, products=products, stores=stores, t=time.time())
    return _cache


def suggest(name, supplier_id, products, mapping):
    """Подбор товара iiko: (название, статус) где статус ok / guess / none."""
    by_id = {p["id"]: p for p in products}
    pid = mapping.get(f"{supplier_id}|{core.norm(name)}")
    if pid in by_id:
        return by_id[pid]["name"], "ok"
    by_norm = {core.norm(p["name"]): p for p in products}
    for cutoff, status in ((0.92, "ok"), (0.6, "guess")):
        hit = difflib.get_close_matches(core.norm(name), by_norm, n=1, cutoff=cutoff)
        if hit:
            return by_norm[hit[0]]["name"], status
    return "", "none"


def to_num(s):
    return float(str(s).replace(" ", "").replace("\u00a0", "").replace(",", "."))


# ---------- страницы ----------
PAGE = """<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#1a6fd4">
<link rel="manifest" href="/manifest.webmanifest">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="Накладные">
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<title>Накладные → iiko</title>
<style>
body{font-family:system-ui,sans-serif;max-width:1000px;margin:0 auto;padding:max(16px,env(safe-area-inset-top)) max(16px,env(safe-area-inset-right)) max(16px,env(safe-area-inset-bottom)) max(16px,env(safe-area-inset-left));color:#222}
h1{font-size:1.4rem} label{display:block;margin:10px 0 4px;font-weight:600}
input,select,button{font:inherit;padding:8px;border:1px solid #bbb;border-radius:6px;max-width:100%}
button{background:#1a6fd4;color:#fff;border:0;padding:10px 18px;cursor:pointer;margin-top:14px}
table{border-collapse:collapse;width:100%;margin-top:14px} td,th{border-bottom:1px solid #ddd;padding:6px;text-align:left;vertical-align:top}
td input{width:100%;box-sizing:border-box} .num{width:90px}
.err{background:#ffe3e3;padding:10px;border-radius:6px}
.ok{background:#dff5df;padding:10px;border-radius:6px}
.warn{background:#fff4cc;padding:10px;border-radius:6px}
input.guess{background:#fff4cc} input.none{background:#ffd9d9}
.wrap{overflow-x:auto}
</style></head><body>
<h1>Накладные → iiko</h1>
{% if error %}<p class="err">{{ error }}</p>{% endif %}
{% if message %}<p class="ok">{{ message }}</p>{% endif %}
{% for w in warnings or [] %}<p class="warn">{{ w }}</p>{% endfor %}

{% if inv %}
<form method="post" action="/send">
  <label>Поставщик</label>
  <select name="supplier" required>
    {% if not supplier_id %}<option value="">— выберите поставщика (распознано: {{ inv.supplier_name }}) —</option>{% endif %}
    {% for s in suppliers %}<option value="{{ s.id }}" {% if s.id == supplier_id %}selected{% endif %}>{{ s.name }}</option>{% endfor %}
  </select>
  <label>Номер накладной</label><input name="number" value="{{ inv.number or '' }}" required>
  <label>Дата</label><input type="date" name="date" value="{{ inv.date or '' }}" required>
  <label>Склад</label>
  <select name="store" required>
    {% for sid, sname in stores %}<option value="{{ sid }}" {% if sid == store_id %}selected{% endif %}>{{ sname }}</option>{% endfor %}
  </select>
  <div class="wrap"><table>
    <tr><th>В накладной</th><th>Кол-во</th><th>Цена</th><th>Сумма</th><th>Товар в iiko</th><th>Пропустить</th></tr>
    {% for r in rows %}
    <tr>
      <td>{{ r.name }} <small>{{ r.unit or '' }}</small><input type="hidden" name="orig" value="{{ r.name }}"></td>
      <td><input class="num" inputmode="decimal" name="qty" value="{{ r.qty if r.qty is not none else '' }}"></td>
      <td><input class="num" inputmode="decimal" name="price" value="{{ r.price if r.price is not none else '' }}"></td>
      <td><input class="num" inputmode="decimal" name="sum" value="{{ r.sum if r.sum is not none else '' }}"></td>
      <td><input name="product" list="prod" value="{{ r.product }}" class="{{ r.status }}" placeholder="начните вводить название"></td>
      <td><input type="checkbox" name="skip" value="{{ loop.index0 }}" style="width:auto"></td>
    </tr>
    {% endfor %}
  </table></div>
  <datalist id="prod">{% for p in products %}<option value="{{ p.name }}">{% endfor %}</datalist>
  <p><small>Жёлтое поле — товар подобран приблизительно, проверьте. Красное — не найден, выберите вручную.</small></p>
  <button type="submit">Загрузить в iiko</button>
</form>
{% else %}
<form method="post" action="/recognize" enctype="multipart/form-data">
  <label>Фото накладной (если страниц несколько, выберите все сразу)</label>
  <input type="file" name="photos" accept="image/*" multiple required>
  <br><button type="submit">Распознать</button>
</form>
{% endif %}
<p><a href="/">← Новая накладная</a> &nbsp;|&nbsp; <a href="/check">Проверить подключение к iiko</a> &nbsp;|&nbsp; <a href="/logout">Выйти</a></p>
</body></html>"""

HEAD = PAGE.split("<body>")[0] + "<body>"
LOGIN = HEAD + """<h1>Накладные → iiko</h1>
{% if error %}<p class="err">{{ error }}</p>{% endif %}
<form method="post" action="/login">
  <label>Логин</label><input name="user" autocomplete="username" autocapitalize="none" required>
  <label>Пароль</label><input type="password" name="password" autocomplete="current-password" required>
  <br><button type="submit">Войти</button>
</form></body></html>"""


def page(**kw):
    kw.setdefault("inv", None)
    return render_template_string(PAGE, **kw)


@app.get("/")
def index():
    return page()


@app.get("/check")
def check():
    try:
        c = lookups(force=True)
    except Exception as e:
        return page(error=f"Не удалось подключиться к iiko: {e}")
    return page(message=f"Подключение к iiko работает. Найдено: поставщиков — {len(c['suppliers'])}, "
                        f"товаров — {len(c['products'])}, складов — {len(c['stores'])}.")


@app.post("/recognize")
def recognize():
    files = [f for f in request.files.getlist("photos") if f.filename]
    if not files:
        return page(error="Выберите хотя бы одно фото.")
    try:
        with tempfile.TemporaryDirectory() as td:
            paths = []
            for i, f in enumerate(files):
                p = Path(td) / f"{i}.jpg"
                img = ImageOps.exif_transpose(Image.open(f.stream)).convert("RGB")
                img.thumbnail((2200, 2200))
                img.save(p, "JPEG", quality=85)
                paths.append(str(p))
            inv = core.recognize(paths)
        c = lookups()
    except Exception as e:
        return page(error=f"Не удалось обработать фото или подключиться к iiko: {e}")

    inv.setdefault("items", [])
    supplier = core.find_supplier(inv, c["suppliers"])
    supplier_id = supplier["id"] if supplier else ""
    mapping = core.load_json(MAPPING_FILE, {})
    rows = []
    for it in inv["items"]:
        pname, status = suggest(it.get("name", ""), supplier_id, c["products"], mapping)
        rows.append({**it, "product": pname, "status": status})

    warnings = []
    calc = round(sum(i.get("sum") or 0 for i in inv["items"]), 2)
    if inv.get("total") and abs(calc - inv["total"]) > 0.05:
        warnings.append(f"Сумма позиций {calc} не равна итогу накладной {inv['total']}. Сверьте с оригиналом.")
    if any(None in (i.get("qty"), i.get("price"), i.get("sum")) for i in inv["items"]):
        warnings.append("У некоторых позиций не прочитано количество, цена или сумма. Заполните вручную.")
    if not supplier:
        warnings.append("Поставщик не найден в iiko автоматически. Выберите его из списка.")

    return page(inv=inv, rows=rows, warnings=warnings, suppliers=c["suppliers"], supplier_id=supplier_id,
                products=c["products"], stores=c["stores"], store_id=os.getenv("IIKO_STORE_ID", ""))


@app.post("/send")
def send():
    f = request.form
    c = lookups()
    by_name = {p["name"]: p for p in c["products"]}
    by_norm = {core.norm(p["name"]): p for p in c["products"]}
    skip = set(f.getlist("skip"))
    matched, learned, errors = [], {}, []
    cols = zip(f.getlist("orig"), f.getlist("qty"), f.getlist("price"), f.getlist("sum"), f.getlist("product"))
    for i, (orig, qty, price, total, pname) in enumerate(cols):
        if str(i) in skip:
            continue
        p = by_name.get(pname.strip()) or by_norm.get(core.norm(pname))
        if not p:
            errors.append(f"Строка «{orig}»: товар iiko не выбран или не найден.")
            continue
        try:
            it = {"qty": to_num(qty), "price": to_num(price), "sum": to_num(total)}
        except ValueError:
            errors.append(f"Строка «{orig}»: проверьте количество, цену и сумму.")
            continue
        matched.append((it, p["id"]))
        learned[core.norm(orig)] = p["id"]
    if not matched and not errors:
        errors.append("Нет ни одной позиции для загрузки.")
    if errors:
        return page(error=" ".join(errors) + " Вернитесь назад (кнопка «назад» в браузере) и поправьте.")

    ok, msg = finish_import(f["supplier"], f["number"].strip(), f["date"], f["store"], matched, learned)
    return page(message=msg) if ok else page(error=msg)


def finish_import(supplier_id, number, date, store_id, matched, learned):
    """Общая отправка накладной в iiko (для сайта и Telegram-бота). Возвращает (успех, текст)."""
    inv = {"number": number, "date": date}
    processed = core.load_json(PROCESSED_FILE, {})
    dup_key = f"{supplier_id}|{number}|{date}"
    if dup_key in processed:
        return False, f"Накладная №{number} от {date} уже загружалась ({processed[dup_key]})."
    try:
        xml = core.build_xml(inv, matched, supplier_id, store_id)
        with core.Iiko() as iiko:
            r = iiko.import_invoice(xml)
    except Exception as e:
        return False, f"Ошибка связи с iiko: {e}"
    try:
        res = ET.fromstring(r.content)
        valid = (res.findtext("valid") or "").lower() == "true"
        detail = " ".join(filter(None, [res.findtext("errorMessage"), res.findtext("additionalInfo")]))
    except ET.ParseError:
        valid, detail = False, r.text[:500]
    if r.ok and valid:
        processed[dup_key] = datetime.now().strftime("%d.%m.%Y %H:%M")
        core.save_json(PROCESSED_FILE, processed)
        mapping = core.load_json(MAPPING_FILE, {})
        for k, pid in learned.items():
            mapping[f"{supplier_id}|{k}"] = pid
        core.save_json(MAPPING_FILE, mapping)
        return True, f"Накладная №{number} загружена в iiko. Проверьте и проведите её в iiko Office. {detail}"
    return False, f"iiko не принял накладную (HTTP {r.status_code}). {detail}"


# ---------- Telegram ----------
@app.post("/telegram/<token_hash>")
def telegram_webhook(token_hash):
    import tgbot
    if not tgbot.TOKEN or not secrets.compare_digest(token_hash.encode(), tgbot.secret().encode()):
        return "", 403
    update = request.get_json(silent=True) or {}
    threading.Thread(target=tgbot.handle, args=(update, sys.modules[__name__]), daemon=True).start()
    return "", 200  # отвечаем сразу, чтобы Telegram не повторял запрос


@app.get("/telegram-setup")
def telegram_setup():
    import tgbot
    if not tgbot.TOKEN:
        return page(error="Не задана переменная TELEGRAM_TOKEN в настройках Render.")
    url = request.url_root.replace("http://", "https://") + "telegram/" + tgbot.secret()
    res = tgbot.tg("setWebhook", url=url, allowed_updates=["message", "callback_query"])
    if res.get("ok"):
        return page(message="Бот подключён. Откройте его в Telegram и напишите /id.")
    return page(error=f"Telegram не принял настройку: {res}")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
