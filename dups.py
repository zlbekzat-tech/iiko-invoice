"""Поиск дублей накладной в iiko: тот же номер или та же сумма у того же поставщика.

Временная функция. Выключить: переменная сервера DUP_CHECK=0. Убрать совсем: этот файл и вызовы dups в invoices.py."""
import os
import re
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta

import ui

NUMBER_DAYS = 90  # в каком окне вокруг даты искать тот же номер
SUM_DAYS = 2      # на сколько дней могут расходиться даты при совпадении суммы


def enabled():
    return os.getenv("DUP_CHECK", "1") != "0"


def clean(number):
    """«№ 00125», «125» и « 125 » считаются одним номером."""
    s = re.sub(r"[\s№#]+", "", str(number or "")).lower()
    return s.lstrip("0") or s


def to_date(s):
    s = str(s or "").strip()[:10]
    for fmt in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def compare(content, supplier_id, number, day, total):
    """Строки с описанием похожих накладных из выгрузки iiko."""
    out = []
    for doc in ET.fromstring(content).iter("document"):
        sup = doc.findtext("supplier")
        if (sup and sup != supplier_id) or (doc.findtext("status") or "").upper() == "DELETED":
            continue
        other_day = to_date(doc.findtext("dateIncoming") or doc.findtext("incomingDate"))
        numbers = [doc.findtext("incomingDocumentNumber"), doc.findtext("documentNumber")]
        other_total = 0.0
        for item in doc.iter("item"):
            try:
                other_total += float(item.findtext("sum") or 0)
            except ValueError:
                pass
        same_number = bool(clean(number)) and clean(number) in [clean(n) for n in numbers if n]
        same_sum = bool(total and other_day and abs(other_total - total) <= 1 and abs((other_day - day).days) <= SUM_DAYS)
        if same_number or same_sum:
            what = "номер и сумма" if same_number and total and abs(other_total - total) <= 1 else ("номер" if same_number else "сумма")
            shown = next((n for n in numbers if n), "без номера")
            when = other_day.strftime("%d.%m.%Y") if other_day else "дата неизвестна"
            out.append(f"В iiko уже есть накладная №{shown} от {when} на {ui.money(other_total)}: совпадает {what}.")
    return out


def exists(core, supplier_id, number, day):
    """Есть ли в iiko неудалённая накладная с этим номером. None: проверить не удалось."""
    day = to_date(day)
    if not day:
        return None
    try:
        with core.Iiko() as iiko:
            r = iiko.get("/api/documents/export/incomingInvoice", supplierId=supplier_id,
                         **{"from": (day - timedelta(days=NUMBER_DAYS)).isoformat(),
                            "to": (day + timedelta(days=NUMBER_DAYS)).isoformat()})
        return bool(compare(r.content, supplier_id, number, day, 0))
    except Exception as e:
        print(f"DUP exists error: {type(e).__name__}", flush=True)
        return None


def find(core, supplier_id, number, day, total):
    """Пустой список: похожих нет. Если проверить не вышло, об этом тоже сообщаем строкой."""
    day = to_date(day)
    if not enabled() or not supplier_id or not day:
        return []
    try:
        with core.Iiko() as iiko:
            r = iiko.get("/api/documents/export/incomingInvoice", supplierId=supplier_id,
                         **{"from": (day - timedelta(days=NUMBER_DAYS)).isoformat(),
                            "to": (day + timedelta(days=NUMBER_DAYS)).isoformat()})
        return compare(r.content, supplier_id, number, day, total)
    except Exception as e:
        print(f"DUP check error: {type(e).__name__}", flush=True)
        return ["Не удалось проверить на дубли: iiko не ответила. Посмотрите в iikoOffice, нет ли уже этой накладной."]
