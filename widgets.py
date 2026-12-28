"""Рабочий стол: показатели, открытые и закрытые счета, отчёт о продажах (только чтение, отчёт по продажам iiko)."""
import time
from datetime import date, timedelta
from urllib.parse import urlencode

import requests
from flask import redirect, request

import tenant
import ui

_cache = {}
MONEY, COST, QTY = "DishDiscountSumInt", "ProductCostBase.ProductCost", "DishAmountInt"
ORDER = ["OpenDate.Typed", "OrderNum", "OpenTime", "CloseTime", "OrderWaiter.Name", "PayTypes", "TableNum"]
LIMIT = 300

CSS = """<style>
.cells{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin:0 0 12px}
.cell{display:block;border:1px solid #ececec;border-radius:16px;padding:12px 14px;min-width:0;color:inherit;text-decoration:none}
.cell small{display:block;font-size:12px;color:#888;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.cell b{display:block;font-size:18px;margin-top:4px;white-space:nowrap;font-variant-numeric:tabular-nums}
.cell em{display:block;font-style:normal;font-size:12px;color:#888;margin-top:2px}
a.cell small:after{content:" ›"}
.ln{display:flex;justify-content:space-between;gap:12px;padding:12px 0;border-bottom:1px solid var(--line);color:inherit;text-decoration:none}
.card>.ln:last-child{border-bottom:0}.card:has(>.ln:last-child){padding-bottom:0}
.ln>div{min-width:0}.ln>b{white-space:nowrap;font-variant-numeric:tabular-nums}
</style>"""

PART = CSS + """<div class="cells">
<div class="cell"><small>Выручка</small><b>{{ total|money0 }} ₸</b><em>{{ label }}</em></div>
<div class="cell"><small>Средний чек</small><b>{{ avg|money0 }} ₸</b><em>чеков: {{ checks }}</em></div>
<a class="cell" href="/desk/orders?state=open&{{ q }}"><small>Открытые счета</small><b>{{ open_sum|money0 }} ₸</b><em>{{ open_n }} шт</em></a>
<a class="cell" href="/desk/orders?state=closed&{{ q }}"><small>Закрытые счета</small><b>{{ total|money0 }} ₸</b><em>{{ checks }} шт</em></a>
<div class="cell"><small>Фудкост</small><b>{{ food ~ '%' if food is not none else '—' }}</b><em>{{ label }}</em></div>
<div class="cell"><small>К прошлому периоду</small><b>{{ '—' if diff is none else ('+' if diff > 0 else '') ~ diff ~ '%' }}</b><em>было {{ prev|money0 }} ₸</em></div>
{% for name, v in pays %}<div class="cell"><small>{{ name }}</small><b>{{ v|money0 }} ₸</b></div>{% endfor %}</div>
<a class="btn full" href="/desk/sales?{{ q }}">Продажи</a>"""

ORDERS = CSS + """<p><a href="/desk?{{ q }}">← Назад</a></p><div class="ph"><h1>{{ 'Открытые счета' if state == 'open' else 'Закрытые счета' }}</h1></div>
{% if err %}<div class="note err">{{ err }}</div>{% else %}<p class="muted" style="text-align:center">{{ label }} · {{ count }} шт · {{ total|money0 }} ₸</p>
<div class="card">{% for o in rows %}<a class="ln" href="/desk/order?{{ o.link }}&{{ q }}"><div><b>№ {{ o.num }}</b>{% if o.table %} · стол {{ o.table }}{% endif %}<br><small class="muted">{{ o.waiter }} · {{ o.when }}{% if o.pays %}<br>{{ o.pays|map(attribute=0)|join(', ') }}{% endif %}</small></div><b>{{ o.sum|money0 }} ₸</b></a>{% else %}<p class="muted">Таких счетов нет.</p>{% endfor %}
{% if count > rows|length %}<p class="muted">Показаны последние {{ rows|length }}.</p>{% endif %}</div>{% endif %}"""

ONE = CSS + """<p><a href="{{ back }}">← Назад</a></p><div class="ph"><h1>Счёт № {{ num }}</h1></div>
{% if err %}<div class="note err">{{ err }}</div>{% else %}
<div class="cells"><div class="cell"><small>Сумма</small><b>{{ o.sum|money0 }} ₸</b></div><div class="cell"><small>Статус</small><b>{{ 'Открыт' if o.open else 'Закрыт' }}</b></div>
<div class="cell"><small>Официант</small><b style="white-space:normal;font-size:15px">{{ o.waiter }}</b></div><div class="cell"><small>Стол</small><b>{{ o.table or '—' }}</b></div>
<div class="cell"><small>Открыт</small><b style="font-size:15px">{{ o.opened or '—' }}</b></div><div class="cell"><small>Закрыт</small><b style="font-size:15px">{{ o.closed or '—' }}</b></div></div>
<div class="card"><h2>Оплата</h2>{% for name, v in o.pays %}<div class="ln"><div>{{ name }}</div><b>{{ v|money0 }} ₸</b></div>{% else %}<p class="muted">Ещё не оплачен.</p>{% endfor %}</div>
<div class="card"><h2>Блюда</h2>{% for name, n, v in dishes %}<div class="ln"><div>{{ name }}<br><small class="muted">{{ n }} шт</small></div><b>{{ v|money0 }} ₸</b></div>{% endfor %}</div>{% endif %}"""

