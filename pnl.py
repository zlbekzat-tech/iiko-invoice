"""Отчёт о прибылях и убытках (ОПиУ) из проводок iiko: OLAP-отчёт TRANSACTIONS, поле Sum.ResignedSum
(знак уже приведён iiko так, что доходы, себестоимость и расходы положительны в своём направлении)."""
import io
from datetime import date, timedelta

import requests
from flask import Response, request

import ui

TYPES = [("INCOME", "Выручка"), ("COST_OF_GOODS_SOLD", "Себестоимость"), ("EXPENSES", "Расходы")]
PERIODS = [("m1", "Прошлый месяц"), ("m0", "Этот месяц"), ("q", "3 месяца"), ("y", "С начала года")]

MONTHS = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря")


def span(a, b):
    """«1 – 28 декабря 2026»."""
    end = f"{b.day} {MONTHS[b.month - 1]} {b.year}"
    if a == b:
        return end
    if (a.year, a.month) == (b.year, b.month):
        return f"{a.day} – {end}"
    start = f"{a.day} {MONTHS[a.month - 1]}" + ("" if a.year == b.year else f" {a.year}")
    return f"{start} – {end}"


PAGE = """<style>
.kpi{margin:0 0 14px;border:1px solid #ececec;border-radius:20px;padding:4px 16px}
.kpi>div{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:13px 0;border-bottom:1px solid #eee}.kpi>div:last-child{border:0}
.kpi span{font-size:14px;color:#666;font-weight:500}.kpi span small{display:block;font-size:12px;color:#999}
.kpi b{font-size:19px;white-space:nowrap;font-variant-numeric:tabular-nums}.kpi .main{display:block;padding:16px 0}.kpi .main b{display:block;font-size:32px;margin-top:2px}
.ph~.when{display:flex;align-items:center;gap:6px;width:auto;min-height:0;margin:2px 0 14px;padding:6px 16px;background:none;border:0;box-shadow:none;color:#151515;font-family:inherit;font-size:18px;font-weight:700;cursor:pointer}
</style>
<div class="ph"><h1>Прибыли и убытки</h1></div>
<div class="chips">{% for k,l in periods %}<a class="chip {{ 'on' if k == p }}" href="/pnl?p={{ k }}">{{ l }}</a>{% endfor %}</div>
<button type="button" class="when" id="own">{{ when }}<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 9l6 6 6-6"/></svg></button>
<form class="row" method="get" id="range" style="margin-bottom:14px" hidden><input type="hidden" name="p" value="c">
<label>С<input type="date" name="from" value="{{ a.isoformat() }}"></label><label>По<input type="date" name="to" value="{{ last.isoformat() }}"></label><button>Показать</button></form>
<script>document.getElementById('own').addEventListener('click',function(e){var f=document.getElementById('range');f.hidden=!f.hidden;});</script>

{% if err %}<div class="note err">{{ err }}</div>{% else %}
<div class="kpi"><div class="main"><span>Выручка</span><b>{{ t.income|money0 }} ₸</b></div>
<div><span>Валовая прибыль<small>{{ t.gross_pct }}% выручки</small></span><b>{{ t.gross|money0 }} ₸</b></div>
<div><span>Чистая прибыль<small>{{ t.net_pct }}% выручки</small></span><b>{{ t.net|money0 }} ₸</b></div>
<div><span>Food cost<small>себестоимость к выручке</small></span><b>{{ t.food_pct }}%</b></div></div>
<div class="card">{% for r in rows %}<div style="display:flex;justify-content:space-between;gap:12px;padding:{{ '12px 0' if r.kind != 'line' else '8px 0' }};border-bottom:1px solid var(--line);{{ 'font-size:17px;' if r.kind == 'result' }}">
<div style="min-width:0;padding-left:{{ '14px' if r.kind == 'line' else '0' }}"><span style="{{ 'font-weight:700' if r.kind != 'line' }}">{{ r.label }}</span><br><small class="muted">{{ r.sub }}</small></div>
<div class="num" style="{{ 'font-weight:700' if r.kind != 'line' }}">{{ r.cur|money0 }}</div></div>{% endfor %}</div>
<a class="btn sec full" href="/pnl.xlsx?p={{ p }}&from={{ a.isoformat() }}&to={{ last.isoformat() }}">Скачать в Excel</a>{% endif %}"""


