"""Приём кассовой смены в iiko (iikoServer API v2).
Шаги: GET cashshifts/closedSessionDocument/{id} -> GET payments/list/{id} -> правка строк -> POST cashshifts/save.
Запись в iiko включается только переменной COSTERA_ALLOW_ACCEPT=1 и подтверждением на экране предпросмотра."""
import hashlib
import json
import os
import threading
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import date, timedelta

import requests
from flask import redirect, request

import db
import shifts
import ui

NEEDS_CA = {"ACCOUNTS_RECEIVABLE", "DEBTS_OF_EMPLOYEES", "EMPLOYEES_LIABILITY", "ACCOUNTS_PAYABLE", "CLIENTS_LIABILITY"}
STATUS = {"ACCEPTED": "Принять", "HASWARNINGS": "Подозрительная", "UNACCEPTED": "Не принимать"}
ERR = {"ACCOUNT_SHORTAGE_NOT_FOUND": "Счёт недостачи не найден", "EMPTY_FIELD": "Не заполнено поле",
       "INVENTORY_ASSETS_TYPE_NOT_ALLOWED": "Этот тип счёта здесь не разрешён", "COUNTERAGENT_DELETED": "Контрагент удалён"}
USER = os.getenv("APP_USER", "admin")

MACROS = """{% macro acc(name, sel, accounts) %}<select name="{{ name }}"><option value="">— выберите счёт —</option>
{% for a in accounts %}<option value="{{ a.id }}" {{ 'selected' if a.id == sel }}>{{ a.code }} {{ a.name }}</option>{% endfor %}</select>{% endmacro %}
{% macro ppl(name, sel, people) %}<select name="{{ name }}"><option value="">— без контрагента —</option>
{% for p in people %}<option value="{{ p.id }}" {{ 'selected' if p.id == sel }}>{{ p.name }}</option>{% endfor %}</select>{% endmacro %}
{% macro st(name, sel) %}<select name="{{ name }}">{% for k,l in statuses.items() %}<option value="{{ k }}" {{ 'selected' if k == sel }}>{{ l }}</option>{% endfor %}</select>{% endmacro %}"""

FORM = MACROS + """<p><a href="/shifts/{{ sid }}">← К смене</a></p>
<div class="ph"><h1>Приём смены №{{ shift.sessionNumber or '—' }}</h1><p>Три шага, как в iiko Office: безналичные платежи, изъятия и внесения, недостача и излишек.</p></div>
{% if err %}<div class="note err">{{ err }}</div>{% else %}
{% if not allow %}<div class="note warn">Запись в iiko выключена: можно проверить всё и посмотреть предпросмотр, но отправить приём нельзя.</div>{% endif %}
<form method="post" action="/shifts/{{ sid }}/accept">{{ csrf() }}<input type="hidden" name="step" value="preview">
<div class="card"><h2>Шаг 1. Безналичные платежи</h2>
{% for g in groups %}<div class="check" style="display:block"><b>{{ g.label }}</b><br><small class="muted">платежей: {{ g.count }} на {{ g.total|money }}</small>
<div class="row" style="margin-top:8px"><label>Счёт{{ acc('gacc_' ~ g.h, g.acc, accounts) }}</label><label>Статус{{ st('gst_' ~ g.h, g.status) }}</label></div></div>
{% else %}<p class="muted">Безналичных платежей нет.</p>{% endfor %}</div>
{% for ttl, rows in [('Шаг 2. Изъятия', payouts), ('Внесения', payins)] %}<div class="card"><h2>{{ ttl }}</h2>
{% for r in rows %}<div style="padding:10px 0;border-top:1px solid var(--line)"><b>{{ r.comment or '—' }}</b>
{% if r.cash_out %}<span class="pill ok">Инкассация</span>{% endif %}<br><small class="muted">{{ r.when|when }} · по кассе {{ r.actual|money }}</small>
<div class="row" style="margin-top:8px"><label>Счёт{{ acc('acc_' ~ r.tid, r.acc, accounts) }}</label><label>Контрагент (для счетов задолженности и расчётов){{ ppl('ca_' ~ r.tid, r.ca, people) }}</label></div>
<div class="row" style="margin-top:8px">{% if r.kind == 'payout' %}<label>Сумма изъятия (можно уточнить)<input name="sum_{{ r.tid }}" inputmode="decimal" value="{{ r.sum }}"></label>{% endif %}
<label>Статус{{ st('st_' ~ r.tid, r.status) }}</label><label>Комментарий<input name="cm_{{ r.tid }}" value="{{ r.cm }}"></label></div></div>
{% else %}<p class="muted">Записей нет.</p>{% endfor %}</div>{% endfor %}
<div class="card"><h2>Шаг 3. Недостача и излишек</h2><p class="muted">iiko требует заполнить эти поля всегда, даже если расхождения нет. Расхождение по смене: <b>{{ shift.cashDiff|money }}</b>.</p>
<div class="two"><div><label>Счёт недостачи{{ acc('acc_short', d.acc_short, accounts) }}</label><label style="margin-top:10px">Контрагент недостачи{{ ppl('ca_short', d.ca_short, people) }}</label></div>
<div><label>Счёт излишка{{ acc('acc_surplus', d.acc_surplus, accounts) }}</label><label style="margin-top:10px">Контрагент излишка{{ ppl('ca_surplus', d.ca_surplus, people) }}</label></div></div></div>
<button class="btn full" type="submit">Проверить и показать предпросмотр</button></form>{% endif %}"""

