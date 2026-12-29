"""Добавление и изменение товаров и блюд в номенклатуре iiko. Запись только после предпросмотра."""
import json
import os
import time
import uuid
from collections import Counter
from datetime import date, datetime
from zoneinfo import ZoneInfo

import requests
from flask import redirect, request

import db
import iiko_invoice as core
import tenant
import ui

_cache = {}
TYPES = {"GOODS": "Товар", "DISH": "Блюдо", "PREPARED": "Заготовка", "MODIFIER": "Модификатор", "SERVICE": "Услуга"}
RECIPE = ("DISH", "PREPARED", "MODIFIER")  # у этих видов бывает техкарта
# эти поля берутся как у соседей по группе: так же, как iikoOffice подставляет их в новую карточку
COPIED = ("taxCategory", "category", "accountingCategory", "cookingPlaceType", "placeType", "useBalanceForSell")


def load(iiko_cls, force=False):
    hit = _cache.get(tenant.key())
    if hit and not force and time.time() - hit[0] < 180:
        return hit[1]
    with iiko_cls() as iiko:
        data = {
            "products": iiko.get("/api/v2/entities/products/list", includeDeleted="false").json(),
            "groups": iiko.get("/api/v2/entities/products/group/list", includeDeleted="false").json(),
            "units": iiko.get("/api/v2/entities/list", rootType="MeasureUnit", includeDeleted="false").json(),
        }
    _cache[tenant.key()] = (time.time(), data)
    return data


def group_names(groups):
    by_id = {g["id"]: g for g in groups}

    def path(g, depth=0):
        parent = by_id.get(g.get("parent"))
        return (path(parent, depth + 1) + " / " if parent and depth < 6 else "") + (g.get("name") or "")

    return sorted(((g["id"], path(g)) for g in groups), key=lambda x: x[1].lower())


def number(value):
    try:
        v = float(str(value or "").replace("\xa0", "").replace(" ", "").replace(",", "."))
    except ValueError:
        return None
    return v if 0 <= v < 10_000_000 else None


def parse(form, data):
    """Разбирает и проверяет форму. Возвращает (черновик, список ошибок)."""
    errors = []
    kind = form.get("type") if form.get("type") in TYPES else "GOODS"
    name = " ".join((form.get("name") or "").split())
    if not 2 <= len(name) <= 120:
        errors.append("Напишите название (от 2 до 120 знаков).")
    units = {u["id"]: u.get("name") or "" for u in data["units"]}
    groups = dict(group_names(data["groups"]))
    unit = form.get("unit") if form.get("unit") in units else ""
    if not unit:
        errors.append("Выберите единицу измерения.")
    parent = form.get("parent") if form.get("parent") in groups else ""
    price = number(form.get("price") or "0")
    if price is None:
        errors.append("Цена должна быть числом.")
        price = 0
    by_name = {}
    for p in data["products"]:
        by_name.setdefault(core.norm(p.get("name")), p)
    items = []
    if kind in RECIPE:
        for ing, amount, out in zip(form.getlist("ing"), form.getlist("amount"), form.getlist("out")):
            if not ing.strip() and not amount.strip():
                continue
            product = by_name.get(core.norm(ing))
            qty, after = number(amount), number(out) if out.strip() else None
            if not product:
                errors.append(f"Нет такого ингредиента: «{ing[:60]}». Выберите из подсказки.")
            elif not qty:
                errors.append(f"«{product['name']}»: укажите количество.")
            else:
                items.append({"id": product["id"], "name": product["name"], "unit": units.get(product.get("mainUnit"), ""),
                              "amount": qty, "out": after if after is not None else qty})
    if core.norm(name) in by_name:
        errors.append(f"«{by_name[core.norm(name)]['name']}» уже есть в номенклатуре. Дубль не создаю.")
    words = {w for w in core.norm(name).split() if len(w) > 3}
    similar = [p["name"] for p in data["products"] if words and words <= set(core.norm(p.get("name")).split())][:6]
    return {"type": kind, "name": name, "unit": unit, "unit_name": units.get(unit, ""), "parent": parent,
            "parent_name": groups.get(parent, "без группы"), "price": price, "in_menu": form.get("in_menu") == "1", "items": items, "similar": similar}, errors


