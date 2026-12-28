"""Кассовые смены. Данные читаются из iikoServer. Статусы проверки, комментарии и разнесение расходов
хранятся в COSTERA и в iiko НЕ записываются (приём смены в iiko выполняется в iiko Office)."""
import tenant
import os
import threading
import time
from datetime import date, timedelta

from flask import redirect, request

import db
import ui

REVIEW = {"new": "Новая", "review": "На проверке", "approved": "Проверена", "rejected": "Отклонена"}
IIKO_STATUS = {"ACCEPTED": ("Принята в iiko", "ok"), "UNACCEPTED": ("Не принята в iiko", "warn"), "OPEN": ("Открыта", "")}
KINDS = {"article": "Статьи расходов", "account": "Финансовые счета", "counterparty": "Контрагенты"}


def num(s, key):
    try:
        return float(s.get(key) or 0)
    except (TypeError, ValueError):
        return 0.0


def rows_of(raw):
    if isinstance(raw, dict):
        raw = next((raw[k] for k in ("cashShifts", "payments", "items", "data") if isinstance(raw.get(k), list)), [])
    return [r for r in raw if isinstance(r, dict)] if isinstance(raw, list) else []


CACHE = {}  # (заведение, с, по, статус) -> (время, смены)
FRESH, STALE = 30, 180  # секунд: до 30 отдаём как есть, до 3 минут отдаём и обновляем в фоне
FETCH = threading.Lock()  # не занимать несколько лицензий iiko одновременно


def fetch_list(core, key):
    d1, d2, status = key[1:]
    with FETCH:
        hit = CACHE.get(key)
        if hit and time.time() - hit[0] < FRESH:  # пока ждали, уже загрузили
            return hit[1]
        with core.Iiko() as iiko:
            rows = rows_of(iiko.get("/api/v2/cashshifts/list", openDateFrom=d1, openDateTo=d2, status=status).json())
        if len(CACHE) > 20:
            CACHE.clear()
        CACHE[key] = (time.time(), rows)
        return rows


def refresh(core, key):
    def work():
        try:
            fetch_list(core, key)
        except Exception:
            pass  # при следующем открытии страницы ошибка покажется обычным путём

    if not FETCH.locked():
        tenant.spawn(work)


def load_list(core, d1, d2, status="ANY"):
    key = (tenant.key(), d1, d2, status)
    hit = CACHE.get(key)
    age = time.time() - hit[0] if hit else STALE
    if age >= STALE:
        rows = fetch_list(core, key)
    else:
        rows = hit[1]
        if age >= FRESH:
            refresh(core, key)
    return [dict(r) for r in rows]  # enrich дописывает поля — в кэше держим чистые


def enrich(rows):
    meta = {m["session_id"]: m for m in db.q("SELECT * FROM shift_meta")}
    alloc = {a["session_id"]: float(a["s"] or 0) for a in db.q("SELECT session_id, SUM(amount) AS s FROM shift_expenses GROUP BY session_id")}
    for r in rows:
        sid = str(r.get("id"))
        r["_id"] = sid
        r["_review"] = (meta.get(sid) or {}).get("review") or "new"
        r["_assignee"] = (meta.get(sid) or {}).get("assignee") or ""
        r["_closed"] = bool(r.get("closeDate"))
        r["_unaccepted"] = r["_closed"] and str(r.get("sessionStatus")) == "UNACCEPTED"
        r["_acceptable"] = r["_closed"] and str(r.get("sessionStatus")) in ("UNACCEPTED", "HASWARNINGS")
        r["_diff"] = num(r, "cashDiff")
        r["_unalloc"] = 0.0  # точный расчёт делается в карточке смены по записям платежей
        r["_attention"] = r["_unaccepted"] or abs(r["_diff"]) > 0.005 or r["_unalloc"] > 0.005
    return rows


def refs(kind):
    return db.q("SELECT * FROM refs WHERE kind=:k ORDER BY archived, name", k=kind)


_names = {"t": 0.0, "d": {}}


def chart_names():
    """id счёта -> название из плана счетов iiko Cloud (кэш 5 минут)."""
    if time.time() - _names["t"] > 300:
        try:
            import finance
            _names["d"] = {i.get("id"): i.get("name") for i in finance.load("chart")}
        except Exception:
            pass
        _names["t"] = time.time()
    return _names["d"]


