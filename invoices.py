"""Накладные: фото -> распознавание Claude -> проверка -> приходная накладная в iiko."""
import hashlib
import tenant
import json
import re
import os
import tempfile
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

from flask import request
from PIL import Image, ImageOps

try:  # фото с iPhone (HEIC)
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError:
    pass

import db
import dups
import match
import ui
import units

core = None
_caches = {}  # заведение -> справочники iiko
PRICE_ALERT = 10.0  # % изменения цены, после которого показываем предупреждение

UPLOAD = """<div class="ph"><h1>Накладные</h1></div>
<nav class="tabseg big"><a href="/invoices">Все накладные</a><a class="on" href="/invoices/new">Новая накладная</a></nav>
{% if error %}<div class="note err">{{ error }}</div>{% endif %}
""" + ui.uploader("/recognize", "Читаю накладную…<br><small>обычно 10–30 секунд</small>", "/manual", "Ввести накладную вручную") + """"""

REVIEW = """<div class="ph"><h1>Проверьте накладную</h1><p>Исправьте, если что-то прочиталось неверно, и выберите товар iiko для каждой позиции.</p></div>
{% if dup %}<div class="note err">Накладная №{{ inv.number }} от этого поставщика уже загружалась. Если она есть в iiko, повторная загрузка будет заблокирована.</div>{% endif %}
{% for w in warnings %}<div class="note warn">{{ w }}</div>{% endfor %}
<form method="post" action="/send" data-busy="Загружаю накладную в iiko…">{{ csrf() }}<input type="hidden" name="inv_supplier" value="{{ inv.supplier_name or '' }}">
<div class="card"><label>Поставщик<select name="supplier" required>{% if not supplier_id %}<option value="">Выберите (в накладной: {{ inv.supplier_name }})</option>{% endif %}
{% for s in suppliers %}<option value="{{ s.id }}" {{ 'selected' if s.id == supplier_id }}>{{ s.name }}</option>{% endfor %}</select></label>
<div class="row" style="margin-top:12px"><label>Номер<input name="number" value="{{ inv.number or '' }}" placeholder="Авто"></label>
<label>Дата<input type="date" name="date" value="{{ inv.date or '' }}" required></label></div>
<label style="margin-top:12px">Склад<select name="store" required>{% for sid, sname in stores %}<option value="{{ sid }}" {{ 'selected' if sid == store_id }}>{{ sname }}</option>{% endfor %}</select></label>
<label style="display:flex;flex-direction:row;align-items:center;gap:10px;margin-top:14px;font-size:14px;font-weight:500;text-transform:none;letter-spacing:0;color:#151515"><input type="checkbox" name="multi_store" value="1" id="multi">Разные склады для товаров</label></div>
<h2 style="margin:18px 2px 10px">Позиции ({{ rows|length }})</h2>
{% for r in rows %}<div class="card item" data-unit="{{ r.unit or '' }}" data-iiko="{{ r.iiko_unit }}" data-last="{{ r.last or '' }}"><div class="sh"><b style="font-size:16px">{{ r.name }}</b>
<span class="pill chip-s {{ {'ok':'ok','guess':'warn','none':'bad'}[r.status] }}">{{ {'ok':'найден','guess':'проверьте','none':'выберите'}[r.status] }}</span></div>
<div class="delta" style="margin-top:6px" data-alert="{{ alert }}">{% if r.delta is not none and (r.delta >= alert or r.delta <= -alert) %}<span class="pill warn">Цена {{ '+' if r.delta > 0 }}{{ r.delta|round(1) }}% к прошлой закупке ({{ r.last|money }})</span>{% endif %}</div>
<div style="display:grid;grid-template-columns:1fr 1fr 1.3fr;gap:8px;margin:12px 0">
<label>Кол-во{% if r.unit %}, {{ r.unit }}{% endif %}<input inputmode="decimal" name="qty" value="{{ r.qty if r.qty is not none else '' }}"></label>
<label><span class="price-l">Цена{% if r.unit or r.iiko_unit %} за {{ r.unit or r.iiko_unit }}{% endif %}</span><input inputmode="decimal" name="price" value="{{ r.price if r.price is not none else '' }}"></label>
<label>Сумма<input inputmode="decimal" name="sum" value="{{ r.sum if r.sum is not none else '' }}"></label></div>
<input type="hidden" name="unit" value="{{ r.unit or '' }}">
<div class="conv" style="margin-bottom:12px" hidden><label><span class="conv-q"></span><input inputmode="decimal" name="factor" value="{{ r.factor if r.factor is not none else '' }}"></label>
<small class="muted conv-note">{{ r.note }}</small><div><b class="conv-out"></b></div></div>
<label>Товар в iiko<input name="product" list="prod" value="{{ r.product }}" placeholder="Выберите товар" autocomplete="off"></label>
{% if r.why %}<small class="muted">{{ r.why }}</small>{% endif %}
<label style="display:flex;align-items:center;gap:10px;margin-top:12px;font-weight:500"><input type="checkbox" name="skip" value="{{ loop.index0 }}" style="width:22px;height:22px;min-height:0;margin:0">Не загружать эту строку</label>
<label class="item-store" style="margin-top:10px" hidden>Склад<select name="item_store">{% for sid, sname in stores %}<option value="{{ sid }}">{{ sname }}</option>{% endfor %}</select></label>
<input type="hidden" name="orig" value="{{ r.name }}"></div>{% endfor %}
<datalist id="prod">{% for p in products %}<option value="{{ p.name }}" data-unit="{{ p.unit }}">{% endfor %}</datalist>
<div class="actionbar"><div class="tot"><b id="tot">—</b><span id="hint" data-total="{{ inv.total if inv.total is not none else '' }}">Итого по позициям</span></div>
<button class="btn" type="submit">Загрузить в iiko</button></div></form>
<script>(function(){var names=new Set(Array.prototype.map.call(document.querySelectorAll('#prod option'),function(o){return o.value}));
var iikoUnit={};document.querySelectorAll('#prod option').forEach(function(o){iikoUnit[o.value]=o.dataset.unit||''});
var alias={'штука':'шт','штук':'шт','штуки':'шт','pcs':'шт','дана':'шт','бут':'шт','бутылка':'шт','бутылок':'шт','бутылки':'шт','бан':'шт','банка':'шт','банок':'шт','банки':'шт','kg':'кг','килограмм':'кг','гр':'г','грамм':'г','литр':'л','литров':'л','l':'л','дм3':'л','ml':'мл','кега':'кег','кегов':'кег','кеги':'кег','упак':'уп','упаковка':'уп','упаковок':'уп'};
function un(s){s=String(s||'').trim().toLowerCase().replace(/\\.+$/,'');return alias[s]||s}
function conv(c){var a=c.dataset.unit,b=c.dataset.iiko,need=!!(un(a)&&un(b)&&un(a)!==un(b)),box=c.querySelector('.conv'),k=1,q=num(c.querySelector('[name=qty]').value);
box.hidden=!need;if(need){k=num(c.querySelector('[name=factor]').value);box.querySelector('.conv-q').textContent='Сколько '+b+' в одной единице «'+a+'»';
box.querySelector('.conv-out').textContent=k&&q?'В iiko: '+(+(q*k).toFixed(3))+' '+b+' по '+(num(c.querySelector('[name=sum]').value)/(q*k)).toFixed(2):'Впишите, иначе не загрузится';}
var d=c.querySelector('.delta'),last=parseFloat(c.dataset.last),price=num(c.querySelector('[name=price]').value),p=k?price/k:0,x=last>0&&p?(p-last)/last*100:0;d.textContent='';
if(Math.abs(x)>=parseFloat(d.dataset.alert)){var s=document.createElement('span');s.className='pill warn';s.textContent='Цена '+(x>0?'+':'')+x.toFixed(1)+'% к прошлой закупке ('+last.toFixed(2)+')';d.appendChild(s);}}
function num(v){v=parseFloat(String(v||'').replace(/\\s/g,'').replace(',','.'));return isNaN(v)?0:v}
function recalc(){var t=0;document.querySelectorAll('.item').forEach(function(c){conv(c);var off=c.querySelector('[name=skip]').checked;c.style.opacity=off?.45:1;
if(!off)t+=num(c.querySelector('[name=sum]').value);});document.getElementById('tot').textContent=t.toFixed(2);
var h=document.getElementById('hint'),inv=parseFloat(h.dataset.total);
if(!isNaN(inv)&&Math.abs(inv-t)>0.05){h.textContent='В накладной: '+inv.toFixed(2)+' — не сходится';h.className='bad';}
else{h.textContent=isNaN(inv)?'Итого по позициям':'Итого сходится с накладной';h.className='';}}
function auto(c,n){var q=num(c.querySelector('[name=qty]').value),p=num(c.querySelector('[name=price]').value);
if((n==='qty'||n==='price')&&q&&p)c.querySelector('[name=sum]').value=Math.round(q*p*100)/100;}
document.querySelectorAll('.item').forEach(function(c){c.addEventListener('input',function(e){auto(c,e.target.name);if(e.target.name==='factor')c.querySelector('.conv-note').textContent='';
if(e.target.name==='product'){var u=iikoUnit[e.target.value]||'';if(!c.dataset.unit)c.querySelector('.price-l').textContent=u?'Цена за '+u:'Цена';if(u!==c.dataset.iiko){c.dataset.iiko=u;c.dataset.last='';c.querySelector('[name=factor]').value='';c.querySelector('.conv-note').textContent='';}var ch=c.querySelector('.chip-s'),ok=names.has(e.target.value);
ch.className='pill chip-s '+(ok?'ok':'bad');ch.textContent=ok?'найден':'выберите';}recalc();});});recalc();})();</script>
<script>(function(){var m=document.getElementById('multi');window.syncStores=function(){var main=document.querySelector('select[name=store]');main.closest('label').hidden=m.checked;main.required=!m.checked;
document.querySelectorAll('.item-store').forEach(function(l){var s=l.querySelector('select');if(l.hidden&&m.checked){s.value=main.value;s.dispatchEvent(new Event('change'));}l.hidden=!m.checked;});};
m.addEventListener('change',window.syncStores);})();</script>"""

