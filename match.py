"""Подбор товара iiko для строки накладной: память прошлых загрузок, история поставщика из iiko, затем ИИ."""
import tenant
import difflib
import json
import os
import re
import time
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import date, timedelta

_hist = {}  # supplier_id -> (время, Counter товаров)


def parse_history(content, supplier_id):
    """Сколько раз каждый товар приходил от поставщика: выгрузка приходных накладных iiko."""
    found = Counter()
    for doc in ET.fromstring(content):
        sup = doc.findtext("supplier")
        if (sup and sup != supplier_id) or (doc.findtext("status") or "").upper() == "DELETED":
            continue
        for item in doc.iter("item"):
            pid = item.findtext("product") or item.findtext("productId")
            if pid:
                found[pid] += 1
    return found


def history(core, supplier_id):
    if not supplier_id:
        return Counter()
    cached = _hist.get((tenant.key(), supplier_id))
    if cached and time.time() - cached[0] < 3600:
        return cached[1]
    try:
        with core.Iiko() as iiko:
            r = iiko.get("/api/documents/export/incomingInvoice", supplierId=supplier_id,
                         **{"from": (date.today() - timedelta(days=365)).isoformat(), "to": date.today().isoformat()})
        found = parse_history(r.content, supplier_id)
    except Exception as e:  # подбор работает и без истории
        print(f"HISTORY error: {type(e).__name__}", flush=True)
        return Counter()
    print(f"HISTORY supplier products={len(found)}", flush=True)
    _hist[(tenant.key(), supplier_id)] = (time.time(), found)
    return found


def digits(s):
    return re.findall(r"\d+", s)


def close(a, names, cutoff):
    """Похожее название с теми же цифрами: «сметана 20%» не равна «сметане 15%»."""
    for hit in difflib.get_close_matches(a, names, n=5, cutoff=cutoff):
        if digits(hit) == digits(a):
            return hit
    return None


def suggest(norm, name, supplier_id, products, mapping, hist):
    """(товар или None, статус ok / guess / none, откуда). mapping: вся память вида {"поставщик|название": id}."""
    by_id = {p["id"]: p for p in products}
    key = norm(name)
    own = {k.split("|", 1)[1]: v for k, v in mapping.items() if k.split("|", 1)[0] == supplier_id and v in by_id}
    if supplier_id and key in own:
        return by_id[own[key]], "ok", "как в прошлый раз"
    hit = close(key, own, 0.88)
    if hit:
        return by_id[own[hit]], "guess", "похоже на прошлую загрузку"
    for k, v in mapping.items():
        if k.split("|", 1)[1] == key and v in by_id:
            return by_id[v], "guess", "так выбирали у другого поставщика"
    by_norm = {norm(p["name"]): p for p in products}
    hit = close(key, by_norm, 0.92)
    if hit:
        return by_norm[hit], "ok", ""
    bought = {norm(by_id[i]["name"]): by_id[i] for i, _ in hist.most_common() if i in by_id}
    hit = close(key, bought, 0.55)
    if hit:
        return bought[hit], "guess", "брали у этого поставщика"
    hit = close(key, by_norm, 0.6)
    if hit:
        return by_norm[hit], "guess", ""
    return None, "none", ""


def candidates(norm, names, products, hist):
    if len(products) <= 800:
        return products
    by_norm = {norm(p["name"]): p for p in products}
    pick = {i for i, _ in hist.most_common(300)}
    for n in names:
        pick.update(by_norm[h]["id"] for h in difflib.get_close_matches(norm(n), by_norm, n=25, cutoff=0.25))
        stems = [w[:4] for w in norm(n).split() if len(w) > 3]
        pick.update([p["id"] for k, p in by_norm.items() if any(s in k for s in stems)][:40])
    return [p for p in products if p["id"] in pick]


def ask_ai(norm, names, products, hist):
    """ИИ подбирает товары для названий, которые не нашлись по буквам. Возвращает {номер названия: товар}."""
    import anthropic
    cands = candidates(norm, names, products, hist)
    catalog = "\n".join(f"{n}. {p['name']}{' *' if p['id'] in hist else ''}" for n, p in enumerate(cands))
    rows = "\n".join(f"{n}: {name}" for n, name in enumerate(names))
    prompt = ("Сопоставь строки накладной поставщика с товарами склада ресторана. Звёздочкой отмечены товары, которые "
              "уже покупали у этого поставщика: при прочих равных выбирай их. Если подходящего товара нет или есть "
              "сомнение в виде, жирности или объёме, ставь null. Верни ТОЛЬКО JSON вида {\"0\": 15, \"1\": null}: "
              f"номер строки и номер товара.\n\nТовары:\n{catalog}\n\nСтроки накладной:\n{rows}")
    resp = anthropic.Anthropic().messages.create(model=os.getenv("CLAUDE_MODEL", "claude-sonnet-5-5"), max_tokens=12000,
                                                  messages=[{"role": "user", "content": prompt}])
    text = "".join(b.text for b in resp.content if b.type == "text")
    data = json.loads(text[text.find("{"):text.rfind("}") + 1])
    return {int(k): cands[v] for k, v in data.items()
            if isinstance(v, int) and 0 <= v < len(cands) and str(k).isdigit() and int(k) < len(names)}