def defaults(draft, products):
    """Служебные поля как у большинства таких же карточек в этой группе (или во всей номенклатуре)."""
    same = [p for p in products if p.get("type") == draft["type"]]
    near = [p for p in same if p.get("parent") == (draft["parent"] or None)] or same
    out = {}
    for field in COPIED:
        values = [p.get(field) for p in near if field in p]
        if values:
            value = Counter(values).most_common(1)[0][0]
            if value is not None:
                out[field] = value
    return out


def payload(draft, products):
    body = {**defaults(draft, products), "name": draft["name"], "type": draft["type"], "mainUnit": draft["unit"],
            "defaultSalePrice": draft["price"], "defaultIncludedInMenu": draft["in_menu"]}
    if draft["parent"]:
        body["parent"] = draft["parent"]
    return body


class Refused(RuntimeError):
    pass


def post(iiko, path, body, **params):
    r = requests.post(f"{iiko.url}{path}", params={"key": iiko.key, **params}, json=body, verify=iiko.verify,
                      timeout=60, allow_redirects=False)
    try:
        answer = r.json()
    except ValueError:
        answer = None
    if r.ok and isinstance(answer, dict) and answer.get("result") == "SUCCESS":
        return answer.get("response") or {}
    reason = str((answer or {}).get("errors") or r.text or "")[:300].replace(iiko.key, "[ключ]")
    print("CATALOG refused", path, r.status_code, reason, flush=True)
    if r.ok and answer is None:
        raise RuntimeError("iiko ответила непонятно")
    raise Refused(f"iiko отказала (HTTP {r.status_code}): {reason}")


def create(iiko_cls, draft, products):
    """(id карточки, сообщение о техкарте или None). Техкарта создаётся вторым запросом."""
    with iiko_cls() as iiko:
        made = post(iiko, "/api/v2/entities/products/save", payload(draft, products),
                    generateNomenclatureCode="true", generateFastCode="false")
        pid = made.get("id")
        if not pid:
            raise RuntimeError("iiko не вернула номер новой карточки")
        if not draft["items"]:
            return pid, None
        chart = {"assembledProductId": pid, "dateFrom": date.today().isoformat(), "assembledAmount": 1,
                 "productWriteoffStrategy": "ASSEMBLE", "productSizeAssemblyStrategy": "COMMON",
                 "items": [{"sortWeight": n, "productId": i["id"], "amountIn": i["amount"],
                            "amountMiddle": i["out"], "amountOut": i["out"]} for n, i in enumerate(draft["items"])]}
        try:
            post(iiko, "/api/v2/assemblyCharts/save", chart)
        except Exception as exc:
            print("CATALOG chart error", ui.scrub(exc)[:300], flush=True)
            return pid, "Карточка создана, а техкарта нет: " + ui.scrub(exc)[:200] + " Добавьте техкарту в iikoOffice."
        return pid, None


TABS = """<div class="tabseg big"><a href="/add" class="{{ '' if edit else 'on' }}">Новая</a><a href="/edit" class="{{ 'on' if edit }}">Изменить</a></div>
"""


def changes(form, product, data):
    """Что изменить в карточке. Возвращает (новые поля, строки «было → стало», ошибки)."""
    errors, new, rows = [], {}, []
    groups = dict(group_names(data["groups"]))
    name = " ".join((form.get("name") or "").split())
    if name != " ".join((product.get("name") or "").split()):
        if not 2 <= len(name) <= 120:
            errors.append("Напишите название (от 2 до 120 знаков).")
        elif any(core.norm(p.get("name")) == core.norm(name) and p["id"] != product["id"] for p in data["products"]):
            errors.append(f"«{name}» уже есть в номенклатуре.")
        else:
            new["name"] = name
            rows.append(("Название", product.get("name"), name))
    parent = form.get("parent") or None
    if parent != (product.get("parent") or None):
        if parent and parent not in groups:
            errors.append("Выберите группу из списка.")
        else:
            new["parent"] = parent
            rows.append(("Группа", groups.get(product.get("parent"), "без группы"), groups.get(parent, "без группы")))
    price, old = number(form.get("price") or "0"), float(product.get("defaultSalePrice") or 0)
    if price is None:
        errors.append("Цена должна быть числом.")
    elif price != old:
        new["defaultSalePrice"] = price
        rows.append(("Цена, ₸", f"{old:g}", f"{price:g}"))
    menu = form.get("in_menu") == "1"
    if menu != bool(product.get("defaultIncludedInMenu")):
        new["defaultIncludedInMenu"] = menu
        rows.append(("В меню", "нет" if menu else "да", "да" if menu else "нет"))
    if not rows and not errors:
        errors.append("Вы ничего не изменили.")
    return new, rows, errors


