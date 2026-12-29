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
import ledger
import inventory
import stock
import theme
import invoices
import pnl
import pwa
import quick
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

MENU = """<style>
.mn-top{text-align:center;margin:12px 0 22px}.mn-top h1{margin:0;font-size:30px;letter-spacing:.1em;overflow-wrap:anywhere}
.mn-top a{display:inline-block;margin-top:10px;padding:11px 22px;border:1px solid #e4e4e4;border-radius:999px;color:#151515;font-size:14px;font-weight:700;text-decoration:none}
.mn-grid{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.mn-grid a{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:12px;min-height:118px;padding:10px;border:1px solid #ececec;border-radius:20px;text-align:center;color:#151515;font-size:14px;font-weight:700;text-decoration:none}
.mn-grid svg{width:30px;height:30px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.mn-exit{display:flex;align-items:center;justify-content:center;height:52px;margin-top:16px;border:1px solid #e4e4e4;border-radius:999px;color:#151515;font-size:15px;font-weight:700;text-decoration:none}
</style>
<div class="mn-top"><h1>{{ place_name() }}</h1><a href="/places">Сменить заведение</a></div>
<nav class="tabseg big"><a class="{{ 'on' if not dark }}" href="/theme/light">Светлая</a><a class="{{ 'on' if dark }}" href="/theme/dark">Тёмная</a></nav>
<div class="mn-grid">
<a href="/add"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8.5"/><path d="M12 8v8M8 12h8"/></svg>Добавить в номенклатуру</a>
<a href="/finance"><svg viewBox="0 0 24 24"><rect x="3" y="6" width="18" height="13" rx="3"/><path d="M3 10h18M16 14.5h2"/></svg>Финансы</a>
<a href="/pnl"><svg viewBox="0 0 24 24"><path d="M4 20V4M4 20h16M8 16v-4M12 16V8M16 16v-6"/></svg>Прибыли и убытки</a>
<a href="/refs"><svg viewBox="0 0 24 24"><path d="M6 4h12v16H6zM9 9h6M9 13h6"/></svg>Справочники</a>
</div>
<a class="mn-exit" href="/logout">Выйти</a>"""


@app.get("/")
def index():
    return redirect("/desk")


@app.get("/menu")
def menu():
    return ui.render(MENU, "menu", "Меню", dark=request.cookies.get("theme") == "dark")


db.init()
app.secret_key = os.getenv("SECRET_KEY") or db.session_key()  # случайный: по чужому входу ваш пароль не подобрать
accounts.register(app, core)  # первым: проверка входа идёт раньше всего
pwa.register(app)
theme.register(app)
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
quick.register(app)
if os.getenv("AUTOPILOT_THREAD", "1") == "1":
    threading.Thread(target=autopilot.loop, args=(core,), daemon=True).start()

