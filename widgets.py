"""Показатели рабочего стола из отчёта по продажам iiko (только чтение). Подгружаются отдельно, чтобы стол открывался сразу."""
import time
from datetime import date, timedelta

import requests
from flask import request

import tenant
import ui

_cache = {}

PART = """<style>
.w-grid{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin:0 0 10px}
.w{border:1px solid #ececec;border-radius:18px;padding:14px 16px;min-width:0}
.w>small{display:block;font-size:12px;color:#888;font-weight:600}.w>b{display:block;font-size:22px;margin-top:4px;white-space:nowrap;font-variant-numeric:tabular-nums}
.w>em{display:block;font-style:normal;font-size:12px;color:#888;margin-top:2px}
.w-wide{margin:0 0 10px}.w-wide h2{margin:0 0 10px;font-size:15px}
.hours{display:flex;align-items:flex-end;gap:3px;height:110px}.hours i{flex:1;min-width:0;background:#151515;border-radius:4px 4px 0 0;min-height:2px}
.hx{display:flex;gap:3px;margin-top:5px}.hx span{flex:1;min-width:0;text-align:center;font-size:9px;color:#999}
.ln{display:flex;justify-content:space-between;gap:12px;font-size:14px;padding:8px 0 4px}.ln b{white-space:nowrap}
.track{height:4px;border-radius:4px;background:#f0f0f0}.track i{display:block;height:4px;border-radius:4px;background:#151515}
</style>
<div class="w-grid">
<div class="w"><small>Средний чек</small><b>{{ avg|money0 }} ₸</b><em>чеков: {{ checks }}</em></div>
<div class="w"><small>Фудкост</small><b>{{ food ~ '%' if food is not none else '—' }}</b><em>по продажам</em></div></div>
<div class="w w-wide"><small>Сравнение выручки</small><b>{{ '—' if diff is none else ('+' if diff > 0 else '') ~ diff ~ '%' }}</b><em>{{ prev_label }}: {{ prev|money0 }} ₸</em></div>
{% if hours %}<div class="w w-wide"><h2>Выручка по часам</h2><div class="hours">{% for h, v, pct in hours %}<i style="height:{{ pct }}%" title="{{ h }}:00 — {{ v|money0 }} ₸"></i>{% endfor %}</div>
<div class="hx">{% for h, v, pct in hours %}<span>{{ h if loop.index0 % 2 == 0 else '' }}</span>{% endfor %}</div><small class="muted">Пик: {{ peak[0] }}:00, {{ peak[1]|money0 }} ₸</small></div>{% endif %}
{% if pays %}<div class="w w-wide"><h2>Выручка по оплатам</h2>{% for name, v, pct in pays %}<div class="ln"><span>{{ name }}</span><b>{{ v|money0 }} ₸</b></div><div class="track"><i style="width:{{ pct }}%"></i></div>{% endfor %}</div>{% endif %}
{% if dishes %}<div class="w w-wide"><h2>Топ-5 блюд</h2>{% for name, v, n, pct in dishes %}<div class="ln"><span>{{ loop.index }}. {{ name }}<br><small class="muted">{{ n }} шт</small></span><b>{{ v|money0 }} ₸</b></div><div class="track"><i style="width:{{ pct }}%"></i></div>{% endfor %}</div>{% endif %}
{% if not hours %}<p class="muted">За этот период продаж нет.</p>{% endif %}"""