def update(iiko_cls, product, new):
    """iiko заменяет карточку целиком, поэтому отправляем всю прежнюю с новыми полями."""
    with iiko_cls() as iiko:
        post(iiko, "/api/v2/entities/products/update", {**product, **new},
             overrideFastCode="false", overrideNomenclatureCode="false")


def today():
    return datetime.now(ZoneInfo(os.getenv("APP_TZ", "Asia/Almaty"))).date().isoformat()


def price_list(iiko):
    """Прейскурант с сегодняшнего дня: по строке на (подразделение, позиция, размер)."""
    return iiko.get("/api/v2/price", dateFrom=today(), type="BASE", includeOutOfSale="true").json()["response"]


def interval(entry, day):
    return next((p for p in entry.get("prices", [])
                 if (p.get("dateFrom") or "")[:10] <= day < (p.get("dateTo") or "9999")[:10]), {})


def states(rows):
    """Что действует сегодня: {(подразделение, позиция, размер): (в продаже, цена)}."""
    day, out = today(), {}
    for e in rows:
        now = interval(e, day)
        out[(e.get("departmentId"), e.get("productId"), e.get("productSizeId"))] = (bool(now.get("included")), now.get("price"))
    return out


def status(rows, product_id):
    """В продаже ли позиция сегодня, по какой цене и что уже запланировано на будущее."""
    day = today()
    mine = [e for e in rows if e.get("productId") == product_id]
    selling = [interval(e, day) for e in mine if interval(e, day).get("included")]
    later = []
    for e in mine:
        on = bool(interval(e, day).get("included"))
        for p in sorted(e.get("prices", []), key=lambda p: p.get("dateFrom") or ""):
            if (p.get("dateFrom") or "")[:10] > day and bool(p.get("included")) != on:
                later.append((p["dateFrom"][:10], bool(p.get("included"))))
                break
    first = min(later) if later else None
    return {"on": bool(selling), "prices": sorted({float(p.get("price") or 0) for p in selling}),
            "later": (f"{first[0][8:10]}.{first[0][5:7]}.{first[0][:4]}", first[1]) if first else None}


def sale_items(rows, product_id, on):
    """Строки приказа для тех подразделений и размеров, где состояние надо поменять."""
    day, items = today(), []
    for e in rows:
        if e.get("productId") != product_id:
            continue
        now = interval(e, day)
        if bool(now.get("included")) == on:
            continue
        past = sorted((p for p in e.get("prices", []) if p.get("price") is not None and (p.get("dateFrom") or "")[:10] <= day),
                      key=lambda p: p.get("dateFrom") or "")
        source = past[-1] if on and past else now
        price = source.get("price")
        if price is None and past:
            price = past[-1]["price"]
        if price is None:
            if on:
                continue  # без цены в продажу не вернуть
            price = 0
        items.append({"num": len(items) + 1, "departmentId": e.get("departmentId"), "productId": product_id,
                      "productSizeId": e.get("productSizeId"), "including": on, "price": price,
                      "taxCategoryId": source.get("taxCategoryId"), "taxCategoryEnabled": bool(source.get("taxCategoryEnabled")),
                      "dishOfDay": bool(source.get("dishOfDay")), "flyerProgram": bool(source.get("flyerProgram")),
                      "pricesForCategories": source.get("pricesForCategories") or [],
                      "includeForCategories": source.get("includeForCategories") or []})
    return items


def read_status(iiko_cls, product_id):
    try:
        with iiko_cls() as iiko:
            return status(price_list(iiko), product_id)
    except Exception as exc:
        print("MENU прейскурант не прочитан:", ui.scrub(exc)[:700], flush=True)
        return None


