"""Опасные операции за период: касса, склад, деньги. Только чтение из iiko.
Находка — повод проверить, а не доказательство нарушения."""
import tenant
import io
import json
import re
import threading
import time
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import date, datetime, timedelta

import requests
from flask import Response, redirect, request

import shifts
import stock_risks
import ui

MAX_DAYS = 31
LEVELS = {3: ("Высокий", "bad"), 2: ("Средний", "warn"), 1: ("Низкий", "")}
GROUPS = ["OpenDate.Typed", "OrderNum", "CloseTime", "DishName", "Storned", "DeletedWithWriteoff", "OrderDeleted",
          "RemovalType", "DeletionComment", "Cashier", "OrderWaiter.Name", "AuthUser", "PayTypes",
          "FiscalChequeNumber", "OrderDiscount.Type", "OrderComment"]
SUMS = ["DishSumInt", "DishDiscountSumInt", "DiscountSum", "DishReturnSum", "DishAmountInt"]
CANCEL = re.compile(r"Отмена чека заказа №\s*(\d+) от ([\d.]+) ([\d:]+), кассир: (.*?), авторизовал: (.*)")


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
def sales(iiko, a, b, wanted=GROUPS, totals=SUMS):
    columns = iiko.get("/api/v2/reports/olap/columns", reportType="SALES").json()
    groups, sums = [g for g in wanted if g in columns], [s for s in totals if s in columns]
    body = {"reportType": "SALES", "buildSummary": "false", "groupByColFields": [], "groupByRowFields": groups,
            "aggregateFields": sums,
            "filters": {"OpenDate.Typed": {"filterType": "DateRange", "periodType": "CUSTOM", "from": a, "to": b,
                                           "includeLow": "true", "includeHigh": "true"}}}
    r = requests.post(f"{iiko.url}/api/v2/reports/olap", params={"key": iiko.key}, json=body, verify=iiko.verify, timeout=120)
    if not r.ok:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
    return r.json().get("data") or []


def registers(iiko, a, b, progress=lambda text: None):
    """Кассовые смены периода и их операции."""
    raw = iiko.get("/api/v2/cashshifts/list", openDateFrom=a, openDateTo=b, status="ANY").json()
    wanted = [s for s in shifts.rows_of(raw) if a <= str(s.get("openDate") or "")[:10] <= b]
    out = []
    for i, s in enumerate(wanted, 1):
        progress(f"Кассовые смены: {i} из {len(wanted)}")
        out.append((s, iiko.get(f"/api/v2/cashshifts/payments/list/{s['id']}", hideAccepted="false").json()))
    return out


# Только то, что нужно правилам: весь журнал за месяц не помещается в память сервера.
KEEP_TYPES = {"orderReturned", "deletedPrintedItems", "orderDeleted", "orderCancelPrecheque", "orderDiscounted",
              "orderDiscountDeleted", "orderPaidNoCash", "orderPaidCredit", "orderPaid", "orderPrechequed",
              "startAfterIncorrectShutdown"}
KEEP_ATTRS = {"orderId", "orderNum", "openTime", "sum", "orderSumAfterDiscount", "prechequeSum", "user", "cashier", "auth",
              "comment", "reason", "dishes", "withWriteoff", "percent", "cardNumber", "ownerName", "counterAgent"}


def journal(iiko, a, b, progress=lambda text: None):
    """Журнал событий iiko с 05:00 первого дня до 05:00 после последнего, по одному дню."""
    day, end = date.fromisoformat(a), date.fromisoformat(b) + timedelta(days=1)
    out = []
    while day < end:
        following = day + timedelta(days=1)
        progress(f"Журнал iiko: день {(following - date.fromisoformat(a)).days} из {(end - date.fromisoformat(a)).days}")
        content = iiko.get("/api/events", from_time=f"{day}T05:00:00.000", to_time=f"{following}T05:00:00.000").content
        for _, e in ET.iterparse(io.BytesIO(content)):
            if e.tag != "event":
                continue
            kind = e.findtext("type") or ""
            if kind in KEEP_TYPES:
                attrs = {x.findtext("name"): x.findtext("value") for x in e.findall("attribute")}
                out.append({"type": kind, "date": (e.findtext("date") or "")[:19],
                            "attrs": {k: v for k, v in attrs.items() if k in KEEP_ATTRS}})
            e.clear()
        day = following
    return sorted(out, key=lambda e: e["date"])


