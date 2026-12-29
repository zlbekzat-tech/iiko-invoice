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
.dsw{position:relative;display:grid;grid-template-columns:1fr 1fr;background:#f0f0f0;border-radius:999px;padding:4px;margin:0 0 14px}
.dsw:before{content:"";position:absolute;top:4px;bottom:4px;left:4px;width:calc(50% - 4px);border-radius:999px;background:#151515;transition:transform .32s cubic-bezier(.34,1.25,.5,1)}
.dsw.right:before{transform:translateX(100%)}
.dsw .period>summary,.dsw>button{position:relative;display:flex;align-items:center;justify-content:center;width:100%;height:48px;min-height:0;padding:0 6px;border:0;border-radius:999px;background:none;color:#777;font:inherit;font-size:17px;font-weight:700;cursor:pointer;transition:color .25s;-webkit-tap-highlight-color:transparent}
.dsw .period>summary>svg{display:none}
.dsw:not(.right) .period>summary,.dsw.right>button{color:#fff}
.dsw>button:hover{background:none}
.dsw .period-panel{left:0;right:auto;text-align:left}
#widgets{transition:opacity .18s,transform .18s}
#widgets.out{opacity:.15;transform:translateY(5px)}
@media(prefers-reduced-motion:reduce){.dsw:before,#widgets{transition:none}}
</style>
<div class="dsw{{ ' right' if right }}" id="dsw">{{ button }}<button type="button" id="other">{{ other }}</button></div>
<form id="cmp-form" method="get" action="/desk" hidden><input type="hidden" name="from" value="{{ d1 }}"><input type="hidden" name="to" value="{{ d2 }}"><input type="hidden" name="side" value="r"><input type="date" name="cmp" value="{{ c1 }}" aria-label="Дата сравнения"></form>
<div id="widgets" data-place="{{ place }}" data-left="/desk/widgets?from={{ d1 }}&to={{ d2 }}&cmp={{ c1 }}" data-right="/desk/widgets?from={{ c1 }}&to={{ c2 }}&cmp={{ d1 }}">{{ blank|safe }}</div>
<script>(function(){var w=document.getElementById('widgets'),f=document.getElementById('cmp-form'),sw=document.getElementById('dsw'),n=0;
function get(u){return fetch(u,{credentials:'same-origin'}).then(function(r){if(!r.ok||r.redirected)throw 0;return r;});}
function fail(c){c.classList.remove('wait');c.querySelector('b').textContent='—';c.querySelector('em').textContent='—';}
function load(){var me=++n,right=sw.classList.contains('right');
return get(right?w.dataset.right:w.dataset.left).then(function(r){return r.text();}).then(function(h){if(me!==n)return;w.innerHTML=h;w.classList.remove('out');
w.querySelectorAll('[data-lazy]').forEach(function(c){get(c.dataset.lazy).then(function(r){return r.json();}).then(function(x){c.classList.remove('wait');c.querySelector('b').textContent=x.value;c.querySelector('em').textContent=x.note;}).catch(function(){fail(c);});});
}).catch(function(){if(me!==n)return;w.classList.remove('out');w.querySelectorAll('.cell').forEach(fail);w.insertAdjacentHTML('afterbegin','<p class="muted" style="text-align:center">Показатели не загрузились. Обновите страницу.</p>');});}
function move(right){sw.classList.toggle('right',right);w.classList.add('out');var u=new URL(location.href);if(right)u.searchParams.set('side','r');else u.searchParams.delete('side');history.replaceState(history.state,'',u);setTimeout(load,180);}
/* первое нажатие переключает, нажатие по уже выбранной стороне открывает выбор даты */
sw.querySelector('summary').addEventListener('click',function(e){if(sw.classList.contains('right')){e.preventDefault();move(false);}});
document.getElementById('other').addEventListener('click',function(){if(!sw.classList.contains('right'))return move(true);var b=f.querySelector('.date-btn');if(b)b.click();});
f.elements.cmp.addEventListener('change',function(){f.submit();});
load();})();</script>"""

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
        button = ui.period_button({"month":"Месяц"}.get(preset, widgets.short(start, end, today)),
                                  [(name, f"/desk?p={key}", preset == key) for key, name in (("today","Сегодня"),("yesterday","Вчера"),("week","Последние 7 дней"),("month","С начала месяца"))],
                                  "/desk", d1, d2, wide=False)
        pa, pb = widgets.compared(start, end, request.args.get("cmp"), today)
        right = request.args.get("side") == "r"
        return ui.render(DESK,"desk","Рабочий стол",button=button,d1=d1,d2=d2,c1=pa.isoformat(),c2=pb.isoformat(),right=right,other=widgets.short(pa,pb,today),persistent=db.PERSISTENT,blank=widgets.blank(start,end),place=tenant.key())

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
