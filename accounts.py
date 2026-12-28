"""Учётные записи и заведения: вход, выбор заведения, подключение iiko, пользователи (только для владельца)."""
import base64
import hashlib
import ipaddress
import os
import re
import secrets
import socket
import time
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken
from flask import abort, redirect, request, session
from werkzeug.security import check_password_hash, generate_password_hash

import db
import tenant
import ui

ADMIN = "admin"
PUBLIC = ("/login", "/manifest.webmanifest", "/apple-touch-icon.png", "/icon-", "/health", "/cron/")
OWN_PAGES = ("/places", "/users", "/password", "/logout", "/phone")  # работают без выбранного заведения
FAILS = {}
BLOCKED = "В подключённых заведениях запись смен, финансы и автопилот пока выключены."


def main_name():
    return os.getenv("MAIN_PLACE_NAME", "ARNA")


# ---------- секреты ----------
def _box():
    seed = os.getenv("DATA_KEY") or os.getenv("SECRET_KEY") or f"{os.environ['APP_USER']}|{os.environ['APP_PASSWORD']}"
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(("costera-places|" + seed).encode()).digest()))


def seal(value):
    return _box().encrypt(value.encode()).decode()


def unseal(value):
    try:
        return _box().decrypt(value.encode()).decode()
    except InvalidToken:
        return ""  # ключ сменился: пароль iiko придётся ввести заново


# ---------- адрес сервера ----------
def clean_url(raw):
    """Адрес iikoServer в виде https://хост[:порт]/resto. Внутренние адреса запрещены."""
    raw = (raw or "").strip()
    if not raw:
        raise ValueError("укажите адрес сервера")
    if "://" not in raw:
        raw = "https://" + raw
    u = urlsplit(raw)
    if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password or u.query:
        raise ValueError("адрес должен выглядеть как example.iiko.it или https://сервер:443")
    if os.getenv("COSTERA_ALLOW_LOCAL_IIKO") != "1":  # только для проверки на своём компьютере
        try:
            found = socket.getaddrinfo(u.hostname, u.port or (443 if u.scheme == "https" else 80))
        except OSError:
            raise ValueError("сервер с таким адресом не найден")
        if not all(ipaddress.ip_address(a[4][0].split("%")[0]).is_global for a in found):
            raise ValueError("это внутренний адрес, из интернета он недоступен")
    host = u.hostname + (f":{u.port}" if u.port else "")
    return f"{u.scheme}://{host}/resto"


# ---------- база ----------
def user_by_id(uid):
    r = db.pq("SELECT * FROM accounts WHERE id=:i", i=uid)
    return r[0] if r else None


def places_of(uid):
    return db.pq("SELECT * FROM places WHERE owner=:o ORDER BY created", o=uid)


def own_place(uid, pid):
    r = db.pq("SELECT * FROM places WHERE id=:i AND owner=:o", i=pid, o=uid)
    return r[0] if r else None


def context_of(row):
    return {"id": row["id"], "name": row["name"], "env": {
        "IIKO_URL": row["url"], "IIKO_LOGIN": row["login"], "IIKO_PASSWORD": unseal(row["secret"]),
        "IIKO_STORE_ID": row["store_id"] or ""}}


def pv(row):  # меняется вместе с паролем: старые входы перестают действовать
    return row["pass_hash"][-12:]


def uid_now():
    return session.get("uid", ADMIN)


def is_admin():
    return uid_now() == ADMIN


# ---------- страницы ----------
LOGIN = """<style>
body.bare .wrap{padding:0 24px!important;min-height:100dvh;display:flex;flex-direction:column;box-sizing:border-box}
.hero{margin:auto 0 0;text-align:center;color:#111}.hero .word{display:block;margin:0 auto;width:88%;max-width:312px;height:auto;overflow:visible}
.lg{margin:44px 0 auto;width:100%}.lg *{box-sizing:border-box}
.lg .box{border:1px solid #e2e2e2;border-radius:16px;overflow:hidden}
.lg .box input{display:block;width:100%;border:0!important;border-radius:0!important;outline:0!important;background:#fff;padding:0 18px;min-height:56px;font-size:16px}
.lg .box input+input{border-top:1px solid #e2e2e2!important}
.lg .box input:-webkit-autofill{-webkit-box-shadow:0 0 0 40px #fff inset}
.lg button{width:100%;height:56px;border-radius:16px;font-size:15px;margin-top:12px}
.hero+.note{margin:28px 0 -32px}
</style>
<div class="hero">{{ wordmark|safe }}</div>
{% if error %}<div class="note err">{{ error }}</div>{% endif %}
<form method="post" action="/login" class="lg"><div class="box"><input name="user" placeholder="Логин" aria-label="Логин" autocomplete="username" autocapitalize="none" required>
<input type="password" name="password" placeholder="Пароль" aria-label="Пароль" autocomplete="current-password" required></div>
<button class="btn" type="submit">Войти</button></form>"""

