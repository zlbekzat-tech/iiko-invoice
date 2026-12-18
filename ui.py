"""Единое оформление COSTERA и общие помощники интерфейса."""
import re
import secrets

from flask import abort, request, session
from jinja2 import DictLoader, Environment
from markupsafe import Markup

LOGO = ('<svg viewBox="0 0 64 64" aria-hidden="true"><path d="M32 4 55 18 32 32 9 18Z" fill="#F7FAFC"/>'
        '<path d="m9 24 23 14 23-14v12L32 50 9 36Z" fill="#16B6A7"/><path d="m9 42 23 14 23-14v9L32 64 9 51Z" fill="#F7FAFC"/></svg>')

NAV = [("desk", "/desk", "Рабочий стол"), ("shifts", "/shifts", "Смены"), ("invoices", "/invoices", "Накладные"),
       ("finance", "/finance", "Финансы"), ("refs", "/refs", "Справочники"), ("audit", "/audit", "Журнал"),
       ("diag", "/diagnostics", "Диагностика")]

BASE = """<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#102536"><link rel="manifest" href="/manifest.webmanifest">
<link rel="apple-touch-icon" href="/apple-touch-icon.png"><title>{{ title or 'COSTERA' }} · COSTERA</title>
<style>
:root{--bg:#f3f6f8;--card:#fff;--text:#142b43;--muted:#6b7c90;--line:#e3eaf0;--brand:#0e9e95;--navy:#102536;--ok:#1b7f45;--okbg:#e2f4ea;--warn:#8a5a00;--warnbg:#fff2d2;--bad:#b3261e;--badbg:#fde7e5}
@media(prefers-color-scheme:dark){:root{--bg:#0e141b;--card:#17202a;--text:#e6ecf2;--muted:#96a3b3;--line:#273341;--brand:#27c2b8;--ok:#5cd08a;--okbg:#14301f;--warn:#f0c15a;--warnbg:#3a2f12;--bad:#ff8a80;--badbg:#3b1b19}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px/1.5 -apple-system,system-ui,"Segoe UI",Roboto,sans-serif;padding-top:env(safe-area-inset-top)}
.wrap{max-width:1100px;margin:0 auto;padding:10px 16px calc(40px + env(safe-area-inset-bottom))}
.head{display:flex;align-items:center;gap:14px;background:var(--navy);color:#fff;border-radius:16px;padding:10px 14px;margin:6px 0 16px}
.logo{display:flex;align-items:center;gap:9px;font-weight:850;letter-spacing:.07em;color:#fff;text-decoration:none}.logo span{width:32px;height:32px;display:grid;place-items:center}
.head nav{display:flex;gap:4px;overflow-x:auto;flex:1;scrollbar-width:none}.head nav a{color:#c9d6e2;text-decoration:none;padding:7px 11px;border-radius:9px;font-size:14px;font-weight:600;white-space:nowrap}
.head nav a.on{background:#ffffff22;color:#fff}.out{color:#9fb3c6;font-size:13px;text-decoration:none}
h1{font-size:26px;margin:6px 0 12px;letter-spacing:-.02em}h2{font-size:17px;margin:0 0 10px}.muted{color:var(--muted)}
.card{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:16px;margin-bottom:14px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin-bottom:14px}
.metric small{color:var(--muted);display:block}.metric b{font-size:23px;letter-spacing:-.02em}
label{display:block;font-size:12px;color:var(--muted);font-weight:600}
input,select,textarea{display:block;width:100%;margin-top:4px;font:inherit;color:var(--text);background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 12px;min-height:44px}
.filters{display:flex;flex-wrap:wrap;gap:10px;align-items:end}.filters>label{flex:1;min-width:140px}.filters .chk{display:flex;gap:8px;align-items:center;flex:none;min-width:0}.filters .chk input{width:20px;min-height:0;margin:0}
.btn,button{display:inline-flex;align-items:center;justify-content:center;border:0;background:var(--brand);color:#fff;font:inherit;font-weight:700;border-radius:11px;padding:0 18px;min-height:44px;cursor:pointer;text-decoration:none}
.btn.sec{background:transparent;color:var(--brand);border:1px solid var(--line)}.btn.bad{background:var(--badbg);color:var(--bad)}.btn.sm{min-height:34px;padding:0 12px;font-size:13px}
.table{overflow-x:auto}table{border-collapse:collapse;width:100%;min-width:640px}th,td{text-align:left;padding:9px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-size:11px;text-transform:uppercase;color:var(--muted)}.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.pill{display:inline-block;border-radius:999px;padding:2px 9px;font-size:12px;font-weight:700;background:var(--line);color:var(--muted)}
.pill.ok{background:var(--okbg);color:var(--ok)}.pill.warn{background:var(--warnbg);color:var(--warn)}.pill.bad{background:var(--badbg);color:var(--bad)}
.note{border-radius:12px;padding:11px 14px;margin-bottom:14px}.note.ok{background:var(--okbg);color:var(--ok)}.note.warn{background:var(--warnbg);color:var(--warn)}.note.err{background:var(--badbg);color:var(--bad)}
a{color:var(--brand)}.row{display:flex;gap:10px;flex-wrap:wrap;align-items:end}.row>*{flex:1;min-width:130px}.row>button{flex:none}
.bar{height:10px;background:var(--line);border-radius:9px;overflow:hidden}.bar i{display:block;height:100%;background:var(--brand)}
.two{display:grid;grid-template-columns:1fr 1fr;gap:14px}@media(max-width:760px){.two{grid-template-columns:1fr}.head{flex-wrap:wrap}}
</style></head><body><div class="wrap">
<div class="head"><a class="logo" href="/desk"><span>{{ logo|safe }}</span>COSTERA</a>
<nav>{% for k,u,l in nav %}<a href="{{ u }}" class="{{ 'on' if k==active }}">{{ l }}</a>{% endfor %}</nav><a class="out" href="/logout">Выйти</a></div>
{% for kind,text in flashes() %}<div class="note {{ kind }}">{{ text }}</div>{% endfor %}
{% block content %}{% endblock %}
</div></body></html>"""


