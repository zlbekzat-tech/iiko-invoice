"""Рабочий стол бухгалтера (задачи по реальным данным) и диагностика подключения к iiko."""
import os
from collections import defaultdict
from datetime import date, timedelta

from flask import redirect, request

import db
import shifts
import ui

DESK = """<div class="ph"><h1>Рабочий стол</h1><p>Что требует внимания и как идут продажи.</p></div>
<div class="chips">{% for d,l in [(7,'7 дней'),(14,'14 дней'),(30,'30 дней')] %}<a class="chip {{ 'on' if d==days }}" href="/desk?days={{ d }}">{{ l }}</a>{% endfor %}<a class="chip" href="/invoices">+ Накладная</a></div>
{% if not persistent %}<div class="note warn">База данных не подключена: комментарии, разнесение расходов и журнал пропадут при перезапуске сервиса (нужна переменная DATABASE_URL).</div>{% endif %}
{% if err %}<div class="note err">{{ err }}</div>{% else %}
<div class="grid"><div class="card metric"><small>Выручка</small><b>{{ total|money0 }}</b></div><div class="card metric"><small>Наличные</small><b>{{ cash|money0 }}</b></div>
<div class="card metric"><small>Карта</small><b>{{ card|money0 }}</b></div><div class="card metric"><small>Кредит</small><b>{{ credit|money0 }}</b></div><div class="card metric"><small>Смен</small><b>{{ count }}</b></div></div>
<div class="two"><div class="card"><h2>Задачи ({{ tasks|length }})</h2>
{% for t in tasks %}<a class="check" style="color:inherit;text-decoration:none" href="/shifts/{{ t.id }}"><i>{{ '🔴' if t.kind == 'bad' else '🟡' }}</i><div style="flex:1"><b>Смена №{{ t.num }}</b> · {{ t.label }}<br><small class="muted">{{ t.when|when }} · {{ t.text }}</small></div><span class="muted">›</span></a>
{% else %}<div class="empty"><b>Всё в порядке</b>Непринятых смен, расхождений и неразнесённых расходов нет.</div>{% endfor %}</div>
<div class="card"><h2>Выручка по дням</h2>{% for d,v,w in days_rows %}<div style="display:grid;grid-template-columns:48px 1fr 92px;gap:8px;align-items:center;margin:9px 0"><span>{{ d[8:10] }}.{{ d[5:7] }}</span><div class="bar"><i style="width:{{ w }}%"></i></div><span class="num">{{ v|money0 }}</span></div>
{% else %}<div class="empty">Нет данных за период.</div>{% endfor %}<p class="muted" style="margin:10px 0 0"><small>Продажи по кассовым сменам: наличные + карта + кредит.</small></p></div></div>{% endif %}"""

DIAG = """<h1>Диагностика подключения</h1><p class="muted">Проверка идёт только на чтение. Если метод недоступен, функция, которая на него опирается, работать не будет, и мы увидим это сразу, а не по неверным данным.</p>
<div class="card table"><table><tr><th>Проверка</th><th>Результат</th><th>Подробности</th></tr>
{% for name,ok,info in results %}<tr><td>{{ name }}</td><td><span class="pill {{ 'ok' if ok is true else ('warn' if ok is none else 'bad') }}">{{ 'работает' if ok is true else ('не настроено' if ok is none else 'ошибка') }}</span></td><td>{{ info }}</td></tr>{% endfor %}</table></div>
<div class="card"><b>База данных:</b> {{ 'Postgres (постоянная)' if persistent else 'временный файл SQLite (данные пропадут при перезапуске)' }}</div>"""


def register(app, core):
    def desk():
        days = request.args.get("days", type=int) or 7
        days = days if days in (7, 14, 30) else 7
        d2, d1 = date.today().isoformat(), (date.today() - timedelta(days=days)).isoformat()
        err, tasks, by_day, rows = None, [], defaultdict(float), []
        cash = card = credit = 0.0
        try:
            rows = shifts.enrich(shifts.load_list(core, d1, d2))
        except Exception as e:
            err = "Не удалось получить смены из iiko: " + ui.scrub(e)
        for r in rows:
            cash += shifts.num(r, "salesCash"); card += shifts.num(r, "salesCard"); credit += shifts.num(r, "salesCredit")
            by_day[str(r.get("openDate"))[:10]] += shifts.num(r, "salesCash") + shifts.num(r, "salesCard") + shifts.num(r, "salesCredit")
            base = {"id": r["_id"], "num": r.get("sessionNumber") or "—", "when": r.get("openDate")}
            if r["_unaccepted"]:
                tasks.append({**base, "kind": "warn", "label": "Не принята", "text": "Закрыта, но не принята в iiko Office."})
            if abs(r["_diff"]) > 0.005:
                tasks.append({**base, "kind": "bad", "label": "Расхождение", "text": f"Разница по кассе: {ui.money(r['_diff'])}."})
            if r["_unalloc"] > 0.005:
                tasks.append({**base, "kind": "warn", "label": "Расходы", "text": f"Не разнесено: {ui.money(r['_unalloc'])}."})
        top = max(by_day.values(), default=0)
        days_rows = [(d, v, round(v / top * 100, 1) if top else 0) for d, v in sorted(by_day.items())]
        return ui.render(DESK, "desk", "Рабочий стол", days=days, err=err, tasks=tasks, total=cash + card + credit, cash=cash, card=card,
                         credit=credit, count=len(rows), days_rows=days_rows, persistent=db.PERSISTENT)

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
        if all(os.getenv(k) for k in ("IIKO_CLOUD_APP_ID", "IIKO_CLOUD_CLIENT_SECRET", "IIKO_CLOUD_API_KEY")):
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
