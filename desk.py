"""Рабочий стол бухгалтера (задачи по реальным данным) и диагностика подключения к iiko."""
import tenant
import os
from collections import defaultdict
from datetime import date, timedelta

from flask import redirect, request

import db
import shifts
import ui
import widgets

DESK = """<style>
</style>
<div class="desk-head"><h1>Рабочий стол</h1>
{{ button }}</div>
{% if not persistent %}<div class="note warn">База данных не подключена: комментарии, разнесение расходов и журнал пропадут при перезапуске сервиса.</div>{% endif %}
<div id="widgets" data-place="{{ place }}" data-url="/desk/widgets?from={{ d1 }}&to={{ d2 }}">{{ blank|safe }}</div>
<script>(function(){var w=document.getElementById('widgets');
function get(u){return fetch(u,{credentials:'same-origin'}).then(function(r){if(!r.ok||r.redirected)throw 0;return r;});}
function fail(c){c.classList.remove('wait');c.querySelector('b').textContent='—';c.querySelector('em').textContent='';}
var still=matchMedia('(prefers-reduced-motion: reduce)').matches;
function digit(){return String(Math.floor(Math.random()*10));}
function roll(){w.querySelectorAll('.cell.wait b[data-mask]').forEach(function(b){b.textContent=b.dataset.mask.replace(/8/g,digit);});}
/* типы оплат заранее неизвестны: помним только их названия, чтобы ячейки сразу стояли на местах */
var memo='pays:'+w.dataset.place;
try{var grid=w.querySelector('.cells'),proto=grid.firstElementChild;JSON.parse(localStorage.getItem(memo)||'[]').forEach(function(n){var c=proto.cloneNode(true);c.href=c.getAttribute('href').replace('/desk/revenue?','/desk/orders?state=closed&pay='+encodeURIComponent(n)+'&');c.querySelector('small span').textContent=n;grid.appendChild(c);});}catch(e){}
if(!still){roll();setInterval(roll,70);}
function count(el){var t=el.textContent,start;if(still||!/\\d/.test(t))return;
function step(now){start=start||now;var k=Math.min((now-start)/600,1),n=Math.floor(k*t.length);
el.textContent=k<1?t.slice(0,n)+t.slice(n).replace(/\\d/g,digit):t;if(k<1)requestAnimationFrame(step);}
el.textContent=t.replace(/\\d/g,digit);requestAnimationFrame(step);}
get(w.dataset.url).then(function(r){return r.text();}).then(function(h){w.innerHTML=h;try{localStorage.setItem(memo,JSON.stringify([].map.call(w.querySelectorAll('a.cell[href*="pay="] small span'),function(s){return s.textContent;})));}catch(e){}w.querySelectorAll('.cell:not(.wait) b').forEach(count);w.querySelectorAll('[data-lazy]').forEach(function(c){
get(c.dataset.lazy).then(function(r){return r.json();}).then(function(x){c.classList.remove('wait');var b=c.querySelector('b');b.textContent=x.value;c.querySelector('em').textContent=x.note;count(b);}).catch(function(){fail(c);});});
}).catch(function(){w.querySelectorAll('.cell').forEach(fail);w.insertAdjacentHTML('afterbegin','<p class="muted" style="text-align:center">Показатели не загрузились. Обновите страницу.</p>');});})();</script>"""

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
                ready = {(today, today): "today", (today - timedelta(days=1),) * 2: "yesterday",
                         (today - timedelta(days=6), today): "week", (today.replace(day=1), today): "month"}
                preset = ready.get((start, end), "custom")
            else:
                start, end, preset = today, today, "today"
        except ValueError:
            start, end, preset = today, today, "today"
        d1, d2 = start.isoformat(), end.isoformat()
        period_label = f"{start.day:02d}.{start.month:02d} — {end.day:02d}.{end.month:02d}"
        if start == end: period_label = f"{start.day:02d}.{start.month:02d}"
        if preset == "today": period_label = "Сегодня"
        elif preset == "yesterday": period_label = "Вчера"
        elif preset == "week": period_label = "Последние 7 дней"
        elif preset == "month": period_label = "С начала месяца"
        try:  # чтобы вкладка «Смены» открылась сразу
            week = (tenant.key(), (today - timedelta(days=7)).isoformat(), today.isoformat(), "ANY")
            if week not in shifts.CACHE:
                shifts.refresh(core, week)
        except Exception as e:
            print("DESK shifts", ui.scrub(e)[:200], flush=True)
        button = ui.period_button({"week":"7 дней","month":"Месяц"}.get(preset,period_label.replace(" — ","–")),
                                  [(name, f"/desk?p={key}", preset == key) for key, name in (("today","Сегодня"),("yesterday","Вчера"),("week","Последние 7 дней"),("month","С начала месяца"))],
                                  "/desk", d1, d2, wide=False)
        return ui.render(DESK,"desk","Рабочий стол",button=button,d1=d1,d2=d2,persistent=db.PERSISTENT,blank=widgets.blank(start,end),place=tenant.key())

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
