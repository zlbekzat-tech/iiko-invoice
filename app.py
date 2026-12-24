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



def _bal_probe():  # временно, разрешено владельцем: остатки по счетам, только чтение
    import json, requests
    from iiko_invoice import Iiko
    try:
        with Iiko() as iiko:
            body = {"reportType": "TRANSACTIONS", "buildSummary": False, "groupByRowFields": ["Account.Name"],
                    "aggregateFields": ["Sum.ResignedSum"],
                    "filters": {"DateTime.DateTyped": {"filterType": "DateRange", "periodType": "CUSTOM",
                                "from": "2015-01-01", "to": "2026-12-25", "includeLow": True, "includeHigh": False}}}
            r = requests.post(f"{iiko.url}/api/v2/reports/olap", params={"key": iiko.key}, json=body, verify=iiko.verify, timeout=150)
            if not r.ok:
                print("BAL_PROBE http", r.status_code, r.text[:200].replace(iiko.key, "[K]"), flush=True)
                return
            rows = r.json().get("data") or []
            rows.sort(key=lambda x: -abs(x.get("Sum.ResignedSum") or 0))
            print("BAL_PROBE", json.dumps([[x.get("Account.Name"), round(x.get("Sum.ResignedSum") or 0)] for x in rows[:40]], ensure_ascii=False), flush=True)
    except Exception as e:
        print("BAL_PROBE error", type(e).__name__, flush=True)


threading.Thread(target=_bal_probe, daemon=True).start()