PREVIEW = """<p><a href="/shifts/{{ sid }}/accept">← Изменить</a></p><div class="ph"><h1>Предпросмотр приёма</h1><p>Смена №{{ number }}. Проверьте, что уйдёт в iiko.</p></div>
{% if not allow %}<div class="note warn">Запись в iiko выключена, поэтому кнопки отправки здесь нет.</div>{% endif %}
<div class="card"><h2>Итог по счетам</h2>{% for name, n, total in by_acc %}<div class="check"><div style="flex:1"><b>{{ name }}</b><br><small class="muted">строк: {{ n }}</small></div><b>{{ total|money }}</b></div>{% endfor %}
<p class="muted" style="margin:10px 0 0">Строк в документе: {{ count }} · {% for k, v in statuses.items() %}{{ v }}: {{ stat.get(k, 0) }}{{ ' · ' if not loop.last }}{% endfor %}</p></div>
<details class="card"><summary>Что будет отправлено (JSON)</summary><pre style="overflow:auto;font-size:12px;white-space:pre-wrap">{{ payload_text }}</pre></details>
{% if allow %}<form method="post" action="/shifts/{{ sid }}/accept/send" data-busy="Отправляю приём смены в iiko…">{{ csrf() }}<textarea name="payload" hidden>{{ payload_json }}</textarea>
<label style="display:flex;gap:10px;align-items:flex-start;font-size:15px;color:var(--text);font-weight:500"><input type="checkbox" name="confirm" value="1" style="width:24px;height:24px;min-height:0;margin:0">Проверил(а): приём создаст проводки в iiko по этой смене.</label>
<button class="btn full" style="margin-top:12px" type="submit">Принять смену в iiko</button></form>{% endif %}"""

RESULT = """<div class="card" style="text-align:center;padding:26px 16px"><div style="font-size:54px">{{ '✅' if ok else '⚠️' }}</div><h2 style="margin-top:10px">{{ heading }}</h2>
{% for t in lines %}<p>{{ t }}</p>{% endfor %}<div style="display:grid;gap:10px;margin-top:16px"><a class="btn" href="/shifts/{{ sid }}">К смене</a>
{% if not ok %}<a class="btn sec" href="javascript:history.back()">Назад и исправить</a>{% endif %}</div></div>"""


def kv_get(k):
    r = db.q("SELECT v FROM kv WHERE k=:k", k=k)
    return r[0]["v"] if r else ""