def add_months(d, n):
    m = d.month - 1 + n
    return d.replace(year=d.year + m // 12, month=m % 12 + 1, day=1)


def period(args):
    """Возвращает (ключ, название, начало, конец не включая)."""
    today, first = date.today(), date.today().replace(day=1)
    p = args.get("p", "m1")
    if p == "c":
        try:
            a, b = date.fromisoformat(args["from"]), date.fromisoformat(args["to"]) + timedelta(days=1)
            if a < b:
                return "c", "Свой период", a, b
        except (KeyError, ValueError):
            pass
        p = "m1"
    if p == "m0":
        return p, "Этот месяц", first, today + timedelta(days=1)
    if p == "q":
        return p, "Последние 3 месяца", add_months(first, -3), first
    if p == "y":
        return p, "С начала года", today.replace(month=1, day=1), today + timedelta(days=1)
    return "m1", "Прошлый месяц", add_months(first, -1), first


def fetch(core, spans):
    """OLAP по проводкам для каждого периода: {тип: {статья: сумма}}."""
    out = []
    with core.Iiko() as iiko:
        for a, b in spans:
            body = {"reportType": "TRANSACTIONS", "buildSummary": "false", "groupByColFields": [],
                    "groupByRowFields": ["Account.Type", "Account.AccountHierarchyTop", "Account.Name"], "aggregateFields": ["Sum.ResignedSum"],
                    "filters": {"DateTime.DateTyped": {"filterType": "DateRange", "periodType": "CUSTOM", "from": a.isoformat(), "to": b.isoformat(),
                                                      "includeLow": "true", "includeHigh": "false"},
                                "Account.Type": {"filterType": "IncludeValues", "values": [t for t, _ in TYPES]}}}
            r = requests.post(f"{iiko.url}/api/v2/reports/olap", params={"key": iiko.key}, json=body, verify=iiko.verify, timeout=120)
            if not r.ok:
                raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
            data = {t: {} for t, _ in TYPES}
            for row in r.json().get("data") or []:
                top, name = (row.get("Account.AccountHierarchyTop") or "").strip(), (row.get("Account.Name") or "").strip()
                label = name if not top or top == name else f"{top} / {name}"
                bucket = data.get(row.get("Account.Type"))
                if bucket is not None:
                    bucket[label] = bucket.get(label, 0.0) + float(row.get("Sum.ResignedSum") or 0)
            out.append(data)
    return out


def pct(x, base):
    return round(x / base * 100, 1) if base else 0


def build(cur, prev):
    """Строки отчёта и итоги. cur/prev: {тип: {статья: сумма}}."""
    tot = {t: sum(cur[t].values()) for t, _ in TYPES}
    ptot = {t: sum(prev[t].values()) for t, _ in TYPES}
    income = tot["INCOME"]

    def sub(c, p):
        return f"{pct(c, income)}% выручки" if income else ""

    rows = []

    def section(t, title):
        rows.append({"kind": "total", "label": title, "cur": tot[t], "sub": sub(tot[t], ptot[t])})
        labels = sorted(set(cur[t]) | set(prev[t]), key=lambda k: -abs(cur[t].get(k, 0)))
        for k in labels:
            c, p = cur[t].get(k, 0.0), prev[t].get(k, 0.0)
            if abs(c) > 0.005 or abs(p) > 0.005:
                rows.append({"kind": "line", "label": k, "cur": c, "sub": sub(c, p)})

    section("INCOME", "Выручка")
    section("COST_OF_GOODS_SOLD", "Себестоимость")
    gross, pgross = income - tot["COST_OF_GOODS_SOLD"], ptot["INCOME"] - ptot["COST_OF_GOODS_SOLD"]
    rows.append({"kind": "result", "label": "Валовая прибыль", "cur": gross, "sub": sub(gross, pgross)})
    section("EXPENSES", "Расходы")
    net, pnet = gross - tot["EXPENSES"], pgross - ptot["EXPENSES"]
    rows.append({"kind": "result", "label": "Чистая прибыль", "cur": net, "sub": sub(net, pnet)})
    totals = {"income": income, "gross": gross, "net": net, "gross_pct": pct(gross, income), "net_pct": pct(net, income),
              "food_pct": pct(tot["COST_OF_GOODS_SOLD"], income)}
    return rows, totals


def register(app, core):
    def prepare():
        p, label, a, b = period(request.args)
        length = b - a
        pa, pb = a - length, a
        cur, prev = fetch(core, [(a, b), (pa, pb)])
        rows, totals = build(cur, prev)
        return {"p": p, "label": label, "a": a, "last": b - timedelta(days=1), "pa": pa, "plast": pb - timedelta(days=1), "rows": rows, "t": totals}

    @app.get("/pnl")
    def pnl():
        p, label, a, b = period(request.args)
        try:
            ctx = prepare()
            err = None
        except Exception as e:
            err, ctx = "Не удалось получить отчёт из iiko: " + ui.scrub(e)[:300], {"p": p, "label": label, "a": a, "last": b - timedelta(days=1),
                                                                                  "pa": a, "plast": a, "rows": [], "t": {}}
        return ui.render(PAGE, "pnl", "Прибыли и убытки", periods=PERIODS, err=err, when=span(ctx["a"], ctx["last"]), **ctx)

    @app.get("/pnl.xlsx")
    def pnl_xlsx():
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font
        ctx = prepare()
        wb = Workbook()
        ws = wb.active
        ws.title = "Прибыли и убытки"
        ws.append([f"Отчёт о прибылях и убытках: {ctx['a'].strftime('%d.%m.%Y')} — {ctx['last'].strftime('%d.%m.%Y')}"])
        ws["A1"].font = Font(bold=True, size=13)
        ws.append([])
        ws.append(["Статья", "Сумма", "Пояснение"])
        for c in ws[3]:
            c.font = Font(bold=True)
        for r in ctx["rows"]:
            ws.append([("    " if r["kind"] == "line" else "") + r["label"], round(r["cur"], 2), r["sub"]])
            if r["kind"] != "line":
                for c in ws[ws.max_row]:
                    c.font = Font(bold=True)
            ws.cell(row=ws.max_row, column=2).number_format = "#,##0.00"
            ws.cell(row=ws.max_row, column=2).alignment = Alignment(horizontal="right")
        ws.column_dimensions["A"].width = 46
        ws.column_dimensions["B"].width = 18
        ws.column_dimensions["C"].width = 40
        buf = io.BytesIO()
        wb.save(buf)
        name = f"pnl_{ctx['a'].isoformat()}_{ctx['last'].isoformat()}.xlsx"
        return Response(buf.getvalue(), mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})
