"""Кассовые смены. Данные читаются из iikoServer. Статусы проверки, комментарии и разнесение расходов
хранятся в COSTERA и в iiko НЕ записываются (приём смены в iiko выполняется в iiko Office)."""
import os
from datetime import date, timedelta

from flask import redirect, request

import db
import ui

REVIEW = {"new": "Новая", "review": "На проверке", "approved": "Проверена", "rejected": "Отклонена"}
IIKO_STATUS = {"ACCEPTED": ("Принята в iiko", "ok"), "UNACCEPTED": ("Не принята в iiko", "warn"), "OPEN": ("Открыта", "")}
KINDS = {"article": "Статьи расходов", "account": "Финансовые счета", "counterparty": "Контрагенты"}
USER = os.getenv("APP_USER", "admin")


def num(s, key):
    try:
        return float(s.get(key) or 0)
    except (TypeError, ValueError):
        return 0.0


def rows_of(raw):
    if isinstance(raw, dict):
        raw = next((raw[k] for k in ("cashShifts", "payments", "items", "data") if isinstance(raw.get(k), list)), [])
    return [r for r in raw if isinstance(r, dict)] if isinstance(raw, list) else []


def load_list(core, d1, d2, status="ANY"):
    with core.Iiko() as iiko:
        return rows_of(iiko.get("/api/v2/cashshifts/list", openDateFrom=d1, openDateTo=d2, status=status).json())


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
        r["_diff"] = num(r, "cashDiff")
        r["_unalloc"] = max(num(r, "payOut") - alloc.get(sid, 0.0), 0.0)
        r["_attention"] = r["_unaccepted"] or abs(r["_diff"]) > 0.005 or r["_unalloc"] > 0.005
    return rows


def refs(kind):
    return db.q("SELECT * FROM refs WHERE kind=:k ORDER BY archived, name", k=kind)


def pay_groups(pays):
    """Ответ iiko: {payOutsRecords, payInRecords, cashlessRecords}. Возвращает [(заголовок, колонки, строки)]."""
    out = []
    if isinstance(pays, dict):
        for key, title in (("payOutsRecords", "Изъятия"), ("payInRecords", "Внесения"), ("cashlessRecords", "Безналичные платежи")):
            rows = [r for r in (pays.get(key) or []) if isinstance(r, dict)]
            if rows:
                cols = []
                for r in rows[:5]:
                    cols += [k for k, v in r.items() if not isinstance(v, (dict, list)) and k not in cols]
                out.append((title, cols[:8], rows))
    return out


LIST = """<div class="ph"><h1>Кассовые смены</h1><p>Данные из iiko. Статус проверки ведётся в COSTERA и не меняет учёт в iiko.</p></div>
<div class="chips">{% for d,l in [(7,'7 дней'),(14,'14 дней'),(30,'30 дней')] %}<a class="chip {{ 'on' if days==d }}" href="/shifts?days={{ d }}{{ '&problems=1' if problems }}">{{ l }}</a>{% endfor %}
<a class="chip {{ 'on' if problems }}" href="/shifts?days={{ days }}{{ '' if problems else '&problems=1' }}">Требуют внимания</a></div>
{% if err %}<div class="note err">{{ err }}</div>{% else %}
<div class="cards">{% for s in rows %}{% set st = ('Открыта', '') if not s.closeDate else iiko_status.get(s.sessionStatus, (s.sessionStatus or '—', '')) %}
<a class="card scard" href="/shifts/{{ s._id }}"><div class="sh"><b>Смена №{{ s.sessionNumber or '—' }}</b><span class="pill {{ st[1] }}">{{ st[0] }}</span></div>
<small class="muted">{{ s.openDate|when }} → {{ s.closeDate|when if s.closeDate else 'открыта' }} · касса {{ s.cashRegNumber or '—' }}</small>
<div class="sn"><div><small>Наличные</small><b>{{ s.salesCash|money0 }}</b></div><div><small>Карта</small><b>{{ s.salesCard|money0 }}</b></div><div><small>Кредит</small><b>{{ s.salesCredit|money0 }}</b></div></div>
<div class="flags">{% if s._diff %}<span class="pill bad">Расхождение {{ s._diff|money0 }}</span>{% endif %}{% if s._unalloc %}<span class="pill warn">Не разнесено {{ s._unalloc|money0 }}</span>{% endif %}
<span class="pill {{ {'approved':'ok','rejected':'bad','review':'warn'}.get(s._review,'') }}">{{ review[s._review] }}</span></div></a>
{% else %}<div class="card empty"><b>Смен нет</b>За выбранный период ничего не найдено.</div>{% endfor %}</div>{% endif %}"""

