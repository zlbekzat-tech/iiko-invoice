"""Инвентаризация: фото бланка с остатками -> проверка -> непроведённая инвентаризация в iiko.

Пустая графа значит «не посчитано»: такая позиция в документ не попадает. Ноль попадает как ноль."""
import base64
import json
import os
import re
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import anthropic
import requests
from flask import request
from PIL import Image, ImageOps

import db
import invoices
import match
import tenant
import ui
import units

core = None
MEMORY = "inventory"  # память «название в бланке -> товар iiko», отдельно от поставщиков

PROMPT = """Это фото бланка инвентаризации склада ресторана: названия товаров и остатки, часто вписанные от руки.
Верни ТОЛЬКО JSON без пояснений:
{"items": [{"name": "название", "unit": "единица или пустая строка", "written": "что написано в графе остатка", "unsure": false}]}
Правила: строки бери по порядку; written переписывай как есть (например "2+0,5"), не считай и не пересчитывай;
если графа остатка пустая или там прочерк, ставь пустую строку; "0" ставь, только если написан ноль;
если цифру или название читаешь неуверенно, unsure = true; следи, чтобы остаток не съехал на соседнюю строку; ничего не выдумывай."""

START = """<div class="ph"><h1>Склад</h1></div>
<nav class="tabseg big"><a href="/inventory">Остатки на складах</a><a class="on" href="/inventory/new">Инвентаризация</a></nav>
{% if error %}<div class="note err">{{ error }}</div>{% endif %}
""" + ui.uploader("/inventory/recognize", "Считываю…<br><small>Не закрывайте страницу</small>", "/inventory/manual", "Ввести инвентаризацию вручную")

PLACE = """<div class="card"><label>Склад<select name="store" required>{% for sid, sname in stores %}<option value="{{ sid }}" {{ 'selected' if sid == store_id }}>{{ sname }}</option>{% endfor %}</select></label>
<label style="margin-top:12px">Время подсчёта<input type="datetime-local" name="when" value="{{ now }}" required></label></div>"""

MANUAL = """<div class="ph"><h1>Ввод вручную</h1></div>
<form method="post" action="/inventory/send" data-busy="Создаю инвентаризацию в iiko…">{{ csrf() }}
<input type="hidden" name="doc" value="{{ doc }}"><input type="hidden" name="manual" value="1">""" + PLACE + """
<div id="rows"></div>
<template id="row"><div class="mrow" style="display:flex;gap:8px;margin-bottom:8px;align-items:center"><input name="product" list="prod" placeholder="Товар или п/ф" autocomplete="off" style="flex:1;min-width:0;margin:0"><input name="qty" inputmode="decimal" placeholder="Кол-во" style="width:88px;margin:0"><span class="muted unit" style="width:28px"></span></div></template>
<datalist id="prod">{% for p in products %}<option value="{{ p.name }}">{% endfor %}</datalist>
<button type="button" class="btn sec full" id="add" style="margin:4px 0 12px">+ Добавить товар</button>
<button class="btn full" type="submit">Сохранить</button></form>
<script>(function(){var h=document.getElementById('rows'),t=document.getElementById('row'),units={{ units|tojson }};
function add(){h.appendChild(t.content.cloneNode(true));}
h.addEventListener('input',function(e){if(e.target.name==='product')e.target.parentNode.querySelector('.unit').textContent=units[e.target.value]||'';});
document.getElementById('add').addEventListener('click',add);add();add();add();})();</script>"""

