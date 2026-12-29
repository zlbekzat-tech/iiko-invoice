"""Приходные накладные и остатки на складах из iiko. Единственная запись: проведение накладной по кнопке."""
import os
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from flask import redirect, request

import db
import invoices
import pnl
import tenant
import ui
import widgets

core = None
_cache = {}  # (заведение, что) -> (время, данные)


def tabs(items, on):
    return '<nav class="tabseg big">' + "".join(
        f'<a class="{"on" if url == on else ""}" href="{url}">{name}</a>' for url, name in items) + "</nav>"


def invoice_tabs(on):
    return tabs((("/invoices", "Все накладные"), ("/invoices/new", "Новая накладная")), on)


def stock_tabs(on):
    return tabs((("/inventory", "Остатки на складах"), ("/inventory/new", "Инвентаризация")), on)


def cached(key, seconds, load):
    key = (tenant.key(),) + key
    hit = _cache.get(key)
    if not hit or time.time() - hit[0] > seconds:
        hit = _cache[key] = (time.time(), load())
        for k in [k for k, v in _cache.items() if time.time() - v[0] > 900]:
            del _cache[k]
    return hit[1]


def num(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def qty(v):
    return f"{v:,.3f}".rstrip("0").rstrip(".").replace(",", " ")


def names():
    """Все товары, включая удалённые и полуфабрикаты: в старых накладных и остатках бывают и они."""
    def load():
        with core.Iiko() as iiko:
            items = iiko.get("/api/v2/entities/products/list", includeDeleted="true").json()
            try:
                units = iiko.units()
            except Exception as e:
                print(f"UNITS error: {type(e).__name__}", flush=True)
                units = {}
        return {p["id"]: (p.get("name") or "без названия", units.get(p.get("mainUnit"), "")) for p in items}
    return cached(("names",), 600, load)


def documents(a, b):
    def load():
        with core.Iiko() as iiko:
            content = iiko.get("/api/documents/export/incomingInvoice",
                               **{"from": a.isoformat(), "to": b.isoformat()}).content
        out = []
        for n, d in enumerate(ET.fromstring(content).iter("document")):
            status = (d.findtext("status") or "").upper()
            if status == "DELETED":
                continue
            lines = [{"product": i.findtext("product") or i.findtext("productId"),
                      "amount": num(i.findtext("actualAmount") or i.findtext("amount")),
                      "price": num(i.findtext("price")), "sum": num(i.findtext("sum")),
                      "store": i.findtext("store") or ""} for i in d.iter("item")]
            day = str(d.findtext("dateIncoming") or d.findtext("incomingDate") or "")[:10]
            out.append({"id": d.findtext("id") or f"n{n}", "day": day, "status": status,
                        "number": d.findtext("incomingDocumentNumber") or d.findtext("documentNumber") or "без номера",
                        "supplier": d.findtext("supplier") or "",
                        "store": d.findtext("defaultStore") or (lines[0]["store"] if lines else ""),
                        "sum": round(sum(x["sum"] for x in lines), 2), "lines": lines})
        print(f"INVOICES документов {len(out)}", flush=True)
        return sorted(out, key=lambda d: (d["day"], d["number"]), reverse=True)
    return cached(("docs", a, b), 60, load)


def raw_documents(a, b):
    """Накладные периода как есть, без кэша: для проведения и проверки после него."""
    with core.Iiko() as iiko:
        content = iiko.get("/api/documents/export/incomingInvoice", **{"from": a.isoformat(), "to": b.isoformat()}).content
    return list(ET.fromstring(content).iter("document"))


def status_of(d):
    return (d.findtext("status") or "").upper()


def fill_dates(doc):
    """Выгрузка iiko может отдать не все даты, которые требует загрузка (ошибка «parsing date 'null'»).
    Недостающую берём из соседней в том же формате, что и при создании; имеющиеся не трогаем."""
    for el in list(doc):
        if el.tag in ("dateIncoming", "incomingDate", "dueDate") and (el.text or "").strip() in ("", "null"):
            doc.remove(el)
    have = doc.findtext("dateIncoming") or doc.findtext("incomingDate")
    if not have:
        return
    day = day_of(have)
    for tag, text in (("dateIncoming", day.strftime("%d.%m.%Y")), ("incomingDate", day.isoformat())):
        if doc.find(tag) is None:
            ET.SubElement(doc, tag).text = text


def day_of(text):
    text = text.strip()
    if "." in text[:10]:
        return datetime.strptime(text[:10], "%d.%m.%Y").date()
    return datetime.strptime(text[:10], "%Y-%m-%d").date()


def fingerprint(d):
    """Что после проведения должно остаться прежним: день прихода и сумма."""
    day = d.findtext("dateIncoming") or d.findtext("incomingDate")
    return day_of(day) if day else None, round(sum(num(i.findtext("sum")) for i in d.iter("item")), 2)


def fit_prices(doc):
    """При проведении iiko требует «количество × цена = сумма» до копейки, а в бумажной накладной сумму
    часто округляют. Сумму оставляем как есть и уточняем цену. Расхождение больше 1 ₸ - не округление:
    возвращаем такую строку, чтобы её проверил человек."""
    for i in doc.iter("item"):
        amount, price, total = (num(i.findtext(k)) for k in ("amount", "price", "sum"))
        discount = num(i.findtext("discountSum"))
        gap = abs(amount * price - discount - total)
        if not amount or not price or gap < 0.005:
            continue
        if gap > 1:
            return f"{qty(amount)} × {ui.money(price)} не сходится с суммой {ui.money(total)}"
        exact = (total + discount) / amount
        i.find("price").text = f"{exact:.9f}"
        net = i.find("priceWithoutVat")  # iiko сверяет и её; долю НДС сохраняем
        if net is not None:
            net.text = f"{num(net.text) * exact / price:.9f}"
    return ""


def snapshot(d):
    """Всё в накладной целиком: чтобы заметить любое изменение соседней с тем же номером."""
    return ET.tostring(d, encoding="unicode").strip()


def twin(one, other):
    return one.findtext("supplier") == other.findtext("supplier") and fingerprint(one) == fingerprint(other)


def conduct(a, b, doc_id):
    """Проводит накладную: отправляет её же обратно, изменив только статус. Возвращает (успех, текст)."""
    before = raw_documents(a, b)
    doc = next((d for d in before if d.findtext("id") == doc_id), None)
    if doc is None:
        return False, "Накладная не найдена в iiko."
    if status_of(doc) != "NEW":
        return False, "Накладная уже проведена или удалена."
    number = doc.findtext("documentNumber")
    if not number:
        return False, "У накладной нет учётного номера. Проведите её в iikoOffice."
    others = [d for d in before if d is not doc and d.findtext("documentNumber") == number and status_of(d) != "DELETED"]
    if any(status_of(d) == "PROCESSED" and twin(d, doc) for d in others):
        return False, ("Такая же накладная (тот же поставщик, день и сумма) уже проведена. "
                       "Похоже на повторную загрузку, поэтому не провожу.")
    for d in others:  # копия в лог: по ней накладную можно восстановить, если iiko заменит не ту
        print("CONDUCT тот же номер:", ET.tostring(d, encoding="unicode"), flush=True)
    kept = sorted(map(snapshot, others))
    # в лог - только шапка документа: по ней видно, чего не хватило, если iiko откажет
    print("CONDUCT выгрузка:", {e.tag: e.text for e in doc if len(e) == 0}, flush=True)
    was = fingerprint(doc)
    fill_dates(doc)
    wrong = fit_prices(doc)
    if wrong:
        return False, f"В строке накладной {wrong}. Исправьте её в iikoOffice."
    doc.find("status").text = "PROCESSED"
    with core.Iiko() as iiko:
        r = iiko.import_invoice(ET.tostring(doc, encoding="utf-8", xml_declaration=True))
    try:
        res = ET.fromstring(r.content)
        valid = (res.findtext("valid") or "").lower() == "true"
        detail = " ".join(filter(None, [res.findtext("errorMessage"), res.findtext("additionalInfo")]))
    except ET.ParseError:
        valid, detail = False, r.text[:300]
    # ответу iiko на слово не верим: перечитываем накладные
    same = [d for d in raw_documents(a, b) if d.findtext("documentNumber") == number and status_of(d) != "DELETED"]
    after = [d for d in same if d.findtext("id") == doc_id]
    rest = sorted(snapshot(d) for d in same if d.findtext("id") != doc_id)
    if rest != kept:
        return False, (f"После отправки изменилась другая накладная с номером {number} или появилась лишняя. "
                       "Не проводите следующие и проверьте этот номер в iikoOffice.")
    if after and status_of(after[0]) == "PROCESSED":
        if was[0] and fingerprint(after[0]) != was:
            return False, "Накладная проведена, но дата или сумма изменились. Проверьте её в iikoOffice."
        return True, "Накладная проведена."
    print("CONDUCT отказ:", detail[:1500], flush=True)
    return False, f"iiko не провела накладную. {detail}".strip()


def balances():
    def load():
        moment = datetime.now(ZoneInfo(os.getenv("APP_TZ", "Asia/Almaty"))).strftime("%Y-%m-%dT%H:%M:%S")
        with core.Iiko() as iiko:
            rows = iiko.get("/api/v2/reports/balance/stores", timestamp=moment).json()
        print(f"BALANCE строк {len(rows)}", flush=True)
        return [r for r in rows if abs(num(r.get("amount"))) >= 0.0005]
    return cached(("balance",), 60, load)


def day_label(iso):
    return f"{iso[8:10]}.{iso[5:7]}.{iso[:4]}" if len(iso) == 10 else iso


SEARCH = """<input type="search" id="find" placeholder="Поиск" aria-label="{{ hint }}" style="width:100%;margin-bottom:4px">
<script>document.getElementById('find').addEventListener('input',function(){var q=this.value.trim().toLowerCase();
document.querySelectorAll('#rows .ln').forEach(function(r){r.style.display=r.textContent.toLowerCase().indexOf(q)<0?'none':''})})</script>"""

ERR = """{% if err %}<div class="note err">{{ err }}</div>{% else %}"""

# Шапка страницы показывается сразу, а то, что читается из iiko, догружается под неё (пока крутится кружок).
SHELL = """<style>.dwait{width:26px;height:26px;margin:48px auto;border-radius:50%;border:2.5px solid #e4e4e4;border-top-color:#141414;animation:dwait .8s linear infinite}
@keyframes dwait{to{transform:rotate(360deg)}}</style>
<div id="data" data-url="{{ part_url }}"><div class="dwait" role="img" aria-label="Загрузка"></div></div>
<script>(function(){var d=document.getElementById('data');
fetch(d.dataset.url,{credentials:'same-origin'}).then(function(r){if(r.redirected){location.replace(r.url);return null;}if(!r.ok)throw 0;return r.text();}).then(function(h){if(h===null)return;d.innerHTML=h;
d.querySelectorAll('script').forEach(function(o){var n=document.createElement('script');n.textContent=o.textContent;o.replaceWith(n);});
}).catch(function(){d.innerHTML='<p class="muted" style="text-align:center">Не загрузилось. Обновите страницу.</p>';});})();</script>"""

LIST_HEAD = widgets.CSS + """{{ seg|safe }}{{ button }}"""

LIST = ERR + """
<div class="cells"><div class="cell"><small>Сумма</small><b>{{ total|money0 }} ₸</b></div><div class="cell"><small>Накладных</small><b>{{ docs|length }}</b></div></div>
{% if docs %}""" + SEARCH + """<div class="card" id="rows">{% for d in docs %}<a class="ln" href="{{ d.href }}"><div><b style="font-weight:600">{{ d.who }}</b><br><small class="muted">№ {{ d.number }} · {{ d.date }}{% if d.status == 'NEW' %} · не проведена{% endif %}</small></div><b>{{ d.sum|money0 }} ₸</b></a>{% endfor %}</div>
{% else %}<p class="muted" style="text-align:center">За этот период накладных нет.</p>{% endif %}{% endif %}"""

# «Назад» всегда ведёт к списку накладных: история браузера после проведения возвращала бы на экран проверки
ONE_HEAD = widgets.CSS + """<p class="bk"><a href="{{ back }}">← Все накладные</a></p>
<style>.inv-top{margin:-54px 0 18px;text-align:center;padding:0 46px}.inv-top b{display:block;font-size:32px;line-height:40px;font-variant-numeric:tabular-nums}
.inv-top span{display:block;font-size:15px;font-weight:600}.inv-meta{text-align:center;color:#888;font-size:13px;margin:0 0 16px}
.inv-st{display:inline-block;margin-top:10px;padding:5px 14px;border-radius:999px;font-size:12.5px;font-weight:700;background:var(--okbg);color:var(--ok)}
.inv-st.new{background:var(--warnbg);color:var(--warn)}
.inv-list{padding:2px 16px}.inv-list .ln:last-child{border-bottom:0}.inv-list .ln>b{white-space:nowrap}</style>"""

ONE = ERR + """<div class="inv-top"><b>{{ d.sum|money0 }} ₸</b><span>{{ who }}</span>
<i class="inv-st{{ ' new' if d.status == 'NEW' }}" style="font-style:normal">{{ 'Не проведена' if d.status == 'NEW' else 'Проведена' }}</i></div>
<p class="inv-meta">№ {{ d.number }} · {{ date }} · {{ store }} · позиций: {{ lines|length }}</p>
<div class="card inv-list">{% for name, sub, value in lines %}<div class="ln"><div>{{ name }}<br><small class="muted">{{ sub }}</small></div><b>{{ value|money0 }} ₸</b></div>{% endfor %}</div>
{% if post_url %}<a class="btn full" href="{{ post_url }}">Провести</a>{% endif %}{% endif %}"""

CONFIRM = widgets.CSS + """<p class="bk"><a href="{{ back }}">← Назад</a></p>
<div class="hero"><b>{{ d.sum|money0 }} ₸</b><span>{{ who }} · № {{ d.number }} · {{ date }}</span></div>
<div class="note warn">После проведения изменятся остатки и себестоимость. Отменить можно только в iikoOffice.</div>
<div class="card">{% for name, sub, value in lines %}<div class="ln"><div>{{ name }}<br><small class="muted">{{ sub }}</small></div><b>{{ value|money0 }} ₸</b></div>{% endfor %}</div>
<p class="muted" style="text-align:center">Склад: {{ store }}</p>
<form method="post" action="{{ action }}" data-busy="Провожу…">{{ csrf() }}<button class="btn full" type="submit">Провести накладную</button></form>"""

STORES_HEAD = widgets.CSS + """{{ seg|safe }}"""

STORES = ERR + """
<div class="cells"><div class="cell"><small>Остатки на сумму</small><b>{{ total|money0 }} ₸</b></div><div class="cell"><small>Складов</small><b>{{ stores|length }}</b></div></div>
<div class="card">{% for s in stores %}<a class="ln" href="/inventory?store={{ s.id|urlencode }}"><div><b style="font-weight:600">{{ s.name }}</b><br><small class="muted">Наименований: {{ s.count }}</small></div><b>{{ s.sum|money0 }} ₸</b></a>
{% else %}<p class="muted">Остатков нет.</p>{% endfor %}</div>{% endif %}"""

STORE = """<div class="ph"><h1>{{ name }}</h1></div>""" + ERR + """
<div class="cells"><div class="cell"><small>Остатки на сумму</small><b>{{ total|money0 }} ₸</b></div><div class="cell"><small>Позиций</small><b>{{ rows|length }}</b></div></div>
""" + SEARCH + """<div class="card" id="rows">{% for r in rows %}<div class="ln"><div>{{ r.name }}<br><small class="{{ 'muted' if r.amount > 0 }}"{% if r.amount < 0 %} style="color:var(--bad)"{% endif %}>{{ r.qty }} {{ r.unit }}</small></div><b>{{ r.sum|money0 }} ₸</b></div>
{% else %}<p class="muted">Остатков нет.</p>{% endfor %}</div>{% endif %}"""


def page(head, body, active, title, load, **shown):
    """Без part=1: сразу шапка и кружок. С part=1: только данные; load() читает их из iiko."""
    if not request.args.get("part"):
        url = request.path + "?" + pnl.urlencode(list(request.args.items(multi=True)) + [("part", "1")])
        return ui.render(head + SHELL, active, title, part_url=url, **shown)
    found = load()
    return ui.env.from_string(body).render(**found) if isinstance(found, dict) else found


def register(app, core_mod):
    global core
    core = core_mod

    def failed(e):
        print(f"STOCK error: {ui.scrub(e)[:300]}", flush=True)
        return f"Не удалось получить данные из iiko: {ui.scrub(e)[:200]}"

    def chosen():
        args = request.args.to_dict()
        args.setdefault("p", "c" if "from" in args else "m0")
        p, _, a, b = pnl.period(args)
        return p, a, b - timedelta(days=1)

    @app.get("/invoices")
    def invoices_list():
        p, a, last = chosen()
        button = ui.period_button(ui.span(a, last), [(name, "/invoices?" + pnl.urlencode([("p", k)]), p == k) for k, name in pnl.PERIODS],
                                  "/invoices", a.isoformat(), last.isoformat())

        def load():
            err, docs = None, []
            try:
                suppliers = {s["id"]: s["name"] for s in invoices.lookups()["suppliers"]}
                for d in documents(a, last):
                    docs.append(dict(d, who=suppliers.get(d["supplier"], "Поставщик не указан"), date=day_label(d["day"]),
                                     href="/invoices/view?" + pnl.urlencode([("from", a.isoformat()), ("to", last.isoformat()), ("id", d["id"])])))
            except Exception as e:
                err = failed(e)
            return {"err": err, "docs": docs, "total": sum(d["sum"] for d in docs), "hint": "Поставщик или номер"}

        return page(LIST_HEAD, LIST, "invoices", "Накладные", load, seg=invoice_tabs("/invoices"), button=button)

    @app.get("/invoices/view")
    def invoices_view():
        try:
            a, last = (datetime.strptime(request.args.get(k, ""), "%Y-%m-%d").date() for k in ("from", "to"))
        except ValueError:
            return redirect("/invoices")

        def load():
            err, d, who, store, lines = None, None, "", "", []
            try:
                d = next((x for x in documents(a, last) if x["id"] == request.args.get("id")), None)
                if not d:
                    return redirect("/invoices")
                look = invoices.lookups()
                who = {s["id"]: s["name"] for s in look["suppliers"]}.get(d["supplier"], "Поставщик не указан")
                stores = dict(look["stores"])
                store = stores.get(d["store"], "склад не указан")
                product = names()
                for x in d["lines"]:
                    name, unit = product.get(x["product"], ("товар без названия", ""))
                    other = f" · {stores.get(x['store'], '')}" if x["store"] and x["store"] != d["store"] else ""
                    price = x["price"] or (x["sum"] / x["amount"] if x["amount"] else 0)
                    lines.append((name, f"{qty(x['amount'])} {unit} × {ui.money(price)}{other}", x["sum"]))
            except Exception as e:
                err = failed(e)
            post_url = ""
            if d and d["status"] == "NEW" and tenant.can_write():
                post_url = "/invoices/post?" + pnl.urlencode([("from", a.isoformat()), ("to", last.isoformat()), ("id", d["id"])])
            found = {"err": err, "d": d, "who": who, "store": store, "lines": lines, "date": day_label(d["day"]) if d else "", "post_url": post_url}
            return found

        return page(ONE_HEAD, ONE, "invoices", "Накладная", load, back="/invoices?" + pnl.urlencode([("from", a), ("to", last)]))

    @app.route("/invoices/post", methods=["GET", "POST"])
    def invoices_post():
        try:
            a, last = (datetime.strptime(request.args.get(k, ""), "%Y-%m-%d").date() for k in ("from", "to"))
        except ValueError:
            return redirect("/invoices")
        doc_id = request.args.get("id", "")
        query = pnl.urlencode([("from", a.isoformat()), ("to", last.isoformat()), ("id", doc_id)])
        view = "/invoices/view?" + query
        if not tenant.can_write():
            ui.flash("err", "Запись в iiko для этого заведения выключена.")
            return redirect(view)
        if request.method == "POST":
            ui.check_csrf()
            try:
                ok, text = conduct(a, last, doc_id)
            except Exception as e:
                print(f"CONDUCT error: {ui.scrub(e)[:300]}", flush=True)
                ok, text = False, "Нет ясного ответа от iiko. Проверьте накладную в iikoOffice, прежде чем повторять."
            _cache.clear()
            print("CONDUCT", doc_id, ok, ui.scrub(text)[:200], flush=True)
            if ok:
                db.audit(tenant.user(), "Проведена приходная накладная", "invoice", doc_id, {})
            ui.flash("ok" if ok else "err", ui.scrub(text)[:300])
            return redirect(view)
        try:
            d = next((x for x in documents(a, last) if x["id"] == doc_id), None)
            if not d or d["status"] != "NEW":
                return redirect(view)
            look = invoices.lookups()
            stores, product = dict(look["stores"]), names()
            lines = []
            for x in d["lines"]:
                name, unit = product.get(x["product"], ("товар без названия", ""))
                price = x["price"] or (x["sum"] / x["amount"] if x["amount"] else 0)
                lines.append((name, f"{qty(x['amount'])} {unit} × {ui.money(price)}", x["sum"]))
            return ui.render(CONFIRM, "invoices", "Проведение", d=d, lines=lines, date=day_label(d["day"]), back=view, action="/invoices/post?" + query,
                             who={s["id"]: s["name"] for s in look["suppliers"]}.get(d["supplier"], "Поставщик не указан"),
                             store=stores.get(d["store"], "не указан"))
        except Exception as e:
            ui.flash("err", failed(e))
            return redirect(view)

    @app.get("/inventory")
    def stock_page():
        wanted = request.args.get("store")

        def load():
            try:
                rows = balances()
                stores = dict(invoices.lookups()["stores"])
                if wanted:
                    product = names()
                    found = []
                    for r in rows:
                        if r.get("store") == wanted:
                            name, unit = product.get(r.get("product"), ("товар без названия", ""))
                            found.append({"name": name, "unit": unit, "amount": num(r.get("amount")),
                                          "qty": qty(num(r.get("amount"))), "sum": num(r.get("sum"))})
                    found.sort(key=lambda x: x["name"].lower())
                    return {"err": None, "name": stores.get(wanted, "Склад"), "rows": found, "total": sum(x["sum"] for x in found),
                            "hint": "Название товара"}
                per = {}
                for r in rows:
                    s = per.setdefault(r.get("store"), {"id": r.get("store") or "", "name": stores.get(r.get("store"), "Склад"),
                                                        "sum": 0.0, "count": 0, "minus": 0})
                    s["sum"] += num(r.get("sum"))
                    s["count"] += 1
                    s["minus"] += num(r.get("amount")) < 0
                found = sorted(per.values(), key=lambda s: s["name"].lower())
                return {"err": None, "stores": found, "total": sum(s["sum"] for s in found)}
            except Exception as e:
                return {"err": failed(e), "stores": [], "rows": [], "name": "Склад", "total": 0}

        if wanted:
            return page(ONE_HEAD, STORE, "inventory", "Остатки", load, back="/inventory")
        return page(STORES_HEAD, STORES, "inventory", "Склад", load, seg=stock_tabs("/inventory"))