CONFIRM = """<div class="ph"><h1>Похоже на дубль</h1><p>Накладная ещё не загружена в iiko.</p></div>
{% for w in found %}<div class="note warn">{{ w }}</div>{% endfor %}
<form method="post" action="/send" data-busy="Загружаю накладную в iiko…">{% for k, v in fields %}<input type="hidden" name="{{ k }}" value="{{ v }}">{% endfor %}
<input type="hidden" name="dup_ok" value="1">
<div style="display:grid;gap:10px;margin-top:18px"><a class="btn" href="javascript:history.back()">Назад, не загружать</a>
<button class="btn sec" type="submit">Это не дубль, загрузить</button></div></form>"""

RESULT = """<div class="card" style="text-align:center;padding:30px 16px"><div style="font-size:54px;line-height:1">{{ mark(ok, 64) }}</div>
<h2 style="margin-top:12px;font-size:21px">{{ 'Готово' if ok else 'Не получилось' }}</h2><p>{{ message }}</p>
<div style="display:grid;gap:10px;margin-top:18px"><a class="btn" href="/invoices/new">{{ 'Следующая накладная' if ok else 'К накладным' }}</a>
{% if not ok %}<a class="btn sec" href="javascript:history.back()">Назад и исправить</a>{% endif %}</div></div>"""


