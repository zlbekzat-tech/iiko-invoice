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
import os
import secrets
import tempfile
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

from flask import Flask, Response, render_template_string, request
from PIL import Image, ImageOps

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


@app.before_request
def require_login():
    a = request.authorization
    ok = a and secrets.compare_digest((a.username or "").encode(), APP_USER.encode()) \
        and secrets.compare_digest((a.password or "").encode(), APP_PASSWORD.encode())
    if not ok:
        return Response("Нужен вход", 401, {"WWW-Authenticate": 'Basic realm="iiko"'})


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
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Накладные → iiko</title>
<style>
body{font-family:system-ui,sans-serif;max-width:1000px;margin:0 auto;padding:16px;color:#222}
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
<p><a href="/">← Новая накладная</a> &nbsp;|&nbsp; <a href="/check">Проверить подключение к iiko</a></p>
</body></html>"""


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

    supplier_id = f["supplier"]
    inv = {"number": f["number"].strip(), "date": f["date"]}
    processed = core.load_json(PROCESSED_FILE, {})
    dup_key = f"{supplier_id}|{inv['number']}|{inv['date']}"
    if dup_key in processed:
        return page(error=f"Накладная №{inv['number']} от {inv['date']} уже загружалась ({processed[dup_key]}).")

    try:
        xml = core.build_xml(inv, matched, supplier_id, f["store"])
        with core.Iiko() as iiko:
            r = iiko.import_invoice(xml)
    except Exception as e:
        return page(error=f"Ошибка связи с iiko: {e}")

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
        return page(message=f"Накладная №{inv['number']} загружена в iiko. Проверьте и проведите её в iiko Office. {detail}")
    return page(error=f"iiko не принял накладную (HTTP {r.status_code}). {detail}")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
