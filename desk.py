"""Рабочий стол бухгалтера (задачи по реальным данным) и диагностика подключения к iiko."""
import os
from collections import defaultdict
from datetime import date, timedelta

from flask import redirect, request

import db
import shifts
import ui

DESK = """<div class="ph desk-head">
<div><h1>Рабочий стол</h1><p>Продажи и кассовые смены.</p></div>
<nav class="period-switch">{% for d,l in [(7,'7д'),(14,'14д'),(30,'30д')] %}<a class="{{ 'on' if d==days }}" href="/desk?days={{ d }}">{{ l }}</a>{% endfor %}</nav>
</div>
{% if not persistent %}<div class="note warn">База данных не подключена: комментарии, разнесение расходов и журнал пропадут при перезапуске сервиса.</div>{% endif %}
{% if err %}<div class="note err">{{ err }}</div>{% else %}
<section class="desk-summary">
<div class="desk-total"><small>ВЫРУЧКА ЗА {{ days }} ДНЕЙ</small><strong>{{ total|money0 }} ₸</strong><span>{{ count }} кассовых смен</span></div>
<div class="desk-breakdown">
<div><small>НАЛИЧНЫЕ</small><b>{{ cash|money0 }}</b></div>
<div><small>КАРТА</small><b>{{ card|money0 }}</b></div>
<div><small>КРЕДИТ</small><b>{{ credit|money0 }}</b></div>
</div></section>
<section class="desk-shifts">
<div class="desk-section-head"><h2>Кассовые смены</h2><a href="/shifts">Все смены <span>›</span></a></div>
{% for s in shift_rows %}
<a class="desk-shift" href="/shifts/{{ s.id }}">
<div class="desk-shift-top"><div><b>№{{ s.num }}</b><span>{{ s.date }} · {{ s.time }}</span></div><strong>{{ s.total|money0 }} ₸</strong></div>
<div class="desk-shift-bar"><i style="width:{{ s.width }}%"></i></div>
<div class="desk-shift-pay"><span>Нал. <b>{{ s.cash|money0 }}</b></span><span>Карта <b>{{ s.card|money0 }}</b></span><span>Кредит <b>{{ s.credit|money0 }}</b></span></div>
<div class="desk-shift-bottom"><span class="pill {{ s.status_class }}">{{ s.status }}</span>{% if s.diff %}<span class="desk-diff">Разница: {{ s.diff|money }}</span>{% endif %}<span class="desk-arrow">›</span></div>
</a>
{% else %}<div class="empty"><b>Нет кассовых смен</b>За выбранный период данные не найдены.</div>{% endfor %}
</section>{% endif %}"""

DIAG = """<h1>Диагностика подключения</h1><p class="muted">Проверка идёт только на чтение. Если метод недоступен, функция, которая на него опирается, работать не будет, и мы увидим это сразу, а не по неверным данным.</p>
<div class="card table"><table><tr><th>Проверка</th><th>Результат</th><th>Подробности</th></tr>
{% for name,ok,info in results %}<tr><td>{{ name }}</td><td><span class="pill {{ 'ok' if ok is true else ('warn' if ok is none else 'bad') }}">{{ 'работает' if ok is true else ('не настроено' if ok is none else 'ошибка') }}</span></td><td>{{ info }}</td></tr>{% endfor %}</table></div>
<div class="card"><b>База данных:</b> {{ 'Postgres (постоянная)' if persistent else 'временный файл SQLite (данные пропадут при перезапуске)' }}</div>"""


def register(app, core):
    def desk():
        days = request.args.get("days", type=int) or 7
        days = days if days in (7, 14, 30) else 7
        d2, d1 = date.today().isoformat(), (date.today() - timedelta(days=days)).isoformat()
        err, rows = None, []
        cash = card = credit = 0.0
        shift_rows = []
        try:
            rows = shifts.enrich(shifts.load_list(core, d1, d2))
            rows.sort(key=lambda r: str(r.get("openDate") or ""), reverse=True)
        except Exception as e:
            err = "Не удалось получить смены из iiko: " + ui.scrub(e)
        for r in rows:
            sc = shifts.num(r, "salesCash")
            sb = shifts.num(r, "salesCard")
            sk = shifts.num(r, "salesCredit")
            total = sc + sb + sk
            cash += sc
            card += sb
            credit += sk
            opened = str(r.get("openDate") or "")
            status = "Открыта" if not r.get("closeDate") else {
                "ACCEPTED": "Принята", "UNACCEPTED": "Не принята",
                "HASWARNINGS": "Есть замечания"
            }.get(str(r.get("sessionStatus") or ""), str(r.get("sessionStatus") or "Закрыта"))
            status_class = "ok" if status == "Принята" else ("warn" if status in ("Открыта", "Не принята", "Есть замечания") else "")
            shift_rows.append({
                "id": r["_id"], "num": r.get("sessionNumber") or "—",
                "date": f"{opened[8:10]}.{opened[5:7]}" if len(opened) >= 10 else "—",
                "time": opened[11:16] if len(opened) >= 16 else "",
                "total": total, "cash": sc, "card": sb, "credit": sk,
                "status": status, "status_class": status_class,
                "diff": abs(shifts.num(r, "cashDiff")) > 0.005,
                "width": 0, "_total": total
            })
        peak = max((s["_total"] for s in shift_rows), default=0)
        for s in shift_rows:
            s["width"] = round(s["_total"] / peak * 100) if peak else 0
            del s["_total"]
        return ui.render(DESK, "desk", "Рабочий стол", days=days, err=err, shift_rows=shift_rows,
                         total=cash + card + credit, cash=cash, card=card, credit=credit,
                         count=len(rows), persistent=db.PERSISTENT)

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