def lookups(force=False):
    _cache = _caches.setdefault(tenant.key(), {"t": 0.0})
    if force or time.time() - _cache["t"] > 600:
        with core.Iiko() as iiko:
            suppliers = sorted((s for s in iiko.suppliers() if s["name"].strip()),  # безымянные дают пустые строки в списке
                               key=lambda s: s["name"].strip().lower())
            stock = sorted(iiko.products(("GOODS", "PREPARED")), key=lambda p: p["name"].lower())
            products = [p for p in stock if p["type"] == "GOODS"]  # в накладных только товары
            stores = sorted(iiko.stores(), key=lambda s: (s[1] or "").lower())
            try:
                names = iiko.units()
            except Exception as e:
                print(f"UNITS error: {type(e).__name__}", flush=True)
                names = {}
        for p in stock:
            p["unit"] = names.get(p.get("unit_id"), "")
        _cache.update(suppliers=suppliers, products=products, stock=stock, stores=stores, t=time.time())
    return _cache


def parse_pasted(text):
    """Накладная из ответа любого ИИ-чата: берёт JSON из текста (допускает ```json и пояснения вокруг)."""
    t = re.sub(r"```(?:json)?", "", text or "").strip()
    i, j = t.find("{"), t.rfind("}")
    if i < 0 or j <= i:
        raise ValueError("в ответе не найден JSON (текст в фигурных скобках)")
    data = json.loads(t[i:j + 1])

    def num(v):
        if v in (None, ""):
            return None
        try:
            return float(str(v).replace(" ", "").replace("\u00a0", "").replace(",", "."))
        except ValueError:
            return None

    d = str(data.get("date") or "").strip()
    m = re.match(r"^(\d{1,2})[./-](\d{1,2})[./-](\d{4})$", d)
    if m:
        d = f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
    items = []
    for it in data.get("items") or []:
        if not isinstance(it, dict) or not str(it.get("name") or "").strip():
            continue
        qty, price, total = num(it.get("qty")), num(it.get("price")), num(it.get("sum"))
        if total is None and qty is not None and price is not None:
            total = round(qty * price, 2)
        if price is None and qty and total is not None:
            price = round(total / qty, 4)
        items.append({"name": str(it["name"]).strip(), "unit": str(it.get("unit") or "").strip(), "qty": qty, "price": price, "sum": total})
    if not items:
        raise ValueError("в накладной нет ни одной позиции")
    return {"supplier_name": str(data.get("supplier_name") or ""), "supplier_inn": str(data.get("supplier_inn") or "") or None,
            "number": str(data.get("number") or "").strip(), "date": d, "total": num(data.get("total")), "items": items}