REVIEW = """<div class="ph"><h1>Проверьте остатки</h1><p>Пустое количество не загружается. Ноль загружается как ноль.</p></div>
<form method="post" action="/inventory/send" data-busy="Создаю инвентаризацию в iiko…">{{ csrf() }}
<input type="hidden" name="doc" value="{{ doc }}">""" + PLACE + """
{% for r in rows %}<div class="card"><div class="sh"><b>{{ r.name }}</b><span class="pill {{ 'ok' if r.sure else 'warn' }}">{{ 'найден' if r.sure else 'проверьте' }}</span></div>
<small class="muted">В бланке: {{ r.written or 'пусто' }} {{ r.unit }}</small>
<input type="hidden" name="orig" value="{{ r.name }}"><input type="hidden" name="unit" value="{{ r.unit }}">
<label style="margin-top:8px"><span class="ql">Количество, {{ r.iiko_unit or 'единица появится после выбора товара' }}</span><input inputmode="decimal" name="qty" value="{{ r.qty }}"></label>
{% if r.note %}<small class="muted">{{ r.note }}</small>{% endif %}
<label style="margin-top:8px">Товар или п/ф в iiko<input name="product" list="prod" value="{{ r.product }}" autocomplete="off" data-packed='{{ r.packed|tojson }}'></label>
<label style="display:flex;align-items:center;gap:10px;margin-top:10px"><input type="checkbox" name="skip" value="{{ loop.index0 }}" style="width:22px;height:22px;min-height:0;margin:0">Не загружать эту строку</label></div>{% endfor %}
<datalist id="prod">{% for p in products %}<option value="{{ p.name }}">{% endfor %}</datalist>
<button class="btn full" type="submit">Создать инвентаризацию в iiko</button></form>
<script>(function(){var units={{ units|tojson }};
document.addEventListener('input',function(e){var i=e.target;if(i.name!=='product'||!i.dataset.packed)return;
var card=i.closest('.card'),u=units[i.value]||'',v=JSON.parse(i.dataset.packed)[u];
card.querySelector('.ql').textContent='Количество, '+(u||'единица появится после выбора товара');
if(v!==undefined)card.querySelector('[name=qty]').value=v;});})();</script>"""

RESULT = """<div class="card" style="text-align:center;padding:30px 16px"><div style="font-size:54px">{{ mark(ok, 64) }}</div>
<h2>{{ 'Готово' if ok else 'Не получилось' }}</h2><p>{{ message }}</p>
<div style="display:grid;gap:10px;margin-top:18px"><a class="btn" href="/inventory/new">К инвентаризации</a>
{% if not ok %}<a class="btn sec" href="javascript:history.back()">Назад и исправить</a>{% endif %}</div></div>"""


def amount(written):
    """«2+0,5» -> 2.5. Всё, что не число и не сумма чисел, возвращает None: впишет человек."""
    s = str(written or "").replace(" ", "").replace(",", ".")
    if not re.fullmatch(r"\d+(\.\d+)?(\+\d+(\.\d+)?)*", s):
        return None
    return round(sum(float(x) for x in s.split("+")), 4)


def packed(text):
    """Вес или объём в скобках: «20 порций (4 кг)» -> {"кг": 4, "г": 4000}. Это итог по строке, а не на штуку."""
    m = re.search(r"\((\d+(?:\.\d+)?)(кг|гр|г|мл|л)\)", str(text).lower().replace(" ", "").replace(",", "."))
    if not m:
        return {}
    value, u = float(m[1]), units.unit(m[2])
    out = {u: value}
    out.update({b: round(value * k, 4) for (a, b), k in units.SIZES.items() if a == u})
    return out


def read_blank(paths):
    content = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                            "data": base64.standard_b64encode(Path(p).read_bytes()).decode()}} for p in paths]
    content.append({"type": "text", "text": PROMPT})
    resp = anthropic.Anthropic().messages.create(model=os.getenv("CLAUDE_MODEL", "claude-sonnet-5-5"), max_tokens=16000,
                                                  messages=[{"role": "user", "content": content}])
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("бланк слишком длинный: загружайте по одной-две страницы")
    text = "".join(b.text for b in resp.content if b.type == "text")
    items = json.loads(text[text.find("{"):text.rfind("}") + 1]).get("items") or []
    return [i for i in items if isinstance(i, dict) and str(i.get("name") or "").strip()]


