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
import fresh
import ledger
import inventory
import stock
import invoices
import openbills
import pnl
import pwa
import shifts
import ui
import widgets
import iiko_invoice as core

APP_USER = os.environ["APP_USER"]
APP_PASSWORD = os.environ["APP_PASSWORD"]

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 60 * 1024 * 1024
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  SESSION_COOKIE_SECURE=os.getenv("INSECURE_COOKIES") != "1", PERMANENT_SESSION_LIFETIME=timedelta(days=90))

MENU = """<div style="text-align:center;margin:12px 0 24px"><h1 style="margin:0;font-size:30px;letter-spacing:.06em;overflow-wrap:anywhere">{{ place_name() }}</h1><a href="/places" style="display:inline-block;margin-top:10px;padding:8px 16px;border-radius:999px;background:#f2f2f2;color:#555;font-size:12.5px;font-weight:600;text-decoration:none">Сменить заведение</a></div>
<div class="card list" style="padding-bottom:0"><a href="/add">Добавить в номенклатуру<span class="arr">›</span></a><a href="/finance">Финансы<span class="arr">›</span></a><a href="/pnl">Прибыли и убытки<span class="arr">›</span></a><a href="/logout">Выйти<span class="arr">›</span></a></div>"""


@app.get("/")
def index():
    return redirect("/desk")


@app.get("/menu")
def menu():
    return ui.render(MENU, "menu", "Меню")


db.init()
app.secret_key = os.getenv("SECRET_KEY") or db.session_key()  # случайный: по чужому входу ваш пароль не подобрать
accounts.register(app, core)  # первым: проверка входа идёт раньше всего
pwa.register(app)
shifts.register(app, core)
accept.register(app, core)
desk.register(app, core)
invoices.register(app, core)
inventory.register(app, core)
stock.register(app, core)
finance.register(app)
pnl.register(app, core)
ledger.register(app, core)
widgets.register(app, core)
autopilot.register(app, core)
checks.register(app, core)
audit.register(app, core)
catalog.register(app, core)
fresh.register(app, data=(widgets._cache, stock._cache, openbills._cache), references=(invoices._caches,))
ui.env.globals["refresh"] = fresh.button
if os.getenv("AUTOPILOT_THREAD", "1") == "1":
    threading.Thread(target=autopilot.loop, args=(core,), daemon=True).start()