def kv_set(k, v):
    db.ex("DELETE FROM kv WHERE k=:k", k=k)
    db.ex("INSERT INTO kv (k, v) VALUES (:k,:v)", k=k, v=v or "")


def groups_of(pays):
    """Три группы записей ответа payments/list: (вид, записи)."""
    pays = pays if isinstance(pays, dict) else {}
    return [("payout", pays.get("payOutsRecords") or pays.get("payOutRecords") or []), ("payin", pays.get("payInRecords") or []),
            ("cashless", pays.get("cashlessRecords") or [])]


def dkey(kind, r):
    info = r.get("info") or {}
    cash_out = "инкас" in (info.get("comment") or "").lower()
    return f"{kind}|{info.get('accountId')}|{info.get('paymentTypeId') or ''}|{'c' if cash_out else ''}"


def load(core, sid):
    """Всё нужное для экрана за один сеанс iiko."""
    from finance import load as load_fin
    with core.Iiko() as iiko:
        doc = iiko.get(f"/api/v2/cashshifts/closedSessionDocument/{sid}").json()
        pays = iiko.get(f"/api/v2/cashshifts/payments/list/{sid}", hideAccepted="false").json()
        shift = iiko.get(f"/api/v2/cashshifts/byId/{sid}").json()
        learned = defaultdict(Counter)
        try:  # подсказки: как бухгалтерия переназначала счета в уже принятых сменах
            d2, d1 = date.today().isoformat(), (date.today() - timedelta(days=90)).isoformat()
            done = shifts.rows_of(iiko.get("/api/v2/cashshifts/list", openDateFrom=d1, openDateTo=d2, status="ACCEPTED").json())
            done.sort(key=lambda r: str(r.get("openDate")), reverse=True)
            for s in done[:3]:
                for kind, recs in groups_of(iiko.get(f"/api/v2/cashshifts/payments/list/{s['id']}", hideAccepted="false").json()):
                    for r in recs:
                        if isinstance(r, dict) and r.get("editedPayAccountId"):
                            learned[dkey(kind, r)][r["editedPayAccountId"]] += 1
        except Exception:
            pass
        people = []
        try:
            for e in ET.fromstring(iiko.get("/api/employees").content).iter("employee"):
                if e.findtext("id") and e.findtext("name"):
                    people.append({"id": e.findtext("id"), "name": e.findtext("name") + " (сотрудник)"})
        except Exception:
            pass
        try:
            people += [{"id": s["id"], "name": s["name"] + " (поставщик)"} for s in iiko.suppliers()]
        except Exception:
            pass
    accounts = sorted([a for a in load_fin("chart") if not a.get("isDeleted")], key=lambda a: str(a.get("code")))
    return doc if isinstance(doc, dict) else {}, pays, shift if isinstance(shift, dict) else {}, learned, sorted(people, key=lambda p: p["name"].lower()), accounts


def model(doc, pays, learned, accounts):
    """Строки и группы для экрана; значения по умолчанию: уже сохранённый документ, затем опыт принятых смен."""
    names = {a["id"]: a for a in accounts}
    existing = {str(i.get("transactionId")): i for i in doc.get("items") or []}
    out = {"groups": [], "payouts": [], "payins": [], "entries": [], "dept": None}
    cl = {}
    for kind, recs in groups_of(pays):
        for r in recs:
            if not isinstance(r, dict):
                continue
            info, tid = r.get("info") or {}, str((r.get("info") or {}).get("id"))
            out["dept"] = out["dept"] or info.get("departmentId")
            ex = existing.get(tid) or {}
            common = learned.get(dkey(kind, r))
            acc = ex.get("accountOverrideId") or (common.most_common(1)[0][0] if common else None) or r.get("editedPayAccountId") or info.get("accountId")
            actual = float(r.get("actualSum") if r.get("actualSum") is not None else info.get("sum") or 0)
            e = {"kind": kind, "tid": tid, "acc": acc, "ca": ex.get("counteragentOverrideId") or r.get("payAgentId") or info.get("counteragentId") or "",
                 "status": ex.get("status") or "ACCEPTED", "actual": actual, "sum": ex.get("sumReal") if ex.get("sumReal") is not None else actual,
                 "cm": ex.get("comment") or r.get("editableComment") or "", "comment": info.get("comment"), "when": info.get("creationDate") or info.get("date"),
                 "cash_out": "инкас" in (info.get("comment") or "").lower()}
            out["entries"].append(e)
            if kind == "cashless":
                gk = f"{info.get('paymentTypeId')}|{info.get('accountId')}"
                g = cl.setdefault(gk, {"h": hashlib.md5(gk.encode()).hexdigest()[:10], "count": 0, "total": 0.0, "acc": acc, "status": e["status"],
                                       "label": f"{info.get('type') or 'Безнал'} → {(names.get(info.get('accountId')) or {}).get('name') or 'счёт'}"})
                g["count"] += 1
                g["total"] += actual
                e["h"] = g["h"]
            else:
                out["payouts" if kind == "payout" else "payins"].append(e)
    out["groups"] = sorted(cl.values(), key=lambda g: -g["total"])
    return out