def build_rows(items, products):
    mapping = {m["k"]: m["product_id"] for m in db.q("SELECT k, product_id FROM mapping")}
    found = [match.suggest(core.norm, i["name"], MEMORY, products, mapping, Counter()) for i in items]
    weak = [n for n, (_, status, _w) in enumerate(found) if status != "ok"]
    if weak and os.getenv("ANTHROPIC_API_KEY"):
        try:
            for n, p in match.ask_ai(core.norm, [items[n]["name"] for n in weak], products, Counter()).items():
                found[weak[n]] = (p, "guess", "подобрал ИИ")
        except Exception as e:
            print(f"INVENTORY AI match error: {type(e).__name__}", flush=True)
    rows = []
    for it, (p, status, why) in zip(items, found):
        written, unit = str(it.get("written") or "").strip(), str(it.get("unit") or "").strip()
        qty, note = amount(written), why
        if written and qty is None:
            note = "Не смог посчитать, впишите количество."
        inside = packed(f"{written} {unit}")
        iu = units.unit(p.get("unit")) if p else ""
        if iu in inside:
            qty, note = inside[iu], "Взял из скобок в бланке."
        elif qty is not None and p:
            factor, src = units.suggest(MEMORY, core.norm(it["name"]), it["name"], unit, p.get("unit"))
            if factor is None:
                qty, note = None, f"В бланке «{unit}», а в iiko «{p.get('unit')}». Впишите количество в единицах iiko."
            elif factor != 1:
                qty, note = round(qty * factor, 4), f"Пересчитано из «{unit}» ({src})."
        rows.append({"name": str(it["name"]).strip(), "unit": unit, "written": written,
                     "qty": "" if qty is None else f"{qty:g}", "note": note, "product": p["name"] if p else "",
                     "iiko_unit": p.get("unit", "") if p else "", "packed": inside,
                     "sure": status == "ok" and not it.get("unsure") and not (written and qty is None)})
    return rows


def build_xml(number, when_, store_id, amounts, source="по фото бланка"):
    d = ET.Element("document")
    ET.SubElement(d, "documentNumber").text = number
    ET.SubElement(d, "dateIncoming").text = when_.strftime("%Y-%m-%dT%H:%M:%S")
    ET.SubElement(d, "status").text = "NEW"  # непроведённая: проводит человек в iikoOffice
    ET.SubElement(d, "storeId").text = store_id
    ET.SubElement(d, "comment").text = f"COSTERA: {source}"
    items = ET.SubElement(d, "items")
    for pid, qty in amounts.items():
        i = ET.SubElement(items, "item")
        ET.SubElement(i, "productId").text = pid
        ET.SubElement(i, "amountContainer").text = f"{qty:.4f}"
    return ET.tostring(d, encoding="utf-8", xml_declaration=True)


def submit(doc, xml):
    """(успех, текст). Повторная отправка той же формы блокируется, пока iiko явно не отказала."""
    key = "inventory|" + doc
    if units.get(key):
        return False, "Эта форма уже отправлялась. Проверьте инвентаризации в iikoOffice."
    units.put(key, "sent")
    try:
        with core.Iiko() as iiko:
            r = requests.post(f"{iiko.url}/api/documents/import/incomingInventory", params={"key": iiko.key},
                              data=xml, headers={"Content-Type": "application/xml"}, verify=iiko.verify, timeout=60)
    except Exception as e:
        print(f"INVENTORY network {type(e).__name__}", flush=True)
        return False, "Связь с iiko оборвалась. Прежде чем повторять, проверьте инвентаризации в iikoOffice."
    try:
        res = ET.fromstring(r.content)
        valid = (res.findtext("valid") or "").lower() == "true"
        detail = " ".join(filter(None, [res.findtext("errorMessage"), res.findtext("additionalInfo")]))
    except ET.ParseError:
        valid, detail = False, ui.scrub(r.text[:300])
    print(f"INVENTORY http={r.status_code} valid={valid} {detail[:300]}", flush=True)
    if r.ok and valid:
        return True, "Инвентаризация создана в iiko непроведённой. Проверьте её в iikoOffice и проведите."
    db.ex("DELETE FROM kv WHERE k=:k", k=key)
    return False, f"iiko не принял инвентаризацию (HTTP {r.status_code}). {detail}"


