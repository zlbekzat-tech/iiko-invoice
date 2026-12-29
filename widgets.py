"""Рабочий стол: показатели, открытые и закрытые счета, отчёт о продажах (только чтение, отчёт по продажам iiko)."""
import os
import time
from datetime import date, datetime, timedelta
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import requests
from flask import redirect, request

import openbills
import tenant
import ui

_cache = {}
MONEY, COST, QTY = "DishDiscountSumInt", "ProductCostBase.ProductCost", "DishAmountInt"
DISCOUNT = "DiscountSum"
SUMS = [MONEY, COST, DISCOUNT]
ORDER = ["OpenDate.Typed", "OrderNum", "OpenTime", "CloseTime", "OrderWaiter.Name", "PayTypes", "TableNum"]
LIMIT = 300

CSS = """<style>
.cells{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin:0 0 12px}
.cell{display:block;border:1px solid #ececec;border-radius:16px;padding:12px 14px;min-width:0;color:inherit;text-decoration:none}
.cell small{display:block;font-size:12px;color:#888;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.cell b{display:block;font-size:18px;margin-top:4px;white-space:nowrap;font-variant-numeric:tabular-nums}
.cell em{display:block;font-style:normal;font-size:12px;color:#888;margin-top:2px}
a.cell{padding:0;overflow:hidden;text-align:center}
a.cell small{display:block;background:#f4f4f4;color:#141414;font-size:12px;font-weight:700;padding:5px 6px;line-height:18px}
a.cell b{font-size:20px;line-height:26px;margin-top:6px}
a.cell em{color:#999;font-size:13px;line-height:18px;margin:0 0 7px}
a.cell.wait b{font-size:0;height:26px}
a.cell.wait b:before{content:"";display:block;box-sizing:border-box;width:20px;height:20px;margin:3px auto 0;border-radius:50%;border:2px solid #e4e4e4;border-top-color:#141414;animation:wait .8s linear infinite}
a.cell.wait em{visibility:hidden}
@keyframes wait{to{transform:rotate(360deg)}}
a.cell:active,a.ln:active{background:#f4f4f4}
.ln{display:flex;justify-content:space-between;gap:12px;padding:12px 0;border-bottom:1px solid var(--line);color:inherit;text-decoration:none}
.card>.ln:last-child{border-bottom:0}.card:has(>.ln:last-child){padding-bottom:0}
.hero{text-align:center;margin:0 0 18px;padding:0 46px}.bk+.hero,.bk+script+.hero{margin-top:-54px}
.hero b{display:block;font-size:32px;line-height:1.25;font-variant-numeric:tabular-nums}.hero span{display:block;font-size:13px;color:#888}
.ln>div{min-width:0}.ln>b{white-space:nowrap;font-variant-numeric:tabular-nums}
</style>"""

PART = CSS + """<div class="cells">
{% for c in cells %}<a class="cell{% if c.wait or c.lazy %} wait{% endif %}" href="{{ c.href }}"{% if c.lazy %} data-lazy="{{ c.lazy }}"{% endif %}><small><span>{{ c.name }}</span></small><b>{% if c.wait or c.lazy %}…{% else %}{{ c.value }}{% endif %}</b><em>{{ c.note }}</em></a>{% endfor %}</div>"""

BACK = """<p class="bk"><a href="{{ back }}" onclick="if(history.length>1){history.back();return false}">← Назад</a></p>"""

ONE_ERROR = CSS + BACK + """<div class="ph"><h1>Открытые счета</h1></div><div class="note err">Не удалось получить открытые счета: {{ e }}</div>"""