def set_sale(iiko_cls, product_id, on):
    """Приказ об изменении прейскуранта на сегодня по одной позиции. Возвращает (успех, текст)."""
    with iiko_cls() as iiko:
        before = price_list(iiko)
        items = sale_items(before, product_id, on)
        if not items:
            return False, "Менять нечего: позиция уже в нужном состоянии или у неё нет цены."
        order = {"dateIncoming": today(), "status": "PROCESSED", "comment": "Costera", "shortName": "",
                 "deletePreviousMenu": False,  # True стёрло бы весь остальной прейскурант
                 "dateTo": "2500-01-01", "items": items}
        print("MENU отправка:", json.dumps(order, ensure_ascii=False)[:3000], flush=True)
        post(iiko, "/api/v2/documents/menuChange", order)
        after = states(price_list(iiko))  # ответу на слово не верим
    was = states(before)
    changed = {(i["departmentId"], product_id, i["productSizeId"]) for i in items}
    if any(k not in changed and after.get(k) != v for k, v in was.items()):
        return False, "Приказ прошёл, но изменились и другие позиции прейскуранта. Проверьте его в iikoOffice."
    if any(after.get(k, (False, None))[0] != on for k in changed):
        return False, "iiko приняла приказ, но статус позиции не изменился. Проверьте приказы в iikoOffice."
    return True, "Возвращено в продажу." if on else "Снято с продажи."


FIND = """<input id="q" type="search" placeholder="Название позиции" autocomplete="off">
<div id="found"></div><p class="muted" id="none" style="text-align:center" hidden>Ничего не нашлось.</p>
<script>(function(){var all={{ items|tojson }},q=document.getElementById('q'),box=document.getElementById('found'),none=document.getElementById('none');
function show(){var t=q.value.trim().toLowerCase().replace(/ё/g,'е'),n=0;box.textContent='';
all.forEach(function(p){if(n>=40||(t&&p[1].toLowerCase().replace(/ё/g,'е').indexOf(t)<0))return;n++;
var a=document.createElement('a');a.href='/edit/item?id='+encodeURIComponent(p[0]);a.style.cssText='display:flex;justify-content:space-between;gap:12px;padding:14px 0;border-bottom:1px solid var(--line);text-decoration:none;color:inherit';
var b=document.createElement('b'),m=document.createElement('small');b.textContent=p[1];m.textContent=p[2];m.className='muted';a.append(b,m);box.append(a);});
none.hidden=n>0;}
q.addEventListener('input',show);show();})();</script>"""

EDIT = """<p class="bk"><a href="/edit">← Назад</a></p>
{% for e in errors %}<div class="note err">{{ e }}</div>{% endfor %}
{% if not allow %}<div class="note warn">Запись в iiko для этого заведения выключена.</div>{% endif %}
{% if sale %}<div class="note {{ 'ok' if sale.on else 'warn' }}">{% if sale.on %}Сейчас в продаже: {% for x in sale.prices %}{{ x|money }} ₸{{ ', ' if not loop.last }}{% endfor %}{% else %}Сейчас не в продаже{% endif %}
{% if sale.later %}<br><b>С {{ sale.later[0] }} в iiko запланировано: {{ 'в продажу' if sale.later[1] else 'снятие с продажи' }}.</b>{% endif %}</div>
{% if allow %}<a class="btn sec full" style="margin-bottom:14px" href="/edit/sale?id={{ p.id|urlencode }}&to={{ 'off' if sale.on else 'on' }}">{{ 'Снять с продажи' if sale.on else 'Вернуть в продажу' }}</a>{% endif %}{% endif %}
<form method="post" action="/edit/preview" data-busy="Проверяю…">{{ csrf() }}<input type="hidden" name="id" value="{{ p.id }}">
<div class="card"><p class="muted">{{ kind }}</p>
<label>Название<input name="name" required maxlength="120" value="{{ f.name }}" autocomplete="off"></label>
<label style="margin-top:14px">Группа<select name="parent"><option value="">Без группы</option>{% for id, n in groups %}<option value="{{ id }}" {{ 'selected' if f.parent == id }}>{{ n }}</option>{% endfor %}</select></label>
<label style="margin-top:14px">Цена в карточке, ₸<input name="price" inputmode="decimal" value="{{ f.price }}"></label>
<label style="display:flex;align-items:center;gap:10px;margin-top:16px;font-size:15px;font-weight:500;text-transform:none;letter-spacing:0;color:#151515"><input type="checkbox" name="in_menu" value="1" {{ 'checked' if f.in_menu }} style="width:22px;height:22px;min-height:0;margin:0">В меню (по карточке)</label></div>
<button class="btn full" type="submit" {{ 'disabled' if not allow }}>Предпросмотр</button></form>"""