def register(app, core_mod):
    global core
    core = core_mod

    def place_fields():
        now = datetime.now(ZoneInfo(os.getenv("APP_TZ", "Asia/Almaty"))).strftime("%Y-%m-%dT%H:%M")
        return {"stores": invoices.lookups()["stores"], "store_id": tenant.cfg("IIKO_STORE_ID"), "now": now}

    def start(error=None):
        return ui.render(START, "inventory", "Инвентаризация", error=error)

    @app.get("/inventory/manual")
    def inventory_manual():
        products = invoices.lookups()["stock"]
        return ui.render(MANUAL, "inventory", "Ввод вручную", doc=db.uid(), products=products,
                         units={p["name"]: p.get("unit", "") for p in products}, **place_fields())

    @app.get("/inventory/new")
    def inventory_page():
        return start()

    @app.post("/inventory/recognize")
    def inventory_recognize():
        ui.check_csrf()
        files = [f for f in request.files.getlist("photos") if f.filename]
        if not files:
            return start("Выберите хотя бы одно фото.")
        try:
            with tempfile.TemporaryDirectory() as td:
                paths = []
                for n, f in enumerate(files):
                    path = Path(td) / f"{n}.jpg"
                    img = ImageOps.exif_transpose(Image.open(f.stream)).convert("RGB")
                    img.thumbnail((2200, 2200))
                    img.save(path, "JPEG", quality=85)
                    paths.append(path)
                items = read_blank(paths)
            if not items:
                return start("На фото не нашлось позиций. Переснимите при хорошем свете.")
            products = invoices.lookups()["stock"]
            rows = build_rows(items, products)
        except Exception as e:
            print(f"INVENTORY recognize error: {type(e).__name__}: {ui.scrub(e)[:300]}", flush=True)
            return start("Не удалось обработать фото: " + ui.scrub(e)[:200])
        return ui.render(REVIEW, "inventory", "Проверка остатков", rows=rows, products=products, doc=db.uid(),
                         units={p["name"]: units.unit(p.get("unit", "")) for p in products},
                         **place_fields())

    @app.post("/inventory/send")
    def inventory_send():
        ui.check_csrf()
        f, c = request.form, invoices.lookups()
        by_norm = {core.norm(p["name"]): p for p in c["stock"]}
        store = f.get("store", "")
        errors, amounts, learned, skip = [], {}, {}, set(f.getlist("skip"))
        try:
            when_ = datetime.fromisoformat(f.get("when", ""))
        except ValueError:
            when_ = None
            errors.append("Укажите, когда считали.")
        if not any(sid == store for sid, _ in c["stores"]):
            errors.append("Выберите склад из списка iiko.")
        manual = f.get("manual") == "1"  # вручную: названия из бланка нет, им служит сам товар
        origs = f.getlist("product") if manual else f.getlist("orig")
        for n, (orig, qty, pname) in enumerate(zip(origs, f.getlist("qty"), f.getlist("product"))):
            if str(n) in skip or not qty.strip():
                continue
            p = by_norm.get(core.norm(pname))
            value = amount(qty)
            if not p:
                errors.append(f"«{orig}»: товар iiko не выбран.")
            elif value is None:
                errors.append(f"«{orig}»: проверьте количество.")
            else:  # один товар в двух местах бланка складываем
                amounts[p["id"]] = amounts.get(p["id"], 0) + value
                if not manual:
                    learned[core.norm(orig)] = p["id"]
        if not amounts and not errors:
            errors.append("Нет ни одной позиции с количеством.")
        if errors:
            return ui.render(RESULT, "inventory", "Инвентаризация", ok=False, message=" ".join(errors))
        number = "C-" + when_.strftime("%d%m-%H%M")
        ok, message = submit(f.get("doc", ""), build_xml(number, when_, store, amounts, "вручную" if manual else "по фото бланка"))
        if ok:
            for k, pid in learned.items():
                db.ex("DELETE FROM mapping WHERE k=:k", k=f"{MEMORY}|{k}")
                db.ex("INSERT INTO mapping (k, product_id) VALUES (:k,:p)", k=f"{MEMORY}|{k}", p=pid)
            db.audit(tenant.user(), "Создана инвентаризация", "inventory", number, {"позиций": len(amounts)})
            message += f" Номер {number}, позиций: {len(amounts)}."
        return ui.render(RESULT, "inventory", "Инвентаризация", ok=ok, message=message)