def pay_view(pays, names):
    """Записи платежей смены: изъятия, внесения и сводка безналичных по счетам."""
    def rec(r):
        info = r.get("info") or {}
        comment = info.get("comment") or r.get("editableComment") or ""
        try:
            total = float(r.get("actualSum") if r.get("actualSum") is not None else info.get("sum") or 0)
        except (TypeError, ValueError):
            total = 0.0
        return {"when": info.get("creationDate") or info.get("date"), "sum": total, "comment": comment,
                "account": names.get(r.get("editedPayAccountId")) or names.get(info.get("accountId")) or "",
                "status": r.get("status") or "", "cash_out": "инкас" in comment.lower()}

    view = {"payouts": [], "payins": [], "cashless": []}
    if isinstance(pays, dict):
        view["payouts"] = [rec(r) for r in pays.get("payOutsRecords") or [] if isinstance(r, dict)]
        view["payins"] = [rec(r) for r in pays.get("payInRecords") or [] if isinstance(r, dict)]
        agg = {}
        for r in pays.get("cashlessRecords") or []:
            if isinstance(r, dict):
                x = rec(r)
                row = agg.setdefault(x["account"] or "—", [0, 0.0])
                row[0] += 1
                row[1] += x["sum"]
        view["cashless"] = sorted(((k, n, t) for k, (n, t) in agg.items()), key=lambda x: -x[2])
    return view


LIST = """<div class="ph"><h1>Кассовые смены</h1><p>Данные из iiko. Статус проверки ведётся в COSTERA и не меняет учёт в iiko.</p></div>
<div style="display:flex;align-items:center;gap:8px;margin-bottom:14px">
<details class="period" id="period"><summary><svg viewBox="0 0 24 24"><rect x="4" y="5" width="16" height="15" rx="3"/><path d="M4 10h16M8 3v4M16 3v4"/></svg>{{ days }} дней<svg class="chev" viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></svg></summary>
<div class="period-panel" style="left:0;right:auto">{% for d in (7, 14, 30) %}<a class="{{ 'on' if days==d }}" href="/shifts?days={{ d }}{{ '&problems=1' if problems }}">{{ d }} дней</a>{% endfor %}</div></details>
<a class="chip {{ 'on' if problems }}" style="display:flex;align-items:center;min-height:40px;margin:0;border-radius:999px" href="/shifts?days={{ days }}{{ '' if problems else '&problems=1' }}">Требуют внимания</a></div>
<script>document.addEventListener('click',function(e){var p=document.getElementById('period');if(p.open&&!p.contains(e.target))p.open=false;});</script>
{% if err %}<div class="note err">{{ err }}</div>{% else %}
{% if acceptable %}<form method="post" action="/shifts/accept-all" data-busy="Запускаю приём смен…"><input type="hidden" name="days" value="{{ days }}">{{ csrf() }}<button class="btn full" style="margin-bottom:14px" type="submit">Принять все непринятые ({{ acceptable }})</button></form>{% endif %}
<div class="cards">{% for s in rows %}{% set st = ('Открыта', '') if not s.closeDate else iiko_status.get(s.sessionStatus, (s.sessionStatus or '—', '')) %}
<div class="card"><a class="scard" href="/shifts/{{ s._id }}"><div class="sh"><b>Смена №{{ s.sessionNumber or '—' }}</b><span class="pill {{ st[1] }}">{{ st[0] }}</span></div>
<small class="muted">{{ s.openDate|when }} → {{ s.closeDate|when if s.closeDate else 'открыта' }} · касса {{ s.cashRegNumber or '—' }}</small>
<div class="sn"><div><small>Наличные</small><b>{{ s.salesCash|money0 }}</b></div><div><small>Карта</small><b>{{ s.salesCard|money0 }}</b></div><div><small>Кредит</small><b>{{ s.salesCredit|money0 }}</b></div></div>
<div class="flags">{% if s._diff %}<span class="pill bad">Расхождение {{ s._diff|money0 }}</span>{% endif %}{% if s._unalloc %}<span class="pill warn">Не разнесено {{ s._unalloc|money0 }}</span>{% endif %}
<span class="pill {{ {'approved':'ok','rejected':'bad','review':'warn'}.get(s._review,'') }}">{{ review[s._review] }}</span></div></a>{% if s._acceptable %}<form method="post" action="/shifts/{{ s._id }}/accept/auto" data-busy="Принимаю смену…<br><small>несколько секунд</small>" style="margin-top:12px">{{ csrf() }}<button class="btn full" type="submit">Принять смену</button></form>{% endif %}</div>
{% else %}<div class="card empty"><b>Смен нет</b>За выбранный период ничего не найдено.</div>{% endfor %}</div>{% endif %}"""

