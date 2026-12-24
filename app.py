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
import probe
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
if os.getenv("COSTERA_PROBE", "0") == "1":
    threading.Thread(target=probe.run, args=(core,), daemon=True).start()
if os.getenv("COSTERA_PROBE_PNL", "0") == "1":
    threading.Thread(target=probe.run_pnl, args=(core,), daemon=True).start()
if os.getenv("COSTERA_PROBE_SERVICE", "0") == "1":
    threading.Thread(target=probe.run_service, args=(core,), daemon=True).start()
if os.getenv("COSTERA_PROBE_ACCEPT", "0") == "1":
    threading.Thread(target=probe.run_accept, args=(core,), daemon=True).start()



def _hprobe():  # временно: только чтение, какие типы изъятий настроены в iiko
    try:
        with core.Iiko() as iiko:
            r = iiko.get("/api/v2/payInOuts/types/list")
            data = r.json()
            rows = data if isinstance(data, list) else data.get("response") or data.get("payInOutTypes") or []
            print("HPROBE types", len(rows), "keys", sorted({k for x in rows for k in x}) if rows else str(data)[:300], flush=True)
            for x in rows[:80]:
                print("HPROBE", json.dumps(x, ensure_ascii=False)[:600], flush=True)
    except Exception as e:
        print("HPROBE error", ui.scrub(e)[:500], flush=True)


import json
threading.Thread(target=_hprobe, daemon=True).start()
