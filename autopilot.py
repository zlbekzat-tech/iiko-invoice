"""Автопилот: ежедневный автоприём смен по расписанию и проверка работоспособности (/health)."""
import tenant
import json
import os
import secrets
import threading
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from flask import jsonify, redirect, request

import accept
import db
import shifts
import ui

TZ = ZoneInfo(os.getenv("APP_TZ", "Asia/Almaty"))
HOUR = int(os.getenv("AUTOPILOT_HOUR", "9"))
LOCK = threading.Lock()

PAGE = """<div class="ph"><h1>Автопилот</h1><p>Каждый день в {{ hour }}:00 ({{ tz }}) сервис сам принимает все закрытые непринятые смены, подставляя счета из истории.</p></div>
<div class="card"><div class="sh"><b style="font-size:18px">{{ 'Включён' if on else 'Выключен' }}</b><span class="pill {{ 'ok' if on else '' }}">{{ 'работает' if on else 'отдыхает' }}</span></div>
<p class="muted" style="margin:8px 0 12px">Последний запуск: {{ last or 'ещё не было' }}. Сейчас у вас: {{ now }}.</p>
<div class="row"><form method="post" action="/autopilot/toggle" style="flex:1">{{ csrf() }}<button class="btn full" type="submit">{{ 'Выключить автопилот' if on else 'Включить автопилот' }}</button></form>
<form method="post" action="/autopilot/run" style="flex:1" data-busy="Запускаю…">{{ csrf() }}<button class="btn sec full" type="submit">Запустить сейчас</button></form></div></div>
{% if report %}<div class="card"><h2>Последний отчёт ({{ report.ts }})</h2>
{% if report.error %}<div class="note err">{{ report.error }}</div>{% endif %}
<p>Принято: <b>{{ report.ok|length }}</b> · с ошибками: <b>{{ report.fail|length }}</b></p>
{% for label, msg in report.fail %}<div class="check"><i>{{ mark(false) }}</i><div><b>{{ label }}</b><br><small class="muted">{{ msg }}</small></div></div>{% endfor %}
{% for label, msg in report.ok %}<div class="check" style="align-items:center;padding:10px 0"><i>{{ mark(true) }}</i><span>{{ label }}</span></div>{% endfor %}</div>{% endif %}
<div class="card"><h2>Чтобы сервис работал всегда</h2><p class="muted">Автопилот выполняется внутри сайта, поэтому сервис должен не засыпать: платный тариф Render или проверка доступности каждые 5 минут по адресу <b>/health</b>.</p></div>"""


def run(core, days=14):
    """Принять все закрытые непринятые смены. Возвращает отчёт и сохраняет его."""
    with LOCK:
        report = {"ts": datetime.now(TZ).strftime("%d.%m.%Y %H:%M"), "ok": [], "fail": [], "error": None}
        try:
            d2, d1 = date.today().isoformat(), (date.today() - timedelta(days=days)).isoformat()
            rows = [r for r in shifts.rows_of(accept.core_list(core, d1, d2))
                    if r.get("closeDate") and str(r.get("sessionStatus")) in ("UNACCEPTED", "HASWARNINGS")]
            rows.sort(key=lambda r: str(r.get("openDate")))
            if rows:
                with core.Iiko() as iiko:
                    ctx = accept.shared_context(iiko)
                    for r in rows:
                        label = f"Смена №{r.get('sessionNumber')} от {ui.when(r.get('openDate'))[:5]}"
                        try:
                            ok, msg = accept.accept_one(iiko, r["id"], ctx)
                        except Exception as e:
                            ok, msg = False, ui.scrub(e)[:200]
                        report["ok" if ok else "fail"].append([label, msg])
        except Exception as e:
            report["error"] = "Сбой: " + ui.scrub(e)[:300]
        accept.kv_set("autopilot_report", json.dumps(report, ensure_ascii=False))
        db.audit("автопилот", f"Автопилот: принято {len(report['ok'])}, ошибок {len(report['fail'])}", "autopilot", "",
                 {"fail": report["fail"][:5], "error": report["error"]})
        return report


def due():
    now = datetime.now(TZ)
    return accept.kv_get("autopilot_on") == "1" and now.hour >= HOUR and accept.kv_get("autopilot_last") != now.date().isoformat()


def tick(core):
    """Запускает день, если пора. Дата отмечается до запуска, чтобы не принять дважды."""
    if due():
        accept.kv_set("autopilot_last", datetime.now(TZ).date().isoformat())
        return run(core)
    return None


def loop(core):
    time.sleep(30)
    while True:
        try:
            tick(core)
        except Exception as e:
            print("AUTOPILOT error", ui.scrub(e)[:200], flush=True)
        time.sleep(60)


def register(app, core):
    @app.get("/health")
    def health():
        try:
            db.q("SELECT 1")
            ok = True
        except Exception:
            ok = False
        return jsonify(ok=ok, time=datetime.now(TZ).isoformat(timespec="seconds")), (200 if ok else 503)

    @app.get("/cron/daily")
    def cron_daily():
        token = os.getenv("CRON_TOKEN", "")
        if not token or not secrets.compare_digest(request.args.get("token", "").encode(), token.encode()):
            return "", 404
        rep = tick(core)
        return jsonify(ran=rep is not None, report=rep)

    @app.get("/autopilot")
    def autopilot():
        raw = accept.kv_get("autopilot_report")
        return ui.render(PAGE, "autopilot", "Автопилот", on=accept.kv_get("autopilot_on") == "1", hour=HOUR, tz=str(TZ),
                         last=accept.kv_get("autopilot_last"), now=datetime.now(TZ).strftime("%d.%m.%Y %H:%M"),
                         report=json.loads(raw) if raw else None)

    @app.post("/autopilot/toggle")
    def autopilot_toggle():
        ui.check_csrf()
        on = accept.kv_get("autopilot_on") != "1"
        accept.kv_set("autopilot_on", "1" if on else "0")
        db.audit(tenant.user(), "Автопилот " + ("включён" if on else "выключен"), "autopilot", "")
        ui.flash("ok", "Автопилот включён: ближайший запуск в %d:00." % HOUR if on else "Автопилот выключен.")
        return redirect("/autopilot")

    @app.post("/autopilot/run")
    def autopilot_run():
        ui.check_csrf()
        tenant.spawn(run, core)
        ui.flash("ok", "Запущено. Обновите страницу через минуту, отчёт появится ниже.")
        return redirect("/autopilot")