def staff(iiko):
    root = ET.fromstring(iiko.get("/api/employees").content)
    return {e.findtext("id"): e.findtext("name") for e in root.iter("employee") if e.findtext("id")}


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
        # Без типа удаления — позицию убрали до печати на кухню, это обычная правка заказа.
        for x in [x for x in deleted if x.get("RemovalType") or x.get("DeletionComment")]:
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
    out, cancels, unaccepted = [], {}, []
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
        # Смену не приняли в офисе: iiko считает недостачей всю сумму, снятую при закрытии.
        closing = sum(abs(num(p.get("actualSum"))) for p in pays.get("payOutsRecords") or []
                      if "закрытие кассовой смены" in str((p.get("info") or {}).get("comment") or "").lower())
        if closing and not num(s.get("payOut")) and diff < 0:
            unaccepted.append((n, closing))
            diff = min(diff + closing, 0)
        if abs(diff) >= 1:
            out.append(finding(
                3 if diff <= -1000 else 2, "Расхождение кассы", day, s.get("closeDate") or s.get("openDate"), None, abs(diff),
                f"Смена {n}: {'недостача' if diff < 0 else 'излишек'} {money(abs(diff))}",
                "Недостача: деньги взяты из кассы. Излишек: продажи могли идти мимо чека.",
                "Ошибка со сдачей, не занесённое изъятие или внесение.",
                "Пересчитать кассу по смене, проверить ордера."))
    if unaccepted:
        total = sum(c for _, c in unaccepted)
        out.append(finding(2, "Смены не приняты", "", "", "офис", 0,
                           f"Не приняты в iiko {len(unaccepted)} кассовых смен, при закрытии из касс снято {money(total)}.",
                           "Никто не подтвердил в iiko, что эти наличные дошли до вас полностью.",
                           "Деньги сдают и считают, но смены в офисе не закрывают.",
                           "Сверить инкассацию по дням с тем, что реально получено, и принимать смены в iikoOffice."))
    return out, cancels


# ---------- разбор журнала ----------
PAID = ("orderPaid", "orderPaidNoCash", "orderPaidCredit")
EVENT_NAMES = {"orderReturned": "Сторно чека", "deletedPrintedItems": "Удаление после кухни", "orderDeleted": "Удаление заказа",
               "orderCancelPrecheque": "Отмена пречека", "orderDiscounted": "Скидка/надбавка", "orderDiscountDeleted": "Снятие скидки/надбавки",
               "orderPaidNoCash": "Оплата без выручки", "orderPaidCredit": "Оплата в долг",
               "startAfterIncorrectShutdown": "Касса выключилась некорректно"}
NEW_NUMBER = re.compile(r"^\s*(\d+)\s*-\s*новый номер", re.I)


def whole(v):
    return str(int(num(v)))


def order_day(e):
    t = stamp(e["attrs"].get("openTime")) or stamp(e["date"])
    return (t - timedelta(hours=5)).date().isoformat() if t else e["date"][:10]


def order_sum(a):
    return num(a.get("orderSumAfterDiscount") or a.get("sum"))