LIST = CSS + BACK + """{% if err %}<div class="note err">{{ err }}</div>{% else %}{% if top|length == 2 %}<div class="hero"><b>{{ top[0][1] }}</b><span>{% if title != 'Закрытые счета' %}{{ title }} · {% endif %}{{ top[1][0]|lower }}: {{ top[1][1] }} · {{ label }}</span></div>
{% else %}<div class="hero"><b style="font-size:22px">{{ title }}</b><span>{{ label }}</span></div>
{% if top %}<div class="cells">{% for name, value in top %}<div class="cell"><small>{{ name }}</small><b>{{ value }}</b></div>{% endfor %}</div>{% endif %}{% endif %}
{% if button %}<a class="btn sec full" style="margin-bottom:12px" href="{{ button[1] }}">{{ button[0] }}</a>{% endif %}
{% for cap, rows in sections %}<div class="card">{% if cap %}<h2>{{ cap }}</h2>{% endif %}{% for r in rows %}{% if r.href %}<a class="ln" href="{{ r.href }}">{% else %}<div class="ln">{% endif %}<div><b style="font-weight:600">{{ r.name }}</b>{% if r.sub %}<br><small class="muted">{{ r.sub }}</small>{% endif %}</div><b>{{ r.value }}</b>{% if r.href %}</a>{% else %}</div>{% endif %}{% else %}<p class="muted">{{ empty }}</p>{% endfor %}</div>{% endfor %}{% endif %}"""

ONE = CSS + BACK + """<div class="ph"><h1>Счёт № {{ num }}</h1></div>
{% if err %}<div class="note err">{{ err }}</div>{% else %}
<div class="cells"><div class="cell"><small>Сумма</small><b>{{ o.sum|money0 }} ₸</b></div><div class="cell"><small>Статус</small><b>{{ 'Открыт' if o.open else 'Закрыт' }}</b></div>
<div class="cell"><small>Официант</small><b style="white-space:normal;font-size:15px">{{ o.waiter }}</b></div><div class="cell"><small>Стол</small><b>{{ o.table or '—' }}</b></div>
<div class="cell"><small>Открыт</small><b style="font-size:15px">{{ o.opened or '—' }}</b></div><div class="cell"><small>Закрыт</small><b style="font-size:15px">{{ o.closed or '—' }}</b></div></div>
<div class="card"><h2>Оплата</h2>{% for name, v in o.pays %}<div class="ln"><div>{{ name }}</div><b>{{ v|money0 }} ₸</b></div>{% else %}<p class="muted">Ещё не оплачен.</p>{% endfor %}</div>
<div class="card"><h2>Блюда</h2>{% for name, n, v in dishes %}<div class="ln"><div>{{ name }}<br><small class="muted">{{ n }} шт</small></div><b>{{ v|money0 }} ₸</b></div>{% endfor %}</div>{% endif %}"""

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
                                                     "waiter": "", "table": "", "sum": 0.0, "cost": 0.0, "discount": 0.0, "pays": {}, "open": True})
        o["sum"] += num(x.get(MONEY))
        o["cost"] += num(x.get(COST))
        o["discount"] += num(x.get(DISCOUNT))
        o["waiter"] = o["waiter"] or str(x.get("OrderWaiter.Name") or "")
        o["table"] = o["table"] or str(x.get("TableNum") or "")
        if x.get("CloseTime"):
            o["open"], o["closed"], o["ct"] = False, when(x.get("CloseTime")), str(x.get("CloseTime"))[:19]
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


def compared(a, b, cmp=None, today=None):
    """Период сравнения той же длины. По умолчанию один день сравниваем с тем же днём неделю назад."""
    today = today or date.today()
    try:
        pa = date.fromisoformat(cmp or "")
    except ValueError:
        pa = None
    if pa is None:
        if a != b:
            return previous(a, b)
        pa = a - timedelta(days=7)
    return pa, min(pa + (b - a), today)


def short(a, b, today=None):
    today = today or date.today()
    if a == b:
        if a == today:
            return "Сегодня"
        if a == today - timedelta(days=1):
            return "Вчера"
        return f"{a.day} {ui.MONTHS[a.month - 1]}" + ("" if a.year == today.year else f" {a.year}")
    if b == today and (b - a).days == 6:
        return "7 дней"
    return f"{a.day:02d}.{a.month:02d}–{b.day:02d}.{b.month:02d}"


