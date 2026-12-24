"""COSTERA: точка входа. Вход, меню и подключение модулей."""
import os
import threading
from datetime import timedelta

from flask import Flask, redirect, request, session

import accept
import accounts
import audit
import autopilot
import checks
import db
import desk
import finance
import invoices
import pnl
import pwa
import shifts
import tenant
import ui
import iiko_invoice as core

APP_USER = os.environ["APP_USER"]
APP_PASSWORD = os.environ["APP_PASSWORD"]

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 60 * 1024 * 1024
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  SESSION_COOKIE_SECURE=os.getenv("INSECURE_COOKIES") != "1", PERMANENT_SESSION_LIFETIME=timedelta(days=90))

MENU = """<div class="ph"><h1>Меню</h1></div>
<div class="card list"><a href="/finance">Финансы и движения<span class="arr">›</span></a><a href="/pnl">Прибыли и убытки<span class="arr">›</span></a><a href="/audit-check">Контроль операций<span class="arr">›</span></a><a href="/checks">Чеки за день<span class="arr">›</span></a><a href="/autopilot">Автопилот<span class="arr">›</span></a><a href="/refs">Справочники<span class="arr">›</span></a><a href="/audit">Журнал действий<span class="arr">›</span></a>
<a href="/diagnostics">Диагностика подключения<span class="arr">›</span></a><a href="/places">Заведения<span class="arr">›</span></a><a href="/logout">Выйти<span class="arr">›</span></a></div>
<div class="card"><dl class="kv"><dt>Пользователь</dt><dd>{{ user }}</dd><dt>База данных</dt><dd>{{ dbname }}</dd></dl></div>"""


@app.get("/")
def index():
    return redirect("/desk")


@app.get("/menu")
def menu():
    return ui.render(MENU, "menu", "Меню", user=tenant.user(), dbname="Postgres (постоянная)" if db.PERSISTENT else "временный файл")


db.init()
app.secret_key = os.getenv("SECRET_KEY") or db.session_key()  # случайный: по чужому входу ваш пароль не подобрать
accounts.register(app, core)  # первым: проверка входа идёт раньше всего
pwa.register(app)
shifts.register(app, core)
accept.register(app, core)
desk.register(app, core)
invoices.register(app, core)
finance.register(app)
pnl.register(app, core)
autopilot.register(app, core)
checks.register(app, core)
audit.register(app, core)
if os.getenv("AUTOPILOT_THREAD", "1") == "1":
    threading.Thread(target=autopilot.loop, args=(core,), daemon=True).start()



def _kprobe():  # временно: только чтение, на какие счета ложатся безналичные оплаты
    import time
    from datetime import date, timedelta
    time.sleep(10)
    try:
        chart = {a.get("id"): a.get("name") for a in finance.load("chart")}
        with core.Iiko() as iiko:
            types = {t.get("id"): t.get("name") for t in iiko.get("/api/v2/entities/list", rootType="PaymentType").json()}
            d2, d1 = date.today().isoformat(), (date.today() - timedelta(days=8)).isoformat()
            rows = shifts.rows_of(iiko.get("/api/v2/cashshifts/list", openDateFrom=d1, openDateTo=d2, status="ANY").json())
            found = {}
            for s in [r for r in rows if r.get("closeDate")]:
                pays = iiko.get(f"/api/v2/cashshifts/payments/list/{s.get('id') or s.get('_id')}", hideAccepted="false").json()
                for r in pays.get("cashlessRecords") or []:
                    i = r.get("info") or {}
                    k = (types.get(i.get("paymentTypeId"), i.get("paymentTypeId")), chart.get(i.get("accountId"), i.get("accountId")),
                         chart.get(r.get("editedPayAccountId"), r.get("editedPayAccountId")) or "-", str(r.get("status")))
                    n, total = found.get(k, (0, 0))
                    found[k] = (n + 1, total + float(i.get("sum") or 0))
        for k, v in sorted(found.items(), key=lambda x: -x[1][1]):
            print("KPROBE", " | ".join(map(str, k)), "|", v[0], "|", round(v[1]), flush=True)
        print("KPROBE end shifts", len(rows), "groups", len(found), flush=True)
    except Exception as e:
        print("KPROBE error", ui.scrub(e)[:300], flush=True)


threading.Thread(target=_kprobe, daemon=True).start()
