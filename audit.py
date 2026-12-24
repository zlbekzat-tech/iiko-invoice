"""Контроль операций: рискованные действия на кассе за период. Только чтение из iiko.
Находка — повод проверить, а не доказательство нарушения."""
import io
import json
import re
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import date, datetime, timedelta

import requests
from flask import Response, request

import shifts
import ui

MAX_DAYS = 31
LEVELS = {3: ("Высокий", "bad"), 2: ("Средний", "warn"), 1: ("Низкий", "")}
GROUPS = ["OpenDate.Typed", "OrderNum", "CloseTime", "DishName", "Storned", "DeletedWithWriteoff", "OrderDeleted",
          "RemovalType", "DeletionComment", "Cashier", "OrderWaiter.Name", "AuthUser", "PayTypes",
          "FiscalChequeNumber", "OrderDiscount.Type", "OrderComment"]
SUMS = ["DishSumInt", "DishDiscountSumInt", "DiscountSum", "DishReturnSum", "DishAmountInt"]
CANCEL = re.compile(r"Отмена чека заказа №\s*(\d+) от ([\d.]+) ([\d:]+), кассир: (.*?), авторизовал: (.*)")
# Слова в названии типа события журнала iiko, по которым оно считается рискованным.
EVENT_WORDS = ("отмен", "удален", "удалён", "сторно", "возврат", "скидк", "денежн", "ящик", "пречек", "перенос", "изменени", "списани")


def money(v):
    return ui.money0(v) + " ₸"