def figures(closed):
    total, cost, discount = (sum(o[k] for o in closed) for k in ("sum", "cost", "discount"))
    return {"Выручка": money(total), "Валовая прибыль": money(total - cost), "Открытые счета": "—", "Закрытые счета": money(total),
            "Себестоимость, ₸": money(cost), "Себестоимость, %": percent(cost, total),
            "Средний чек": money(total / len(closed) if closed else 0), "Заказов": str(len(closed)),
            "Сумма скидки": money(discount), "Процент скидки": percent(discount, total + discount)}


def money(v):
    return f"{v:,.0f}".replace(",", " ") + " ₸"


def percent(part, total):
    return f"{part / total * 100:.1f}%" if total and part else "—"


def row(name, value, sub="", href=""):
    return {"name": name, "value": value, "sub": sub, "href": href}


def day_name(d):
    return f"{d.day:02d}.{d.month:02d}"


def closed_of(core, a, b):
    return [o for o in orders(olap(core, a, b, ORDER, SUMS)) if not o["open"]]


def dishes_of(core, a, b):
    """Проданные блюда закрытых счетов: название → количество, сумма, себестоимость."""
    found = {}
    for x in olap(core, a, b, ["DishName", "CloseTime"], [MONEY, COST, QTY]):
        if not x.get("CloseTime"):
            continue
        d = found.setdefault(str(x.get("DishName") or "—"), {"name": str(x.get("DishName") or "—"), "qty": 0.0, "sum": 0.0, "cost": 0.0})
        d["qty"] += num(x.get(QTY))
        d["sum"] += num(x.get(MONEY))
        d["cost"] += num(x.get(COST))
    return sorted(found.values(), key=lambda d: -d["sum"])


def waiters_of(found):
    by = {}
    for o in found:
        w = by.setdefault(o["waiter"], {"name": o["waiter"], "sum": 0.0, "n": 0})
        w["sum"] += o["sum"]
        w["n"] += 1
    return sorted(by.values(), key=lambda w: -w["sum"])


def bill_rows(found, ctx, amount=None):
    rows = []
    for o in found[:LIMIT]:
        sub = " · ".join(x for x in (o["waiter"], o["when"], ", ".join(p for p, _ in o["pays"])) if x)
        rows.append(row(f"№ {o['num']}" + (f" · стол {o['table']}" if o["table"] else ""), money(amount(o) if amount else o["sum"]), sub,
                        f"/desk/order?{o['link']}&{ctx['q']}"))
    return rows


def cells(core, a, b, ctx, cmp=None, now=None):
    """Ячейки рабочего стола: сверху выбранный период, серым период сравнения; каждая открывается глубже."""
    now = now or datetime.now(ZoneInfo(os.getenv("APP_TZ", "Asia/Almaty"))).replace(tzinfo=None)
    closed = closed_of(core, a, b)
    pa, pb = compared(a, b, cmp, now.date())
    before = closed_of(core, pa, pb)
    if a <= now.date() <= b:  # сегодняшний день ещё идёт: прошлый берём до того же часа
        limit = f"{pb.isoformat()}T{now:%H:%M:%S}"
        before = [o for o in before if o["ct"] <= limit]
    this, old, q = figures(closed), figures(before), ctx["q"]

    def cell(name, path, extra):
        return {"name": name, "value": this[name], "note": old[name], "href": path + "?" + (urlencode(extra) + "&" if extra else "") + q}

    found = [cell(*x) for x in NAMES]
    for c in found:
        if c["name"] == "Открытые счета":
            c.update(value="…", lazy="/desk/open/cell")
    return found


NAMES = (("Выручка", "/desk/revenue", {}), ("Валовая прибыль", "/desk/food", {"by": "profit"}),
         ("Открытые счета", "/desk/open", {}), ("Закрытые счета", "/desk/orders", {"state": "closed"}),
         ("Себестоимость, ₸", "/desk/food", {}), ("Себестоимость, %", "/desk/food", {}),
         ("Средний чек", "/desk/waiters", {}), ("Заказов", "/desk/orders", {"state": "closed"}),
         ("Сумма скидки", "/desk/orders", {"state": "closed", "only": "discount"}),
         ("Процент скидки", "/desk/orders", {"state": "closed", "only": "discount"}))