CHECK = """<p class="bk"><a href="/edit/item?id={{ p.id }}">← Назад</a></p>
<div class="card"><h2>{{ p.name }}</h2>{% for field, old, new in rows %}<div style="padding:10px 0;border-bottom:1px solid var(--line)"><small class="muted">{{ field }}</small><br><s class="muted">{{ old }}</s> → <b>{{ new }}</b></div>{% endfor %}</div>
<form method="post" action="/edit/save" data-busy="Сохраняю…">{{ csrf() }}{% for k, v in f %}<input type="hidden" name="{{ k }}" value="{{ v }}">{% endfor %}
<button class="btn full" type="submit">Сохранить в iiko</button></form>"""

SALE = """<p class="bk"><a href="/edit/item?id={{ p.id|urlencode }}">← Назад</a></p>
<div class="card"><h2>{{ p.name }}</h2><p>{{ 'Вернуть в продажу' if on else 'Снять с продажи' }} с сегодняшнего дня.</p>
<p class="muted">В iiko будет проведён приказ об изменении прейскуранта только по этой позиции.</p></div>
{% if sale.later and sale.later[1] != on %}<div class="note warn">С {{ sale.later[0] }} в iiko уже запланировано {{ 'возвращение в продажу' if sale.later[1] else 'снятие с продажи' }}. Ваше изменение подействует только до этой даты.</div>{% endif %}
<form method="post" action="/edit/sale?id={{ p.id|urlencode }}&to={{ 'on' if on else 'off' }}" data-busy="Отправляю…">{{ csrf() }}
<button class="btn full" type="submit">{{ 'Вернуть в продажу' if on else 'Снять с продажи' }}</button></form>"""