def auto_number(supplier_id, date_, matched):
    """Номер, если в документе его нет: БН-дата-код. Код считается из содержимого, поэтому
    повторная загрузка той же накладной получит тот же номер и поймается как дубль."""
    text = supplier_id + date_ + "".join(sorted(f"{pid}:{it['qty']}:{it['sum']};" for it, pid in matched))
    day = "".join(reversed(date_.split("-")[1:]))
    return f"БН-{day}-{hashlib.sha1(text.encode()).hexdigest()[:4].upper()}"


def to_num(s):
    return float(str(s).replace(" ", "").replace("\u00a0", "").replace(",", "."))


def finish(supplier, number, date_, store_id, matched, learned, prices, total):
    """Отправка накладной в iiko. Возвращает (успех, текст). История и запоминание пишутся в базу."""
    sid, sname = supplier["id"], supplier["name"]
    old = db.q("SELECT ts, usr FROM invoices_log WHERE supplier_id=:s AND number=:n AND inv_date=:d AND status='ok' ORDER BY ts DESC",
               s=sid, n=number, d=date_)
    if old:
        # Журнал помнит загрузку, даже если накладную потом удалили в iiko. Поэтому спрашиваем iiko.
        found = dups.exists(core, sid, number, date_)
        if found is not False:  # есть в iiko или проверить не вышло: не рискуем
            why = "Она есть в iiko: ищите в iikoOffice." if found else "Проверить в iiko не удалось, попробуйте позже."
            return False, f"Накладная №{number} от {date_} ({sname}) уже загружалась: {old[0]['ts']}, {old[0]['usr']}. {why}"

    def log(status, message):
        db.ex("INSERT INTO invoices_log (id, ts, usr, supplier_id, supplier_name, number, inv_date, total, status, message) "
              "VALUES (:i,:t,:u,:s,:sn,:n,:d,:tt,:st,:m)", i=db.uid(), t=db.now(), u=tenant.user(), s=sid, sn=sname, n=number, d=date_, tt=total, st=status, m=message[:300])

    try:
        xml = core.build_xml({"number": number, "date": date_}, matched, sid, store_id)
        with core.Iiko() as iiko:
            r = iiko.import_invoice(xml)
    except Exception as e:
        msg = "Ошибка связи с iiko: " + ui.scrub(e)
        log("error", msg)
        return False, msg
    try:
        res = ET.fromstring(r.content)
        valid = (res.findtext("valid") or "").lower() == "true"
        detail = " ".join(filter(None, [res.findtext("errorMessage"), res.findtext("additionalInfo")]))
    except ET.ParseError:
        valid, detail = False, r.text[:300]
    if r.ok and valid:
        log("ok", detail)
        for k, pid in learned.items():
            db.ex("DELETE FROM mapping WHERE k=:k", k=f"{sid}|{k}")
            db.ex("INSERT INTO mapping (k, product_id) VALUES (:k,:p)", k=f"{sid}|{k}", p=pid)
        for pid, price in prices:
            db.ex("INSERT INTO price_history (id, product_id, supplier_id, ts, price) VALUES (:i,:p,:s,:t,:pr)", i=db.uid(), p=pid, s=sid, t=db.now(), pr=price)
        db.audit(tenant.user(), "Загружена приходная накладная", "invoice", number, {"поставщик": sname, "сумма": total})
        return True, f"Накладная №{number} загружена в iiko. Откройте её в iiko Office, проверьте и проведите. {detail}"
    msg = f"iiko не принял накладную (HTTP {r.status_code}). {detail}"
    log("error", msg)
    return False, msg


