"""Просмотр приходных накладных и остатки на складах: всё читается из iiko, ничего не меняется."""
import os
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from flask import redirect, request

import fresh
import invoices
import pnl
import tenant
import ui
import widgets

core = None
_cache = {}  # (заведение, что) -> (время, данные)


def tabs(items, on):
    return '<nav class="tabseg">' + "".join(
        f'<a class="{"on" if url == on else ""}" href="{url}">{name}</a>' for url, name in items) + "</nav>"


def invoice_tabs(on):
    return tabs((("/invoices", "Все накладные"), ("/invoices/new", "Новая накладная")), on)


def stock_tabs(on):
    return tabs((("/inventory", "Остатки на складах"), ("/inventory/new", "Инвентаризация")), on)


def cached(key, load, seconds=fresh.TTL):
    key = (tenant.key(),) + key
    hit = _cache.get(key)
    if not hit or time.time() - hit[0] > seconds:
        hit = _cache[key] = (time.time(), load())
        for k in [k for k, v in _cache.items() if time.time() - v[0] > 900]:
            del _cache[k]
    fresh.used(hit[0])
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
    return cached(("names",), load)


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
    return cached(("docs", a, b), load)


def balances():
    def load():
        moment = datetime.now(ZoneInfo(os.getenv("APP_TZ", "Asia/Almaty"))).strftime("%Y-%m-%dT%H:%M:%S")
        with core.Iiko() as iiko:
            rows = iiko.get("/api/v2/reports/balance/stores", timestamp=moment).json()
        print(f"BALANCE строк {len(rows)}", flush=True)
        return [r for r in rows if abs(num(r.get("amount"))) >= 0.0005]
    return cached(("balance",), load)


def day_label(iso):
    return f"{iso[8:10]}.{iso[5:7]}.{iso[:4]}" if len(iso) == 10 else iso


SEARCH = """<input type="search" id="find" placeholder="{{ hint }}" aria-label="{{ hint }}" style="width:100%;margin-bottom:4px">
<script>document.getElementById('find').addEventListener('input',function(){var q=this.value.trim().toLowerCase();
document.querySelectorAll('#rows .ln').forEach(function(r){r.style.display=r.textContent.toLowerCase().indexOf(q)<0?'none':''})})</script>"""

ERR = """{% if err %}<div class="note err">{{ err }}</div>{% else %}"""

LIST = widgets.CSS + """<div class="ph"><h1>Накладные</h1></div>{{ seg|safe }}{{ button }}""" + ERR + """{{ refresh(here) }}
<div class="cells"><div class="cell"><small>Сумма</small><b>{{ total|money0 }} ₸</b></div><div class="cell"><small>Накладных</small><b>{{ docs|length }}</b></div></div>
{% if docs %}""" + SEARCH + """<div class="card" id="rows">{% for d in docs %}<a class="ln" href="{{ d.href }}"><div><b style="font-weight:600">{{ d.who }}</b><br><small class="muted">№ {{ d.number }} · {{ d.date }}{% if d.status == 'NEW' %} · не проведена{% endif %}</small></div><b>{{ d.sum|money0 }} ₸</b></a>{% endfor %}</div>
{% else %}<p class="muted" style="text-align:center">За этот период накладных нет.</p>{% endif %}{% endif %}"""

ONE = widgets.CSS + widgets.BACK + """<div class="ph"><h1>Накладная № {{ d.number if d else '' }}</h1></div>""" + ERR + """
<p style="text-align:center;margin:0 0 4px"><b>{{ who }}</b></p><p class="muted" style="text-align:center;margin-top:0">{{ date }} · {{ store }}</p>
<div class="cells"><div class="cell"><small>Сумма</small><b>{{ d.sum|money0 }} ₸</b></div><div class="cell"><small>Статус</small><b style="font-size:15px">{{ 'Не проведена' if d.status == 'NEW' else 'Проведена' }}</b></div></div>
<div class="card">{% for name, sub, value in lines %}<div class="ln"><div>{{ name }}<br><small class="muted">{{ sub }}</small></div><b>{{ value|money0 }} ₸</b></div>{% endfor %}</div>{% endif %}"""