def check_events(events, names, paytypes):
    """Находки по журналу iiko. paytypes: {(день, номер заказа): типы оплат}."""
    def name(uid):
        return names.get(uid) or (f"сотрудник {uid[:8]}" if uid else "не указан")

    by_order, by_number = defaultdict(list), defaultdict(list)
    for e in events:
        a = e["attrs"]
        if a.get("orderId"):
            by_order[a["orderId"]].append(e)
        if a.get("orderNum"):
            by_number[(order_day(e), whole(a["orderNum"]))].append(e)

    def of(oid, *types):
        return [e for e in by_order.get(oid, []) if e["type"] in types]

    # Заказы, созданные взамен сторнированных: их судьба разбирается вместе с исходным чеком.
    replaced = {}
    for e in events:
        m = NEW_NUMBER.match(e["attrs"].get("comment") or "")
        if e["type"] == "orderReturned" and m:
            replaced[(order_day(e), whole(e["attrs"].get("orderNum")))] = (order_day(e), m.group(1))
    children = set(replaced.values())

    def outcome(key, seen=()):
        """Сколько денег в итоге осталось в выручке по заказу-замене."""
        if key in replaced and key not in seen:
            return outcome(replaced[key], (*seen, key))
        rows = by_number.get(key, [])
        if any(e["type"] == "orderReturned" for e in rows):
            return key, 0, rows
        return key, sum(order_sum(e["attrs"]) for e in rows if e["type"] in ("orderPaid", "orderPaidCredit")), rows

    def printed_before(oid, when):
        return [e for e in of(oid, "orderPrechequed") if e["date"] <= when]

    out, cards, after_check, shutdowns = [], defaultdict(list), set(), defaultdict(list)
    for e in events:
        kind, a, when, oid = e["type"], e["attrs"], e["date"], e["attrs"].get("orderId")
        if kind not in EVENT_NAMES:
            continue
        day, order = order_day(e), whole(a.get("orderNum"))
        user, auth = a.get("user") or a.get("cashier"), a.get("auth")
        who, comment = name(user), (a.get("comment") or "").strip()
        by = f" Разрешил: {name(auth)}." if auth and auth != user else (" Разрешил сам себе." if auth else "")
        dishes = a.get("dishes") or "состав не указан"

        def add(level, label, amount, title, risk, normal, check, extra=None):
            f = finding(level, label, day, when, who, amount, title + by, risk, normal, check)
            f.update(extra or {})
            out.append(f)

        if kind == "orderReturned":
            amount = order_sum(a)
            pay = paytypes.get((day, order)) or "тип оплаты не определён"
            cash = "налич" in pay.lower()
            paid = of(oid, *PAID)
            delay = int((stamp(when) - stamp(paid[-1]["date"])).total_seconds() // 60) if paid else None
            late = f" через {delay} мин после оплаты" if delay is not None and delay >= 30 else ""
            note = f" Комментарий: «{comment}»." if comment else " Комментария нет."
            risk = ("Гость заплатил наличными и ушёл, чек сторнировали, деньги забрали из кассы." if cash else
                    "Возврат на карту гостю могли не сделать, а такую же сумму наличных забрать из кассы.")
            check = ("Гость должен был получить наличные обратно: есть ли подпись, объяснительная, видео." if cash else
                     "Найти в отчёте терминала или банка возврат на эту сумму. Нет возврата, значит деньги у банка остались.")
            normal = "Чек пробили по ошибке, сменили формат или тип оплаты, вернули деньги гостю."
            key = replaced.get((day, order))
            if key:
                final, left, rows = outcome(key)
                reasons = sorted({(x["attrs"].get("comment") or "").strip() for x in rows if x["type"] == "deletedPrintedItems"} - {""})
                lost = max(amount - left, 0)
                why = f" Причина удаления в новом заказе: {', '.join(reasons)}." if reasons else ""
                if lost < 1:
                    add(1, "Чек перебит", 0, f"Заказ {order} ({money(amount)}, {pay}) сторнирован{late} и перебит в заказ {final[1]} на {money(left)}.{note}{why}",
                        "Деньги в выручке остались. Проверить только, не поменяли ли тип оплаты (карта на наличные или наоборот).", normal,
                        "Сравнить тип оплаты старого и нового чека.", {"returned": amount, "pay": pay})
                else:
                    state = f"в новом заказе {final[1]} оплачено только {money(left)}" if left else f"новый заказ {final[1]} не оплачен"
                    add(3 if cash or lost >= 5000 else 2, "Сторно без повторной оплаты", lost,
                        f"Заказ {order} ({money(amount)}, {pay}) сторнирован{late}, {state}.{note}{why}", risk, normal, check,
                        {"returned": amount, "pay": pay})
            else:
                add(3 if cash or late else 2, "Сторно чека", amount, f"Заказ {order}: сторно {money(amount)} ({pay}){late}. {dishes}.{note}",
                    risk, normal, check, {"returned": amount, "pay": pay})
        elif (day, order) in children and kind in ("deletedPrintedItems", "orderDeleted"):
            continue
        elif kind == "deletedPrintedItems":
            amount = num(a.get("sum"))
            checks = printed_before(oid, when)
            written = num(a.get("withWriteoff")) > 0 or (a.get("reason") or "").lower().startswith("со списанием")
            reason = " / ".join(x for x in (a.get("reason"), comment) if x) or "причина не указана"
            title = f"Заказ {order}: удалено «{dishes}» на {money(amount)} ({reason})"
            if checks:
                after_check.add(oid)
                add(3, "Удаление после пречека", amount, title + ", когда гостю уже распечатали пречек.",
                    "Гость заплатил по пречеку полную сумму, потом позиции удалили, разницу забрали.",
                    "Гость вернул блюдо или услугу уже после счёта.", "Сравнить пречек с итоговым чеком, спросить гостя или официанта, посмотреть камеру.")
            else:
                add(2 if amount >= 5000 or not comment else 1, "Удаление после кухни", amount, title + ".",
                    "Блюдо или услугу могли отдать гостю, взять деньги и убрать из чека.",
                    "Отказ гостя, замена, ошибка официанта.", "Спросить кухню или администратора, готовили ли и отдавали ли это.")
        elif kind == "orderDeleted":
            amount = order_sum(a)
            if amount:
                add(3, "Удаление заказа", amount, f"Заказ {order} удалён с суммой {money(amount)}: {dishes}.",
                    "Гостя обслужили без чека, деньги взяли себе.", "Гость ушёл, заказ открыт ошибочно.", "Камера и бронь на это время.")
        elif kind == "orderCancelPrecheque":
            amount = num(a.get("prechequeSum") or a.get("sum"))
            paid = of(oid, *PAID)
            left = sum(order_sum(x["attrs"]) for x in paid)
            if not paid:
                add(3, "Отмена пречека", amount, f"Заказ {order}: пречек на {money(amount)} отменён, оплаты в периоде нет.",
                    "Гостю показали счёт, взяли деньги и не провели оплату.", "Заказ ещё открыт или оплачен позже.", "Найти заказ на кассе и проверить, закрыт ли он.")
            elif oid in after_check or any(printed_before(oid, x["date"]) for x in of(oid, "deletedPrintedItems")):
                continue  # уменьшение суммы уже показано как удаление после пречека
            elif amount - left >= 1:
                add(3, "Отмена пречека", amount - left, f"Заказ {order}: пречек был на {money(amount)}, после отмены оплачено {money(left)}.",
                    "Гость заплатил по первому счёту, в чек провели меньше.", "Гость отказался от части заказа, применили положенную скидку, разделили счёт.",
                    "Сравнить первый пречек и чек.")
            else:
                add(1, "Отмена пречека", 0, f"Заказ {order}: пречек на {money(amount)} отменён, оплачено {money(left)}.",
                    "Сумма не уменьшилась.", "Гость что-то дозаказал.", "Действий не требуется.")
        elif kind in ("orderDiscounted", "orderDiscountDeleted"):
            percent, base = num(a.get("percent")), num(a.get("sum"))
            amount = abs(base * percent / 100)
            late = bool(printed_before(oid, when))
            card = a.get("cardNumber")
            owner = f", карта {card} ({a.get('ownerName') or 'владелец не указан'})" if card else ""
            if kind == "orderDiscounted" and percent < 0:
                if card:
                    cards[card].append((order, amount, a.get("ownerName")))
                add(3 if late else (2 if amount >= 3000 else 1), "Скидка", amount,
                    f"Заказ {order}: скидка {abs(percent):.0f}% = {money(amount)}{owner}" + (", уже после пречека." if late else "."),
                    "Гость мог заплатить полную цену, а разницу после скидки забрали.", "Карта гостя, акция, скидка сотруднику.",
                    "Проверить, был ли владелец карты среди гостей.")
            elif kind == "orderDiscountDeleted" and percent > 0 and late:
                add(2, "Снята надбавка после пречека", amount, f"Заказ {order}: после пречека сняли надбавку {percent:.0f}% = {money(amount)}.",
                    "Гость заплатил с надбавкой, в чек провели без неё.", "Гость не согласился платить за обслуживание.", "Сравнить пречек и чек.")
        elif kind == "orderPaidNoCash":
            amount = num(a.get("sum"))
            add(3 if amount >= 10000 else 2, "Отдано без выручки", amount,
                f"Заказ {order}: закрыт без оплаты на {money(amount)}: {dishes}." + (f" Комментарий: «{comment}»." if comment else " Комментария нет."),
                "Гость мог заплатить наличными, а заказ закрыли как бесплатный.", "Представительские, угощение с разрешения руководителя.",
                "Подтверждает ли руководитель это угощение.")
        elif kind == "orderPaidCredit":
            amount = order_sum(a)
            add(2 if amount >= 10000 else 1, "Запись в долг", amount, f"Заказ {order}: {money(amount)} записано в долг на «{name(a.get('counterAgent'))}».",
                "Гость заплатил наличными, а заказ повесили долгом на чужое имя.", "Питание сотрудника или долг по договорённости.",
                "Подтверждает ли этот человек свой долг и гасится ли он.")
        elif kind == "startAfterIncorrectShutdown":
            shutdowns[when[:10]].append(when[11:16])

    # Пречек есть, а заказ так и не оплачен и пречек не отменяли.
    for oid, rows in by_order.items():
        checks = [e for e in rows if e["type"] == "orderPrechequed"]
        if not checks or of(oid, *PAID, "orderCancelPrecheque", "orderReturned"):
            continue
        e = checks[-1]
        a, key = e["attrs"], (order_day(e), whole(e["attrs"].get("orderNum")))
        amount = num(a.get("prechequeSum") or a.get("sum"))
        if amount and key not in children:
            out.append(finding(2, "Счёт без оплаты", key[0], e["date"], name(a.get("user")), amount,
                               f"Заказ {key[1]}: пречек на {money(amount)} распечатан, оплаты в периоде нет.",
                               "Гость заплатил по пречеку, деньги не провели.", "Заказ ещё открыт, оплачен позже или объединён с другим.",
                               "Проверить открытые заказы на кассе."))

    for day, times in shutdowns.items():
        out.append(finding(1, "Выключение кассы", day, day, "касса", 0,
                           f"Некорректное выключение терминалов: {len(times)} раз ({', '.join(times[:8])}).",
                           "Выключением можно прервать операцию на кассе.", "Не было света, завис компьютер.", "Сверить с отключениями электричества."))

    for card, uses in cards.items():
        if len(uses) >= 3:
            out.append(finding(2, "Одна скидочная карта много раз", "", "", f"карта {card}", sum(u[1] for u in uses),
                               f"Карта {card} ({uses[0][2] or 'владелец не указан'}) применена в заказах {', '.join(u[0] for u in uses)}.",
                               "Кассир мог подставлять свою или чужую карту и забирать разницу.", "Постоянный гость или большая компания.",
                               "Спросить владельца карты и посмотреть камеру."))

    log = [{"when": e["date"], "name": EVENT_NAMES[e["type"]], "who": name(e["attrs"].get("user") or e["attrs"].get("cashier")),
            "amount": num(e["attrs"].get("sum")),
            "details": "; ".join(f"{t}: {e['attrs'][k]}" for k, t in (("orderNum", "заказ"), ("dishes", "состав"), ("reason", "причина"), ("comment", "комментарий"))
                                 if e["attrs"].get(k)).replace(".000000000", "")}
           for e in events if e["type"] in EVENT_NAMES and (num(e["attrs"].get("sum")) or e["type"] == "startAfterIncorrectShutdown")]
    return out, log


AREAS = ("Касса", "Склад", "Деньги")
MONEY_KINDS = ("Изъятие из кассы", "Расхождение кассы", "Смены не приняты")
BUSY = threading.Lock()  # две проверки за месяц одновременно не помещаются в память


def collect(core, a, b, progress=lambda text: None):
    with BUSY:
        return _collect(core, a, b, progress)


def _collect(core, a, b, progress):
    errors, found, cancels, rows, events, names = [], [], {}, [], None, {}
    progress("Подключение к iiko")
    with core.Iiko() as iiko:
        try:
            progress("Список кассовых смен")
            found, cancels = check_registers(registers(iiko, a, b, progress))
        except Exception as e:
            errors.append("Кассовые смены не загрузились: " + ui.scrub(e)[:200])
        try:
            events = journal(iiko, a, b, progress)
        except Exception as e:
            errors.append("Журнал событий не загрузился, удаления и отмены разобраны только по продажам: " + ui.scrub(e)[:200])
        since = min((order_day(e) for e in events), default="9999") if events is not None else a
        try:
            progress("Продажи и типы оплат")
            # С журналом из продаж нужны только типы оплат, без него — все подробности.
            full = events is None or since > a
            rows = sales(iiko, a, b) if full else sales(iiko, a, b, ["OpenDate.Typed", "OrderNum", "PayTypes"], ["DishDiscountSumInt"])
        except Exception as e:
            errors.append("Продажи (OLAP) не загрузились: " + ui.scrub(e)[:200])
        try:
            progress("Имена сотрудников")
            names = staff(iiko)
        except Exception as e:
            errors.append("Имена сотрудников не загрузились: " + ui.scrub(e)[:200])
        stock, problems = stock_risks.collect(
            iiko, a, b, progress, lambda *x: print("RISK", a, b, *x, flush=True))
        errors += problems
    log = []
    if events is not None and since > a:
        errors.append(("Журнал iiko за этот период пуст" if since > b else f"Журнал iiko начинается только с {since}") +
                      " (iiko хранит его ограниченное время). Дни без журнала разобраны по продажам: менее точно, без пречеков и разрешивших.")
    if events is not None:
        old_cancels = {k: v for k, v in cancels.items() if k[0] < since}
        found += check_sales([r for r in rows if str(r.get("OpenDate.Typed") or "")[:10] < since], old_cancels)
        for (day, order), info in old_cancels.items():
            found.append(cancel_finding(day, order, None, info["cashier"], "безнал", info["amount"], info))
        paytypes = defaultdict(set)
        for r in rows:
            if r.get("PayTypes"):
                paytypes[(str(r.get("OpenDate.Typed") or "")[:10], str(r.get("OrderNum")))].add(str(r["PayTypes"]))
        more, log = check_events(events, names, {k: ", ".join(sorted(v)) for k, v in paytypes.items()})
        found += more
    else:
        found += check_sales(rows, cancels)
        for (day, order), info in cancels.items():  # отмены, которых нет в продажах периода
            found.append(cancel_finding(day, order, None, info["cashier"], "безнал", info["amount"], info))
    found += stock
    for f in found:
        f.setdefault("area", "Деньги" if f["kind"] in MONEY_KINDS else "Касса")
    found.sort(key=lambda f: (-f["level"], -f["amount"], f["when"]))
    people, kinds, returns = defaultdict(lambda: [0, 0.0, 0]), defaultdict(lambda: [0, 0.0]), defaultdict(float)
    for f in found:
        if f["who"] not in ("не указан", "офис", "касса"):
            p = people[f["who"]]
            p[0] += 1
            p[1] += f["amount"]
            p[2] += f["level"] == 3
        kinds[f["kind"]][0] += 1
        kinds[f["kind"]][1] += f["amount"]
        if f.get("returned"):
            returns[f["pay"]] += f["returned"]
    areas = [(name, sum(1 for f in found if f["area"] == name)) for name in AREAS]
    return {"found": found, "areas": areas, "events": log, "errors": errors, "returns": sorted(returns.items(), key=lambda x: -x[1]),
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


JOBS = {}  # (с, по) -> состояние проверки; живёт в памяти единственного процесса
FRESH = 600  # секунд результат считается свежим


def job(core, a, b, restart=False):
    """Проверка месяца дольше, чем ждёт браузер, поэтому идёт в фоне."""
    j = JOBS.get((tenant.key(), a, b))
    stale = j and j["state"] != "run" and (restart or time.time() - j["ts"] > FRESH)
    if j and not stale:
        return j
    for key in [k for k, v in JOBS.items() if v["state"] != "run"][:-2]:
        JOBS.pop(key, None)
    j = JOBS[(tenant.key(), a, b)] = {"state": "run", "stage": "Жду очереди", "res": None, "error": "", "ts": time.time()}

    def work():
        started = time.time()

        def log(*x):  # по этим строкам видно, на каком шаге проверка застряла
            print("CONTROL", a, b, f"{time.time() - started:.0f}s", *x, flush=True)

        def progress(text):
            j["stage"] = text
            log(text)

        try:
            j["res"] = collect(core, a, b, progress)
            j["state"] = "ready"
            log("готово", len(j["res"]["found"]), j["res"]["errors"])
        except Exception as e:
            j["error"], j["state"] = ui.scrub(e)[:250], "failed"
            log("ошибка", j["error"])
        j["ts"] = time.time()

    tenant.spawn(work)
    return j


PAGE = """<div class="ph"><h1>Опасные операции</h1><p>Касса, склад и деньги за выбранный период. Это повод проверить, а не доказательство нарушения.</p></div>
<form class="card" method="get" action="/audit-check">
<div class="two"><label>С<input type="date" name="from" value="{{ a }}" required></label><label>По<input type="date" name="to" value="{{ b }}" required></label></div>
<input type="hidden" name="run" value="1"><input type="hidden" name="again" value="1"><button class="full btn" style="margin-top:14px" type="submit">Проверить (не больше 31 дня)</button></form>
{% for e in errors %}<div class="note warn">{{ e }}</div>{% endfor %}
{% if wait %}<div class="card"><h2>Проверяю операции…</h2><p>{{ wait.stage }}. Месяц может занять несколько минут, страница обновится сама.</p></div>
<script>setTimeout(function(){location.replace("/audit-check?run=1&from={{ a }}&to={{ b }}")},4000)</script>{% endif %}
{% if res %}
<a class="btn sec full" href="/audit-check.xlsx?from={{ a }}&to={{ b }}">Скачать в Excel</a>
<div class="grid" style="margin-top:14px">{% for k,v in res.kinds %}<div class="card metric"><small>{{ k }}: {{ v[0] }}</small><b>{{ v[1]|money0 }} ₸</b></div>{% endfor %}</div>
{% if res.returns %}<div class="card"><h2>Сверить с терминалами и кассой</h2><p class="muted">По iiko эти деньги возвращали гостям (включая перебитые чеки). Столько же возвратов должно быть в отчётах банка и терминалов, а по наличным должны быть объяснения.</p>
{% for p,v in res.returns %}<div class="check"><div style="flex:1">{{ p }}</div><b>{{ v|money0 }} ₸</b></div>{% endfor %}</div>{% endif %}
{% if res.people %}<div class="card"><h2>По сотрудникам</h2>{% for n,v in res.people %}<div class="check"><i>👤</i><div style="flex:1"><b>{{ n }}</b><br><small class="muted">операций: {{ v[0] }}, высокий риск: {{ v[2] }}</small></div><b>{{ v[1]|money0 }} ₸</b></div>{% endfor %}
<small class="muted">Больше операций часто значит больше смен. Суммы разных видов складываются только для сравнения.</small></div>{% endif %}
<div class="chips"><a class="chip {{ 'on' if not area }}" href="/audit-check?run=1&from={{ a }}&to={{ b }}">Все: {{ res.found|length }}</a>{% for name, n in res.areas %}<a class="chip {{ 'on' if area == name }}" href="/audit-check?run=1&from={{ a }}&to={{ b }}&area={{ name }}">{{ name }}: {{ n }}</a>{% endfor %}</div>
{% if shown|length > 300 %}<div class="note warn">Найдено {{ shown|length }}. Здесь 300 самых важных, все остальные в Excel.</div>{% endif %}
{% for f in shown[:300] %}<div class="card"><span class="pill {{ levels[f.level][1] }}">{{ levels[f.level][0] }} риск</span> <span class="pill">{{ f.kind }}</span>
<h2 style="margin-top:10px">{{ f.title }}</h2><p class="muted" style="margin:0 0 8px">{{ f.when|when }} · {{ f.who }}{% if f.amount %} · под вопросом {{ f.amount|money0 }} ₸{% endif %}</p>
<p style="margin:0 0 6px"><b>Что могло быть:</b> {{ f.risk }}</p><p style="margin:0 0 6px"><b>Обычное объяснение:</b> {{ f.normal }}</p><p style="margin:0"><b>Как проверить:</b> {{ f.check }}</p></div>
{% else %}<div class="card empty"><b>По правилам ничего не найдено</b>Это не гарантирует, что нарушений не было.</div>{% endfor %}
{% if res.events %}<details class="card"><summary><b>Все отмены, удаления и скидки по времени: {{ res.events|length }}</b></summary>{% for e in res.events[:500] %}
<p style="margin:10px 0 0"><b>{{ e.when|when }} · {{ e.name }}</b> {{ e.who }}<br><small class="muted">{{ e.details }}</small></p>{% endfor %}
{% if res.events|length > 500 %}<p class="muted">Показаны первые 500, остальные в Excel.</p>{% endif %}</details>{% endif %}
<div class="card"><small class="muted">Что сюда не входит: продажи, которые вообще не пробили, подмена наличных на терминале, правки документов задним числом и работа под чужим паролем. Их видно только при сверке с терминалами, пересчётом кассы и склада, камерами.</small></div>
{% endif %}"""


def workbook(res):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font
    wb = Workbook()
    ws = wb.active
    ws.title = "Находки"
    ws.append(["Риск", "Вид", "Время", "Сотрудник", "Сумма", "Что произошло", "Что могло быть", "Обычное объяснение", "Как проверить", "Раздел"])
    for f in res["found"]:
        ws.append([LEVELS[f["level"]][0], f["kind"], f["when"][:19], f["who"], f["amount"], f["title"], f["risk"], f["normal"], f["check"], f["area"]])
    ev = wb.create_sheet("Журнал iiko")
    ev.append(["Время", "Событие", "Сотрудник", "Сумма", "Детали"])
    for e in res["events"]:
        ev.append([e["when"], e["name"], e["who"], e["amount"] or None, e["details"]])
    if res["errors"]:
        er = wb.create_sheet("Не загрузилось")
        for e in res["errors"]:
            er.append([e])
    for sheet, widths in ((ws, (10, 24, 20, 28, 12, 55, 55, 40, 45, 10)), (ev, (20, 32, 28, 12, 100))):
        for i, w in enumerate(widths):
            sheet.column_dimensions["ABCDEFGHIJ"[i]].width = w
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
        res, wait, errors = None, None, []
        if request.args.get("run"):
            j = job(core, a, b, restart=bool(request.args.get("again")))
            if j["state"] == "ready":
                res, errors = j["res"], j["res"]["errors"]
            elif j["state"] == "failed":
                errors = ["Не удалось подключиться к iiko: " + j["error"]]
            else:
                wait = j
        area = request.args.get("area") if request.args.get("area") in AREAS else ""
        shown = [f for f in res["found"] if not area or f["area"] == area] if res else []
        return ui.render(PAGE, "control", "Опасные операции", area=area, shown=shown, a=a, b=b, res=res, wait=wait, errors=errors, levels=LEVELS)

    @app.get("/audit-check.xlsx")
    def control_xlsx():
        a, b = period(request.args)
        j = job(core, a, b)
        if j["state"] != "ready":  # результат устарел или сервер перезапускался — сначала проверка на странице
            return redirect(f"/audit-check?run=1&from={a}&to={b}")
        return Response(workbook(j["res"]), mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="operations_{a}_{b}.xlsx"'})
