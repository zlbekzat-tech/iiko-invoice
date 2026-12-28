"""Рабочий стол бухгалтера (задачи по реальным данным) и диагностика подключения к iiko."""
import tenant
import os
from collections import defaultdict
from datetime import date, timedelta

from flask import redirect, request

import db
import shifts
import ui

DESK = """<style>
.desk-head{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:12px;margin:0 0 20px}.desk-head h1{margin:0;font-size:28px;white-space:nowrap}
.period{position:relative;flex:none}
.period>summary{list-style:none;display:flex;align-items:center;gap:7px;min-height:40px;padding:0 12px;border-radius:999px;background:#151515;color:#fff;font-size:13px;font-weight:600;cursor:pointer;white-space:nowrap}
.period>summary::-webkit-details-marker{display:none}
.period svg{width:17px;height:17px;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}.period summary svg.chev{width:13px;height:13px;transition:transform .2s}.period[open] summary svg.chev{transform:rotate(180deg)}
.period-panel{position:absolute;right:0;top:calc(100% + 8px);z-index:50;width:min(280px,calc(100vw - 40px));padding:8px;background:#fff;border:1px solid #ececec;border-radius:20px;box-shadow:0 16px 44px #00000024}
.period-panel a{display:flex;justify-content:space-between;align-items:center;min-height:44px;padding:0 12px;border-radius:12px;color:#151515;text-decoration:none;font-size:15px;font-weight:500}
.period-panel a.on{background:#f2f2f2;font-weight:700}.period-panel a.on:after{content:"✓"}
.dates{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin-top:8px;padding:10px 4px 4px;border-top:1px solid #eee}
.dates input{min-width:0;padding:8px;font-size:14px!important;min-height:42px}.dates button{grid-column:1/-1;min-height:44px}
</style>
<div class="desk-head"><h1>Рабочий стол</h1>
<details class="period" id="period"><summary><svg viewBox="0 0 24 24"><rect x="4" y="5" width="16" height="15" rx="3"/><path d="M4 10h16M8 3v4M16 3v4"/></svg>{{ short }}<svg class="chev" viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></svg></summary>
<div class="period-panel">{% for key,name in (('today','Сегодня'),('yesterday','Вчера'),('week','Последние 7 дней'),('month','С начала месяца')) %}<a class="{{ 'on' if preset==key }}" href="/desk?p={{ key }}">{{ name }}</a>{% endfor %}
<form class="dates" method="get" action="/desk"><label>С<input type="date" name="from" value="{{ d1 }}" required></label><label>По<input type="date" name="to" value="{{ d2 }}" required></label><button type="submit">Показать</button></form></div></details></div>
<script>document.addEventListener('click',function(e){var p=document.getElementById('period');if(p.open&&!p.contains(e.target))p.open=false;});</script>
{% if not persistent %}<div class="note warn">База данных не подключена: комментарии, разнесение расходов и журнал пропадут при перезапуске сервиса.</div>{% endif %}
{% if err %}<div class="note err">{{ err }}</div>{% else %}
<section class="desk-summary"><div class="desk-total"><small>ВЫРУЧКА · {{ period_label|upper }}</small><strong>{{ total|money0 }} ₸</strong></div>
<div class="desk-breakdown"><div><small>НАЛИЧНЫЕ</small><b>{{ cash|money0 }}</b></div><div><small>КАРТА</small><b>{{ card|money0 }}</b></div><div><small>КРЕДИТ</small><b>{{ credit|money0 }}</b></div></div></section>{% endif %}"""

DIAG = """<h1>Диагностика подключения</h1><p class="muted">Проверка идёт только на чтение. Если метод недоступен, функция, которая на него опирается, работать не будет, и мы увидим это сразу, а не по неверным данным.</p>
<div class="card table"><table><tr><th>Проверка</th><th>Результат</th><th>Подробности</th></tr>
{% for name,ok,info in results %}<tr><td>{{ name }}</td><td><span class="pill {{ 'ok' if ok is true else ('warn' if ok is none else 'bad') }}">{{ 'работает' if ok is true else ('не настроено' if ok is none else 'ошибка') }}</span></td><td>{{ info }}</td></tr>{% endfor %}</table></div>
<div class="card"><b>База данных:</b> {{ 'Postgres (постоянная)' if persistent else 'временный файл SQLite (данные пропадут при перезапуске)' }}</div>"""


