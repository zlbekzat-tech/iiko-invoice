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
import iiko_cloud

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
            "display": "standalone", "background_color": "#f3f6f8", "theme_color": "#12304a",
            "icons": [{"src": "/icon-192.png", "sizes": "192x192", "type": "image/png"},
                      {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png"}]}
    return Response(json.dumps(data, ensure_ascii=False), mimetype="application/manifest+json")


_icons = {}


def make_icon(size):
    s = size * 4  # рисуем крупнее и уменьшаем: края получаются гладкими
    img = Image.new("RGB", (s, s), "#12304a")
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
PAGE = """<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#111827">
<link rel="manifest" href="/manifest.webmanifest"><link rel="apple-touch-icon" href="/apple-touch-icon.png">
<meta name="apple-mobile-web-app-capable" content="yes"><meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="Накладные">
<title>COSTERA · Накладные</title>
<style>
:root{color-scheme:light;--ink:#172033;--muted:#697386;--line:#e5e9f0;--paper:#f4f6fa;--white:#fff;--blue:#315efb;--blue2:#2448d8;--green:#16845b;--red:#b42318;--amber:#9a6700;--shadow:0 12px 36px rgba(24,39,75,.07)}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:15px/1.5 Inter,ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif}
.shell{max-width:1120px;margin:0 auto;padding:32px 28px 48px}
.topbar{display:flex;align-items:center;justify-content:space-between;gap:16px;margin-bottom:28px}
.brand{display:flex;align-items:center;gap:12px}.logo{width:42px;height:42px;border-radius:13px;background:linear-gradient(145deg,#426bff,#2347d9);display:grid;place-items:center;color:#fff;font-weight:800;font-size:20px;box-shadow:0 7px 18px #315efb44}
.brand-title{font-weight:750;letter-spacing:-.03em;font-size:18px}.brand-sub{font-size:12px;color:var(--muted)}
.nav{display:flex;gap:8px;flex-wrap:wrap}.nav a{color:#566176;text-decoration:none;font-size:13px;padding:8px 11px;border-radius:9px}.nav a:hover{background:#e9edf5;color:var(--ink)}
.hero{margin:0 0 20px}.eyebrow{font-size:11px;text-transform:uppercase;letter-spacing:.12em;color:var(--blue);font-weight:800}.hero h1{font-size:clamp(25px,4vw,34px);line-height:1.15;letter-spacing:-.045em;margin:7px 0}.hero p{color:var(--muted);margin:0}
.card{background:var(--white);border:1px solid var(--line);border-radius:18px;padding:24px;box-shadow:var(--shadow);margin:18px 0}
.card-head{display:flex;align-items:flex-start;justify-content:space-between;gap:16px;margin-bottom:18px}.card h2{font-size:17px;letter-spacing:-.02em;margin:0}.sub{font-size:13px;color:var(--muted);margin-top:4px}
label{display:block;font-weight:650;font-size:13px;margin:15px 0 6px;color:#344054}
input,select{font:inherit;color:var(--ink);background:#fff;border:1px solid #d7dce5;border-radius:10px;padding:11px 12px;min-height:44px;width:100%;outline:none;transition:border .15s,box-shadow .15s}
input:focus,select:focus{border-color:var(--blue);box-shadow:0 0 0 3px #315efb1c}
input[type=file]{padding:10px;background:#f9fafc;border-style:dashed}
button{font:inherit;font-weight:700;border:0;border-radius:11px;background:var(--blue);color:#fff;padding:12px 18px;min-height:46px;cursor:pointer;box-shadow:0 5px 12px #315efb2b;transition:background .15s,transform .15s}
button:hover{background:var(--blue2);transform:translateY(-1px)}button:active{transform:translateY(0)}
.primary-row{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-top:20px}
.hint{font-size:12px;color:var(--muted)}
.notice{padding:13px 15px;border-radius:12px;margin:14px 0;font-size:14px;border:1px solid transparent}
.err{background:#fff1f0;border-color:#ffd6d2;color:#912018}.ok{background:#ecfdf3;border-color:#b7ebcd;color:#116044}.warn{background:#fffaeb;border-color:#f5df9b;color:#805b00}
.upload-box{border:1px dashed #cbd3e1;background:#f9fbff;border-radius:14px;padding:22px}
.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:0 18px}
.field-wide{grid-column:1/-1}
.table-wrap{overflow:auto;border:1px solid var(--line);border-radius:12px}
table{border-collapse:separate;border-spacing:0;width:100%;min-width:820px;font-size:13px}
th{background:#f7f8fb;color:#667085;font-size:11px;text-transform:uppercase;letter-spacing:.06em;font-weight:750}
td,th{padding:11px 10px;text-align:left;border-bottom:1px solid var(--line);vertical-align:middle}
tr:last-child td{border-bottom:0}tbody tr:hover{background:#fafbff}
td input{min-width:84px;min-height:39px;padding:8px 9px;border-radius:8px}
td input[name=product]{min-width:190px}.num{width:92px}.item-name{font-weight:650}.item-unit{display:block;color:var(--muted);font-size:11px}
input.guess{background:#fff9e8;border-color:#f1d48a}input.none{background:#fff1f0;border-color:#f2b8b5}
input[type=checkbox]{width:18px;min-height:18px;accent-color:var(--blue);cursor:pointer}
.status-key{display:flex;gap:14px;flex-wrap:wrap;color:var(--muted);font-size:12px;margin-top:12px}.dot{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:5px;background:#e6b94f}.dot.red{background:#e87972}
.footer{display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;color:#8992a3;font-size:12px;margin-top:26px}.footer a{color:#667085;text-decoration:none}.footer a:hover{color:var(--blue)}
@media(max-width:700px){.shell{padding:18px 14px 32px}.topbar{align-items:flex-start;margin-bottom:22px}.nav{justify-content:flex-end}.nav a{padding:7px;font-size:12px}.card{padding:17px;border-radius:15px}.grid{grid-template-columns:1fr}.field-wide{grid-column:auto}.hero h1{font-size:27px}.primary-row button{width:100%}.upload-box{padding:15px}.brand-sub{display:none}}
</style></head><body><main class="shell">
<header class="topbar"><div class="brand"><div class="logo">A</div><div><div class="brand-title">ARNA</div><div class="brand-sub">Управление накладными · iiko</div></div></div>
<nav class="nav"><a href="/check">Проверить iiko</a><a href="/logout">Выйти</a></nav></header>
<section class="hero"><div class="eyebrow">Документы и склад</div><h1>{% if inv %}Проверьте накладную{% else %}Новая накладная{% endif %}</h1><p>{% if inv %}Сверьте распознанные данные и сопоставьте позиции со справочником iiko.{% else %}Загрузите фото документа. Данные распознаются и подготавливаются к проверке.{% endif %}</p></section>
{% if error %}<div class="notice err">{{ error }}</div>{% endif %}
{% if message %}<div class="notice ok">{{ message }}</div>{% endif %}
{% for w in warnings or [] %}<div class="notice warn">{{ w }}</div>{% endfor %}
{% if inv %}
<form method="post" action="/send">
<section class="card"><div class="card-head"><div><h2>Реквизиты документа</h2><div class="sub">Основная информация о поставке</div></div></div>
<div class="grid">
<div><label>Поставщик</label><select name="supplier" required>{% if not supplier_id %}<option value="">Выберите поставщика · распознано: {{ inv.supplier_name }}</option>{% endif %}{% for s in suppliers %}<option value="{{ s.id }}" {% if s.id == supplier_id %}selected{% endif %}>{{ s.name }}</option>{% endfor %}</select></div>
<div><label>Склад</label><select name="store" required>{% for sid, sname in stores %}<option value="{{ sid }}" {% if sid == store_id %}selected{% endif %}>{{ sname }}</option>{% endfor %}</select></div>
<div><label>Номер накладной</label><input name="number" value="{{ inv.number or '' }}" required></div>
<div><label>Дата документа</label><input type="date" name="date" value="{{ inv.date or '' }}" required></div>
</div></section>
<section class="card"><div class="card-head"><div><h2>Состав накладной</h2><div class="sub">Проверьте количество, цену и соответствие товара в iiko</div></div></div>
<div class="table-wrap"><table><thead><tr><th>Позиция в документе</th><th>Кол-во</th><th>Цена</th><th>Сумма</th><th>Номенклатура iiko</th><th>Пропустить</th></tr></thead><tbody>
{% for r in rows %}<tr>
<td><span class="item-name">{{ r.name }}</span><span class="item-unit">{{ r.unit or '' }}</span><input type="hidden" name="orig" value="{{ r.name }}"></td>
<td><input class="num" inputmode="decimal" name="qty" value="{{ r.qty if r.qty is not none else '' }}"></td>
<td><input class="num" inputmode="decimal" name="price" value="{{ r.price if r.price is not none else '' }}"></td>
<td><input class="num" inputmode="decimal" name="sum" value="{{ r.sum if r.sum is not none else '' }}"></td>
<td><input name="product" list="prod" value="{{ r.product }}" class="{{ r.status }}" placeholder="Выберите товар"></td>
<td><input type="checkbox" name="skip" value="{{ loop.index0 }}" aria-label="Пропустить позицию"></td>
</tr>{% endfor %}</tbody></table></div>
<datalist id="prod">{% for p in products %}<option value="{{ p.name }}">{% endfor %}</datalist>
<div class="status-key"><span><i class="dot"></i>Приблизительное совпадение</span><span><i class="dot red"></i>Не найдено, выберите вручную</span><span>Отметьте чекбокс, чтобы исключить строку</span></div>
<div class="primary-row"><button type="submit">Загрузить накладную в iiko</button><span class="hint">Перед отправкой ещё раз проверьте реквизиты и позиции.</span></div>
</section></form>
{% else %}
<section class="card"><div class="card-head"><div><h2>Загрузить документ</h2><div class="sub">Поддерживаются фото с телефона и несколько страниц одной накладной</div></div></div>
<form method="post" action="/recognize" enctype="multipart/form-data"><div class="upload-box"><label for="photos">Фотографии накладной</label><input id="photos" type="file" name="photos" accept="image/*" multiple required><div class="hint" style="margin-top:9px">Можно выбрать сразу несколько изображений. Для точного распознавания снимайте документ целиком, без бликов.</div></div><div class="primary-row"><button type="submit">Распознать накладную</button><span class="hint">После распознавания данные можно будет отредактировать.</span></div></form>
</section>{% endif %}
<footer class="footer"><span>ARNA · Накладные для iiko</span><span><a href="/">Новая накладная</a> · <a href="/check">Статус подключения</a></span></footer>
</main></body></html>"""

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
    return redirect("/desk")


@app.get("/invoices")
def invoices():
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




MANAGER_PAGE = """<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>COSTERA · Кабинет</title><style>
*{box-sizing:border-box}body{margin:0;background:#f3f5f8;color:#172033;font:15px/1.45 Inter,system-ui,sans-serif}.wrap{max-width:1120px;margin:auto;padding:30px 20px 60px}.head{display:flex;justify-content:space-between;align-items:center;margin-bottom:44px;padding:15px 19px;background:#fff;border:1px solid #e4eaf1;border-radius:20px;box-shadow:0 8px 26px #142b4a0b}.brand{font-size:22px;font-weight:850;display:flex;align-items:center;gap:10px;letter-spacing:-.04em}.brand b{display:grid;place-items:center;width:38px;height:38px;border-radius:13px;background:#12304a;color:#fff;font-size:19px;box-shadow:inset 0 -3px 0 #18a6a0}.muted{color:#77869a;font-size:13px}.eyebrow{font-size:11px;letter-spacing:.16em;text-transform:uppercase;color:#139b96;font-weight:850;text-align:center}h1{font-size:clamp(30px,5vw,44px);letter-spacing:-.05em;margin:8px 0;text-align:center}.intro{color:#77869a;margin:0 0 30px;text-align:center}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}.tile{display:block;padding:25px;background:#fff;border:1px solid #e4eaf1;border-radius:20px;text-decoration:none;color:inherit;min-height:160px;transition:.18s;box-shadow:0 8px 26px #142b4a08}.tile:hover{transform:translateY(-3px);border-color:#a8d9d6;box-shadow:0 14px 32px #142b4a12}.tile h2{font-size:18px;margin:14px 0 5px}.tile p{font-size:13px;color:#77869a;margin:0}.symbol{width:44px;height:44px;border-radius:14px;background:#e7f5f3;color:#118f8a;display:grid;place-items:center;font-size:21px;font-weight:800}.actions{display:flex;gap:14px}.actions a,.back{color:#118f8a;text-decoration:none;font-size:13px;font-weight:750}@media(max-width:600px){.grid{grid-template-columns:1fr}.wrap{padding:20px 14px}}
.brand-lockup{display:inline-flex;align-items:center;gap:11px;text-decoration:none;color:#172b3d}.brand-mark{display:inline-grid;place-items:center;width:42px;height:42px;padding:7px;border-radius:13px;background:#102536;box-shadow:0 5px 16px #1025361c}.brand-mark svg{width:100%;height:100%;display:block}.brand-name{font-size:21px;font-weight:850;letter-spacing:.075em}.site-head{display:flex;align-items:center;justify-content:space-between;gap:18px;padding:13px 17px;margin-bottom:34px;background:#fff;border:1px solid #e4eaf0;border-radius:17px;box-shadow:0 8px 24px #1025360a}.site-head nav{display:flex;gap:18px;align-items:center;flex-wrap:wrap}.site-head nav a{color:#526779;text-decoration:none;font-size:13px;font-weight:650}.site-head nav a:hover{color:#079b91}h1{font-weight:780;letter-spacing:-.045em}h2{letter-spacing:-.02em}button,.button{background:#0e9e95!important;border-radius:10px!important;box-shadow:0 5px 13px #0e9e9520;transition:transform .16s,filter .16s}button:hover,.button:hover{transform:translateY(-1px);filter:brightness(.96)}input,select,textarea{border-radius:10px!important;border-color:#dce5e9!important}a{transition:color .15s} .card,.metric,.tile{box-shadow:0 8px 26px #10253608!important;border-radius:17px!important;border-color:#e3eaee!important}@media(max-width:620px){.site-head{align-items:flex-start;flex-direction:column;margin-bottom:25px}.site-head nav{gap:14px}.brand-name{font-size:19px}}</style></head><body><main class="wrap"><header class="head site-head"><div><div class="brand-lockup"><span class="brand-mark"><svg viewBox="0 0 64 64" aria-hidden="true"><path d="M32 4 55 18 32 32 9 18Z" fill="#F7FAFC"/><path d="m9 24 23 14 23-14v12L32 50 9 36Z" fill="#16B6A7"/><path d="m9 42 23 14 23-14v9L32 64 9 51Z" fill="#F7FAFC"/></svg></span><span class="brand-name">COSTERA</span></div><div class="muted">Финансы · Аналитика · Операции ресторана</div></div><nav class="actions"><a href="/invoices">Накладные</a><a href="/logout">Выйти</a></nav></header><div class="eyebrow">RESTAURANT MANAGEMENT</div><h1>Управление рестораном. В одной системе.</h1><p class="intro">Операции, финансы и аналитика без лишней сложности.</p><section class="grid">
<a class="tile" href="/finance"><div class="symbol">◈</div><h2>Финансы и план счетов</h2><p>Статьи ДДС, финансовые счета и план счетов из iiko.</p></a>
<a class="tile" href="/cash-shifts"><div class="symbol">◷</div><h2>Кассовые смены</h2><p>Работа с закрытыми сменами и их приёмом.</p></a>
<a class="tile" href="/analytics"><div class="symbol">⌁</div><h2>Аналитика</h2><p>Продажи и показатели заведения.</p></a>
<a class="tile" href="/invoices"><div class="symbol">▧</div><h2>Приходные накладные</h2><p>Распознавание, проверка и загрузка в iiko.</p></a>
</section></main></body></html>"""


FINANCE_PAGE = """<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>COSTERA · Финансы</title><style>
*{box-sizing:border-box}body{margin:0;background:#f3f6f8;color:#142b43;font:14px/1.5 Inter,system-ui,sans-serif}.wrap{max-width:1120px;margin:auto;padding:22px 16px 55px}.back{color:#118f8a;text-decoration:none;font-weight:700}h1{font-size:32px;letter-spacing:-.04em;margin:22px 0 3px;text-align:center}h2{text-align:center}button{transition:.18s;box-shadow:0 5px 12px #118f8a22}button:hover{transform:translateY(-1px);filter:brightness(.96)}.back:hover,a:hover{filter:brightness(.85)}.muted{color:#77869a}.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin:18px 0}.metric,.card{background:white;border:1px solid #e3eaf0;border-radius:16px;padding:17px}.metric small{color:#77869a}.metric strong{display:block;font-size:25px;letter-spacing:-.04em;margin-top:7px}.card{margin:14px 0}.card h2{font-size:16px;margin:0 0 14px}.row{display:flex;gap:9px;flex-wrap:wrap;align-items:end}.field{flex:1;min-width:130px}label{display:block;font-size:12px;color:#667085;margin:0 0 5px}input,select{width:100%;padding:10px;border:1px solid #d8e3e9;border-radius:9px;font:inherit;background:white}button{border:0;background:#118f8a;color:white;padding:10px 14px;border-radius:9px;font-weight:700;cursor:pointer}.secondary{background:#e7f5f3;color:#118f8a}.danger{background:#fff1f0;color:#b42318}.table{overflow:auto}table{border-collapse:collapse;width:100%;min-width:650px}th,td{text-align:left;padding:10px 8px;border-bottom:1px solid #edf0f4;vertical-align:middle}th{font-size:11px;text-transform:uppercase;color:#77869a}td{font-size:13px}td input,td select{min-width:90px;padding:7px}.empty{color:#77869a}.err{padding:12px;background:#fff1f0;color:#912018;border-radius:10px;margin:12px 0}.ok{padding:12px;background:#ecfdf3;color:#116044;border-radius:10px;margin:12px 0}.edit{display:flex;gap:6px;align-items:center}.edit input{min-width:100px}@media(max-width:650px){.grid{grid-template-columns:1fr}.wrap{padding:18px 12px}}
</style></head><body><main class="wrap"><a class="back" href="/manager">← Кабинет</a><div style="text-align:center;margin:8px 0 24px"><div class="brand-lockup"><span class="brand-mark"><svg viewBox="0 0 64 64" aria-hidden="true"><path d="M32 4 55 18 32 32 9 18Z" fill="#F7FAFC"/><path d="m9 24 23 14 23-14v12L32 50 9 36Z" fill="#16B6A7"/><path d="m9 42 23 14 23-14v9L32 64 9 51Z" fill="#F7FAFC"/></svg></span><span class="brand-name">COSTERA</span></div><h1>Финансы</h1><p class="muted">Остатки, движения и справочники iiko.</p></div><p><a href="/finance-documents" style="color:#118f8a;font-weight:700">Открыть финансовые документы →</a></p>{% if error %}<div class="err">{{ error }}</div>{% endif %}{% if message %}<div class="ok">{{ message }}</div>{% endif %}
<form class="card row" method="get"><div class="field"><label>Начало периода</label><input type="date" name="from" value="{{ date_from }}"></div><div class="field"><label>Конец периода</label><input type="date" name="to" value="{{ date_to }}"></div><div class="field"><label>Остаток на дату</label><input type="date" name="balance_at" value="{{ balance_at }}"></div><button>Применить</button></form>
<div class="grid"><div class="metric"><small>Входящий остаток за период</small><strong>{{ "%.2f"|format(opening) if opening is not none else "—" }} ₸</strong></div><div class="metric"><small>Изменение за период</small><strong>{{ "%.2f"|format(change) if change is not none else "—" }} ₸</strong></div><div class="metric"><small>Остаток на {{ balance_at }}</small><strong>{{ "%.2f"|format(balance_total) if balance_total is not none else "—" }} ₸</strong></div></div>
<section class="card"><h2>Движение по счетам</h2>{% if postings %}<div class="table"><table><tr><th>Счёт</th><th>Входящий остаток</th><th>Изменение</th><th>Операций</th></tr>{% for p in postings %}<tr><td>{{ p.accountName or p.accountId or "Счёт" }}</td><td>{{ "%.2f"|format(p.openingBalanceAmount or 0) }}</td><td>{{ "%.2f"|format(p.periodChangeAmount or 0) }}</td><td>{{ p.postings|length if p.postings else 0 }}</td></tr>{% endfor %}</table></div>{% else %}<p class="empty">Нет движений за выбранный период или API не вернул данные.</p>{% endif %}</section>
<section class="card"><h2>Статьи движения денежных средств</h2><form method="post" action="/finance/category/save" class="row"><input type="hidden" name="id" value=""><div class="field"><label>Название новой статьи</label><input name="name" required></div><div class="field"><label>Код</label><input name="code" required></div><div class="field"><label>Тип</label><select name="type"><option>FINANCE</option><option>OPERATIONAL</option><option>INVESTMENT</option></select></div><button>Добавить статью</button></form>
{% if categories %}<div class="table"><table><tr><th>Название / код</th><th>Тип</th><th>Действия</th></tr>{% for x in categories %}<tr><td><form class="edit" method="post" action="/finance/category/save"><input type="hidden" name="id" value="{{ x.id }}"><input name="name" value="{{ x.name }}" required><input name="code" value="{{ x.code or '' }}" required></td><td><select name="type"><option value="FINANCE" {% if x.type=="FINANCE" %}selected{% endif %}>FINANCE</option><option value="OPERATIONAL" {% if x.type=="OPERATIONAL" %}selected{% endif %}>OPERATIONAL</option><option value="INVESTMENT" {% if x.type=="INVESTMENT" %}selected{% endif %}>INVESTMENT</option></select></td><td><button class="secondary">Сохранить</button></form> <form method="post" action="/finance/category/delete" style="display:inline" onsubmit="return confirm('Удалить статью?')"><input type="hidden" name="id" value="{{ x.id }}"><button class="danger">Удалить</button></form></td></tr>{% endfor %}</table></div>{% else %}<p class="empty">Нет статей ДДС.</p>{% endif %}</section>
<section class="card"><h2>Финансовые счета</h2><form method="post" action="/finance/account/save" class="row"><div class="field"><label>Название</label><input name="name" required></div><div class="field"><label>Тип счёта</label><input name="type" placeholder="cash" required></div><div class="field"><label>Начальный остаток</label><input name="startBalanceSum" type="number" step="0.01" value="0"></div><div class="field"><label>Дата остатка</label><input name="startBalanceDate" type="date" value="{{ balance_at }}"></div><div class="field"><label>Описание</label><input name="description"></div><button>Создать счёт</button></form>
{% if accounts %}<div class="table"><table><tr><th>Название</th><th>Тип</th><th>Начальный остаток</th><th>Дата</th><th></th></tr>{% for x in accounts %}<tr><td><form class="edit" method="post" action="/finance/account/save"><input type="hidden" name="id" value="{{ x.id }}"><input name="name" value="{{ x.name }}" required></td><td><input name="type" value="{{ x.type }}" required></td><td><input name="startBalanceSum" type="number" step="0.01" value="{{ x.startBalanceSum or 0 }}"></td><td><input name="startBalanceDate" type="date" value="{{ x.startBalanceDate or balance_at }}"></td><td><input name="description" value="{{ x.description or '' }}"><button class="secondary">Сохранить</button></form></td></tr>{% endfor %}</table></div>{% else %}<p class="empty">Нет финансовых счетов.</p>{% endif %}</section>
<section class="card"><h2>План счетов</h2>{% if chart %}<div class="table"><table><tr><th>Код</th><th>Название</th><th>Группа</th><th>Тип</th></tr>{% for x in chart %}<tr><td>{{ x.code or "—" }}</td><td>{{ x.name or "—" }}</td><td>{{ x.accountGroup or "—" }}</td><td>{{ x.accountType or "—" }}</td></tr>{% endfor %}</table></div>{% else %}<p class="empty">План счетов недоступен.</p>{% endif %}</section></main></body></html>"""


@app.get("/manager")
def manager():
    return redirect("/desk")


@app.get("/finance")
def finance():
    from datetime import date
    date_from = request.args.get("from") or date.today().replace(day=1).isoformat()
    date_to = request.args.get("to") or date.today().isoformat()
    balance_at = request.args.get("balance_at") or date_to
    try:
        orgs = iiko_cloud.organizations()
        org_id = orgs[0].get("id") if orgs else None
        if not org_id:
            raise RuntimeError("iiko Cloud не вернул организацию.")
        categories = iiko_cloud.finance_list("categories")
        accounts = iiko_cloud.finance_list("accounts")
        chart = iiko_cloud.finance_list("chart")
        # iiko account-posting endpoint requires a valid account UUID.
        # Query each account separately instead of sending an empty accountId.
        postings = []
        for account in accounts:
            account_id = account.get("id") if isinstance(account, dict) else None
            if not account_id:
                continue
            raw = iiko_cloud.finance_report("postings", org_id, date_from, date_to, account_id=account_id)
            rows = raw if isinstance(raw, list) else raw.get("items", raw.get("postings", [])) if isinstance(raw, dict) else []
            if isinstance(raw, dict) and ("openingBalanceAmount" in raw or "periodChangeAmount" in raw):
                rows = [{**raw, "accountName": account.get("name") or "Счёт", "accountId": account_id}]
            for row in rows:
                if isinstance(row, dict):
                    row.setdefault("accountName", account.get("name") or "Счёт")
                    row.setdefault("accountId", account_id)
                    postings.append(row)
        balance = iiko_cloud.finance_report("balance", org_id, balance_at=balance_at)
        if isinstance(balance, dict):
            balances = balance.get("items", balance.get("accounts", balance.get("balanceSheet", [])))
        else:
            balances = balance if isinstance(balance, list) else []
        opening = sum(float(x.get("openingBalanceAmount") or 0) for x in postings if isinstance(x, dict)) if postings else None
        change = sum(float(x.get("periodChangeAmount") or 0) for x in postings if isinstance(x, dict)) if postings else None
        balance_total = sum(float(x.get("balance") or x.get("balanceAmount") or x.get("amount") or 0) for x in balances if isinstance(x, dict)) if balances else None
        return render_template_string(FINANCE_PAGE, categories=categories, accounts=accounts, chart=chart, postings=postings, opening=opening, change=change, balance_total=balance_total, date_from=date_from, date_to=date_to, balance_at=balance_at)
    except Exception as e:
        return render_template_string(FINANCE_PAGE, categories=[], accounts=[], chart=[], postings=[], opening=None, change=None, balance_total=None, date_from=date_from, date_to=date_to, balance_at=balance_at, error=f"Ошибка загрузки iiko: {e}")


@app.post("/finance/category/save")
def finance_category_save():
    f = request.form
    payload = {"name": f.get("name", "").strip(), "code": f.get("code", "").strip(), "type": f.get("type", "FINANCE")}
    if f.get("id"):
        payload["id"] = f.get("id")
        action = "update"
    else:
        action = "create"
    try:
        iiko_cloud.finance_write("categories", action, payload)
        return redirect("/finance")
    except Exception as e:
        return redirect("/finance?error=" + str(e))


@app.post("/finance/category/delete")
def finance_category_delete():
    try:
        iiko_cloud.finance_write("categories", "delete", {"id": request.form.get("id", "")})
        return redirect("/finance")
    except Exception as e:
        return redirect("/finance?error=" + str(e))


@app.post("/finance/account/save")
def finance_account_save():
    f = request.form
    payload = {"name": f.get("name", "").strip(), "type": f.get("type", "").strip(), "description": f.get("description", "").strip(), "startBalanceDate": f.get("startBalanceDate"), "startBalanceSum": float(f.get("startBalanceSum") or 0)}
    action = "create"
    if f.get("id"):
        payload["id"] = f.get("id")
        action = "update"
    try:
        iiko_cloud.finance_write("accounts", action, payload)
        return redirect("/finance")
    except Exception as e:
        return redirect("/finance?error=" + str(e))


import db
import desk
import shifts
import ui

db.init()
shifts.register(app, core)
desk.register(app, core)


@app.after_request
def add_tabbar(resp):
    """Нижняя панель навигации для телефона на всех страницах (в том числе старых)."""
    if (resp.mimetype == "text/html" and session.get("ok") and not request.path.startswith(("/login", "/telegram"))
            and not resp.direct_passthrough):
        body = resp.get_data(as_text=True)
        if "data-tabbar" not in body and "</body>" in body:
            resp.set_data(body.replace("</body>", ui.tabbar(request.path) + "</body>", 1))
    return resp



@app.get("/cloud-check")
def cloud_check():
    try:
        orgs = iiko_cloud.organizations()
        if not orgs:
            return page(error="Авторизация Cloud API прошла, но список организаций пуст. Проверьте доступ API-ключа в iikoWeb.")
        names = [str(o.get("name") or o.get("id") or "Без названия") for o in orgs]
        return page(message="Cloud API подключён. Доступные организации: " + ", ".join(names))
    except Exception as e:
        return page(error=f"Cloud API: {e}")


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