PLACES = """<style>
body.bare .wrap{padding:0 24px!important;min-height:100dvh;display:flex;flex-direction:column;box-sizing:border-box}
.hero{margin:auto 0 0;text-align:center;color:#111}.hero .word{display:block;margin:0 auto;width:88%;max-width:312px;height:auto;overflow:visible}
.pl{margin:44px 0 auto;width:100%}.pl *{box-sizing:border-box}
.pl .box{border:1px solid #e2e2e2;border-radius:16px;overflow:hidden}
.pl .pr{display:flex;align-items:stretch}.pl .pr+.pr{border-top:1px solid #e2e2e2}
.pl .pr form{flex:1;min-width:0;margin:0}
.pl .pr button{width:100%;min-height:60px;display:flex;align-items:center;justify-content:space-between;gap:12px;padding:0 18px;background:#fff;color:#111;border:0;border-radius:0;font-size:16px;text-align:left;cursor:pointer}
.pl .pr button:active{background:#ececec}
.pl .pr button:after{content:"";flex:none;width:8px;height:8px;border:solid #999;border-width:2px 2px 0 0;transform:rotate(45deg)}
.pl .cfg{flex:none;width:56px;display:flex;align-items:center;justify-content:center;border-left:1px solid #e2e2e2;color:#777}
.pl .cfg svg{width:20px;height:20px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round}
.pl>.btn{width:100%;height:56px;display:flex;align-items:center;justify-content:center;border-radius:16px;font-size:15px;margin-top:12px}
.pl .links{display:flex;justify-content:center;gap:28px;margin-top:22px}.pl .links a{color:#777;text-decoration:none;font-size:14px;padding:8px 0}
.pl .none{text-align:center}
</style>
<div class="hero">{{ wordmark|safe }}</div>
<div class="pl">{% if admin or places %}<div class="box">
{% if admin %}<div class="pr"><form method="post" action="/places/main/open">{{ csrf() }}<button>{{ main }}</button></form></div>{% endif %}
{% for p in places %}<div class="pr"><form method="post" action="/places/{{ p.id }}/open">{{ csrf() }}<button>{{ p.name }}</button></form>
<a class="cfg" href="/places/{{ p.id }}/edit" aria-label="Настроить подключение"><svg viewBox="0 0 24 24"><path d="M4 7h10M18 7h2M4 17h2M10 17h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/></svg></a></div>{% endfor %}
</div>{% else %}<p class="muted none">Пока нет ни одного заведения.</p>{% endif %}
{% if can_add %}<a class="btn sec" href="/places/new">+ Добавить заведение</a>{% elif not admin %}<p class="muted none">Чтобы добавить ещё заведение, обратитесь к владельцу платформы.</p>{% endif %}
<div class="links">{% if admin %}<a href="/users">Пользователи</a>{% else %}<a href="/password">Сменить пароль</a>{% endif %}<a href="/logout">Выйти</a></div></div>"""

PLACE_FORM = """<div class="ph"><h1>{{ 'Подключение iiko' if not p else p.name }}</h1><p>Те же данные, что на экране входа в iikoOffice. Вход занимает лицензию iiko, поэтому лучше отдельный пользователь.</p></div>
<form method="post" class="card" data-busy="Проверяю подключение…">{{ csrf() }}
<label>Название заведения<input name="name" value="{{ v.name }}" required maxlength="60"></label>
<label style="margin-top:12px">Адрес сервера iiko<input name="url" value="{{ v.url }}" autocapitalize="none" placeholder="example.iiko.it" required></label>
<label style="margin-top:12px">Логин iiko<input name="login" value="{{ v.login }}" autocapitalize="none" autocomplete="off" required></label>
<label style="margin-top:12px">Пароль iiko<input type="password" name="password" autocomplete="new-password" {{ '' if p else 'required' }} placeholder="{{ 'оставьте пустым, чтобы не менять' if p else '' }}"></label>
{% if stores %}<label style="margin-top:12px">Склад для накладных<select name="store">{% for sid, n in stores %}<option value="{{ sid }}" {{ 'selected' if sid == v.store_id }}>{{ n }}</option>{% endfor %}</select></label>{% endif %}
<button class="btn full" style="margin-top:16px">Проверить и сохранить</button></form>
<p><a href="/places">‹ К заведениям</a></p>
{% if p %}<form method="post" action="/places/{{ p.id }}/remove" onsubmit="return confirm('Отключить это заведение?')">{{ csrf() }}<button class="btn sec full">Отключить заведение</button></form>{% endif %}"""

