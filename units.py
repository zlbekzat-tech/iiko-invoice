"""Единицы измерения: накладная считает в штуках и кегах, а склад iiko в кг и литрах.

Коэффициент: сколько единиц iiko в одной единице накладной (1 кега = 30 л, 1 буханка = 0,345 кг).
Введённое человеком запоминается по паре «поставщик + название в накладной»."""
import json
import re

import db

ALIASES = {"шт": ("шт", "штука", "штук", "штуки", "pcs", "дана",
                  "бут", "бутылка", "бутылок", "бутылки", "бан", "банка", "банок", "банки"), "кг": ("кг", "kg", "килограмм"),
           "г": ("г", "гр", "грамм"), "л": ("л", "литр", "литров", "l", "дм3"), "мл": ("мл", "ml"),
           "кег": ("кег", "кега", "кегов", "кеги"), "уп": ("уп", "упак", "упаковка", "упаковок")}
SIZES = {("г", "кг"): 0.001, ("мл", "л"): 0.001, ("кг", "г"): 1000, ("л", "мл"): 1000}


def unit(s):
    s = str(s or "").strip().lower().rstrip(".")
    return next((k for k, v in ALIASES.items() if s in v), s)


def from_name(name, target):
    """Объём или вес упаковки из названия («кег 30 л», «500 гр»). Без единицы («0,4») не угадываем."""
    if target not in ("кг", "л") or re.search(r"\d\s*[xх*×]\s*\d", str(name).lower()):
        return None
    found = set()
    for num, u in re.findall(r"(\d+(?:[.,]\d+)?)\s*(кг|гр|г|мл|литров|литр|л)(?![а-яa-z])", str(name).lower()):
        u, value = unit(u), float(num.replace(",", "."))
        if u == target:
            found.add(value)
        elif (u, target) in SIZES:
            found.add(round(value * SIZES[(u, target)], 6))
    return found.pop() if len(found) == 1 else None


def get(key):
    r = db.q("SELECT v FROM kv WHERE k=:k", k=key)
    return r[0]["v"] if r else None


def put(key, value):
    db.ex("DELETE FROM kv WHERE k=:k", k=key)
    db.ex("INSERT INTO kv (k, v) VALUES (:k, :v)", k=key, v=value)


def remember(supplier_id, name_key, iiko_unit, invoice_unit, factor):
    put(f"factor|{supplier_id}|{name_key}", json.dumps([unit(invoice_unit), unit(iiko_unit), factor]))


def suggest(supplier_id, name_key, name, invoice_unit, iiko_unit):
    """(коэффициент или None, откуда)."""
    a, b = unit(invoice_unit), unit(iiko_unit)
    if not a or not b or a == b:
        return 1, ""
    saved = get(f"factor|{supplier_id}|{name_key}")
    if saved:
        was_a, was_b, factor = json.loads(saved)
        if (unit(was_a), unit(was_b)) == (a, b):
            return factor, "как в прошлый раз"
    if (a, b) in SIZES:
        return SIZES[(a, b)], "пересчёт единиц"
    factor = from_name(name, b)
    return (factor, "из названия, проверьте") if factor else (None, "")
