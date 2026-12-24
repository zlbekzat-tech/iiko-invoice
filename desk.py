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
.desk-head{display:flex;align-items:center;justify-content:space-between;gap:14px}.desk-head .ph{margin:10px 0 0}.desk-head .ph h1{margin:0}
.period-picker{position:relative;flex:0 0 auto}.period-picker>summary{list-style:none;cursor:pointer;display:flex;align-items:center;gap:9px;padding:10px 13px;border:1px solid #e5e5e5;border-radius:12px;background:#fff;color:#171717;font-size:12px;font-weight:600;white-space:nowrap}.period-picker>summary::-webkit-details-marker{display:none}.period-picker>summary:after{content:'⌄';font-size:16px;color:#888}
.period-panel{position:absolute;right:0;top:calc(100% + 8px);z-index:50;width:min(310px,calc(100vw - 40px));padding:15px;background:#fff;border:1px solid #e8e8e8;border-radius:14px;box-shadow:0 12px 36px #00000018}
.period-presets{display:grid;grid-template-columns:repeat(3,1fr);gap:6px;margin-bottom:14px}.period-presets a{padding:9px 5px;text-align:center;text-decoration:none;color:#444;border:1px solid #e8e8e8;border-radius:8px;font-size:11px}.period-presets a.active{background:#171717;color:#fff;border-color:#171717}
.period-panel label{display:block;margin:9px 0 4px;font-size:10px;color:#888}.period-panel input{width:100%;min-height:40px;margin:0;padding:7px 9px;border:1px solid #e3e3e3;border-radius:8px;background:#fff;color:#171717;font:13px inherit}
.period-apply{width:100%;margin-top:13px;padding:11px;border:0;border-radius:8px;background:#171717;color:white;font:600 12px inherit}
.desk-accordion{margin:34px 0 0;border-top:1px solid #e7e7e7;border-bottom:1px solid #e7e7e7}.desk-accordion>summary{display:flex;align-items:center;justify-content:space-between;gap:12px;list-style:none;cursor:pointer;padding:19px 0;font-size:18px;font-weight:700}.desk-accordion>summary::-webkit-details-marker{display:none}.desk-accordion>summary:after{content:none}.desk-accordion .desk-count{margin-left:auto;margin-right:7px;color:#888;font-size:12px;font-weight:500}.desk-accordion .desk-section-link{color:#888;text-decoration:none;font-size:12px;font-weight:500}
.desk-shift{display:block;color:#171717;text-decoration:none;padding:15px 0;border-top:1px solid #eee}.desk-shift-top{display:flex;align-items:baseline;justify-content:space-between;gap:10px}.desk-shift-top>div{display:flex;align-items:baseline;gap:9px;min-width:0}.desk-shift-top>div b{font-size:14px;white-space:nowrap}.desk-shift-top>div span{font-size:11px;color:#858585;white-space:nowrap}.desk-shift-top>strong{font-size:15px;white-space:nowrap}
.desk-shift-bar{height:6px;background:#ededed;border-radius:10px;overflow:hidden;margin:11px 0 9px}.desk-shift-bar i{display:block;height:100%;background:#171717;border-radius:10px}.desk-shift-pay{display:flex;gap:12px;flex-wrap:wrap;color:#858585;font-size:10px}.desk-shift-pay b{color:#333;font-weight:500}.desk-shift-bottom{display:flex;align-items:center;gap:9px;margin-top:9px;min-height:18px}.desk-shift-bottom .pill{font-size:9px;padding:2px 6px}.desk-diff{font-size:10px;color:#b3261e}.desk-arrow{margin-left:auto;color:#999;font-size:18px}
@media(max-width:520px){.desk-head .ph h1{font-size:26px}.period-picker>summary{padding:9px 10px;font-size:11px}.desk-breakdown b{font-size:14px}}
</style>
<div class="desk-head"><div class="ph"><h1>Рабочий стол</h1><p>Продажи и кассовые смены.</p></div>
<details class="period-picker"><summary>{{ period_label }}</summary><div class="period-panel">
<div class="period-presets"><a class="{{ 'active' if preset=='today' }}" href="/desk?p=today">Сегодня</a><a class="{{ 'active' if preset=='week' }}" href="/desk?p=week">Неделя</a><a class="{{ 'active' if preset=='month' }}" href="/desk?p=month">Месяц</a></div>
<form method="get" action="/desk"><label for="date-from">Начало периода</label><input id="date-from" type="date" name="from" value="{{ d1 }}" required><label for="date-to">Конец периода</label><input id="date-to" type="date" name="to" value="{{ d2 }}" required><button class="period-apply" type="submit">Применить период</button></form>
</div></details></div>
{% if not persistent %}<div class="note warn">База данных не подключена: комментарии, разнесение расходов и журнал пропадут при перезапуске сервиса.</div>{% endif %}
{% if err %}<div class="note err">{{ err }}</div>{% else %}
<section class="desk-summary"><div class="desk-total"><small>ВЫРУЧКА · {{ period_label|upper }}</small><strong>{{ total|money0 }} ₸</strong><span>{{ count }} кассовых смен</span></div>
<div class="desk-breakdown"><div><small>НАЛИЧНЫЕ</small><b>{{ cash|money0 }}</b></div><div><small>КАРТА</small><b>{{ card|money0 }}</b></div><div><small>КРЕДИТ</small><b>{{ credit|money0 }}</b></div></div></section>
<details class="desk-accordion"><summary><span>Кассовые смены</span><span class="desk-accordion-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></svg></span></summary>
{% for s in shift_rows %}<a class="desk-shift" href="/shifts/{{ s.id }}"><div class="desk-shift-top"><div><b>№{{ s.num }}</b><span>{{ s.date }} · {{ s.time }}</span></div><strong>{{ s.total|money0 }} ₸</strong></div><div class="desk-shift-bar"><i style="width:{{ s.width }}%"></i></div><div class="desk-shift-pay"><span>Нал. <b>{{ s.cash|money0 }}</b></span><span>Карта <b>{{ s.card|money0 }}</b></span><span>Кредит <b>{{ s.credit|money0 }}</b></span></div><div class="desk-shift-bottom"><span class="pill {{ s.status_class }}">{{ s.status }}</span>{% if s.diff|abs > 0.005 %}<span class="desk-diff">Разница {{ s.diff|money }}</span>{% endif %}<span class="desk-arrow">›</span></div></a>
{% else %}<div class="empty"><b>Нет кассовых смен</b>За выбранный период данные не найдены.</div>{% endfor %}</details>{% endif %}"""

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
        elif preset == "week": period_label = "Последние 7 дней"
        elif preset == "month": period_label = "С начала месяца"
        err, rows = None, []
        cash = card = credit = 0.0
        shift_rows = []
        try:
            rows = shifts.enrich(shifts.load_list(core, d1, d2))
            rows.sort(key=lambda r: str(r.get("openDate") or ""), reverse=True)
            week = (tenant.key(), (today - timedelta(days=7)).isoformat(), today.isoformat(), "ANY")
            if week not in shifts.CACHE:
                shifts.refresh(core, week)  # чтобы вкладка «Смены» открылась сразу
        except Exception as e:
            err = "Не удалось получить смены из iiko: " + ui.scrub(e)
        for r in rows:
            sc, sb, sk = shifts.num(r, "salesCash"), shifts.num(r, "salesCard"), shifts.num(r, "salesCredit")
            total = sc + sb + sk
            cash += sc; card += sb; credit += sk
            opened = str(r.get("openDate") or "")
            status = "Открыта" if not r.get("closeDate") else {"ACCEPTED":"Принята","UNACCEPTED":"Не принята","HASWARNINGS":"Есть замечания"}.get(str(r.get("sessionStatus") or ""), str(r.get("sessionStatus") or "Закрыта"))
            status_class = "ok" if status == "Принята" else ("warn" if status in ("Открыта","Не принята","Есть замечания") else "")
            shift_rows.append({"id":r["_id"],"num":r.get("sessionNumber") or "—","date":f"{opened[8:10]}.{opened[5:7]}" if len(opened)>=10 else "—","time":opened[11:16] if len(opened)>=16 else "","total":total,"cash":sc,"card":sb,"credit":sk,"status":status,"status_class":status_class,"diff":shifts.num(r,"cashDiff"),"width":0,"_total":total})
        peak = max((s["_total"] for s in shift_rows), default=0)
        for s in shift_rows:
            s["width"] = round(s["_total"]/peak*100) if peak else 0
            del s["_total"]
        return ui.render(DESK,"desk","Рабочий стол",d1=d1,d2=d2,preset=preset,period_label=period_label,err=err,shift_rows=shift_rows,total=cash+card+credit,cash=cash,card=card,credit=credit,count=len(rows),persistent=db.PERSISTENT)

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