SALES = CSS + """<p><a href="/desk?{{ q }}">← Назад</a></p><div class="ph"><h1>Продажи</h1></div>
{% if err %}<div class="note err">{{ err }}</div>{% else %}<p class="muted" style="text-align:center">{{ label }}</p>
<div class="cells"><div class="cell"><small>Сумма</small><b>{{ total|money0 }} ₸</b></div><div class="cell"><small>Продано</small><b>{{ qty }} шт</b></div></div>
<div class="card">{% for name, n, v, share in rows %}<div class="ln"><div>{{ name }}<br><small class="muted">{{ n }} шт · {{ share }}%</small></div><b>{{ v|money0 }} ₸</b></div>{% else %}<p class="muted">За этот период продаж нет.</p>{% endfor %}</div>{% endif %}"""


def num(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def whole(v):
    return int(v) if v == int(v) else round(v, 2)


def when(v):
    """'2026-12-28T13:05:11' → '28.12 13:05'."""
    s = str(v or "")
    return f"{s[8:10]}.{s[5:7]} {s[11:16]}" if len(s) >= 16 else ""


def olap(core, a, b, group, sums):
    """Отчёт по продажам без удалённых; кэш на 2 минуты, чтобы переходы между экранами не ждали iiko."""
    key = (tenant.key(), a, b, tuple(group), tuple(sums))
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < 120:
        return hit[1]
    only = {"filterType": "IncludeValues", "values": ["NOT_DELETED"]}
    with core.Iiko() as iiko:
        columns = iiko.get("/api/v2/reports/olap/columns", reportType="SALES").json()
        body = {"reportType": "SALES", "buildSummary": "false", "groupByColFields": [],
                "groupByRowFields": [g for g in group if g in columns], "aggregateFields": [s for s in sums if s in columns],
                "filters": {"OpenDate.Typed": {"filterType": "DateRange", "periodType": "CUSTOM", "from": a.isoformat(), "to": b.isoformat(),
                                               "includeLow": "true", "includeHigh": "true"},
                            "DeletedWithWriteoff": only, "OrderDeleted": only}}
        r = requests.post(f"{iiko.url}/api/v2/reports/olap", params={"key": iiko.key}, json=body, verify=iiko.verify, timeout=120)
    if not r.ok:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
    data = r.json().get("data") or []
    if len(_cache) > 60:
        _cache.clear()
    _cache[key] = (time.time(), data)
    return data


def orders(rows):
    """Строки отчёта в счета. Открытый счёт: у него ещё нет времени закрытия."""
    found = {}
    for x in rows:
        day, number, opened = str(x.get("OpenDate.Typed") or "")[:10], str(x.get("OrderNum") or ""), str(x.get("OpenTime") or "")
        o = found.setdefault((day, number, opened), {"day": day, "num": number, "stamp": opened or day, "opened": when(opened), "closed": "",
                                                     "waiter": "", "table": "", "sum": 0.0, "cost": 0.0, "pays": {}, "open": True})
        o["sum"] += num(x.get(MONEY))
        o["cost"] += num(x.get(COST))
        o["waiter"] = o["waiter"] or str(x.get("OrderWaiter.Name") or "")
        o["table"] = o["table"] or str(x.get("TableNum") or "")
        if x.get("CloseTime"):
            o["open"], o["closed"] = False, when(x.get("CloseTime"))
            pay = str(x.get("PayTypes") or "Без оплаты")
            o["pays"][pay] = o["pays"].get(pay, 0.0) + num(x.get(MONEY))
    for o in found.values():
        o["waiter"] = o["waiter"] or "официант не указан"
        o["pays"] = sorted(o["pays"].items(), key=lambda p: -p[1])
        o["when"] = o["opened"] if o["open"] else o["closed"]
        o["link"] = urlencode({"day": o["day"], "num": o["num"], "t": o["stamp"]})
    return sorted(found.values(), key=lambda o: o["stamp"], reverse=True)


def previous(a, b):
    """С чем сравнивать: месяц с теми же числами прошлого месяца, остальное с таким же числом дней перед периодом."""
    if a.day == 1 and (b.year, b.month) == (a.year, a.month):
        last = a - timedelta(days=1)
        return last.replace(day=1), last.replace(day=min(b.day, last.day))
    days = (b - a).days + 1
    return a - timedelta(days=days), a - timedelta(days=1)


def collect(core, a, b):
    all_orders = orders(olap(core, a, b, ORDER, [MONEY, COST]))
    closed = [o for o in all_orders if not o["open"]]
    opened = [o for o in all_orders if o["open"]]
    pa, pb = previous(a, b)
    prev = sum(o["sum"] for o in orders(olap(core, pa, pb, ORDER, [MONEY, COST])) if not o["open"])
    total, cost = sum(o["sum"] for o in closed), sum(o["cost"] for o in closed)
    pays = {}
    for o in closed:
        for name, v in o["pays"]:
            pays[name] = pays.get(name, 0.0) + v
    return {"total": total, "checks": len(closed), "avg": total / len(closed) if closed else 0,
            "open_n": len(opened), "open_sum": sum(o["sum"] for o in opened),
            "food": round(cost / total * 100, 1) if total and cost else None,
            "prev": prev, "diff": round((total - prev) / prev * 100, 1) if prev else None,
            "pays": sorted(pays.items(), key=lambda p: -p[1])}


def span():
    a, b = date.fromisoformat(request.args["from"]), date.fromisoformat(request.args["to"])
    if a > b or (b - a).days > 366:
        raise ValueError("Некорректный диапазон")
    return a, b


def register(app, core):
    def page(tpl, title, **ctx):
        return ui.render(tpl, "desk", title, **ctx)

    def common():
        a, b = span()
        return a, b, {"q": urlencode({"from": a, "to": b}), "label": ui.span(a, b)}

    def failed(exc):
        print("WIDGETS error", ui.scrub(exc)[:300], flush=True)
        return "Не удалось получить данные из iiko: " + ui.scrub(exc)[:200]

    @app.get("/desk/widgets")
    def desk_widgets():
        try:
            a, b, ctx = common()
            return ui.env.from_string(PART).render(**ctx, **collect(core, a, b))
        except Exception as exc:
            return ui.env.from_string('<div class="note err">{{ e }}</div>').render(e=failed(exc))

    @app.get("/desk/orders")
    def desk_orders():
        try:
            a, b, ctx = common()
        except (KeyError, ValueError):
            return redirect("/desk")
        state = "open" if request.args.get("state") == "open" else "closed"
        try:
            found = [o for o in orders(olap(core, a, b, ORDER, [MONEY, COST])) if o["open"] == (state == "open")]
            return page(ORDERS, "Счета", err=None, state=state, rows=found[:LIMIT], count=len(found), total=sum(o["sum"] for o in found), **ctx)
        except Exception as exc:
            return page(ORDERS, "Счета", err=failed(exc), state=state, **ctx)

    @app.get("/desk/order")
    def desk_order():
        try:
            day = date.fromisoformat(request.args.get("day", ""))
        except ValueError:
            return redirect("/desk")
        number, stamp = request.args.get("num", ""), request.args.get("t", "")
        try:
            a, b = span()
        except (KeyError, ValueError):
            a = b = day
        back = "/desk?" + urlencode({"from": a, "to": b})
        try:
            rows = [x for x in olap(core, day, day, ORDER + ["DishName"], [MONEY, COST, QTY])
                    if str(x.get("OrderNum") or "") == number and (str(x.get("OpenTime") or "") or str(day)) == stamp]
            if not rows:
                raise ValueError("Счёт не найден.")
            o = orders(rows)[0]
            dishes = {}
            for x in rows:
                d = dishes.setdefault(str(x.get("DishName") or "—"), [0.0, 0.0])
                d[0] += num(x.get(QTY))
                d[1] += num(x.get(MONEY))
            back = "/desk/orders?" + urlencode({"state": "open" if o["open"] else "closed", "from": a, "to": b})
            return page(ONE, "Счёт", err=None, num=number, o=o, back=back, dishes=[(n, whole(q), v) for n, (q, v) in dishes.items()])
        except Exception as exc:
            return page(ONE, "Счёт", err=failed(exc), num=number, back=back)

    @app.get("/desk/sales")
    def desk_sales():
        try:
            a, b, ctx = common()
        except (KeyError, ValueError):
            return redirect("/desk")
        try:
            data = [x for x in olap(core, a, b, ["DishName", "CloseTime"], [MONEY, QTY]) if x.get("CloseTime")]  # открытые счета не продажи
            total, qty = sum(num(x.get(MONEY)) for x in data), sum(num(x.get(QTY)) for x in data)
            dishes = {}
            for x in data:
                d = dishes.setdefault(str(x.get("DishName") or "—"), [0.0, 0.0])
                d[0] += num(x.get(QTY))
                d[1] += num(x.get(MONEY))
            rows = [(n, whole(q), v, round(v / total * 100, 1) if total else 0) for n, (q, v) in sorted(dishes.items(), key=lambda i: -i[1][1])]
            return page(SALES, "Продажи", err=None, rows=rows, total=total, qty=whole(qty), **ctx)
        except Exception as exc:
            return page(SALES, "Продажи", err=failed(exc), **ctx)
