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
.seg{display:flex;gap:2px;padding:4px;margin:0 0 12px;background:#f2f2f2;border-radius:14px}
.seg>a,.seg>button{flex:1;display:flex;align-items:center;justify-content:center;min-height:40px;padding:0 4px;border-radius:11px;background:none;color:#666;text-decoration:none;font-size:13px;font-weight:600}
.seg>button{flex:0 0 46px}.seg>button:active{background:#e4e4e4}.seg>.on{background:#fff;color:#151515;box-shadow:0 1px 4px #0000001a}
.seg svg{width:20px;height:20px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round}
.dates{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin-bottom:12px}.dates input{min-width:0}.dates button{grid-column:1/-1}
</style>
<div class="ph"><h1>Рабочий стол</h1></div>
<nav class="seg">{% for key,name in (('today','Сегодня'),('yesterday','Вчера'),('week','Неделя'),('month','Месяц')) %}<a class="{{ 'on' if preset==key }}" href="/desk?p={{ key }}">{{ name }}</a>{% endfor %}
<button type="button" class="{{ 'on' if preset=='custom' }}" id="cal" aria-label="Выбрать даты"><svg viewBox="0 0 24 24"><rect x="4" y="5" width="16" height="15" rx="3"/><path d="M4 10h16M8 3v4M16 3v4"/></svg></button></nav>
<form class="dates" id="dates" method="get" action="/desk" {{ 'hidden' if preset!='custom' }}><label>С<input type="date" name="from" value="{{ d1 }}" required></label><label>По<input type="date" name="to" value="{{ d2 }}" required></label><button type="submit">Показать</button></form>
<script>document.getElementById('cal').addEventListener('click',function(){var f=document.getElementById('dates');f.hidden=!f.hidden;});</script>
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
        return ui.render(DESK,"desk","Рабочий стол",d1=d1,d2=d2,preset=preset,period_label=period_label,err=err,total=cash+card+credit,cash=cash,card=card,credit=credit,persistent=db.PERSISTENT)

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
