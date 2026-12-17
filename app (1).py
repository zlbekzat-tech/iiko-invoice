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
<meta name="color-scheme" content="light dark">
<link rel="manifest" href="/manifest.webmanifest">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="Накладные">
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<title>Накладные → iiko</title>
<style>
:root{--bg:#f3f5f9;--card:#fff;--text:#1b2430;--muted:#6b7686;--line:#e0e5ee;--brand:#1a6fd4;--field:#fff;
--ok:#1b7f45;--okbg:#e2f4ea;--warn:#8a5a00;--warnbg:#fff2d2;--bad:#b3261e;--badbg:#fde7e5}
@media (prefers-color-scheme:dark){:root{--bg:#0f141b;--card:#18202a;--text:#e8edf3;--muted:#98a4b4;--line:#293442;--brand:#4a93f0;--field:#0f141b;
--ok:#5cd08a;--okbg:#14301f;--warn:#f0c15a;--warnbg:#3a2f12;--bad:#ff8a80;--badbg:#3b1b19}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:16px/1.45 -apple-system,system-ui,"Segoe UI",Roboto,sans-serif;
padding-top:env(safe-area-inset-top)}
.wrap{max-width:680px;margin:0 auto;padding:10px 16px calc(120px + env(safe-area-inset-bottom))}
.top{display:flex;justify-content:space-between;align-items:center;padding:6px 0 14px}
.logo{display:flex;align-items:center;gap:10px;font-weight:700;font-size:18px;color:var(--text);text-decoration:none}
.logo img{width:34px;height:34px;border-radius:9px}
.muted,.top a.muted{color:var(--muted);font-size:14px;text-decoration:none}
.card{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:14px;margin-bottom:12px}
h2{margin:0 0 4px;font-size:20px} p{margin:6px 0}
.f{display:block;font-size:12px;color:var(--muted);font-weight:600;letter-spacing:.02em}
.f input,.f select,input.big,select.big{display:block;margin-top:4px}
input,select,textarea{width:100%;font:inherit;color:var(--text);background:var(--field);border:1px solid var(--line);
border-radius:10px;padding:11px 12px;min-height:46px;-webkit-appearance:none;appearance:none}
select{background-image:linear-gradient(45deg,transparent 50%,var(--muted) 50%),linear-gradient(135deg,var(--muted) 50%,transparent 50%);
background-position:calc(100% - 20px) 20px,calc(100% - 14px) 20px;background-size:6px 6px;background-repeat:no-repeat;padding-right:34px}
input:focus,select:focus{outline:2px solid var(--brand);outline-offset:0}
.row2{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:10px}
.grid3{display:grid;grid-template-columns:1fr 1fr 1.3fr;gap:8px;margin:10px 0}
.btn{display:flex;align-items:center;justify-content:center;gap:8px;width:100%;min-height:52px;border:0;border-radius:14px;
background:var(--brand);color:#fff;font:inherit;font-weight:700;font-size:17px;text-decoration:none;cursor:pointer}
.btn[disabled]{opacity:.45} .btn.ghost{background:transparent;color:var(--brand);border:1px solid var(--line)}
.pick{display:block;text-align:center;border:2px dashed var(--brand);border-radius:16px;padding:30px 16px;cursor:pointer;color:var(--text)}
.pick .ico{font-size:44px;display:block} .pick b{display:block;font-size:18px;margin-top:6px} .pick small{color:var(--muted)}
.thumbs{display:grid;grid-template-columns:repeat(auto-fill,minmax(88px,1fr));gap:8px;margin:12px 0}
.thumbs img{width:100%;aspect-ratio:3/4;object-fit:cover;border-radius:10px;border:1px solid var(--line)}
.note{border-radius:12px;padding:11px 13px;margin-bottom:12px;font-size:15px}
.note.warn{background:var(--warnbg);color:var(--warn)} .note.err{background:var(--badbg);color:var(--bad)} .note.ok{background:var(--okbg);color:var(--ok)}
.result{text-align:center;padding:26px 16px}
.result .big-ico{font-size:52px;line-height:1} .result .btns{display:grid;gap:10px;margin-top:18px}
.item.off{opacity:.45}
.item-head{display:flex;justify-content:space-between;gap:10px;align-items:flex-start}
.item-name{font-weight:700} .item small{color:var(--muted)}
.chip{flex:none;font-size:12px;font-weight:700;border-radius:999px;padding:3px 9px;white-space:nowrap}
.chip.ok{background:var(--okbg);color:var(--ok)} .chip.guess{background:var(--warnbg);color:var(--warn)} .chip.none{background:var(--badbg);color:var(--bad)}
.skip{display:flex;align-items:center;gap:10px;margin-top:10px;color:var(--muted);font-size:14px}
.skip input{width:22px;height:22px;min-height:0;padding:0}
.bar{position:fixed;left:0;right:0;bottom:0;background:var(--card);border-top:1px solid var(--line);
padding:10px 16px calc(10px + env(safe-area-inset-bottom))}
.bar-in{max-width:680px;margin:0 auto;display:flex;align-items:center;gap:14px}
.bar .tot{flex:1;min-width:0} .bar .tot b{font-size:19px;display:block} .bar .tot span{font-size:12px;color:var(--muted)}
.bar .tot span.bad{color:var(--bad);font-weight:700} .bar .btn{width:auto;flex:none;padding:0 22px}
.tips{color:var(--muted);font-size:14px;padding-left:18px;margin:8px 0 0}
.busy{position:fixed;inset:0;background:rgba(10,16,24,.72);display:none;align-items:center;justify-content:center;
flex-direction:column;color:#fff;text-align:center;padding:24px;z-index:9;font-size:18px}
.busy.on{display:flex} .spin{width:46px;height:46px;border:5px solid rgba(255,255,255,.3);border-top-color:#fff;border-radius:50%;
animation:sp 1s linear infinite;margin-bottom:16px} @keyframes sp{to{transform:rotate(360deg)}}
</style></head><body>
<div class="wrap">
<div class="top"><a class="logo" href="/"><img src="/icon-192.png" alt="">Накладные</a><a class="muted" href="/logout">Выйти</a></div>

{% if inv %}
{% for w in warnings or [] %}<div class="note warn">⚠️ {{ w }}</div>{% endfor %}
<form method="post" action="/send" id="send" data-busy="Загружаю накладную в iiko…">
  <div class="card">
    <label class="f">ПОСТАВЩИК
      <select name="supplier" required>
        {% if not supplier_id %}<option value="">Выберите (в накладной: {{ inv.supplier_name }})</option>{% endif %}
        {% for s in suppliers %}<option value="{{ s.id }}" {% if s.id == supplier_id %}selected{% endif %}>{{ s.name }}</option>{% endfor %}
      </select></label>
    <div class="row2">
      <label class="f">НОМЕР<input name="number" value="{{ inv.number or '' }}" required></label>
      <label class="f">ДАТА<input type="date" name="date" value="{{ inv.date or '' }}" required></label>
    </div>
    <label class="f" style="margin-top:10px">СКЛАД
      <select name="store" required>
        {% for sid, sname in stores %}<option value="{{ sid }}" {% if sid == store_id %}selected{% endif %}>{{ sname }}</option>{% endfor %}
      </select></label>
  </div>

  <h2 style="margin:16px 2px 8px">Позиции ({{ rows|length }})</h2>
  {% for r in rows %}
  <div class="card item">
    <div class="item-head">
      <div class="item-name">{{ r.name }}</div>
      <span class="chip {{ r.status }}">{{ {'ok':'✓ найден','guess':'проверьте','none':'выберите'}[r.status] }}</span>
    </div>
    <div class="grid3">
      <label class="f">КОЛ-ВО{% if r.unit %}, {{ r.unit }}{% endif %}<input inputmode="decimal" name="qty" value="{{ r.qty if r.qty is not none else '' }}"></label>
      <label class="f">ЦЕНА<input inputmode="decimal" name="price" value="{{ r.price if r.price is not none else '' }}"></label>
      <label class="f">СУММА<input inputmode="decimal" name="sum" value="{{ r.sum if r.sum is not none else '' }}"></label>
    </div>
    <label class="f">ТОВАР В IIKO
      <input name="product" list="prod" value="{{ r.product }}" placeholder="начните вводить название" autocomplete="off"></label>
    <label class="skip"><input type="checkbox" name="skip" value="{{ loop.index0 }}"> Не загружать эту строку</label>
    <input type="hidden" name="orig" value="{{ r.name }}">
  </div>
  {% endfor %}
  <datalist id="prod">{% for p in products %}<option value="{{ p.name }}">{% endfor %}</datalist>
  <div class="bar"><div class="bar-in">
    <div class="tot"><b id="tot">—</b><span id="hint" data-total="{{ inv.total if inv.total is not none else '' }}">Итого по позициям</span></div>
    <button class="btn" type="submit">Загрузить в iiko</button>
  </div></div>
</form>

{% elif message or error %}
<div class="card result">
  {% if message %}<div class="big-ico">✅</div><h2>Готово</h2><p>{{ message }}</p>
  <div class="btns"><a class="btn" href="/">Следующая накладная</a></div>
  {% else %}<div class="big-ico">⚠️</div><h2>Не получилось</h2><p>{{ error }}</p>
  <div class="btns"><a class="btn" href="javascript:history.back()">Назад</a><a class="btn ghost" href="/">На главную</a></div>{% endif %}
</div>

{% else %}
<form method="post" action="/recognize" enctype="multipart/form-data" id="up" data-busy="Распознаю накладную…<br><small>обычно 10–30 секунд</small>">
  <div class="card">
    <label class="pick" for="photos"><span class="ico">📷</span><b>Сфотографировать накладную</b><small>или выбрать фото из галереи (можно несколько страниц сразу)</small></label>
    <input id="photos" type="file" name="photos" accept="image/*" multiple hidden>
    <div class="thumbs" id="thumbs"></div>
    <button class="btn" id="go" type="submit" disabled>Распознать</button>
  </div>
  <ul class="tips"><li>Снимайте накладную целиком, при хорошем свете</li><li>Без бликов и теней, текст должен читаться</li></ul>
  <p style="margin-top:18px"><a class="muted" href="/check">Проверить подключение к iiko</a></p>
</form>
{% endif %}
</div>

<div class="busy" id="busy"><div class="spin"></div><div id="busyText"></div></div>
<script>
(function(){
  var busy=document.getElementById('busy');
  document.querySelectorAll('form[data-busy]').forEach(function(f){
    f.addEventListener('submit',function(){document.getElementById('busyText').innerHTML=f.dataset.busy;busy.classList.add('on');});
  });
  window.addEventListener('pageshow',function(){busy.classList.remove('on');});
  var ph=document.getElementById('photos');
  if(ph){ph.addEventListener('change',function(){
    var t=document.getElementById('thumbs');t.innerHTML='';
    Array.prototype.forEach.call(ph.files,function(f){var i=new Image();i.src=URL.createObjectURL(f);t.appendChild(i);});
    document.getElementById('go').disabled=!ph.files.length;
  });}
  var names=new Set(Array.prototype.map.call(document.querySelectorAll('#prod option'),function(o){return o.value}));
  function num(v){v=parseFloat(String(v||'').replace(/\\s/g,'').replace(',','.'));return isNaN(v)?0:v}
  function recalc(){
    var tot=0;
    document.querySelectorAll('.item').forEach(function(c){
      var off=c.querySelector('[name=skip]').checked;c.classList.toggle('off',off);
      if(!off)tot+=num(c.querySelector('[name=sum]').value);
    });
    var el=document.getElementById('tot');if(!el)return;
    el.textContent=tot.toFixed(2);
    var h=document.getElementById('hint'),inv=parseFloat(h.dataset.total);
    if(!isNaN(inv)&&Math.abs(inv-tot)>0.05){h.textContent='В накладной: '+inv.toFixed(2)+' — не сходится';h.className='bad';}
    else{h.textContent=isNaN(inv)?'Итого по позициям':'Итого сходится с накладной';h.className='';}
  }
  document.querySelectorAll('.item').forEach(function(c){
    c.addEventListener('input',function(e){
      if(e.target.name==='product'){var ch=c.querySelector('.chip');
        var ok=names.has(e.target.value);ch.className='chip '+(ok?'ok':'none');ch.textContent=ok?'✓ найден':'выберите';}
      recalc();
    });
  });
  recalc();
})();
</script>
</body></html>"""

HEAD = PAGE.split("<body>")[0] + "<body>"
LOGIN = HEAD + """<div class="wrap" style="padding-top:12vh">
<div style="text-align:center;margin-bottom:18px"><img src="/icon-192.png" alt="" width="72" height="72" style="border-radius:18px">
<h2 style="margin-top:12px">Накладные → iiko</h2></div>
{% if error %}<div class="note err">{{ error }}</div>{% endif %}
<form method="post" action="/login" class="card">
  <label class="f">ЛОГИН<input name="user" autocomplete="username" autocapitalize="none" required></label>
  <label class="f" style="margin-top:12px">ПАРОЛЬ<input type="password" name="password" autocomplete="current-password" required></label>
  <button class="btn" type="submit" style="margin-top:16px">Войти</button>
</form></div></body></html>"""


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