FORM = """{% for e in errors %}<div class="note err">{{ e }}</div>{% endfor %}
{% if not allow %}<div class="note warn">Запись в iiko для этого заведения выключена.</div>{% endif %}
<form method="post" action="/add/preview" id="addform" data-busy="Проверяю…">{{ csrf() }}
<div class="card">
<label>Тип номенклатуры<select name="type" id="type">{% for k, n in types.items() %}<option value="{{ k }}" {{ 'selected' if f.get('type', 'GOODS') == k }}>{{ n }}</option>{% endfor %}</select></label>
<label style="margin-top:14px">Название<input name="name" required maxlength="120" value="{{ f.get('name', '') }}" autocomplete="off"></label>
<label style="margin-top:14px">Группа<select name="parent"><option value="">Без группы</option>{% for id, n in groups %}<option value="{{ id }}" {{ 'selected' if f.get('parent') == id }}>{{ n }}</option>{% endfor %}</select></label>
<label style="margin-top:14px">Единица измерения<select name="unit" id="unit" required><option value="">Выберите</option>{% for u in units %}<option value="{{ u.id }}" data-n="{{ u.name }}" {{ 'selected' if f.get('unit') == u.id }}>{{ u.name }}</option>{% endfor %}</select></label>
<label style="margin-top:14px">Цена продажи, ₸<input name="price" inputmode="decimal" value="{{ f.get('price', '') }}" placeholder="0"></label>
<label style="display:flex;align-items:center;gap:10px;margin-top:16px;font-size:15px;font-weight:500;text-transform:none;letter-spacing:0;color:#151515"><input type="checkbox" name="in_menu" value="1" {{ 'checked' if f.get('in_menu') }} style="width:22px;height:22px;min-height:0;margin:0">Добавить в меню всех точек продаж</label>
</div>
<div class="card" id="recipe"><h2>Техкарта на 1 единицу</h2>
<p class="muted">Количество пишите в единицах ингредиента: 200 г = 0,2 кг.</p>
<div id="rows">{% for ing, amount, out in rows %}<div class="ingrow" style="border-top:1px solid var(--line,#e5e5e5);padding:10px 0">
<input name="ing" list="ingredients" value="{{ ing }}" placeholder="Ингредиент" autocomplete="off">
<div style="display:flex;gap:8px;margin-top:8px"><input name="amount" inputmode="decimal" value="{{ amount }}" placeholder="Брутто"><input name="out" inputmode="decimal" value="{{ out }}" placeholder="Выход (можно пусто)"></div>
<span class="muted unit"></span></div>{% endfor %}</div>
<button type="button" class="btn sec full" id="more">+ ингредиент</button></div>
<datalist id="ingredients">{% for p in ingredients %}<option value="{{ p.name }}">{{ p.unit }}</option>{% endfor %}</datalist>
<button class="btn full" type="submit" {{ 'disabled' if not allow }}>Предпросмотр</button></form>
<script>
(function(){
var units={{ unit_of|tojson }},type=document.getElementById('type'),recipe=document.getElementById('recipe'),rows=document.getElementById('rows'),unit=document.getElementById('unit');
function show(){recipe.style.display=['DISH','PREPARED','MODIFIER'].indexOf(type.value)>=0?'':'none';if(!unit.value){var want=type.value==='DISH'?'порц':(type.value==='GOODS'||type.value==='PREPARED'?'кг':'шт');for(var i=0;i<unit.options.length;i++){if((unit.options[i].dataset.n||'').toLowerCase()===want){unit.selectedIndex=i;break}}}}
type.addEventListener('change',function(){unit.value='';show()});show();
rows.addEventListener('input',function(e){if(e.target.name==='ing'){var u=units[e.target.value];e.target.parentNode.querySelector('.unit').textContent=u?'единица: '+u:''}});
document.getElementById('more').addEventListener('click',function(){var n=rows.lastElementChild.cloneNode(true);n.querySelectorAll('input').forEach(function(i){i.value=''});n.querySelector('.unit').textContent='';rows.appendChild(n)});
})();
</script>"""

PREVIEW = """<div class="ph"><h1>Проверьте</h1><p>После отправки изменить или удалить можно только в iikoOffice.</p></div>
{% if d.similar %}<div class="note warn">Есть похожие: {{ d.similar|join(', ') }}. Убедитесь, что это не то же самое.</div>{% endif %}
<div class="card"><div class="check"><div style="flex:1">{{ types[d.type] }}</div><b>{{ d.name }}</b></div>
<div class="check"><div style="flex:1">Группа</div><b>{{ d.parent_name }}</b></div>
<div class="check"><div style="flex:1">Единица</div><b>{{ d.unit_name }}</b></div>
<div class="check"><div style="flex:1">Цена</div><b>{% if d.price %}{{ d.price|money }} ₸{% else %}нет{% endif %}</b></div><div class="check"><div style="flex:1">В меню</div><b>{{ 'да' if d.in_menu else 'нет' }}</b></div></div>
{% if d.type in ('DISH', 'PREPARED', 'MODIFIER') %}<div class="card"><h2>Техкарта</h2>{% for i in d['items'] %}<div class="check"><div style="flex:1;min-width:0">{{ i.name }}</div><b>{{ i.amount }} {{ i.unit }}{% if i.out != i.amount %} → {{ i.out }}{% endif %}</b></div>{% else %}<p class="muted">Без техкарты: продукты со склада списываться не будут.</p>{% endfor %}</div>{% endif %}
<form method="post" action="/add/save" data-busy="Создаю…">{{ csrf() }}<input type="hidden" name="token" value="{{ token }}">
{% for k, v in f %}<input type="hidden" name="{{ k }}" value="{{ v }}">{% endfor %}
<button class="btn full" type="submit">Создать</button></form>
<button type="button" class="btn sec full" onclick="history.back()">Назад</button>"""


