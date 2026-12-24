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



def _fprobe():  # временно: только чтение
    import json
    try:
        print("FPROBE suppliers", len(finance.suppliers()), "services", len(finance.services()), "expense_accounts", len(finance.expense_accounts()), flush=True)
        kinds = {}
        for p in finance.cloud_list("nomenclature_products"):
            t = str(p.get("type") or p.get("productType"))
            kinds[t] = kinds.get(t, 0) + 1
        s = [p for p in finance.cloud_list("nomenclature_products") if str(p.get("type")).upper() == "SERVICE"]
        print("FPROBE keys", sorted(s[0]), flush=True)
        print("FPROBE sample", json.dumps(s[0], ensure_ascii=False)[:1500], flush=True)
        print("FPROBE deleted", [sum(bool(p.get(k)) for p in s) for k in ("isDeleted", "deleted")], flush=True)
    except Exception as e:
        print("FPROBE error", ui.scrub(e)[:500], flush=True)


threading.Thread(target=_fprobe, daemon=True).start()