def build(doc, m, form, accounts, shift):
    """Документ для cashshifts/save из значений формы. Возвращает (payload, ошибки)."""
    errors, types = [], {a["id"]: a.get("accountType") for a in accounts}
    names_by_id = {a["id"]: a.get("name") for a in accounts}
    existing = {str(i.get("transactionId")): i for i in doc.get("items") or []}
    nxt = max([i.get("num", -1) for i in existing.values()] + [-1]) + 1
    items = []
    for e in m["entries"]:
        if e["kind"] == "cashless":
            acc, st, ca, sm, cm = form.get("gacc_" + e["h"]) or e["acc"], form.get("gst_" + e["h"]) or e["status"], e["ca"], e["actual"], e["cm"]
        else:
            t = e["tid"]
            acc, st, ca, cm = form.get("acc_" + t) or e["acc"], form.get("st_" + t) or e["status"], form.get("ca_" + t) or e["ca"], form.get("cm_" + t, e["cm"])
            sm = e["actual"]
            if e["kind"] == "payout":
                try:
                    sm = float(str(form.get("sum_" + t, e["sum"])).replace(" ", "").replace(",", "."))
                except ValueError:
                    errors.append(f"Изъятие «{e['comment'] or e['tid'][:8]}»: сумма не число.")
        what = e["comment"] or f"платёж {ui.money(e['actual'])}"
        if not acc and f"Не выбран счёт: {what}." not in errors:
            errors.append(f"Не выбран счёт: {what}.")
        if types.get(acc) in NEEDS_CA and not ca:
            msg = f"У записи «{what}» счёт «{names_by_id.get(acc, '?')}» требует контрагента (сотрудника или поставщика), а в записи его нет."
            if msg not in errors:
                errors.append(msg)
        if types.get(acc) not in NEEDS_CA:
            ca = ""
        base = existing.get(e["tid"])
        num = base["num"] if base and base.get("num") is not None else nxt
        nxt += 0 if base else 1
        items.append({"num": num, "transactionId": e["tid"], "sumReal": sm, "accountOverrideId": acc, "counteragentOverrideId": ca or None,
                      "status": st if st in STATUS else "ACCEPTED", "comment": cm or None})
    top = {"acc_short": form.get("acc_short"), "ca_short": form.get("ca_short"), "acc_surplus": form.get("acc_surplus"), "ca_surplus": form.get("ca_surplus")}
    for k, label in (("acc_short", "счёт недостачи"), ("ca_short", "контрагент недостачи"), ("acc_surplus", "счёт излишка"), ("ca_surplus", "контрагент излишка")):
        if not top[k]:
            errors.append(f"Заполните {label}: iiko требует его всегда.")
    dept = doc.get("departmentId") or m.get("dept")
    payload = {"id": doc.get("id"), "session": doc.get("session"), "accountShortageId": top["acc_short"], "counteragentShortageId": top["ca_short"],
               "accountSurplusId": top["acc_surplus"], "counteragentSurplusId": top["ca_surplus"], "departmentId": dept, "items": items}
    return payload, errors, top