DETAIL = """<p><a href="/shifts">← К списку смен</a></p>
<h1>Смена №{{ s.sessionNumber or '—' }}</h1>
{% if err %}<div class="note err">{{ err }}</div>{% endif %}
<div class="grid">{% for l,v in fields %}<div class="card metric"><small>{{ l }}</small><b>{{ v if v is string else (v|money) }}</b></div>{% endfor %}</div>
<div class="card"><h2>Готовность к приёму</h2>{% for ok,t in checks %}<div class="check"><i>{{ mark(ok) }}</i><span>{{ t }}</span></div>{% endfor %}{% if s.closeDate and s.sessionStatus in ('UNACCEPTED', 'HASWARNINGS') %}<form method="post" action="/shifts/{{ sid }}/accept/auto" data-busy="Принимаю смену…<br><small>несколько секунд</small>" style="margin-top:12px">{{ csrf() }}<button class="btn full" type="submit">Принять смену</button></form>
<a class="btn sec full" style="margin-top:8px" href="/shifts/{{ sid }}/accept">Настроить вручную</a>{% elif s.closeDate %}<a class="btn sec full" style="margin-top:10px" href="/shifts/{{ sid }}/accept">Посмотреть документ приёма</a>{% endif %}</div>
<div class="two">
<div class="card"><h2>Проверка в COSTERA</h2>
<form method="post" action="/shifts/{{ sid }}/review">{{ csrf() }}
<label>Статус проверки<select name="review">{% for k,l in review.items() %}<option value="{{ k }}" {{ 'selected' if k==meta.review }}>{{ l }}</option>{% endfor %}</select></label>
<label style="margin-top:10px">Ответственный<input name="assignee" value="{{ meta.assignee or '' }}" placeholder="Кто проверяет"></label>
<button style="margin-top:12px">Сохранить</button></form>
<p class="muted" style="margin-top:12px">Это внутренний статус COSTERA. Приём смены в iiko выполняется в iiko Office.</p></div>
<div class="card"><h2>Комментарии</h2>
<form method="post" action="/shifts/{{ sid }}/note">{{ csrf() }}<textarea name="body" rows="2" required placeholder="Комментарий к смене"></textarea><button style="margin-top:8px">Добавить</button></form>
{% for n in notes %}<p style="margin:10px 0 0"><small class="muted">{{ n.ts|when }} · {{ n.usr }}</small><br>{{ n.body }}</p>{% endfor %}</div></div>
{% if payout > 0.005 or expenses %}<div class="card"><h2>Разнесение расходов</h2>
<p>Расходы к разнесению (изъятия кроме инкассации): <b>{{ payout|money }}</b> · разнесено: <b>{{ allocated|money }}</b> · не разнесено:
<span class="pill {{ 'warn' if unalloc > 0.005 else 'ok' }}">{{ unalloc|money }}</span></p>
{% if not (articles and accounts) %}<div class="note warn">Чтобы разносить расходы, добавьте статьи и счета в разделе <a href="/refs">«Справочники»</a>.</div>{% else %}
<form method="post" action="/shifts/{{ sid }}/expense" class="row">{{ csrf() }}
<label>Статья<select name="article" required>{% for a in articles if not a.archived %}<option>{{ a.name }}</option>{% endfor %}</select></label>
<label>Счёт<select name="account" required>{% for a in accounts if not a.archived %}<option>{{ a.name }}</option>{% endfor %}</select></label>
<label>Контрагент<select name="counterparty"><option value="">—</option>{% for a in cparties if not a.archived %}<option>{{ a.name }}</option>{% endfor %}</select></label>
<label>Сумма<input name="amount" inputmode="decimal" required></label><label>Комментарий<input name="comment"></label><button>Добавить строку</button></form>{% endif %}
{% if expenses %}<div class="table" style="margin-top:12px"><table><tr><th>Статья</th><th>Счёт</th><th>Контрагент</th><th class="num">Сумма</th><th>Комментарий</th><th></th></tr>
{% for e in expenses %}<tr><td>{{ e.article }}</td><td>{{ e.account }}</td><td>{{ e.counterparty or '—' }}</td><td class="num">{{ e.amount|money }}</td><td>{{ e.comment or '' }}</td>
<td><form method="post" action="/shifts/{{ sid }}/expense/{{ e.id }}/delete">{{ csrf() }}<button class="btn bad sm" onclick="return confirm('Удалить строку?')">Удалить</button></form></td></tr>{% endfor %}</table></div>{% endif %}</div>{% endif %}
{% if perr %}<div class="note err">Платежи по смене не загрузились: {{ perr }}</div>
{% elif not (view.payouts or view.payins or view.cashless) %}<div class="note warn">iiko не вернул платежей по этой смене.</div>{% endif %}
{% for title, rows in [('Изъятия из кассы', view.payouts), ('Внесения в кассу', view.payins)] %}{% if rows %}<div class="card"><h2>{{ title }} ({{ rows|length }})</h2><div class="table"><table>
<tr><th>Время</th><th class="num">Сумма</th><th>Комментарий</th><th>Счёт в iiko</th><th>Статус</th></tr>
{% for p in rows %}<tr><td>{{ p.when|when }}</td><td class="num">{{ p.sum|money }}</td><td>{{ p.comment or '—' }}
{% if title.startswith('Изъятия') %}{% if p.cash_out %}<span class="pill ok">Инкассация</span>{% else %}<span class="pill warn">Расход?</span>{% endif %}{% endif %}</td>
<td>{{ p.account or '—' }}</td><td><span class="pill {{ 'ok' if p.status == 'ACCEPTED' else 'warn' }}">{{ p.status or '—' }}</span></td></tr>{% endfor %}</table></div></div>{% endif %}{% endfor %}
{% if view.cashless %}<div class="card"><h2>Безналичные платежи по счетам</h2>{% for k,n,t in view.cashless %}<div class="check"><i>💳</i><div style="flex:1"><b>{{ k }}</b><br><small class="muted">платежей: {{ n }}</small></div><b>{{ t|money }}</b></div>{% endfor %}</div>{% endif %}
<details class="card"><summary><b>Все поля смены из iiko</b> <span class="muted">(для проверки)</span></summary><div class="table"><table>{% for k,v in raw_fields %}<tr><td>{{ k }}</td><td>{{ v }}</td></tr>{% endfor %}</table></div></details>
<div class="card"><h2>История действий</h2>{% for a in history %}<p style="margin:4px 0"><small class="muted">{{ a.ts|when }} · {{ a.usr }}</small> {{ a.action }} {{ a.details or '' }}</p>{% else %}<p class="muted">Пока нет записей.</p>{% endfor %}</div>"""