def register(app, core_mod):
    global core
    core = core_mod

    def upload_page(error=None):
        recent = db.q("SELECT * FROM invoices_log ORDER BY ts DESC LIMIT 50")
        return ui.render(UPLOAD, "invoices", "Накладные", error=error, recent=recent, prompt=getattr(core, "PROMPT", ""))

    @app.get("/invoices/new")
    def invoices_page():
        return upload_page()


    MANUAL = """<div class="ph"><h1>Новая накладная</h1></div>
{% if error %}<div class="note err">{{ error }}</div>{% endif %}
<form method="post" action="/send" data-busy="Отправляю накладную в iiko…">{{ csrf() }}
<div class="card">
<label>Поставщик<select name="supplier" required><option value="">Выберите поставщика</option>{% for s in suppliers %}<option value="{{ s.id }}">{{ s.name }}</option>{% endfor %}</select></label>
<div class="row" style="margin-top:12px"><label>Номер накладной<input name="number" maxlength="100" placeholder="Авто"></label>
<label>Дата документа<input type="date" name="date" value="{{ today }}" required></label></div>
<label style="margin-top:12px">Склад<select name="store" required><option value="">Выберите склад</option>{% for sid, sname in stores %}<option value="{{ sid }}" {{ 'selected' if sid == default_store }}>{{ sname }}</option>{% endfor %}</select></label>
<label style="display:flex;flex-direction:row;align-items:center;gap:10px;margin-top:14px;font-size:14px;font-weight:500;text-transform:none;letter-spacing:0;color:#151515"><input type="checkbox" name="multi_store" value="1" id="multi">Разные склады для товаров</label>
</div>
<div class="sh" style="margin:18px 2px 10px"><h2 style="margin:0">Товары</h2><span class="muted" id="row-count">0 позиций</span></div>
<div id="manual-rows"></div>
<datalist id="manual-products">{% for p in products %}<option value="{{ p.name }}"></option>{% endfor %}</datalist>
<template id="manual-row-template"><div class="card item manual-item">
<label>Номенклатура iiko<input name="product" list="manual-products" required autocomplete="off" placeholder="Выберите товар"></label>
<input type="hidden" name="orig" value="">
<div class="row" style="margin-top:10px"><label><span class="qty-l">Количество</span><input name="qty" type="number" inputmode="decimal" min="0.0001" step="any" required placeholder="0"></label>
<label><span class="price-l">Цена за единицу</span><input name="price" type="number" inputmode="decimal" min="0" step="any" required placeholder="0"></label>
<label>Сумма<input name="sum" type="number" inputmode="decimal" min="0" step="any" required placeholder="0"></label></div>
<label class="item-store" style="margin-top:10px" hidden>Склад<select name="item_store">{% for sid, sname in stores %}<option value="{{ sid }}">{{ sname }}</option>{% endfor %}</select></label>
<div class="sh" style="margin-top:10px"><small class="muted line-total">Сумма: 0.00 ₸</small><button type="button" class="btn sec sm remove-row">Удалить</button></div>
</div></template>
<button type="button" class="btn sec full" id="add-row">＋ Добавить товар</button>
<div class="actionbar"><div class="tot"><b id="manual-total">0.00 ₸</b><span>Итого по накладной</span></div><button class="btn" type="submit">Загрузить в iiko</button></div>
</form>
<script>(function(){var m=document.getElementById('multi');window.syncStores=function(){var main=document.querySelector('select[name=store]');main.closest('label').hidden=m.checked;main.required=!m.checked;
document.querySelectorAll('.item-store').forEach(function(l){var s=l.querySelector('select');if(l.hidden&&m.checked){s.value=main.value;s.dispatchEvent(new Event('change'));}l.hidden=!m.checked;});};
m.addEventListener('change',window.syncStores);})();</script>
<script>(function(){var units={{ units|tojson }};
var host=document.getElementById('manual-rows'),tpl=document.getElementById('manual-row-template'),count=document.getElementById('row-count'),total=document.getElementById('manual-total');
function num(v){var n=parseFloat(String(v||'').replace(',','.'));return Number.isFinite(n)?n:0}
function recalc(){var sum=0,items=host.querySelectorAll('.manual-item');items.forEach(function(row){var q=num(row.querySelector('[name=qty]').value),p=num(row.querySelector('[name=price]').value),v=row.querySelector('[name=sum]');if(document.activeElement!==v&&q&&p)v.value=(q*p).toFixed(2);var n=num(v.value);sum+=n;row.querySelector('.line-total').textContent='Сумма: '+n.toFixed(2)+' ₸';});count.textContent=items.length+' поз.';total.textContent=sum.toFixed(2)+' ₸';}
function add(){var row=tpl.content.firstElementChild.cloneNode(true);row.querySelector('.remove-row').addEventListener('click',function(){row.remove();recalc();});row.addEventListener('input',recalc);row.querySelector('[name=product]').addEventListener('change',function(){row.querySelector('[name=orig]').value=this.value;var u=units[this.value];row.querySelector('.qty-l').textContent=u?'Количество, '+u:'Количество';row.querySelector('.price-l').textContent='Цена за '+(u||'единицу');});host.appendChild(row);if(window.enhanceSelects){window.enhanceSelects(row);window.syncStores();}else document.addEventListener('DOMContentLoaded',function(){window.syncStores();});recalc();}
document.getElementById('add-row').addEventListener('click',add);add();
})();</script>"""
    
    @app.get("/manual")
    def manual_invoice():
        c = lookups()
        return ui.render(MANUAL, "invoices", "Новая накладная", suppliers=c["suppliers"],
                         products=c["products"], stores=c["stores"],
                         units={p["name"]: p.get("unit", "") for p in c["products"]},
                         default_store=tenant.cfg("IIKO_STORE_ID"),
                         today=datetime.now().strftime("%Y-%m-%d"))

    def review(inv, c):
        items = inv.get("items") or []
        for it in items:  # чего нет в накладной, досчитываем: сумма = кол-во × цена, цена = сумма / кол-во
            if it.get("sum") is None and it.get("qty") is not None and it.get("price") is not None:
                it["sum"] = round(it["qty"] * it["price"], 2)
            elif it.get("price") is None and it.get("qty") and it.get("sum") is not None:
                it["price"] = round(it["sum"] / it["qty"], 2)
        supplier = core.find_supplier(inv, c["suppliers"])
        if not supplier:  # этого поставщика уже выбирали вручную
            known = units.get("supplier|" + core.bare_name(inv.get("supplier_name")))
            supplier = next((s for s in c["suppliers"] if s["id"] == known), None)
        sid = supplier["id"] if supplier else ""
        mapping = {m["k"]: m["product_id"] for m in db.q("SELECT k, product_id FROM mapping")}
        hist = match.history(core, sid)
        found = [match.suggest(core.norm, it.get("name", ""), sid, c["products"], mapping, hist) for it in items]
        # То, что не узнали по буквам, отдаём ИИ одним запросом
        weak = [i for i, (_, status, why) in enumerate(found) if status != "ok" and why in ("", "брали у этого поставщика")]
        if weak and os.getenv("ANTHROPIC_API_KEY"):
            try:
                picked = match.ask_ai(core.norm, [items[i].get("name", "") for i in weak], c["products"], hist)
                for n, product in picked.items():
                    found[weak[n]] = (product, "guess", "подобрал ИИ")
                print(f"AI match: asked={len(weak)} found={len(picked)}", flush=True)
            except Exception as e:
                print(f"AI match error: {type(e).__name__}: {ui.scrub(e)[:300]}", flush=True)
        rows = []
        for it, (p, status, why) in zip(items, found):
            last = delta = factor = None
            note = ""
            if p:
                factor, note = units.suggest(sid, core.norm(it.get("name", "")), it.get("name", ""), it.get("unit"), p.get("unit"))
                prev = db.q("SELECT price FROM price_history WHERE product_id=:p ORDER BY ts DESC LIMIT 1", p=p["id"])
                if prev and it.get("price") and float(prev[0]["price"]) > 0:
                    last = float(prev[0]["price"])
                    delta = (float(it["price"]) / factor - last) / last * 100 if factor else None
            rows.append({**it, "why": why, "product": p["name"] if p else "", "status": status, "last": last, "delta": delta,
                         "factor": factor, "note": note, "iiko_unit": p.get("unit", "") if p else ""})
        warnings = []
        calc = round(sum(i.get("sum") or 0 for i in items), 2)
        if inv.get("total") and abs(calc - inv["total"]) > 0.05:
            warnings.append(f"Сумма позиций {calc} не равна итогу накладной {inv['total']}. Сверьте с оригиналом.")
        if any(None in (i.get("qty"), i.get("price"), i.get("sum")) for i in items):
            warnings.append("У некоторых позиций не прочитано количество, цена или сумма. Заполните вручную.")
        if c["products"] and not any(p.get("unit") for p in c["products"]):
            warnings.append("iiko не отдала единицы измерения: проверьте количество в кг и литрах вручную.")
        if not supplier:
            warnings.append("Поставщик не найден в iiko автоматически. Выберите его из списка.")
        dup = bool(supplier and db.q("SELECT 1 FROM invoices_log WHERE supplier_id=:s AND number=:n AND inv_date=:d AND status='ok'",
                                     s=sid, n=str(inv.get("number")), d=str(inv.get("date"))))
        if not dup:
            total = inv.get("total") or calc
            warnings += dups.find(core, sid, inv.get("number"), inv.get("date"), total)
        return ui.render(REVIEW, "invoices", "Проверка накладной", inv=inv, rows=rows, warnings=warnings, dup=dup, alert=PRICE_ALERT,
                         suppliers=c["suppliers"], supplier_id=sid,
                         products=sorted(c["products"], key=lambda x: -hist[x["id"]]), stores=c["stores"], store_id=tenant.cfg("IIKO_STORE_ID"))

    @app.post("/recognize")
    def recognize():
        files = [f for f in request.files.getlist("photos") if f.filename]
        if not files:
            return upload_page("Выберите хотя бы одно фото.")
        try:
            with tempfile.TemporaryDirectory() as td:
                paths = []
                for i, f in enumerate(files):
                    p = Path(td) / f"{i}.jpg"
                    img = ImageOps.exif_transpose(Image.open(f.stream)).convert("RGB")
                    img.thumbnail((2200, 2200))
                    img.save(p, "JPEG", quality=85)
                    paths.append(str(p))
                print(f"RECOGNIZE start: photos={len(paths)}", flush=True)
                inv = core.recognize(paths)
                print(f"RECOGNIZE ok: items={len(inv.get('items') or [])}", flush=True)
            c = lookups()
        except Exception as e:
            text = ui.scrub(e)
            print(f"RECOGNIZE error: {type(e).__name__}: {text[:500]}", flush=True)
            if any(w in text.lower() for w in ("api_key", "api key", "authentication", "credit", "balance")):
                text = "Распознавание по фото сейчас недоступно: не задан ключ Claude или нет баланса. Используйте бесплатный способ ниже (через ИИ-чат) или ручной ввод."
            return upload_page("Не удалось обработать фото: " + text[:300])
        return review(inv, c)

    @app.post("/recognize-text")
    def recognize_text():
        ui.check_csrf()
        try:
            inv = parse_pasted(request.form.get("text", ""))
            c = lookups()
        except Exception as e:
            return upload_page("Не удалось прочитать ответ чата: " + ui.scrub(e)[:200] + ". Проверьте, что вставлен ответ целиком.")
        return review(inv, c)

    @app.post("/send")
    def send():
        ui.check_csrf()
        f, c = request.form, lookups()
        by_name = {p["name"]: p for p in c["products"]}
        by_norm = {core.norm(p["name"]): p for p in c["products"]}
        supplier = next((s for s in c["suppliers"] if s["id"] == f.get("supplier")), None)
        skip, matched, learned, prices, errors, total = set(f.getlist("skip")), [], {}, [], [], 0.0
        if not supplier:
            errors.append("Выберите поставщика.")
        number = f.get("number", "").strip()
        date_ = f.get("date", "").strip()
        store_id = f.get("store", "").strip()
        if re.fullmatch(r"(?i)\s*б\s*[/\\.]?\s*н\.?\s*", number):  # «б/н» в документе: это не номер
            number = ""
        if not date_:
            errors.append("Укажите дату накладной.")
        if f.get("multi_store") != "1" and not any(sid == store_id for sid, _ in c["stores"]):
            errors.append("Выберите склад из списка iiko.")
        cols = zip(f.getlist("orig"), f.getlist("qty"), f.getlist("price"), f.getlist("sum"), f.getlist("product"))
        inv_units, factors, to_learn = f.getlist("unit"), f.getlist("factor"), []
        multi, item_stores = f.get("multi_store") == "1", f.getlist("item_store")
        for i, (orig, qty, price, sm, pname) in enumerate(cols):
            if str(i) in skip:
                continue
            p = by_name.get(pname.strip()) or by_norm.get(core.norm(pname))
            if not p:
                errors.append(f"«{orig}»: товар iiko не выбран.")
                continue
            try:
                it = {"qty": to_num(qty), "price": to_num(price), "sum": to_num(sm)}
            except ValueError:
                errors.append(f"«{orig}»: проверьте количество, цену и сумму.")
                continue
            if it["qty"] <= 0 or it["price"] < 0 or it["sum"] < 0:
                errors.append(f"«{orig}»: количество должно быть больше нуля, цена и сумма не могут быть отрицательными.")
                continue
            inv_unit = inv_units[i] if i < len(inv_units) else ""
            a, b = units.unit(inv_unit), units.unit(p.get("unit"))
            if a and b and a != b:
                try:
                    factor = to_num(factors[i])
                    assert 0 < factor < 100000
                except (IndexError, ValueError, AssertionError):
                    errors.append(f"«{orig}»: укажите, сколько {p['unit']} в одной единице «{inv_unit}».")
                    continue
                to_learn.append((core.norm(orig), p["unit"], inv_unit, factor))
                it["qty"] = round(it["qty"] * factor, 4)
                it["price"] = round(it["sum"] / it["qty"], 4)
            if multi:
                it["store"] = item_stores[i] if i < len(item_stores) else ""
                if not any(sid == it["store"] for sid, _ in c["stores"]):
                    errors.append(f"«{orig}»: выберите склад.")
                    continue
            matched.append((it, p["id"]))
            learned[core.norm(orig)] = p["id"]
            prices.append((p["id"], it["price"]))
            total += it["sum"]
        if not matched and not errors:
            errors.append("Нет ни одной позиции для загрузки.")
        if errors:
            return ui.render(RESULT, "invoices", "Накладная", ok=False, message=" ".join(errors))
        if not number:
            number = auto_number(supplier["id"], date_, matched)
        if f.get("dup_ok") != "1":
            found = dups.find(core, supplier["id"], number, date_, round(total, 2))
            if found:
                return ui.render(CONFIRM, "invoices", "Возможный дубль", found=found, fields=list(f.items(multi=True)))
        ok, msg = finish(supplier, number, date_, store_id, matched, learned, prices, round(total, 2))
        if ok:
            for name_key, iiko_unit, inv_unit, factor in to_learn:
                units.remember(supplier["id"], name_key, iiko_unit, inv_unit, factor)
            if f.get("inv_supplier"):
                units.put("supplier|" + core.bare_name(f["inv_supplier"]), supplier["id"])
        return ui.render(RESULT, "invoices", "Накладная", ok=ok, message=msg)

    app.add_url_rule("/check", "old_check", lambda: __import__("flask").redirect("/diagnostics"))