def jget(iiko, path, step, **params):
    """GET с разбором JSON; при пустом или не JSON ответе объясняет, что именно вернул iiko."""
    r = requests.get(f"{iiko.url}{path}", params={"key": iiko.key, **params}, verify=iiko.verify, timeout=60)
    try:
        return r.json()
    except ValueError:
        msg = f"{step}: HTTP {r.status_code}, ответ не JSON ({len(r.content)} байт): {r.text[:140]!r}"
        print("ACCEPTFAIL", msg, flush=True)
        raise RuntimeError(msg)


def save(iiko, payload):
    """POST cashshifts/save. Возвращает (успех, статус документа, список ошибок по-русски)."""
    r = requests.post(f"{iiko.url}/api/v2/cashshifts/save", params={"key": iiko.key}, json=payload, verify=iiko.verify, timeout=90)
    try:
        res = r.json()
    except ValueError:
        msg = f"save: HTTP {r.status_code}, ответ не JSON: {r.text[:200]!r}"
        print("ACCEPTFAIL", msg, flush=True)
        return False, None, [msg]
    errs = res.get("errors") or {}
    lines = [f"{ERR.get(x.get('code'), x.get('code'))}: {x.get('value')}" for x in errs.get("documentError") or []]
    for ie in errs.get("itemError") or []:
        lines += [f"строка {ie.get('identifier')}: {ERR.get(x.get('code'), x.get('code'))}" for x in ie.get("error") or []]
    if res.get("importResult") != "SUCCESS":
        print("ACCEPTFAIL save", r.status_code, json.dumps(res, ensure_ascii=False)[:600], flush=True)
    return res.get("importResult") == "SUCCESS", res.get("status"), lines or ([] if res.get("importResult") == "SUCCESS" else [f"HTTP {r.status_code}"])


def shared_context(iiko):
    """Общее для всех смен: план счетов, подсказки из принятых смен и счета недостачи и излишка из последнего принятого документа."""
    from finance import load as load_fin
    learned, dd = defaultdict(Counter), {}
    try:
        d2, d1 = date.today().isoformat(), (date.today() - timedelta(days=90)).isoformat()
        done = shifts.rows_of(iiko.get("/api/v2/cashshifts/list", openDateFrom=d1, openDateTo=d2, status="ACCEPTED").json())
        done.sort(key=lambda r: str(r.get("openDate")), reverse=True)
        for s in done[:3]:
            for kind, recs in groups_of(iiko.get(f"/api/v2/cashshifts/payments/list/{s['id']}", hideAccepted="false").json()):
                for r in recs:
                    if isinstance(r, dict) and r.get("editedPayAccountId"):
                        learned[dkey(kind, r)][r["editedPayAccountId"]] += 1
        for s in done[:3]:
            d = iiko.get(f"/api/v2/cashshifts/closedSessionDocument/{s['id']}").json()
            if isinstance(d, dict) and d.get("accountShortageId") and d.get("accountSurplusId"):
                dd = {"acc_short": d.get("accountShortageId"), "ca_short": d.get("counteragentShortageId"),
                      "acc_surplus": d.get("accountSurplusId"), "ca_surplus": d.get("counteragentSurplusId")}
                break
    except Exception:
        pass
    accounts = sorted([x for x in load_fin("chart") if not x.get("isDeleted")], key=lambda x: str(x.get("code")))
    for k in ("acc_short", "ca_short", "acc_surplus", "ca_surplus"):
        dd.setdefault(k, kv_get(k))
    return {"learned": learned, "accounts": accounts, "dd": dd}