PASSWORD = """<div class="ph"><h1>Новый пароль</h1><p>{{ 'Временный пароль нужно заменить на свой.' if forced else '' }}</p></div>
<form method="post" class="card">{{ csrf() }}<label>Новый пароль (не короче 8 знаков)<input type="password" name="p1" autocomplete="new-password" minlength="8" required></label>
<label style="margin-top:12px">Ещё раз<input type="password" name="p2" autocomplete="new-password" minlength="8" required></label>
<button class="btn full" style="margin-top:16px">Сохранить</button></form>{% if not forced %}<p><a href="/places">‹ К заведениям</a></p>{% endif %}"""

USERS = """<div class="ph"><h1>Пользователи</h1><p>Учётные записи создаёте только вы.</p></div>
<form method="post" action="/users/add" class="card">{{ csrf() }}<label>Логин<input name="login" autocapitalize="none" autocomplete="off" required></label>
<label style="margin-top:12px">Временный пароль (не короче 8 знаков)<input name="password" autocapitalize="none" autocomplete="off" minlength="8" required></label>
<label style="margin-top:12px">Сколько заведений можно подключить<input type="number" name="max_places" value="1" min="1" max="20"></label>
<button class="btn full" style="margin-top:16px">Создать</button></form>
{% for u, n in users %}<div class="card"><b>{{ u.login }}</b> <span class="pill {{ '' if u.disabled else 'ok' }}">{{ 'отключён' if u.disabled else 'активен' }}</span><p class="muted" style="margin:6px 0">Заведений: {{ n }} из {{ u.max_places }}</p>
<form method="post" action="/users/{{ u.id }}" class="row">{{ csrf() }}<label>Лимит<input type="number" name="max_places" value="{{ u.max_places }}" min="1" max="20"></label>
<label>Новый временный пароль<input name="password" autocomplete="off" minlength="8" placeholder="не менять"></label>
<button class="btn sm" name="do" value="save">Сохранить</button><button class="btn sec sm" name="do" value="toggle">{{ 'Включить' if u.disabled else 'Отключить' }}</button></form></div>{% endfor %}
<p><a href="/places">‹ К заведениям</a></p>"""


def page(tpl, title, **ctx):
    return ui.render(tpl, title=title, bare=True, **ctx)


def too_many(*keys):
    now = time.time()
    for k in keys:
        FAILS[k] = [t for t in FAILS.get(k, []) if now - t < 600]
    return any(len(FAILS[k]) >= 5 for k in keys)


def probe_iiko(core, name, url, login, password):
    """Пробный вход в iiko с этими данными. Возвращает список складов."""
    before, who = tenant.place(), tenant.user()
    tenant.use({"id": "none", "env": {"IIKO_URL": url, "IIKO_LOGIN": login, "IIKO_PASSWORD": password}}, who)
    try:
        with core.Iiko() as iiko:
            return sorted(iiko.stores(), key=lambda s: (s[1] or "").lower())
    finally:
        tenant.use(before, who)