DETAIL = """<p><a href="/shifts">← К списку смен</a></p>
<h1>Смена №{{ s.sessionNumber or '—' }}</h1>
{% if err %}<div class="note err">{{ err }}</div>{% endif %}
<div class="grid">{% for l,v in fields %}<div class="card metric"><small>{{ l }}</small><b>{{ v if v is string else (v|money) }}</b></div>{% endfor %}</div>
<div class="card"><h2>Готовность к приёму</h2>{% for ok,t in checks %}<div class="check"><i>{{ '✅' if ok else '⚠️' }}</i><span>{{ t }}</span></div>{% endfor %}<p class="muted" style="margin:8px 0 0"><small>Принять смену нужно в iiko Office (Розничные продажи → Кассовые смены): метод приёма в API пока не найден.</small></p></div>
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
<div class="card"><h2>Разнесение расходов</h2>
<p>Изъятия по смене: <b>{{ payout|money }}</b> · разнесено: <b>{{ allocated|money }}</b> · не разнесено:
<span class="pill {{ 'warn' if unalloc > 0.005 else 'ok' }}">{{ unalloc|money }}</span></p>
{% if not (articles and accounts) %}<div class="note warn">Чтобы разносить расходы, добавьте статьи и счета в разделе <a href="/refs">«Справочники»</a>.</div>{% else %}
<form method="post" action="/shifts/{{ sid }}/expense" class="row">{{ csrf() }}
<label>Статья<select name="article" required>{% for a in articles if not a.archived %}<option>{{ a.name }}</option>{% endfor %}</select></label>
<label>Счёт<select name="account" required>{% for a in accounts if not a.archived %}<option>{{ a.name }}</option>{% endfor %}</select></label>
<label>Контрагент<select name="counterparty"><option value="">—</option>{% for a in cparties if not a.archived %}<option>{{ a.name }}</option>{% endfor %}</select></label>
<label>Сумма<input name="amount" inputmode="decimal" required></label><label>Комментарий<input name="comment"></label><button>Добавить строку</button></form>{% endif %}
{% if expenses %}<div class="table" style="margin-top:12px"><table><tr><th>Статья</th><th>Счёт</th><th>Контрагент</th><th class="num">Сумма</th><th>Комментарий</th><th></th></tr>
{% for e in expenses %}<tr><td>{{ e.article }}</td><td>{{ e.account }}</td><td>{{ e.counterparty or '—' }}</td><td class="num">{{ e.amount|money }}</td><td>{{ e.comment or '' }}</td>
<td><form method="post" action="/shifts/{{ sid }}/expense/{{ e.id }}/delete">{{ csrf() }}<button class="btn bad sm" onclick="return confirm('Удалить строку?')">Удалить</button></form></td></tr>{% endfor %}</table></div>{% endif %}</div>
{% if perr %}<div class="note err">Платежи по смене не загрузились: {{ perr }}</div>{% elif not pay_groups %}<div class="note warn">iiko не вернул ни изъятий, ни внесений, ни безналичных платежей по этой смене.</div>{% endif %}
{% for title, cols, rows in pay_groups %}<div class="card"><h2>{{ title }} из iiko ({{ rows|length }})</h2><div class="table"><table><tr>{% for c in cols %}<th>{{ c }}</th>{% endfor %}</tr>
{% for r in rows %}<tr>{% for c in cols %}<td>{{ r.get(c, '') }}</td>{% endfor %}</tr>{% endfor %}</table></div></div>{% endfor %}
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
        return ui.render(LIST, "shifts", "Смены", days=days, problems=problems, err=err, rows=rows, review=REVIEW, iiko_status=IIKO_STATUS)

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
        payout = num(s, "payOut")
        fields = [("Открыта", ui.when(s.get("openDate"))), ("Закрыта", ui.when(s.get("closeDate")) if s.get("closeDate") else "открыта"),
                  ("Продажи наличными", num(s, "salesCash")), ("Продажи картой", num(s, "salesCard")), ("Продажи в кредит", num(s, "salesCredit")),
                  ("Внесения", num(s, "payIn")), ("Изъятия", payout), ("Остаток кассы", num(s, "cashRemain")), ("Расхождение", num(s, "cashDiff")),
                  ("Статус в iiko", IIKO_STATUS.get(s.get("sessionStatus"), (str(s.get("sessionStatus") or "—"),))[0])]
        if s.get("acceptDate"):
            fields.append(("Принята в iiko", ui.when(s.get("acceptDate"))))
        diff, unalloc = num(s, "cashDiff"), max(payout - allocated, 0.0)
        checks = [(abs(diff) < 0.005, "Расхождения по кассе нет" if abs(diff) < 0.005 else f"Расхождение по кассе: {ui.money(diff)}"),
                  (unalloc < 0.005, "Изъятия разнесены по статьям" if unalloc < 0.005 else f"Не разнесено изъятий: {ui.money(unalloc)}"),
                  (meta["review"] == "approved", "Проверка в COSTERA завершена" if meta["review"] == "approved" else "Проверка в COSTERA не завершена")]
        groups = pay_groups(pays)
        return ui.render(DETAIL, "shifts", "Смена", s=s, sid=sid, err=err, fields=fields, meta=meta, review=REVIEW,
                         notes=db.q("SELECT * FROM shift_notes WHERE session_id=:s ORDER BY ts DESC", s=sid),
                         expenses=db.q("SELECT * FROM shift_expenses WHERE session_id=:s ORDER BY ts", s=sid),
                         articles=refs("article"), accounts=refs("account"), cparties=refs("counterparty"),
                         checks=checks, payout=payout, allocated=allocated, unalloc=max(payout - allocated, 0.0), pay_groups=groups, perr=perr,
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
              s=sid, r=review, a=assignee, u=USER, t=db.now())
        db.audit(USER, "Статус проверки: " + REVIEW[review], "shift", sid, {"assignee": assignee})
        ui.flash("ok", "Сохранено.")
        return redirect(f"/shifts/{sid}")

    @app.post("/shifts/<sid>/note")
    def shift_note(sid):
        ui.check_csrf()
        body = request.form.get("body", "").strip()[:2000]
        if body:
            db.ex("INSERT INTO shift_notes (id, session_id, ts, usr, body) VALUES (:i,:s,:t,:u,:b)", i=db.uid(), s=sid, t=db.now(), u=USER, b=body)
            db.audit(USER, "Комментарий", "shift", sid)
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
              cp=f.get("counterparty", ""), am=amount, cm=f.get("comment", "").strip()[:300], u=USER, t=db.now())
        db.audit(USER, "Разнесён расход", "shift", sid, {"статья": f.get("article"), "сумма": amount})
        return redirect(f"/shifts/{sid}")

    @app.post("/shifts/<sid>/expense/<eid>/delete")
    def shift_expense_delete(sid, eid):
        ui.check_csrf()
        db.ex("DELETE FROM shift_expenses WHERE id=:i AND session_id=:s", i=eid, s=sid)
        db.audit(USER, "Удалена строка расхода", "shift", sid)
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
            db.audit(USER, "Справочник: добавлено", "refs", kind, {"name": name})
        return redirect("/refs")

    @app.post("/refs/<rid>/toggle")
    def refs_toggle(rid):
        ui.check_csrf()
        db.ex("UPDATE refs SET archived = CASE WHEN archived=1 THEN 0 ELSE 1 END WHERE id=:i", i=rid)
        db.audit(USER, "Справочник: архив/возврат", "refs", rid)
        return redirect("/refs")

    @app.get("/audit")
    def audit_page():
        return ui.render(AUDIT, "audit", "Журнал", rows=db.q("SELECT * FROM audit ORDER BY ts DESC LIMIT 200"))