def register(app, iiko_mod):
    def page(data, form, errors=()):
        units = {u["id"]: u.get("name") or "" for u in data["units"]}
        ingredients = sorted(({"name": p["name"], "unit": units.get(p.get("mainUnit"), "")} for p in data["products"]
                              if p.get("type") in ("GOODS", "PREPARED", "DISH")), key=lambda p: p["name"].lower())
        rows = list(zip(form.getlist("ing"), form.getlist("amount"), form.getlist("out"))) if form else []
        rows += [("", "", "")] * max(0, 3 - len(rows))
        return ui.render(TABS + FORM, "add", "Добавить", errors=list(errors), f=form or {}, rows=rows, ingredients=ingredients,
                         unit_of={p["name"]: p["unit"] for p in ingredients}, groups=group_names(data["groups"]),
                         types=TYPES, units=sorted(data["units"], key=lambda u: (u.get("name") or "").lower()), allow=tenant.can_write())

    def fail(exc):
        print("CATALOG error", ui.scrub(exc)[:300], flush=True)
        ui.flash("err", "Ошибка iiko: " + ui.scrub(exc)[:300])
        return redirect("/")

    def find(data, pid):
        return next((p for p in data["products"] if p["id"] == pid), None)

    def card(data, product, form=None, errors=(), sale=None):
        f = ({"name": form.get("name", ""), "parent": form.get("parent", ""), "price": form.get("price", ""), "in_menu": form.get("in_menu") == "1"}
             if form else {"name": product.get("name") or "", "parent": product.get("parent") or "",
                           "price": f"{float(product.get('defaultSalePrice') or 0):g}", "in_menu": bool(product.get("defaultIncludedInMenu"))})
        return ui.render(EDIT, "add", "Изменить", sale=sale, p=product, f=f, errors=list(errors), groups=group_names(data["groups"]),
                         kind=TYPES.get(product.get("type"), ""), allow=tenant.can_write())

    @app.get("/edit")
    def edit_list():
        try:
            data = load(iiko_mod.Iiko)
        except Exception as exc:
            return fail(exc)
        items = sorted(([p["id"], p.get("name") or "", TYPES.get(p.get("type"), "")] for p in data["products"]), key=lambda x: x[1].lower())
        return ui.render(TABS + FIND, "add", "Изменить", edit=True, items=items)

    @app.get("/edit/item")
    def edit_item():
        try:
            data = load(iiko_mod.Iiko)
        except Exception as exc:
            return fail(exc)
        product = find(data, request.args.get("id"))
        return card(data, product, sale=read_status(iiko_mod.Iiko, product["id"])) if product else redirect("/edit")

    @app.route("/edit/sale", methods=["GET", "POST"])
    def edit_sale():
        try:
            data = load(iiko_mod.Iiko)
        except Exception as exc:
            return fail(exc)
        product = find(data, request.args.get("id"))
        if not product or request.args.get("to") not in ("on", "off"):
            return redirect("/edit")
        on = request.args["to"] == "on"
        back = "/edit/item?id=" + product["id"]
        if not tenant.can_write():
            ui.flash("err", "Запись в iiko выключена.")
            return redirect(back)
        if request.method == "POST":
            ui.check_csrf()
            try:
                ok, text = set_sale(iiko_mod.Iiko, product["id"], on)
                db.audit(tenant.user(), "Прейскурант: " + ("в продажу" if on else "снято с продажи"), "product", product["id"],
                         {"позиция": product.get("name"), "результат": text})
                ui.flash("ok" if ok else "err", f"{product.get('name')}: {text}")
            except Refused as exc:
                ui.flash("err", ui.scrub(exc)[:300])
            except Exception as exc:
                print("MENU unknown", ui.scrub(exc)[:300], flush=True)
                ui.flash("err", "Нет ясного ответа от iiko. Проверьте приказы в iikoOffice, прежде чем повторять.")
            return redirect(back)
        sale = read_status(iiko_mod.Iiko, product["id"])
        if not sale:
            ui.flash("err", "Не удалось прочитать прейскурант.")
            return redirect(back)
        return ui.render(SALE, "add", "Продажа", p=product, on=on, sale=sale)

    @app.post("/edit/preview")
    def edit_preview():
        ui.check_csrf()
        try:
            data = load(iiko_mod.Iiko)
        except Exception as exc:
            return fail(exc)
        product = find(data, request.form.get("id"))
        if not product:
            return redirect("/edit")
        _, rows, errors = changes(request.form, product, data)
        if errors:
            return card(data, product, request.form, errors)
        hidden = [(k, v) for k, v in request.form.items(multi=True) if k != "_csrf"]
        return ui.render(CHECK, "add", "Проверка", p=product, rows=rows, f=hidden)

    @app.post("/edit/save")
    def edit_save():
        ui.check_csrf()
        if not tenant.can_write():
            ui.flash("err", "Запись в iiko выключена.")
            return redirect("/edit")
        try:
            data = load(iiko_mod.Iiko, force=True)  # свежая карточка, чтобы не затереть чужие правки
        except Exception as exc:
            return fail(exc)
        product = find(data, request.form.get("id"))
        if not product:
            ui.flash("err", "Такой позиции в iiko больше нет.")
            return redirect("/edit")
        new, rows, errors = changes(request.form, product, data)
        if errors:
            return card(data, product, request.form, errors)
        try:
            update(iiko_mod.Iiko, product, new)
        except Refused as exc:
            ui.flash("err", ui.scrub(exc)[:300])
            return card(data, product, request.form)
        except Exception as exc:
            print("CATALOG unknown", ui.scrub(exc)[:300], flush=True)
            ui.flash("err", "Нет ясного ответа от iiko. Проверьте позицию в iikoOffice, прежде чем повторять.")
            return redirect("/edit")
        _cache.pop(tenant.key(), None)
        db.audit(tenant.user(), "Номенклатура: изменено", "product", product["id"],
                 {"позиция": product.get("name"), **{field: f"{old} → {value}" for field, old, value in rows}})
        ui.flash("ok", f"«{new.get('name', product.get('name'))}» сохранено в iiko.")
        return redirect("/edit")

    @app.get("/add")
    def add_form():
        try:
            return page(load(iiko_mod.Iiko), None)
        except Exception as exc:
            return fail(exc)

    @app.post("/add/preview")
    def add_preview():
        ui.check_csrf()
        try:
            data = load(iiko_mod.Iiko)
            draft, errors = parse(request.form, data)
        except Exception as exc:
            return fail(exc)
        if errors:
            return page(data, request.form, errors)
        hidden = [(k, v) for k, v in request.form.items(multi=True) if k != "_csrf"]
        return ui.render(PREVIEW, "add", "Проверка", d=draft, f=hidden, types=TYPES, token=uuid.uuid4().hex)

    @app.post("/add/save")
    def add_save():
        ui.check_csrf()
        token = request.form.get("token") or ""
        if not tenant.can_write() or len(token) != 32:
            ui.flash("err", "Запись в iiko выключена.")
            return redirect("/add")
        try:
            data = load(iiko_mod.Iiko, force=True)  # заново: вдруг такую карточку уже успели создать
            draft, errors = parse(request.form, data)
        except Exception as exc:
            return fail(exc)
        if errors:
            return page(data, request.form, errors)
        with db.conn() as c:  # двойное нажатие не должно создать две карточки
            fresh = c.execute(db.text("INSERT INTO kv (k, v) VALUES (:k, '1') ON CONFLICT (k) DO NOTHING"), {"k": "add:" + token}).rowcount
        if not fresh:
            ui.flash("err", "Это уже отправлено. Проверьте в iikoOffice.")
            return redirect("/add")
        try:
            pid, warning = create(iiko_mod.Iiko, draft, data["products"])
        except Refused as exc:
            ui.flash("err", ui.scrub(exc)[:300])
            return page(data, request.form)
        except Exception as exc:
            print("CATALOG unknown", ui.scrub(exc)[:300], flush=True)
            ui.flash("err", "Нет ясного ответа от iiko. Проверьте в iikoOffice, появилась ли карточка, прежде чем повторять.")
            return redirect("/add")
        _cache.pop(tenant.key(), None)
        db.audit(tenant.user(), "Номенклатура: создано", "product", pid, {"название": draft["name"], "тип": TYPES[draft["type"]], "цена": draft["price"]})
        print("CATALOG created", draft["type"], pid, "chart", bool(draft["items"]) and not warning, flush=True)
        ui.flash("err" if warning else "ok", warning or f"«{draft['name']}» создано в iiko. Проверьте в iikoOffice.")
        return redirect("/add")