def num(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def olap(iiko, columns, a, b, group, sums):
    only = {"filterType": "IncludeValues", "values": ["NOT_DELETED"]}
    body = {"reportType": "SALES", "buildSummary": "false", "groupByColFields": [], "groupByRowFields": group,
            "aggregateFields": [s for s in sums if s in columns],
            "filters": {"OpenDate.Typed": {"filterType": "DateRange", "periodType": "CUSTOM", "from": a.isoformat(), "to": b.isoformat(),
                                           "includeLow": "true", "includeHigh": "true"},
                        "DeletedWithWriteoff": only, "OrderDeleted": only}}
    r = requests.post(f"{iiko.url}/api/v2/reports/olap", params={"key": iiko.key}, json=body, verify=iiko.verify, timeout=120)
    if not r.ok:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
    return r.json().get("data") or []


def previous(a, b):
    """С чем сравнивать: месяц с теми же числами прошлого месяца, остальное с таким же числом дней перед периодом."""
    if a.day == 1 and (b.year, b.month) == (a.year, a.month):
        last = a - timedelta(days=1)
        return last.replace(day=1), last.replace(day=min(b.day, last.day))
    days = (b - a).days + 1
    return a - timedelta(days=days), a - timedelta(days=1)


def collect(core, a, b):
    pa, pb = previous(a, b)
    money, cost = "DishDiscountSumInt", "ProductCostBase.ProductCost"
    with core.Iiko() as iiko:
        columns = iiko.get("/api/v2/reports/olap/columns", reportType="SALES").json()
        count = next((c for c in ("UniqOrderId.OrdersCount", "UniqOrderId") if c in columns), "UniqOrderId")
        by_hour = olap(iiko, columns, a, b, ["HourOpen"], [money, count, cost])
        by_pay = olap(iiko, columns, a, b, ["PayTypes"], [money])
        by_dish = olap(iiko, columns, a, b, ["DishName"], [money, "DishAmountInt"])
        before = olap(iiko, columns, pa, pb, ["HourOpen"], [money])
    total = sum(num(x.get(money)) for x in by_hour)
    checks = int(sum(num(x.get(count)) for x in by_hour))
    prev = sum(num(x.get(money)) for x in before)
    hours = sorted((int(num(x.get("HourOpen"))), num(x.get(money))) for x in by_hour)
    top = max((v for _, v in hours), default=0)
    filled = dict(hours)
    if hours:
        hours = [(h, filled.get(h, 0.0), round(filled.get(h, 0.0) / top * 100) if top else 0) for h in range(hours[0][0], hours[-1][0] + 1)]
    pays = sorted(((str(x.get("PayTypes") or "Без оплаты"), num(x.get(money))) for x in by_pay), key=lambda p: -p[1])
    pays = [(n, v, max(0, round(v / total * 100)) if total else 0) for n, v in pays if abs(v) > 0.005]
    dishes = sorted(((str(x.get("DishName") or "—"), num(x.get(money)), num(x.get("DishAmountInt"))) for x in by_dish), key=lambda d: -d[1])[:5]
    dishes = [(n, v, int(q) if q == int(q) else round(q, 2), max(0, round(v / dishes[0][1] * 100)) if dishes[0][1] else 0) for n, v, q in dishes if v > 0]
    spent = sum(num(x.get(cost)) for x in by_hour)
    return {"avg": total / checks if checks else 0, "checks": checks, "prev": prev,
            "prev_label": ui.span(pa, pb), "diff": round((total - prev) / prev * 100, 1) if prev else None,
            "food": round(spent / total * 100, 1) if total and cost in columns else None,
            "hours": hours, "peak": max(((h, v) for h, v, _ in hours), key=lambda p: p[1], default=None), "pays": pays, "dishes": dishes}


def register(app, core):
    @app.get("/desk/widgets")
    def desk_widgets():
        try:
            a, b = date.fromisoformat(request.args["from"]), date.fromisoformat(request.args["to"])
            if a > b or (b - a).days > 366:
                raise ValueError("Некорректный диапазон")
            key = (tenant.key(), a, b)
            hit = _cache.get(key)
            if not hit or time.time() - hit[0] > 180:
                hit = _cache[key] = (time.time(), collect(core, a, b))
            return ui.env.from_string(PART).render(**hit[1])
        except Exception as exc:
            print("WIDGETS error", ui.scrub(exc)[:300], flush=True)
            return ui.env.from_string('<div class="note err">Не удалось получить показатели из iiko: {{ e }}</div>').render(e=ui.scrub(exc)[:200])