def num(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def stamp(s):
    try:
        return datetime.fromisoformat(str(s)[:19])
    except ValueError:
        return None


def finding(level, kind, day, when, who, amount, title, risk, normal, check):
    return {"level": level, "kind": kind, "day": str(day or "")[:10], "when": str(when or day or ""), "who": who or "не указан",
            "amount": round(amount or 0, 2), "title": title, "risk": risk, "normal": normal, "check": check}


# ---------- источники ----------
def sales(iiko, a, b):
    columns = iiko.get("/api/v2/reports/olap/columns", reportType="SALES").json()
    groups, sums = [g for g in GROUPS if g in columns], [s for s in SUMS if s in columns]
    body = {"reportType": "SALES", "buildSummary": "false", "groupByColFields": [], "groupByRowFields": groups,
            "aggregateFields": sums,
            "filters": {"OpenDate.Typed": {"filterType": "DateRange", "periodType": "CUSTOM", "from": a, "to": b,
                                           "includeLow": "true", "includeHigh": "true"}}}
    r = requests.post(f"{iiko.url}/api/v2/reports/olap", params={"key": iiko.key}, json=body, verify=iiko.verify, timeout=120)
    if not r.ok:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
    return r.json().get("data") or []


def registers(iiko, a, b):
    """Кассовые смены периода и их операции."""
    raw = iiko.get("/api/v2/cashshifts/list", openDateFrom=a, openDateTo=b, status="ANY").json()
    out = []
    for s in shifts.rows_of(raw):
        if a <= str(s.get("openDate") or "")[:10] <= b:
            out.append((s, iiko.get(f"/api/v2/cashshifts/payments/list/{s['id']}", hideAccepted="false").json()))
    return out


def journal(iiko, a, b):
    """Журнал событий iiko: только типы, похожие на рискованные."""
    meta = ET.fromstring(iiko.get("/api/events/metadata").content)
    names = {t.findtext("id"): t.findtext("name") or t.findtext("id") for t in meta.iter("type") if t.findtext("id")}
    end = (date.fromisoformat(b) + timedelta(days=1)).isoformat()
    root = ET.fromstring(iiko.get("/api/events", from_time=f"{a}T00:00:00.000", to_time=f"{end}T00:00:00.000").content)
    out = []
    for e in root.iter("event"):
        kind = e.findtext("type") or ""
        out.append({"type": kind, "name": names.get(kind, kind), "date": e.findtext("date") or "",
                    "attrs": {x.findtext("name"): x.findtext("value") for x in e.findall("attribute")}})
    return out


# ---------- правила ----------
def check_sales(rows, cancels):
    out = []
    orders = defaultdict(list)
    for r in rows:
        orders[(str(r.get("OpenDate.Typed") or "")[:10], str(r.get("OrderNum")))].append(r)
    for (day, order), lines in orders.items():
        first = lines[0]
        who, when = first.get("Cashier") or first.get("OrderWaiter.Name"), first.get("CloseTime")
        stornos = [x for x in lines if str(x.get("Storned")).upper() == "TRUE"]
        if stornos:
            info = cancels.pop((day, order), None)
            pay = ", ".join(sorted({str(x.get("PayTypes")) for x in stornos}))
            amount = sum(abs(num(x.get("DishReturnSum"))) for x in stornos) or (info or {}).get("amount", 0)
            out.append(cancel_finding(day, order, when, who, pay, amount, info))
        deleted = [x for x in lines if x.get("DeletedWithWriteoff") not in (None, "", "NOT_DELETED")]
        for x in deleted:
            written = x.get("DeletedWithWriteoff") == "DELETED_WITH_WRITEOFF"
            amount = num(x.get("DishSumInt"))
            reason = " / ".join(str(x.get(k)) for k in ("RemovalType", "DeletionComment") if x.get(k)) or "причина не указана"
            out.append(finding(
                2 if written or amount < 5000 else 3, "Удаление блюда", day, when, x.get("AuthUser") or who, amount,
                f"Заказ {order}: удалено «{x.get('DishName')}» {'со списанием' if written else 'без списания'} ({reason})",
                "Блюдо могли отдать гостю, получить за него деньги и убрать из чека." if not written else
                "Приготовленное блюдо списано: его могли отдать без оплаты или оплату взять мимо кассы.",
                "Ошибка официанта, гость передумал, блюдо вернули на кухню.",
                "Спросить кухню, готовили ли блюдо; сверить с камерой и чеком гостя."))
        free = [x for x in lines if num(x.get("DishSumInt")) > 0 and num(x.get("DishDiscountSumInt")) == 0
                and x not in stornos and x not in deleted]
        if free:
            amount = sum(num(x.get("DishSumInt")) for x in free)
            out.append(finding(
                3 if amount >= 10000 else 2, "Отдано бесплатно", day, when, who, amount,
                f"Заказ {order}: позиции с нулевой оплатой ({first.get('PayTypes')})",
                "Гость мог заплатить наличными, а заказ закрыли как бесплатный.",
                "Представительские расходы, угощение с разрешения руководителя, акция.",
                "Проверить, кто разрешил угощение и есть ли основание."))
        discount = sum(num(x.get("DiscountSum")) for x in lines if x not in stornos and x not in free and x not in deleted)
        total = sum(num(x.get("DishSumInt")) for x in lines if x not in stornos and x not in deleted)
        if discount > 0:
            share = discount / total if total else 0
            out.append(finding(
                2 if share >= 0.2 or discount >= 10000 else 1, "Скидка", day, when, who, discount,
                f"Заказ {order}: скидка {money(discount)} ({share:.0%}), {first.get('OrderDiscount.Type') or 'тип не указан'}",
                "Гость мог заплатить полную цену, а скидку применили после и забрали разницу.",
                "Действующая акция, дисконтная карта, скидка сотруднику.",
                "Проверить карту или основание скидки; сравнить с пречеком гостя."))
    return out


def cancel_finding(day, order, closed, who, pay, amount, info):
    cash = "налич" in pay.lower()
    level, when, extra = 3 if cash else 2, closed, []
    if info:
        when, who = info["when"], info["cashier"]
        start = stamp(closed)
        end = stamp(info["when"])
        if start and end:
            minutes = int((end - start).total_seconds() // 60)
            if minutes >= 30:
                level = 3
                extra.append(f"отменён через {minutes} мин после оплаты")
        if info["cashier"] == info["auth"]:
            extra.append("кассир сам себе разрешил отмену")
    risk = ("Гость заплатил наличными и ушёл, чек отменили, деньги забрали из кассы." if cash else
            "Если возврата на терминале нет: оплату могли пробить на карту, а деньги взять наличными или не взять вовсе.")
    return finding(level, "Отмена чека", day, when, who, amount,
                   f"Заказ {order}: отмена чека ({pay})" + (": " + ", ".join(extra) if extra else ""), risk,
                   "Чек пробили по ошибке, выбрали не тот тип оплаты, гостю вернули деньги.",
                   "Найти возврат в отчёте терминала (для карты) или объяснительную и повторный чек (для наличных).")


def check_registers(data):
    """Изъятия и расхождения по кассе; отдельно — отмены по безналу для привязки к чекам."""
    out, cancels = [], {}
    for s, pays in data:
        day, n = str(s.get("openDate") or "")[:10], s.get("sessionNumber")
        for p in pays.get("cashlessRecords") or []:
            info = p.get("info") or {}
            m = CANCEL.search(str(info.get("comment") or p.get("editableComment") or ""))
            if m:
                opened = datetime.strptime(m.group(2), "%d.%m.%Y").date().isoformat()
                key = (opened, m.group(1))
                old = cancels.get(key, {}).get("amount", 0)
                cancels[key] = {"when": str(info.get("creationDate") or info.get("date") or "")[:19], "cashier": m.group(4).strip(),
                                "auth": m.group(5).strip(), "amount": old + abs(num(p.get("actualSum", info.get("sum"))))}
        for p in pays.get("payOutsRecords") or []:
            info = p.get("info") or {}
            comment = str(info.get("comment") or p.get("editableComment") or "")
            amount = abs(num(p.get("actualSum") if p.get("actualSum") is not None else info.get("sum")))
            if "инкас" in comment.lower() or "закрытие кассовой смены" in comment.lower():
                continue
            out.append(finding(
                3 if not comment or amount >= 20000 else 2, "Изъятие из кассы", day, info.get("creationDate") or info.get("date"),
                None, amount, f"Смена {n}: изъятие «{comment or 'без комментария'}»",
                "Деньги вынули из кассы под видом расхода, которого не было.",
                "Зарплата, развозка, хозяйственные расходы по ордеру.",
                "Найти расходный ордер с подписью получателя и чек покупки."))
        diff = num(s.get("cashDiff"))
        if abs(diff) >= 1:
            out.append(finding(
                3 if diff <= -1000 else 2, "Расхождение кассы", day, s.get("closeDate") or s.get("openDate"), None, abs(diff),
                f"Смена {n}: {'недостача' if diff < 0 else 'излишек'} {money(abs(diff))}",
                "Недостача: деньги взяты из кассы. Излишек: продажи могли идти мимо чека.",
                "Ошибка со сдачей, не занесённое изъятие или внесение.",
                "Пересчитать кассу по смене, проверить ордера."))
    return out, cancels


def check_events(events):
    out = []
    for e in events:
        label = f"{e['name']} {e['type']}".lower()
        if not any(w in label for w in EVENT_WORDS):
            continue
        a = e["attrs"]
        who = next((v for k, v in a.items() if v and k and k.lower() in ("user", "username", "auth", "authuser", "cashier", "waiter")), None)
        amount = next((abs(num(v)) for k, v in a.items() if k and k.lower() in ("sum", "ordersum", "rowsum", "paymentsum", "discountsum") and num(v)), 0)
        details = "; ".join(f"{k}: {v}" for k, v in a.items() if v and len(str(v)) < 80)[:400]
        out.append({"when": e["date"][:19], "name": e["name"], "who": who or "", "amount": amount, "details": details})
    return sorted(out, key=lambda x: x["when"])


def collect(core, a, b):
    errors, found, cancels, events = [], [], {}, []
    with core.Iiko() as iiko:
        try:
            found, cancels = check_registers(registers(iiko, a, b))
        except Exception as e:
            errors.append("Кассовые смены не загрузились: " + ui.scrub(e)[:200])
        try:
            found += check_sales(sales(iiko, a, b), cancels)
        except Exception as e:
            errors.append("Продажи (OLAP) не загрузились: " + ui.scrub(e)[:200])
        try:
            events = check_events(journal(iiko, a, b))
        except Exception as e:
            errors.append("Журнал событий не загрузился: " + ui.scrub(e)[:200])
    for (day, order), info in cancels.items():  # отмены, которых нет в продажах периода
        found.append(cancel_finding(day, order, None, info["cashier"], "безнал", info["amount"], info))
    found.sort(key=lambda f: (-f["level"], -f["amount"], f["when"]))
    people, kinds = defaultdict(lambda: [0, 0.0, 0]), defaultdict(lambda: [0, 0.0])
    for f in found:
        p = people[f["who"]]
        p[0] += 1
        p[1] += f["amount"]
        p[2] += f["level"] == 3
        kinds[f["kind"]][0] += 1
        kinds[f["kind"]][1] += f["amount"]
    return {"found": found, "events": events, "errors": errors,
            "people": sorted(people.items(), key=lambda x: (-x[1][2], -x[1][1])),
            "kinds": sorted(kinds.items(), key=lambda x: -x[1][1])}


def period(args):
    today = date.today()
    try:
        a = date.fromisoformat(args.get("from", ""))
        b = date.fromisoformat(args.get("to", ""))
    except ValueError:
        a, b = today - timedelta(days=1), today
    if b < a:
        a, b = b, a
    return a.isoformat(), min(b, a + timedelta(days=MAX_DAYS - 1)).isoformat()


PAGE = """<div class="ph"><h1>Контроль операций</h1><p>Действия, которые стоит проверить. Это не доказательство нарушения.</p></div>
<form class="card" method="get" action="/audit-check" data-busy="Проверяю операции…">
<div class="two"><label>С<input type="date" name="from" value="{{ a }}" required></label><label>По<input type="date" name="to" value="{{ b }}" required></label></div>
<input type="hidden" name="run" value="1"><button class="full btn" style="margin-top:14px" type="submit">Проверить (не больше 31 дня)</button></form>
{% for e in errors %}<div class="note err">{{ e }} Проверка неполная.</div>{% endfor %}
{% if res %}
<a class="btn sec full" href="/audit-check.xlsx?from={{ a }}&to={{ b }}">Скачать в Excel</a>
<div class="grid" style="margin-top:14px">{% for k,v in res.kinds %}<div class="card metric"><small>{{ k }}: {{ v[0] }}</small><b>{{ v[1]|money0 }} ₸</b></div>{% endfor %}</div>
{% if res.people %}<div class="card"><h2>По сотрудникам</h2>{% for n,v in res.people %}<div class="check"><i>👤</i><div style="flex:1"><b>{{ n }}</b><br><small class="muted">операций: {{ v[0] }}, высокий риск: {{ v[2] }}</small></div><b>{{ v[1]|money0 }} ₸</b></div>{% endfor %}
<small class="muted">Больше операций часто значит больше смен. Суммы разных видов складываются только для сравнения.</small></div>{% endif %}
{% for f in res.found %}<div class="card"><span class="pill {{ levels[f.level][1] }}">{{ levels[f.level][0] }} риск</span> <span class="pill">{{ f.kind }}</span>
<h2 style="margin-top:10px">{{ f.title }}</h2><p class="muted" style="margin:0 0 8px">{{ f.when|when }} · {{ f.who }}{% if f.amount %} · под вопросом {{ f.amount|money0 }} ₸{% endif %}</p>
<p style="margin:0 0 6px"><b>Что могло быть:</b> {{ f.risk }}</p><p style="margin:0 0 6px"><b>Обычное объяснение:</b> {{ f.normal }}</p><p style="margin:0"><b>Как проверить:</b> {{ f.check }}</p></div>
{% else %}<div class="card empty"><b>По правилам ничего не найдено</b>Это не гарантирует, что нарушений не было.</div>{% endfor %}
{% if res.events %}<details class="card"><summary><b>Журнал iiko: {{ res.events|length }} событий</b></summary>{% for e in res.events[:500] %}
<p style="margin:10px 0 0"><b>{{ e.when|when }} · {{ e.name }}</b> {{ e.who }}<br><small class="muted">{{ e.details }}</small></p>{% endfor %}
{% if res.events|length > 500 %}<p class="muted">Показаны первые 500, остальные в Excel.</p>{% endif %}</details>{% endif %}
<div class="card"><small class="muted">Что сюда не входит: продажи, которые вообще не пробили, и подмена наличных на терминале. Их видно только при сверке с терминалами, пересчётом кассы и камерами.</small></div>
{% endif %}"""


def workbook(res):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font
    wb = Workbook()
    ws = wb.active
    ws.title = "Находки"
    ws.append(["Риск", "Вид", "Время", "Сотрудник", "Сумма", "Что произошло", "Что могло быть", "Обычное объяснение", "Как проверить"])
    for f in res["found"]:
        ws.append([LEVELS[f["level"]][0], f["kind"], f["when"][:19], f["who"], f["amount"], f["title"], f["risk"], f["normal"], f["check"]])
    ev = wb.create_sheet("Журнал iiko")
    ev.append(["Время", "Событие", "Сотрудник", "Сумма", "Детали"])
    for e in res["events"]:
        ev.append([e["when"], e["name"], e["who"], e["amount"] or None, e["details"]])
    if res["errors"]:
        er = wb.create_sheet("Не загрузилось")
        for e in res["errors"]:
            er.append([e])
    for sheet, widths in ((ws, (10, 18, 20, 28, 12, 55, 55, 40, 45)), (ev, (20, 32, 28, 12, 100))):
        for i, w in enumerate(widths):
            sheet.column_dimensions["ABCDEFGHI"[i]].width = w
        for row in sheet.iter_rows():
            for c in row:
                if c.data_type == "f":  # текст из iiko не должен стать формулой
                    c.data_type = "s"
                c.alignment = Alignment(wrap_text=True, vertical="top")
        for c in sheet[1]:
            c.font = Font(bold=True)
        sheet.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def register(app, core):
    @app.get("/audit-check")
    def control_page():
        a, b = period(request.args)
        res, errors = None, []
        if request.args.get("run"):
            try:
                res = collect(core, a, b)
                errors = res["errors"]
            except Exception as e:
                errors = ["Не удалось подключиться к iiko: " + ui.scrub(e)[:250]]
        return ui.render(PAGE, "control", "Контроль", a=a, b=b, res=res, errors=errors, levels=LEVELS)

    @app.get("/audit-check.xlsx")
    def control_xlsx():
        a, b = period(request.args)
        try:
            data = workbook(collect(core, a, b))
        except Exception as e:
            return ui.render(PAGE, "control", "Контроль", a=a, b=b, res=None, levels=LEVELS,
                             errors=["Не удалось выгрузить: " + ui.scrub(e)[:250]])
        return Response(data, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="control_{a}_{b}.xlsx"'})


def probe(core, day):
    """Разовая проверка на живых данных: в журнал сервиса идут только счётчики и названия полей."""
    def log(*x):
        print("AUDIT_PROBE", *x, flush=True)
    try:
        with core.Iiko() as iiko:
            columns = iiko.get("/api/v2/reports/olap/columns", reportType="SALES").json()
            log("missing", [f for f in GROUPS + SUMS if f not in columns])
            log("similar", [k for k in columns if any(w in k for w in ("Remov", "Delet", "Auth", "Storn", "Precheque", "Return", "Discount"))])
            try:
                events = journal(iiko, day, day)
                counts = defaultdict(int)
                for e in events:
                    counts[(e["type"], e["name"])] += 1
                log("event_types", json.dumps(sorted([[t, n, c] for (t, n), c in counts.items()], key=lambda x: -x[2]), ensure_ascii=False)[:9000])
                shown = set()
                for e in events:
                    if e["type"] not in shown and check_events([e]):
                        shown.add(e["type"])
                        log("event_keys", e["type"], sorted(k for k in e["attrs"] if k))
            except Exception as e:
                log("journal_error", ui.scrub(e)[:300])
        with core.Iiko() as iiko:
            seen = defaultdict(int)
            limits = {"orderReturned": 13, "orderDeleted": 6, "deletedPrintedItems": 5, "orderPaid": 2, "orderPrechequed": 2,
                      "orderCancelPrecheque": 2, "orderDiscounted": 3, "orderDiscountDeleted": 2, "orderPaidNoCash": 2,
                      "orderPaidCredit": 2, "orderMoved": 2, "dishServedCancelled": 2, "permissionChecked": 3,
                      "fiscalChequePrinted": 2, "startAfterIncorrectShutdown": 1, "deletedNewItems": 1}
            for e in journal(iiko, day, day):
                if seen[e["type"]] < limits.get(e["type"], 0):
                    seen[e["type"]] += 1
                    log("sample", e["type"], e["date"][:19], json.dumps(e["attrs"], ensure_ascii=False)[:700])
            for s, pays in registers(iiko, day, day):
                log("shift", s.get("sessionNumber"), s.get("cashDiff"), json.dumps({k: len(v) for k, v in pays.items() if isinstance(v, list)}))
        res = collect(core, day, day)
        log("kinds", json.dumps(res["kinds"], ensure_ascii=False))
        log("events_selected", len(res["events"]), "errors", res["errors"])
        for f in res["found"][:40]:
            log("finding", f["level"], f["kind"], f["when"][:19], f["amount"], f["title"])
    except Exception as e:
        log("error", ui.scrub(e)[:400])