def accept_one(iiko, sid, ctx):
    """Принять одну смену без вопросов. Возвращает (успех, текст)."""
    doc = jget(iiko, f"/api/v2/cashshifts/closedSessionDocument/{sid}", "документ приёма")
    pays = jget(iiko, f"/api/v2/cashshifts/payments/list/{sid}", "платежи смены", hideAccepted="false")
    shift = jget(iiko, f"/api/v2/cashshifts/byId/{sid}", "данные смены")
    doc, shift = (doc if isinstance(doc, dict) else {}), (shift if isinstance(shift, dict) else {})
    accounts, dd = ctx["accounts"], ctx["dd"]
    types = {x["id"]: x.get("accountType") for x in accounts}
    who = shift.get("responsibleUserId") or shift.get("responsibleUser") or shift.get("managerId") or ""
    m = model(doc, pays, ctx["learned"], accounts)
    for e in m["entries"]:
        if types.get(e["acc"]) in NEEDS_CA and not e["ca"]:
            e["ca"] = who
    debt = next((x["id"] for x in accounts if x.get("accountType") == "DEBTS_OF_EMPLOYEES"), "")
    form = {"acc_short": doc.get("accountShortageId") or dd.get("acc_short") or debt, "ca_short": doc.get("counteragentShortageId") or dd.get("ca_short") or who,
            "acc_surplus": doc.get("accountSurplusId") or dd.get("acc_surplus") or debt, "ca_surplus": doc.get("counteragentSurplusId") or dd.get("ca_surplus") or who}
    payload, errors, top = build(doc, m, form, accounts, shift)
    if not payload["departmentId"]:
        errors.append("не определено торговое предприятие")
    if errors:
        return False, "; ".join(errors[:2])
    ok, status, lines = save(iiko, payload)
    db.audit(USER, "Автоприём смены: " + ("SUCCESS" if ok else "ERROR"), "shift", sid, {"status": status, "errors": lines[:5], "items": len(payload["items"])})
    if ok:
        for k, f in (("acc_short", "accountShortageId"), ("ca_short", "counteragentShortageId"), ("acc_surplus", "accountSurplusId"), ("ca_surplus", "counteragentSurplusId")):
            kv_set(k, payload.get(f) or "")
        return True, f"принята, статус {status}"
    return False, "; ".join(lines[:3])


JOBS = {}

JOB = """<div class="ph"><h1>Приём смен</h1><p>{{ 'Готово' if job.finished else 'Принимаю смены…' }}</p></div>
<div class="card"><b>{{ job.done }} из {{ job.total }}</b><div class="bar" style="margin-top:8px"><i style="width:{{ pct }}%"></i></div>
<p style="margin:10px 0 0">Принято: <b>{{ job.ok|length }}</b> · с ошибками: <b>{{ job.fail|length }}</b></p></div>
{% if job.error %}<div class="note err">{{ job.error }}</div>{% endif %}
{% if job.fail %}<div class="card"><h2>Не удалось принять</h2>{% for label, msg in job.fail %}<div class="check"><i>⚠️</i><div><b>{{ label }}</b><br><small class="muted">{{ msg }}</small></div></div>{% endfor %}</div>{% endif %}
{% if job.ok %}<div class="card"><h2>Принято</h2>{% for label, msg in job.ok %}<div class="check"><i>✅</i><div><b>{{ label }}</b><br><small class="muted">{{ msg }}</small></div></div>{% endfor %}</div>{% endif %}
<a class="btn full" href="/shifts">{{ 'К списку смен' if job.finished else 'Обновить' }}</a>
{% if not job.finished %}<script>setTimeout(function(){location.reload()},3000)</script>{% endif %}"""