def blank(a, b):
    """Стол до ответа iiko: все ячейки на местах, вместо цифр многоточие."""
    q = urlencode({"from": a, "to": b})
    found = [{"name": name, "value": "…", "note": "…", "wait": True, "href": path + "?" + (urlencode(extra) + "&" if extra else "") + q}
             for name, path, extra in NAMES]
    return ui.env.from_string(PART).render(cells=found)


def span():
    a, b = date.fromisoformat(request.args["from"]), date.fromisoformat(request.args["to"])
    if a > b or (b - a).days > 366:
        raise ValueError("Некорректный диапазон")
    return a, b


def register(app, core):
    def failed(exc):
        print("WIDGETS error", ui.scrub(exc)[:300], flush=True)
        return "Не удалось получить данные из iiko: " + ui.scrub(exc)[:200]

    def common():
        a, b = span()
        return a, b, {"q": urlencode({"from": a, "to": b}), "label": ui.span(a, b)}

    def detail(path):
        """Общий каркас экранов «глубже»: период из адреса, ошибки iiko показываются на странице."""
        def wrap(build):
            def view():
                try:
                    a, b, ctx = common()
                except (KeyError, ValueError):
                    return redirect("/desk")
                back = "/desk?" + ctx["q"]
                try:
                    title, top, sections, empty, *button = build(a, b, ctx)
                    return ui.render(LIST, "desk", title, top=top, sections=sections, empty=empty, err=None, back=back, label=ctx["label"], button=button[0] if button else None)
                except Exception as exc:
                    return ui.render(LIST, "desk", "Показатели", err=failed(exc), back=back)
            app.add_url_rule(path, "desk_" + build.__name__, view)
            return build
        return wrap

    @app.get("/desk/open/cell")
    def open_cell():
        try:
            opened = openbills.fetch()
            return {"value": money(sum(o["sum"] for o in opened)), "note": "—"}
        except Exception as exc:  # показываем прочерк, а не ноль
            print("OPEN error", ui.scrub(exc)[:300], flush=True)
            return {"value": "—", "note": "ошибка"}

    @app.get("/desk/widgets")
    def desk_widgets():
        try:
            a, b, ctx = common()
            _cache.clear()  # на столе только фактические цифры; переходы «глубже» берут то, что он только что прочитал
            return ui.env.from_string(PART).render(cells=cells(core, a, b, ctx, request.args.get("cmp")))
        except Exception as exc:
            return ui.env.from_string('<div class="note err">{{ e }}</div>').render(e=failed(exc))

    @detail("/desk/revenue")
    def revenue(a, b, ctx):
        found = closed_of(core, a, b)
        total = sum(o["sum"] for o in found)
        by, pays = {}, {}
        for o in found:
            key = o["day"] if a != b else o["stamp"][11:13]
            x = by.setdefault(key, [0.0, 0])
            x[0] += o["sum"]
            x[1] += 1
            for name, v in o["pays"]:
                pays[name] = pays.get(name, 0.0) + v
        times = []
        for key, (v, n) in sorted(by.items(), reverse=a != b):
            if a != b:
                d = date.fromisoformat(key)
                times.append(row(day_name(d), money(v), f"чеков: {n}", "/desk/revenue?" + urlencode({"from": d, "to": d})))
            else:
                times.append(row(f"{key}:00", money(v), f"чеков: {n}", "/desk/orders?" + urlencode({"state": "closed", "hour": key}) + "&" + ctx["q"]))
        kinds = [row(name, money(v), percent(v, total), "/desk/orders?" + urlencode({"state": "closed", "pay": name}) + "&" + ctx["q"])
                 for name, v in sorted(pays.items(), key=lambda p: -p[1])]
        return ("Выручка", [("Сумма", money(total)), ("Чеков", len(found))],
                [("По типам оплаты", kinds), ("По дням" if a != b else "По часам", times)], "Продаж нет.")

    @detail("/desk/compare")
    def compare(a, b, ctx):
        pa, pb = previous(a, b)
        sums = []
        for x, y in ((a, b), (pa, pb)):
            by = {}
            for o in closed_of(core, x, y):
                by[o["day"]] = by.get(o["day"], 0.0) + o["sum"]
            sums.append(by)
        now, before = sums
        rows = []
        for i in range((b - a).days + 1):
            d, p = a + timedelta(days=i), pa + timedelta(days=i)
            v, old = now.get(d.isoformat(), 0.0), before.get(p.isoformat(), 0.0) if p <= pb else 0.0
            diff = f"{(v - old) / old * 100:+.1f}%" if old else "—"
            rows.append(row(f"{day_name(d)} · {diff}", money(v), f"{day_name(p)}: {money(old)}", "/desk/revenue?" + urlencode({"from": d, "to": d})))
        total, old = sum(now.values()), sum(before.values())
        return "Сравнение", [("Сейчас", money(total)), ("Было · " + ui.span(pa, pb), money(old))], [("", rows[::-1])], "Продаж нет."

    @detail("/desk/orders")
    def orders_list(a, b, ctx):
        arg = request.args.get
        found = closed_of(core, a, b)
        title, amount = "Закрытые счета", lambda o: o["sum"]
        if arg("pay"):
            title, amount = arg("pay")[:60], lambda o: dict(o["pays"]).get(arg("pay"), 0.0)
            found = [o for o in found if arg("pay") in dict(o["pays"])]
        if arg("waiter"):
            title = arg("waiter")[:60]
            found = [o for o in found if o["waiter"] == arg("waiter")]
        if arg("hour"):
            title = f"Счета с {arg('hour')[:2]}:00"
            found = [o for o in found if o["stamp"][11:13] == arg("hour")]
        if arg("only") == "discount":
            title, amount = "Счета со скидкой", lambda o: o["discount"]
            found = [o for o in found if o["discount"]]
        total = sum(amount(o) for o in found)
        cap = f"Показаны последние {LIMIT}" if len(found) > LIMIT else ""
        return title, [("Сумма", money(total)), ("Счетов", len(found))], [(cap, bill_rows(found, ctx, amount))], "Таких счетов нет."

    @app.get("/desk/open")
    def open_list():
        back = "/desk"
        try:
            found = openbills.fetch()
        except Exception as exc:
            print("OPEN error", ui.scrub(exc)[:300], flush=True)
            return ui.render(ONE_ERROR, "desk", "Открытые счета", back=back, e=ui.scrub(exc)[:300])
        ident = request.args.get("id")
        if ident:
            o = next((o for o in found if o["id"] == ident), None)
            if o:
                return ui.render(ONE, "desk", "Счёт", err=None, num=o["num"], o=o, back="/desk/open", dishes=o["dishes"])
        rows = [row(f"№ {o['num']}" + (f" · стол {o['table']}" if o["table"] else ""), money(o["sum"]),
                    " · ".join(x for x in (o["waiter"], o["opened"], "пречек" if o["bill"] else "") if x),
                    "/desk/open?" + urlencode({"id": o["id"]})) for o in found]
        return ui.render(LIST, "desk", "Открытые счета", err=None, back=back, label="Сейчас на кассе", empty="Открытых счетов нет.",
                         top=[("Сумма", money(sum(o["sum"] for o in found))), ("Счетов", len(found))], sections=[("", rows)])

    @detail("/desk/waiters")
    def waiters(a, b, ctx):
        found = closed_of(core, a, b)
        rows = [row(w["name"], money(w["sum"] / w["n"]), f"чеков: {w['n']} · сумма {money(w['sum'])}",
                    "/desk/orders?" + urlencode({"state": "closed", "waiter": w["name"]}) + "&" + ctx["q"]) for w in waiters_of(found)]
        total = sum(o["sum"] for o in found)
        top = [("Средний чек", money(total / len(found) if found else 0)), ("Чеков", len(found))]
        if request.args.get("by") == "waiter":
            return "По официантам", top, [("", rows)], "Продаж нет."
        by = {}
        for o in found:
            x = by.setdefault(o["day"] if a != b else o["stamp"][11:13], [0.0, 0])
            x[0] += o["sum"]
            x[1] += 1
        times = []
        for key, (v, n) in sorted(by.items(), reverse=a != b):
            if a != b:
                d = date.fromisoformat(key)
                name, href = day_name(d), "/desk/waiters?" + urlencode({"from": d, "to": d})
            else:
                name, href = f"{key}:00", "/desk/orders?" + urlencode({"state": "closed", "hour": key}) + "&" + ctx["q"]
            times.append(row(name, money(v / n), f"чеков: {n} · сумма {money(v)}", href))
        return ("Средний чек", top, [("По дням" if a != b else "По часам", times)], "Продаж нет.",
                ("По официантам", "/desk/waiters?by=waiter&" + ctx["q"]))

    def dish_link(name, ctx):
        return "/desk/dish?" + urlencode({"name": name}) + "&" + ctx["q"]

    @detail("/desk/food")
    def food(a, b, ctx):
        found = dishes_of(core, a, b)
        total, cost = sum(d["sum"] for d in found), sum(d["cost"] for d in found)
        profit = request.args.get("by") == "profit"
        found.sort(key=lambda d: -(d["sum"] - d["cost"]) if profit else -d["cost"])
        rows = [row(d["name"], money(d["sum"] - d["cost"]) if profit else percent(d["cost"], d["sum"]),
                    f"продажи {money(d['sum'])} · себестоимость {money(d['cost'])}", dish_link(d["name"], ctx)) for d in found]
        return ("Валовая прибыль" if profit else "Себестоимость",
                [("Себестоимость, %", percent(cost, total)), ("Прибыль", money(total - cost) if cost else "—"), ("Выручка", money(total)), ("Себестоимость", money(cost))],
                [("По блюдам", rows)], "Продаж нет.")

    @detail("/desk/sales")
    def sales(a, b, ctx):
        found = dishes_of(core, a, b)
        total = sum(d["sum"] for d in found)
        rows = [row(d["name"], money(d["sum"]), f"{whole(d['qty'])} шт · {percent(d['sum'], total)}", dish_link(d["name"], ctx)) for d in found]
        return "Блюда", [("Сумма", money(total)), ("Продано", f"{whole(sum(d['qty'] for d in found))} шт")], [("", rows)], "Продаж нет."

    @detail("/desk/dish")
    def dish(a, b, ctx):
        name = request.args.get("name", "")
        d = next((d for d in dishes_of(core, a, b) if d["name"] == name), {"qty": 0, "sum": 0, "cost": 0})
        lines = [x for x in olap(core, a, b, ORDER + ["DishName"], [MONEY, COST, QTY]) if str(x.get("DishName") or "—") == name]
        found = [o for o in orders(lines) if not o["open"]]
        return (name[:80] or "Блюдо",
                [("Продано", f"{whole(d['qty'])} шт"), ("Сумма", money(d["sum"])), ("Себестоимость", money(d["cost"])), ("Себестоимость, %", percent(d["cost"], d["sum"]))],
                [("В каких счетах", bill_rows(found, ctx))], "Продаж нет.")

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
            rows = [x for x in olap(core, day, day, ORDER + ["DishName"], [MONEY, COST, DISCOUNT, QTY])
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
            return ui.render(ONE, "desk", "Счёт", err=None, num=number, o=o, back=back, dishes=[(n, whole(q), v) for n, (q, v) in dishes.items()])
        except Exception as exc:
            return ui.render(ONE, "desk", "Счёт", err=failed(exc), num=number, back=back)