STORES = widgets.CSS + """<div class="ph"><h1>Склад</h1></div>{{ seg|safe }}""" + ERR + """{{ refresh("/inventory") }}
<div class="cells"><div class="cell"><small>Остатки на сумму</small><b>{{ total|money0 }} ₸</b></div><div class="cell"><small>Складов</small><b>{{ stores|length }}</b></div></div>
<div class="card">{% for s in stores %}<a class="ln" href="/inventory?store={{ s.id|urlencode }}"><div><b style="font-weight:600">{{ s.name }}</b><br><small class="muted">{{ s.count }} поз.{% if s.minus %} · в минусе {{ s.minus }}{% endif %}</small></div><b>{{ s.sum|money0 }} ₸</b></a>
{% else %}<p class="muted">Остатков нет.</p>{% endfor %}</div>{% endif %}"""

STORE = widgets.CSS + widgets.BACK + """<div class="ph"><h1>{{ name }}</h1></div>""" + ERR + """{{ refresh(here) }}
<div class="cells"><div class="cell"><small>Остатки на сумму</small><b>{{ total|money0 }} ₸</b></div><div class="cell"><small>Позиций</small><b>{{ rows|length }}</b></div></div>
""" + SEARCH + """<div class="card" id="rows">{% for r in rows %}<div class="ln"><div>{{ r.name }}<br><small class="{{ 'muted' if r.amount > 0 }}"{% if r.amount < 0 %} style="color:var(--bad)"{% endif %}>{{ r.qty }} {{ r.unit }}</small></div><b>{{ r.sum|money0 }} ₸</b></div>
{% else %}<p class="muted">Остатков нет.</p>{% endfor %}</div>{% endif %}"""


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
        err, docs = None, []
        try:
            suppliers = {s["id"]: s["name"] for s in invoices.lookups()["suppliers"]}
            for d in documents(a, last):
                docs.append(dict(d, who=suppliers.get(d["supplier"], "Поставщик не указан"), date=day_label(d["day"]),
                                 href="/invoices/view?" + pnl.urlencode([("from", a.isoformat()), ("to", last.isoformat()), ("id", d["id"])])))
        except Exception as e:
            err = failed(e)
        return ui.render(LIST, "invoices", "Накладные", seg=invoice_tabs("/invoices"), button=button, err=err,
                         docs=docs, here="/invoices?" + pnl.urlencode([("p", p), ("from", a.isoformat()), ("to", last.isoformat())] if p == "c" else [("p", p)]), total=sum(d["sum"] for d in docs), hint="Поставщик или номер")

    @app.get("/invoices/view")
    def invoices_view():
        try:
            a, last = (datetime.strptime(request.args.get(k, ""), "%Y-%m-%d").date() for k in ("from", "to"))
        except ValueError:
            return redirect("/invoices")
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
        return ui.render(ONE, "invoices", "Накладная", err=err, d=d, who=who, store=store, lines=lines,
                         date=day_label(d["day"]) if d else "")

    @app.get("/inventory")
    def stock_page():
        wanted = request.args.get("store")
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
                return ui.render(STORE, "inventory", "Остатки", err=None, name=stores.get(wanted, "Склад"), rows=found,
                                 total=sum(x["sum"] for x in found), here="/inventory?" + pnl.urlencode([("store", wanted)]), hint="Название товара")
            per = {}
            for r in rows:
                s = per.setdefault(r.get("store"), {"id": r.get("store") or "", "name": stores.get(r.get("store"), "Склад"),
                                                    "sum": 0.0, "count": 0, "minus": 0})
                s["sum"] += num(r.get("sum"))
                s["count"] += 1
                s["minus"] += num(r.get("amount")) < 0
            found = sorted(per.values(), key=lambda s: s["name"].lower())
            return ui.render(STORES, "inventory", "Склад", err=None, seg=stock_tabs("/inventory"), stores=found,
                             total=sum(s["sum"] for s in found))
        except Exception as e:
            return ui.render(STORES, "inventory", "Склад", err=failed(e), seg=stock_tabs("/inventory"))
