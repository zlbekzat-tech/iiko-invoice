"""COSTERA: точка входа. Вход, меню и подключение модулей."""
import os
import threading
from datetime import timedelta

from flask import Flask, redirect, request, session

import accept
import accounts
import audit
import autopilot
import catalog
import checks
import db
import desk
import finance
import inventory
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
<a href="/places" style="display:flex;align-items:center;justify-content:space-between;gap:12px;padding:16px 18px;margin-bottom:14px;border-radius:18px;background:#151515;color:#fff;text-decoration:none"><span><small style="display:block;opacity:.65">Заведение</small><b style="font-size:19px">{{ place_name() }}</b></span><span style="font-size:13px;font-weight:600">Сменить ›</span></a>
<div class="card list"><a href="/add">Добавить товар или блюдо<span class="arr">›</span></a><a href="/finance">Расходы и остатки<span class="arr">›</span></a><a href="/pnl">Прибыли и убытки<span class="arr">›</span></a><a href="/audit-check">Опасные операции<span class="arr">›</span></a><a href="/logout">Выйти<span class="arr">›</span></a></div>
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
inventory.register(app, core)
finance.register(app)
pnl.register(app, core)
autopilot.register(app, core)
checks.register(app, core)
audit.register(app, core)
catalog.register(app, core)
if os.getenv("AUTOPILOT_THREAD", "1") == "1":
    threading.Thread(target=autopilot.loop, args=(core,), daemon=True).start()