def register(app, core):
    def desk():
        today = date.today()
        preset = request.args.get("p", "")
        try:
            if preset == "today":
                start, end = today, today
            elif preset == "yesterday":
                start = end = today - timedelta(days=1)
            elif preset == "week":
                start, end = today - timedelta(days=6), today
            elif preset == "month":
                start, end = today.replace(day=1), today
            elif request.args.get("from") and request.args.get("to"):
                start, end = date.fromisoformat(request.args["from"]), date.fromisoformat(request.args["to"])
                if start > end or (end - start).days > 366: raise ValueError("Некорректный диапазон")
                preset = "custom"
            else:
                start, end, preset = today, today, "today"
        except ValueError:
            start, end, preset = today, today, "today"
        d1, d2 = start.isoformat(), end.isoformat()
        period_label = f"{start.day:02d}.{start.month:02d} — {end.day:02d}.{end.month:02d}"
        if preset == "today": period_label = "Сегодня"
        elif preset == "yesterday": period_label = "Вчера"
        elif preset == "week": period_label = "Последние 7 дней"
        elif preset == "month": period_label = "С начала месяца"
        err, rows = None, []
        cash = card = credit = 0.0
        try:
            rows = shifts.enrich(shifts.load_list(core, d1, d2))
            week = (tenant.key(), (today - timedelta(days=7)).isoformat(), today.isoformat(), "ANY")
            if week not in shifts.CACHE:
                shifts.refresh(core, week)  # чтобы вкладка «Смены» открылась сразу
        except Exception as e:
            err = "Не удалось получить смены из iiko: " + ui.scrub(e)
        for r in rows:
            cash += shifts.num(r, "salesCash"); card += shifts.num(r, "salesCard"); credit += shifts.num(r, "salesCredit")
        return ui.render(DESK,"desk","Рабочий стол",d1=d1,d2=d2,preset=preset,short={"week":"7 дней","month":"Месяц"}.get(preset,period_label.replace(" — ","–")),period_label=period_label,err=err,total=cash+card+credit,cash=cash,card=card,credit=credit,persistent=db.PERSISTENT)

    def diagnostics():
        results, today = [], date.today().isoformat()

        def run(name, fn):
            try:
                results.append((name, True, str(fn())))
            except Exception as e:
                results.append((name, False, ui.scrub(e)[:300]))

        try:
            with core.Iiko() as iiko:
                results.append(("Вход в iikoServer", True, "логин и пароль приняты"))
                run("Склады", lambda: f"найдено: {len(iiko.stores())}")
                run("Поставщики", lambda: f"найдено: {len(iiko.suppliers())}")
                run("Номенклатура (товары)", lambda: f"найдено: {len(iiko.products())}")
                run("Кассовые смены: список", lambda: f"за сегодня: {len(shifts.rows_of(iiko.get('/api/v2/cashshifts/list', openDateFrom=today, openDateTo=today, status='ANY').json()))}")
                run("OLAP-отчёты (поля продаж)", lambda: f"полей: {len(iiko.get('/api/v2/reports/olap/columns', reportType='SALES').json())}")
        except Exception as e:
            results.append(("Вход в iikoServer", False, ui.scrub(e)[:300]))
        if tenant.is_main() and all(os.getenv(k) for k in ("IIKO_CLOUD_APP_ID", "IIKO_CLOUD_CLIENT_SECRET", "IIKO_CLOUD_API_KEY")):
            import iiko_cloud
            orgs = []
            try:
                orgs = iiko_cloud.organizations()
                results.append(("iiko Cloud: организации", True, f"найдено: {len(orgs)}"))
            except Exception as e:
                results.append(("iiko Cloud: организации", False, ui.scrub(e)[:300]))
            org = orgs[0].get("id") if orgs and isinstance(orgs[0], dict) else None
            for kind, label in (("chart", "План счетов"), ("accounts", "Финансовые счета"), ("categories", "Статьи движения денег")):
                run(f"iiko Cloud: {label}", lambda k=kind: f"найдено (первые 100): {len(iiko_cloud.finance_list(k, org))}")
        else:
            results.append(("iiko Cloud API", None, "ключи IIKO_CLOUD_* не заданы (не обязательно)"))
        return ui.render(DIAG, "diag", "Диагностика", results=results, persistent=db.PERSISTENT)

    app.add_url_rule("/desk", "desk", desk)
    app.add_url_rule("/diagnostics", "diagnostics", diagnostics)
    app.add_url_rule("/cash-shifts", "old_cash_shifts", lambda: redirect("/shifts"))
    app.add_url_rule("/analytics", "old_analytics", lambda: redirect("/desk"))
