"""COSTERA: точка входа. Вход, меню и подключение модулей."""
import hashlib
import os
import secrets
import threading
import time
from datetime import timedelta

from flask import Flask, redirect, request, session

import accept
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
import ui
import iiko_invoice as core

APP_USER = os.environ["APP_USER"]
APP_PASSWORD = os.environ["APP_PASSWORD"]

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 60 * 1024 * 1024
app.secret_key = os.getenv("SECRET_KEY") or hashlib.sha256(f"iiko|{APP_USER}|{APP_PASSWORD}".encode()).hexdigest()
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  SESSION_COOKIE_SECURE=os.getenv("INSECURE_COOKIES") != "1", PERMANENT_SESSION_LIFETIME=timedelta(days=90))
PUBLIC = ("/login", "/manifest.webmanifest", "/apple-touch-icon.png", "/icon-", "/health", "/cron/")
FAILS = {}

LOGIN = """<div style="text-align:center;margin-bottom:18px"><div style="width:76px;height:76px;margin:0 auto;background:#141414;color:#fff;border-radius:20px;padding:12px">{{ logo|safe }}</div>
<h1 style="margin-top:14px">COSTERA</h1><p class="muted" style="margin:0">Финансы и закупки ресторана</p></div>
{% if error %}<div class="note err">{{ error }}</div>{% endif %}
<form method="post" action="/login" class="card"><label>Логин<input name="user" autocomplete="username" autocapitalize="none" required></label>
<label style="margin-top:12px">Пароль<input type="password" name="password" autocomplete="current-password" required></label>
<button class="full btn" style="margin-top:16px" type="submit">Войти</button></form>"""

MENU = """<div class="ph"><h1>Меню</h1></div>
<div class="card list"><a href="/finance">Финансы и движения<span class="arr">›</span></a><a href="/pnl">Прибыли и убытки<span class="arr">›</span></a><a href="/audit-check">Контроль операций<span class="arr">›</span></a><a href="/checks">Чеки за день<span class="arr">›</span></a><a href="/autopilot">Автопилот<span class="arr">›</span></a><a href="/refs">Справочники<span class="arr">›</span></a><a href="/audit">Журнал действий<span class="arr">›</span></a>
<a href="/diagnostics">Диагностика подключения<span class="arr">›</span></a><a href="/logout">Выйти<span class="arr">›</span></a></div>
<div class="card"><dl class="kv"><dt>Пользователь</dt><dd>{{ user }}</dd><dt>База данных</dt><dd>{{ dbname }}</dd></dl></div>"""


@app.before_request
def require_login():
    if request.path.startswith(PUBLIC) or session.get("ok"):
        return None
    return redirect("/login")


@app.route("/login", methods=["GET", "POST"])
def login():
    def page(error=None, code=200):
        return ui.render(LOGIN, title="Вход", bare=True, error=error), code

    if request.method == "POST":
        ip = request.headers.get("X-Forwarded-For", request.remote_addr or "").split(",")[0].strip()
        now = time.time()
        FAILS[ip] = [t for t in FAILS.get(ip, []) if now - t < 600]
        if len(FAILS[ip]) >= 5:
            return page("Слишком много попыток. Подождите 10 минут.", 429)
        ok_user = secrets.compare_digest(request.form.get("user", "").encode(), APP_USER.encode())
        ok_pass = secrets.compare_digest(request.form.get("password", "").encode(), APP_PASSWORD.encode())
        if ok_user and ok_pass:
            session.clear()
            session["ok"] = True
            session.permanent = True
            return redirect("/")
        FAILS[ip].append(now)
        return page("Неверный логин или пароль.", 401)
    return page()


@app.get("/logout")
def logout():
    session.clear()
    return redirect("/login")


@app.get("/")
def index():
    return redirect("/desk")


@app.get("/menu")
def menu():
    return ui.render(MENU, "menu", "Меню", user=APP_USER, dbname="Postgres (постоянная)" if db.PERSISTENT else "временный файл")


db.init()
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



def _probe_history():  # временно: проверить формат выгрузки накладных iiko (только чтение, в журнал только счётчики)
    import time
    import xml.etree.ElementTree as ET
    from datetime import date, timedelta
    time.sleep(5)
    try:
        with core.Iiko() as iiko:
            r = iiko.get("/api/documents/export/incomingInvoice",
                         **{"from": (date.today() - timedelta(days=60)).isoformat(), "to": date.today().isoformat()})
        root = ET.fromstring(r.content)
        docs = list(root)
        items = [i for d in docs for i in d.iter("item")]
        print("HPROBE", root.tag, "docs", len(docs), "items", len(items), "docTags", sorted({c.tag for d in docs[:20] for c in d}),
              "itemTags", sorted({c.tag for i in items[:50] for c in i}), "persistent", db.PERSISTENT, flush=True)
    except Exception as e:
        print("HPROBE error", type(e).__name__, str(e)[:300], flush=True)


threading.Thread(target=_probe_history, daemon=True).start()