def register(app, core):
    @app.before_request
    def require_login():
        tenant.use(tenant.NOBODY)
        path = request.path
        if path.startswith(PUBLIC):
            tenant.use(tenant.MAIN)
            return None
        if not session.get("ok"):
            return redirect("/login")
        uid = uid_now()
        if uid == ADMIN:
            name = os.environ["APP_USER"]
        else:
            row = user_by_id(uid)
            if not row or row["disabled"] or session.get("pv") != pv(row):
                session.clear()
                return redirect("/login")
            name = row["login"]
            if row["must_change"] and path not in ("/password", "/logout"):
                return redirect("/password")
        tenant.use(tenant.NOBODY, name)
        if path.startswith(OWN_PAGES):
            return None
        pid = session.get("place", "main" if uid == ADMIN else "")
        if pid == "main" and uid == ADMIN:
            tenant.use(tenant.MAIN, name)
            return None
        row = own_place(uid, pid) if pid else None
        if not row:
            return redirect("/places")
        tenant.use(context_of(row), name)
        if not tenant.cfg("IIKO_PASSWORD"):
            return redirect(f"/places/{pid}/edit")
        write = request.method == "POST" and ("/accept" in path)
        if write or path.startswith(("/finance", "/autopilot")):
            ui.flash("err", BLOCKED)
            return redirect("/desk")
        return None

    @app.route("/login", methods=["GET", "POST"])
    def login():
        def show(error=None, code=200):
            return page(LOGIN, "Вход", error=error), code

        if request.method != "POST":
            return show()
        ip = request.headers.get("X-Forwarded-For", request.remote_addr or "").split(",")[-1].strip()
        name, password = request.form.get("user", "").strip(), request.form.get("password", "")
        keys = ("ip:" + ip, "user:" + name.lower())
        if too_many(*keys):
            return show("Слишком много попыток. Подождите 10 минут.", 429)
        ok_admin = (secrets.compare_digest(name.encode(), os.environ["APP_USER"].encode())
                    and secrets.compare_digest(password.encode(), os.environ["APP_PASSWORD"].encode()))
        row = None
        if not ok_admin:
            found = db.pq("SELECT * FROM accounts WHERE login=:l", l=name.lower())
            if found and not found[0]["disabled"] and check_password_hash(found[0]["pass_hash"], password):
                row = found[0]
        if not ok_admin and not row:
            for k in keys:
                FAILS[k].append(time.time())
            return show("Неверный логин или пароль.", 401)
        session.clear()
        session.permanent = True
        session["ok"] = True
        session["uid"] = ADMIN if ok_admin else row["id"]
        session["place"] = ""
        if row:
            session["pv"] = pv(row)
        return redirect("/places")

    @app.get("/logout")
    def logout():
        session.clear()
        return redirect("/login")

    def can_add(uid):
        if uid == ADMIN:
            return True
        return len(places_of(uid)) < user_by_id(uid)["max_places"]

    @app.get("/places")
    def places():
        uid = uid_now()
        return page(PLACES, "Заведения", places=places_of(uid), admin=uid == ADMIN, main=main_name(), can_add=can_add(uid))

    @app.post("/places/<pid>/open")
    def open_place(pid):
        ui.check_csrf()
        uid = uid_now()
        if not ((pid == "main" and uid == ADMIN) or own_place(uid, pid)):
            abort(404)
        session["place"] = pid
        return redirect("/desk")

    def place_form(row):
        uid = uid_now()
        v = dict(row) if row else {"name": "", "url": "", "login": "", "store_id": ""}
        stores = []
        if request.method == "POST":
            ui.check_csrf()
            f = request.form
            v.update(name=f.get("name", "").strip()[:60], url=f.get("url", "").strip(), login=f.get("login", "").strip())
            password = f.get("password", "")
            try:
                url = clean_url(v["url"])
                if not password:
                    if not row or url != row["url"] or v["login"] != row["login"]:
                        raise ValueError("введите пароль iiko")  # старый пароль не отправляем на новый адрес
                    password = unseal(row["secret"])
                if not v["name"] or not v["login"] or not password:
                    raise ValueError("заполните все поля")
                if too_many("iiko:" + uid):
                    raise ValueError("слишком много неудачных попыток, подождите 10 минут")
                try:
                    stores = probe_iiko(core, v["name"], url, v["login"], password)
                except Exception as e:
                    FAILS["iiko:" + uid].append(time.time())
                    print(f"PLACE connect error: {type(e).__name__}", flush=True)
                    raise ValueError("iiko не пустил: проверьте адрес, логин и пароль")
            except ValueError as e:
                ui.flash("err", "Не получилось: " + str(e))
                return page(PLACE_FORM, "Подключение", p=row, v=v, stores=stores)
            ids = [s[0] for s in stores]
            store = f.get("store", "")
            if store not in ids:
                store = ids[0] if len(ids) == 1 else ""
            v.update(url=url, store_id=store or v.get("store_id") or "")
            if row:
                db.pex("UPDATE places SET name=:n, url=:u, login=:l, secret=:s, store_id=:st WHERE id=:i AND owner=:o",
                       n=v["name"], u=url, l=v["login"], s=seal(password), st=store, i=row["id"], o=uid)
                pid = row["id"]
            else:
                pid = db.uid()
                db.create_place_storage(pid)
                db.pex("INSERT INTO places (id, owner, name, url, login, secret, store_id, created) VALUES (:i,:o,:n,:u,:l,:s,:st,:c)",
                       i=pid, o=uid, n=v["name"], u=url, l=v["login"], s=seal(password), st=store, c=db.now())
            if not store and stores:
                ui.flash("ok", "Подключение работает. Выберите склад для накладных и сохраните.")
                return redirect(f"/places/{pid}/edit?pick=1")
            session["place"] = pid
            ui.flash("ok", "Заведение подключено.")
            return redirect("/desk")
        if row and request.args.get("pick"):
            try:
                stores = probe_iiko(core, row["name"], row["url"], row["login"], unseal(row["secret"]))
            except Exception:
                ui.flash("err", "Не удалось получить список складов из iiko.")
        return page(PLACE_FORM, "Подключение", p=row, v=v, stores=stores)

    @app.route("/places/new", methods=["GET", "POST"])
    def new_place():
        if not can_add(uid_now()):
            return redirect("/places")
        return place_form(None)

    @app.route("/places/<pid>/edit", methods=["GET", "POST"])
    def edit_place(pid):
        row = own_place(uid_now(), pid)
        if not row:
            abort(404)
        return place_form(row)

    @app.post("/places/<pid>/remove")
    def remove_place(pid):
        ui.check_csrf()
        db.pex("DELETE FROM places WHERE id=:i AND owner=:o", i=pid, o=uid_now())
        session["place"] = ""
        return redirect("/places")

    @app.route("/password", methods=["GET", "POST"])
    def password():
        uid = uid_now()
        if uid == ADMIN:
            return redirect("/places")
        row = user_by_id(uid)
        if request.method == "POST":
            ui.check_csrf()
            p1, p2 = request.form.get("p1", ""), request.form.get("p2", "")
            if len(p1) < 8 or p1 != p2:
                ui.flash("err", "Пароли должны совпадать и быть не короче 8 знаков.")
            elif check_password_hash(row["pass_hash"], p1):
                ui.flash("err", "Новый пароль должен отличаться от прежнего.")
            else:
                h = generate_password_hash(p1)
                db.pex("UPDATE accounts SET pass_hash=:h, must_change=0 WHERE id=:i", h=h, i=uid)
                session["pv"] = h[-12:]
                return redirect("/places")
        return page(PASSWORD, "Пароль", forced=bool(row["must_change"]))

    def admin_only():
        if not is_admin():
            abort(404)

    @app.get("/users")
    def users():
        admin_only()
        rows = db.pq("SELECT * FROM accounts ORDER BY created")
        return page(USERS, "Пользователи", users=[(u, len(places_of(u["id"]))) for u in rows])

    def limit():
        return min(max(request.form.get("max_places", type=int) or 1, 1), 20)

    @app.post("/users/add")
    def add_user():
        admin_only()
        ui.check_csrf()
        name, password = request.form.get("login", "").strip().lower(), request.form.get("password", "")
        if not re.fullmatch(r"[a-z0-9._@-]{3,40}", name) or name == os.environ["APP_USER"].lower():
            ui.flash("err", "Логин: 3–40 латинских букв и цифр, не совпадающий с вашим.")
        elif len(password) < 8:
            ui.flash("err", "Пароль не короче 8 знаков.")
        elif db.pq("SELECT 1 FROM accounts WHERE login=:l", l=name):
            ui.flash("err", "Такой логин уже есть.")
        else:
            db.pex("INSERT INTO accounts (id, login, pass_hash, max_places, disabled, must_change, created) VALUES (:i,:l,:h,:m,0,1,:c)",
                   i=db.uid(), l=name, h=generate_password_hash(password), m=limit(), c=db.now())
            ui.flash("ok", f"Учётная запись {name} создана. Передайте человеку логин и временный пароль.")
        return redirect("/users")

    @app.post("/users/<uid>")
    def change_user(uid):
        admin_only()
        ui.check_csrf()
        row = user_by_id(uid)
        if not row:
            abort(404)
        if request.form.get("do") == "toggle":
            db.pex("UPDATE accounts SET disabled=:d WHERE id=:i", d=0 if row["disabled"] else 1, i=uid)
        else:
            db.pex("UPDATE accounts SET max_places=:m WHERE id=:i", m=limit(), i=uid)
            password = request.form.get("password", "")
            if password and len(password) < 8:
                ui.flash("err", "Пароль не короче 8 знаков.")
            elif password:
                db.pex("UPDATE accounts SET pass_hash=:h, must_change=1 WHERE id=:i", h=generate_password_hash(password), i=uid)
            ui.flash("ok", "Сохранено.")
        return redirect("/users")