def register(app, core):
    def defaults(doc):
        return {"acc_short": doc.get("accountShortageId") or kv_get("acc_short"), "ca_short": doc.get("counteragentShortageId") or kv_get("ca_short"),
                "acc_surplus": doc.get("accountSurplusId") or kv_get("acc_surplus"), "ca_surplus": doc.get("counteragentSurplusId") or kv_get("ca_surplus")}

    def page(body, **ctx):
        return ui.render(body, "shifts", "Приём смены", allow=os.getenv("COSTERA_ALLOW_ACCEPT", "1") != "0", statuses=STATUS, **ctx)

    @app.route("/shifts/<sid>/accept", methods=["GET", "POST"])
    def accept(sid):
        try:
            doc, pays, shift, learned, people, accounts = load(core, sid)
        except Exception as e:
            return page(FORM, sid=sid, err="Не удалось загрузить данные приёма: " + ui.scrub(e)[:300], shift={})
        m = model(doc, pays, learned, accounts)
        if request.method == "GET":
            kinds = Counter(e["kind"] for e in m["entries"])
            unknown = sorted({str(e["acc"])[:8] for e in m["entries"] if e["acc"] not in {x["id"] for x in accounts}})
            print("ACCEPT", sid[:8], "doc_items", len(doc.get("items") or []), "records", dict(kinds), "groups", len(m["groups"]),
                  "learned_keys", len(learned), "unknown_accounts", unknown, "defaults", {k: bool(v) for k, v in defaults(doc).items()}, flush=True)
            return page(FORM, sid=sid, err=None, shift=shift, groups=m["groups"], payouts=m["payouts"], payins=m["payins"], accounts=accounts, people=people, d=defaults(doc))
        ui.check_csrf()
        payload, errors, top = build(doc, m, request.form, accounts, shift)
        if not payload["departmentId"]:
            errors.append("Не определено торговое предприятие смены.")
        if errors:
            return page(RESULT, sid=sid, ok=False, heading="Нужно поправить", lines=errors[:8])
        by = defaultdict(lambda: [0, 0.0])
        names = {a["id"]: f"{a.get('code')} {a.get('name')}" for a in accounts}
        by_id = {e["tid"]: e for e in m["entries"]}
        for it in payload["items"]:
            e = by_id[it["transactionId"]]
            row = by[names.get(it["accountOverrideId"], "?")]
            row[0] += 1
            row[1] += it["sumReal"] if it["sumReal"] is not None else e["actual"]
        text = json.dumps(payload, ensure_ascii=False, indent=1)
        return page(PREVIEW, sid=sid, number=shift.get("sessionNumber") or "—", by_acc=sorted(((k, v[0], v[1]) for k, v in by.items()), key=lambda x: -x[2]),
                    count=len(payload["items"]), stat=Counter(i["status"] for i in payload["items"]), payload_text=text[:6000],
                    payload_json=json.dumps(payload, ensure_ascii=False))

    @app.post("/shifts/<sid>/accept/send")
    def accept_send(sid):
        ui.check_csrf()
        if os.getenv("COSTERA_ALLOW_ACCEPT", "1") == "0":
            return page(RESULT, sid=sid, ok=False, heading="Запись выключена", lines=["Отправка приёма в iiko сейчас отключена в настройках сервиса."])
        if request.form.get("confirm") != "1":
            return page(RESULT, sid=sid, ok=False, heading="Нужно подтверждение", lines=["Отметьте, что вы проверили предпросмотр."])
        try:
            payload = json.loads(request.form.get("payload", ""))
            assert (payload.get("session") or {}).get("sessionId") == sid and payload.get("items")
        except Exception:
            return page(RESULT, sid=sid, ok=False, heading="Документ повреждён", lines=["Откройте приём заново и повторите предпросмотр."])
        try:
            with core.Iiko() as iiko:
                r = requests.post(f"{iiko.url}/api/v2/cashshifts/save", params={"key": iiko.key}, json=payload, verify=iiko.verify, timeout=90)
            res = r.json()
        except Exception as e:
            db.audit(USER, "Приём смены: ошибка связи", "shift", sid, {"error": ui.scrub(e)[:200]})
            return page(RESULT, sid=sid, ok=False, heading="Ошибка связи с iiko", lines=[ui.scrub(e)[:300], "Проверьте смену в iiko Office, прежде чем повторять."])
        ok = res.get("importResult") == "SUCCESS"
        errs = res.get("errors") or {}
        lines = [f"{ERR.get(x.get('code'), x.get('code'))}: {x.get('value')}" for x in errs.get("documentError") or []]
        for ie in errs.get("itemError") or []:
            lines += [f"Строка {ie.get('identifier')}: {ERR.get(x.get('code'), x.get('code'))} ({x.get('value')})" for x in ie.get("error") or []]
        db.audit(USER, "Приём смены: " + str(res.get("importResult")), "shift", sid, {"status": res.get("status"), "errors": lines[:10], "items": len(payload["items"])})
        if ok:
            for k, f in (("acc_short", "accountShortageId"), ("ca_short", "counteragentShortageId"), ("acc_surplus", "accountSurplusId"), ("ca_surplus", "counteragentSurplusId")):
                kv_set(k, payload.get(f) or "")
            return page(RESULT, sid=sid, ok=True, heading="Смена принята в iiko", lines=[f"Статус документа: {res.get('status')}", "Откройте смену в iiko Office и сверьте проводки."])
        return page(RESULT, sid=sid, ok=False, heading="iiko не принял документ", lines=lines[:10] or [f"HTTP {r.status_code}"])

    @app.post("/shifts/<sid>/accept/auto")
    def accept_auto(sid):
        ui.check_csrf()
        if os.getenv("COSTERA_ALLOW_ACCEPT", "1") == "0":
            ui.flash("err", "Приём смен отключён в настройках сервиса.")
            return redirect("/shifts")
        try:
            with core.Iiko() as iiko:
                ok, msg = accept_one(iiko, sid, shared_context(iiko))
        except Exception as e:
            ok, msg = False, ui.scrub(e)[:300]
        ui.flash("ok" if ok else "err", ("Смена " + msg) if ok else ("Смена не принята: " + msg))
        return redirect(f"/shifts/{sid}")

    def run_job(jid, items):
        job = JOBS[jid]
        try:
            with core.Iiko() as iiko:
                ctx = shared_context(iiko)
                for sid, label in items:
                    try:
                        ok, msg = accept_one(iiko, sid, ctx)
                    except Exception as e:
                        ok, msg = False, ui.scrub(e)[:200]
                    job["done"] += 1
                    job["ok" if ok else "fail"].append((label, msg))
        except Exception as e:
            job["error"] = "Сбой: " + ui.scrub(e)[:300]
        shifts.CACHE.clear()  # статусы смен изменились
        job["finished"] = True

    @app.post("/shifts/accept-all")
    def accept_all():
        ui.check_csrf()
        if os.getenv("COSTERA_ALLOW_ACCEPT", "1") == "0":
            ui.flash("err", "Приём смен отключён в настройках сервиса.")
            return redirect("/shifts")
        days = request.form.get("days", type=int) or 7
        d2, d1 = date.today().isoformat(), (date.today() - timedelta(days=min(max(days, 1), 90))).isoformat()
        try:
            rows = [r for r in shifts.rows_of(core_list(core, d1, d2)) if r.get("closeDate") and str(r.get("sessionStatus")) in ("UNACCEPTED", "HASWARNINGS")]
        except Exception as e:
            ui.flash("err", "Не удалось получить смены: " + ui.scrub(e)[:200])
            return redirect("/shifts")
        rows.sort(key=lambda r: str(r.get("openDate")))
        if not rows:
            ui.flash("ok", "Непринятых смен нет.")
            return redirect("/shifts")
        jid = db.uid()[:10]
        JOBS[jid] = {"total": len(rows), "done": 0, "ok": [], "fail": [], "finished": False, "error": None}
        threading.Thread(target=run_job, args=(jid, [(r["id"], f"Смена №{r.get('sessionNumber')} от {ui.when(r.get('openDate'))[:5]}") for r in rows]), daemon=True).start()
        return redirect(f"/shifts/accept-all/{jid}")

    @app.get("/shifts/accept-all/<jid>")
    def accept_job(jid):
        job = JOBS.get(jid)
        if not job:
            return redirect("/shifts")
        return ui.render(JOB, "shifts", "Приём смен", job=job, pct=round(job["done"] / max(job["total"], 1) * 100))


def core_list(core, d1, d2):
    with core.Iiko() as iiko:
        return iiko.get("/api/v2/cashshifts/list", openDateFrom=d1, openDateTo=d2, status="ANY").json()