REFS = """<h1>Справочники</h1><p class="muted">Статьи расходов, финансовые счета и контрагенты, которые используются при разнесении расходов по сменам.</p>
<div class="two">{% for kind,title in kinds.items() %}<div class="card"><h2>{{ title }}</h2>
<form method="post" action="/refs/add" class="row">{{ csrf() }}<input type="hidden" name="kind" value="{{ kind }}"><label>Название<input name="name" required></label><button>Добавить</button></form>
{% for r in data[kind] %}<form method="post" action="/refs/{{ r.id }}/toggle" style="display:flex;justify-content:space-between;align-items:center;margin-top:8px">{{ csrf() }}
<span class="{{ 'muted' if r.archived }}">{{ r.name }}{% if r.archived %} (в архиве){% endif %}</span><button class="btn sec sm">{{ 'Вернуть' if r.archived else 'В архив' }}</button></form>{% else %}<p class="muted">Пока пусто.</p>{% endfor %}</div>{% endfor %}</div>"""

AUDIT = """<h1>Журнал действий</h1><div class="card table"><table><tr><th>Когда</th><th>Кто</th><th>Действие</th><th>Объект</th><th>Детали</th></tr>
{% for a in rows %}<tr><td>{{ a.ts }}</td><td>{{ a.usr }}</td><td>{{ a.action }}</td><td>{{ a.entity }} {{ a.entity_id[:8] }}</td><td>{{ a.details or '' }}</td></tr>
{% else %}<tr><td colspan="5" class="muted">Записей пока нет.</td></tr>{% endfor %}</table></div>"""