def scrub(msg):
    """Убирает токены и хеши паролей из текста ошибок, чтобы они не попали на страницу."""
    return re.sub(r"(key|pass|token)=[^&\s'\"]+", r"\1=***", str(msg))


def money(v):
    try:
        return f"{float(v):,.2f}".replace(",", " ")
    except Exception:  # None, пусто, отсутствующее поле в ответе iiko
        return "—"


def when(s):
    s = str(s or "")
    return f"{s[8:10]}.{s[5:7]} {s[11:16]}" if len(s) >= 16 else (s or "—")


def csrf():
    return Markup('<input type="hidden" name="_csrf" value="%s">' % session.setdefault("csrf", secrets.token_hex(16)))


def check_csrf():
    sent, real = request.form.get("_csrf", ""), session.get("csrf", "")
    if not real or not secrets.compare_digest(sent.encode(), real.encode()):
        abort(400, "Сессия устарела, обновите страницу и повторите.")


def flash(kind, text):
    session.setdefault("flash", []).append((kind, text))


def flashes():
    items = session.pop("flash", [])
    session.modified = True
    return items


env = Environment(loader=DictLoader({"base.html": BASE}), autoescape=True)
env.filters.update(money=money, when=when)
env.globals.update(csrf=csrf, flashes=flashes, nav=NAV, logo=LOGO)


def render(body, active="", title="", **ctx):
    tpl = env.from_string("{% extends 'base.html' %}{% block content %}" + body + "{% endblock %}")
    return tpl.render(active=active, title=title, **ctx)


ICONS = {
    "desk": '<path d="M3 11 12 3l9 8"/><path d="M5 10v10h14V10"/>',
    "shifts": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "invoices": '<path d="M6 3h9l4 4v14H6z"/><path d="M14 3v5h5M9 13h6M9 17h6"/>',
    "finance": '<circle cx="12" cy="12" r="9"/><path d="M14.5 9.5c-.5-1-1.5-1.5-2.5-1.5-1.5 0-2.5.8-2.5 2s1 1.7 2.5 2 2.5.8 2.5 2-1 2-2.5 2c-1 0-2-.5-2.5-1.5M12 6v2M12 16v2"/>',
    "more": '<circle cx="5" cy="12" r="1.6"/><circle cx="12" cy="12" r="1.6"/><circle cx="19" cy="12" r="1.6"/>',
}
TABS = [("desk", "/desk", "Стол", ("/desk",)), ("shifts", "/shifts", "Смены", ("/shifts", "/cash-shifts")),
        ("invoices", "/invoices", "Накладные", ("/invoices", "/recognize", "/send", "/check")),
        ("finance", "/finance", "Финансы", ("/finance",))]
MORE = [("/refs", "Справочники"), ("/audit", "Журнал действий"), ("/diagnostics", "Диагностика"), ("/logout", "Выйти")]

TAB_CSS = """<style>
.tb,.tbsheet{display:none}
@media(max-width:820px){
 body{padding-bottom:calc(84px + env(safe-area-inset-bottom))!important}
 .head nav{display:none!important}
 .tb{display:flex;position:fixed;left:0;right:0;bottom:0;z-index:50;background:#102536;border-top:1px solid #ffffff1f;
  padding:6px 4px calc(6px + env(safe-area-inset-bottom))}
 .tb a,.tb button{flex:1;display:flex;flex-direction:column;align-items:center;gap:3px;background:none;border:0;color:#9fb3c6;
  font:600 11px/1.1 -apple-system,system-ui,sans-serif;text-decoration:none;padding:6px 2px;min-height:48px;border-radius:12px;cursor:pointer}
 .tb svg{width:25px;height:25px;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
 .tb .on{color:#fff;background:#ffffff1c}.tb .on svg{stroke:#27c2b8}
 .tbsheet.open{display:block;position:fixed;inset:0;z-index:60;background:#0008}
 .tbsheet .box{position:absolute;left:10px;right:10px;bottom:calc(84px + env(safe-area-inset-bottom));background:#17202a;border:1px solid #ffffff22;
  border-radius:16px;padding:6px;box-shadow:0 8px 30px #0008}
 .tbsheet a{display:block;color:#e6ecf2;text-decoration:none;padding:14px 16px;border-radius:10px;font:600 16px -apple-system,system-ui,sans-serif}
 .tbsheet a:active{background:#ffffff1c}
}</style>"""
TAB_JS = """<script>(function(){var b=document.getElementById('tbmore'),s=document.getElementById('tbsheet');
if(!b)return;b.onclick=function(){s.classList.toggle('open')};s.onclick=function(e){if(e.target===s)s.classList.remove('open')};})();</script>"""


def tabbar(path):
    items = []
    for key, url, label, prefixes in TABS:
        on = "on" if any(path == p or path.startswith(p + "/") for p in prefixes) else ""
        items.append(f'<a href="{url}" class="{on}"><svg viewBox="0 0 24 24">{ICONS[key]}</svg>{label}</a>')
    items.append(f'<button id="tbmore" type="button"><svg viewBox="0 0 24 24">{ICONS["more"]}</svg>Ещё</button>')
    sheet = "".join(f'<a href="{u}">{l}</a>' for u, l in MORE)
    return (TAB_CSS + '<nav class="tb" data-tabbar>' + "".join(items) + '</nav><div class="tbsheet" id="tbsheet"><div class="box">'
            + sheet + "</div></div>" + TAB_JS)