def register(app, core):
    def money_num(text):
        return round(float(str(text).replace(" ", "").replace(",", ".")), 2)

    @app.after_request
    def forget_shifts(response):
        if request.method == "POST":  # приняли смену или что-то изменили — читаем iiko заново
            CACHE.clear()
        return response

    @app.get("/shifts")
    def shifts_list():
        days = request.args.get("days", type=int) or 7
        days = days if days in (7, 14, 30) else 7
        d2, d1 = date.today().isoformat(), (date.today() - timedelta(days=days)).isoformat()
        problems, err, rows = bool(request.args.get("problems")), None, []
        try:
            rows = enrich(load_list(core, d1, d2))
            rows.sort(key=lambda r: str(r.get("openDate")), reverse=True)
            if problems:
                rows = [r for r in rows if r["_attention"]]
        except Exception as e:
            err = "Не удалось получить смены из iikoServer: " + ui.scrub(e)
        return ui.render(LIST, "shifts", "Смены", days=days, problems=problems, err=err, rows=rows, acceptable=sum(1 for r in rows if r['_acceptable']), review=REVIEW, iiko_status=IIKO_STATUS)

    @app.get("/shifts/<sid>")
    def shift_detail(sid):
        s, pays, err, perr = {}, [], None, None
        try:
            with core.Iiko() as iiko:
                s = iiko.get(f"/api/v2/cashshifts/byId/{sid}").json()
                try:
                    pays = iiko.get(f"/api/v2/cashshifts/payments/list/{sid}", hideAccepted="false").json()
                except Exception as e:
                    pays, perr = [], ui.scrub(e)[:250]
        except Exception as e:
            err = "Не удалось загрузить смену: " + ui.scrub(e)
        s = s if isinstance(s, dict) else {}
        meta = (db.q("SELECT * FROM shift_meta WHERE session_id=:s", s=sid) or [{}])[0]
        meta.setdefault("review", "new")
        allocated = float(db.q("SELECT COALESCE(SUM(amount),0) AS t FROM shift_expenses WHERE session_id=:s", s=sid)[0]["t"] or 0)
        payout_total = num(s, "payOut")
        view = pay_view(pays, chart_names())
        payout = sum(p["sum"] for p in view["payouts"] if not p["cash_out"])  # расходы к разнесению (без инкассации)
        fields = [("Открыта", ui.when(s.get("openDate"))), ("Закрыта", ui.when(s.get("closeDate")) if s.get("closeDate") else "открыта"),
                  ("Продажи наличными", num(s, "salesCash")), ("Продажи картой", num(s, "salesCard")), ("Продажи в кредит", num(s, "salesCredit")),
                  ("Внесения", num(s, "payIn")), ("Изъятия, всего", payout_total), ("Остаток кассы", num(s, "cashRemain")), ("Расхождение", num(s, "cashDiff")),
                  ("Статус в iiko", IIKO_STATUS.get(s.get("sessionStatus"), (str(s.get("sessionStatus") or "—"),))[0])]
        if s.get("acceptDate"):
            fields.append(("Принята в iiko", ui.when(s.get("acceptDate"))))
        diff, unalloc = num(s, "cashDiff"), max(payout - allocated, 0.0)
        checks = [(abs(diff) < 0.005, "Расхождения по кассе нет" if abs(diff) < 0.005 else f"Расхождение по кассе: {ui.money(diff)}"),
                  (unalloc < 0.005, "Изъятия разнесены по статьям" if unalloc < 0.005 else f"Не разнесено изъятий: {ui.money(unalloc)}"),
                  (meta["review"] == "approved", "Проверка в COSTERA завершена" if meta["review"] == "approved" else "Проверка в COSTERA не завершена")]
        return ui.render(DETAIL, "shifts", "Смена", s=s, sid=sid, err=err, fields=fields, meta=meta, review=REVIEW,
                         notes=db.q("SELECT * FROM shift_notes WHERE session_id=:s ORDER BY ts DESC", s=sid),
                         expenses=db.q("SELECT * FROM shift_expenses WHERE session_id=:s ORDER BY ts", s=sid),
                         articles=refs("article"), accounts=refs("account"), cparties=refs("counterparty"),
                         checks=checks, payout=payout, allocated=allocated, unalloc=max(payout - allocated, 0.0), view=view, perr=perr,
                         raw_fields=[(k, v) for k, v in s.items() if not isinstance(v, (dict, list))],
                         history=db.q("SELECT * FROM audit WHERE entity='shift' AND entity_id=:s ORDER BY ts DESC LIMIT 30", s=sid),
                         back={"from": request.args.get("from", ""), "to": request.args.get("to", "")})

    @app.post("/shifts/<sid>/review")
    def shift_review(sid):
        ui.check_csrf()
        review = request.form.get("review", "new")
        if review not in REVIEW:
            review = "new"
        assignee = request.form.get("assignee", "").strip()[:80]
        db.ex("DELETE FROM shift_meta WHERE session_id=:s", s=sid)
        db.ex("INSERT INTO shift_meta (session_id, review, assignee, updated_by, updated_at) VALUES (:s,:r,:a,:u,:t)",
              s=sid, r=review, a=assignee, u=tenant.user(), t=db.now())
        db.audit(tenant.user(), "Статус проверки: " + REVIEW[review], "shift", sid, {"assignee": assignee})
        ui.flash("ok", "Сохранено.")
        return redirect(f"/shifts/{sid}")

    @app.post("/shifts/<sid>/note")
    def shift_note(sid):
        ui.check_csrf()
        body = request.form.get("body", "").strip()[:2000]
        if body:
            db.ex("INSERT INTO shift_notes (id, session_id, ts, usr, body) VALUES (:i,:s,:t,:u,:b)", i=db.uid(), s=sid, t=db.now(), u=tenant.user(), b=body)
            db.audit(tenant.user(), "Комментарий", "shift", sid)
        return redirect(f"/shifts/{sid}")

    @app.post("/shifts/<sid>/expense")
    def shift_expense(sid):
        ui.check_csrf()
        f = request.form
        try:
            amount = money_num(f.get("amount", ""))
            if amount <= 0:
                raise ValueError
        except ValueError:
            ui.flash("err", "Сумма должна быть числом больше нуля.")
            return redirect(f"/shifts/{sid}")
        db.ex("INSERT INTO shift_expenses (id, session_id, article, account, counterparty, amount, comment, usr, ts) "
              "VALUES (:i,:s,:ar,:ac,:cp,:am,:cm,:u,:t)", i=db.uid(), s=sid, ar=f.get("article", ""), ac=f.get("account", ""),
              cp=f.get("counterparty", ""), am=amount, cm=f.get("comment", "").strip()[:300], u=tenant.user(), t=db.now())
        db.audit(tenant.user(), "Разнесён расход", "shift", sid, {"статья": f.get("article"), "сумма": amount})
        return redirect(f"/shifts/{sid}")

    @app.post("/shifts/<sid>/expense/<eid>/delete")
    def shift_expense_delete(sid, eid):
        ui.check_csrf()
        db.ex("DELETE FROM shift_expenses WHERE id=:i AND session_id=:s", i=eid, s=sid)
        db.audit(tenant.user(), "Удалена строка расхода", "shift", sid)
        return redirect(f"/shifts/{sid}")

    @app.get("/refs")
    def refs_page():
        return ui.render(REFS, "refs", "Справочники", kinds=KINDS, data={k: refs(k) for k in KINDS})

    @app.post("/refs/add")
    def refs_add():
        ui.check_csrf()
        kind, name = request.form.get("kind", ""), request.form.get("name", "").strip()[:120]
        if kind in KINDS and name:
            db.ex("INSERT INTO refs (id, kind, name, archived) VALUES (:i,:k,:n,0)", i=db.uid(), k=kind, n=name)
            db.audit(tenant.user(), "Справочник: добавлено", "refs", kind, {"name": name})
        return redirect("/refs")

    @app.post("/refs/<rid>/toggle")
    def refs_toggle(rid):
        ui.check_csrf()
        db.ex("UPDATE refs SET archived = CASE WHEN archived=1 THEN 0 ELSE 1 END WHERE id=:i", i=rid)
        db.audit(tenant.user(), "Справочник: архив/возврат", "refs", rid)
        return redirect("/refs")

    @app.get("/audit")
    def audit_page():
        return ui.render(AUDIT, "audit", "Журнал", rows=db.q("SELECT * FROM audit ORDER BY ts DESC LIMIT 200"))
