"""Опасные операции на складе и в деньгах: списания, инвентаризация, накладные, техкарты,
отрицательные остатки, ручные проводки. Только чтение из iiko."""
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import date, datetime, timedelta
from statistics import median

import requests

import shifts
import ui


def num(v):
    try:
        return float(str(v).replace(",", "."))
    except (TypeError, ValueError):
        return 0.0


def money(v):
    return ui.money0(v) + " ₸"


def qty(v):
    return f"{v:.3f}".rstrip("0").rstrip(".")


def finding(level, kind, area, when, amount, title, risk, normal, check, who="не указан"):
    return {"level": level, "kind": kind, "area": area, "day": str(when or "")[:10], "when": str(when or "")[:19], "who": who,
            "amount": round(amount or 0, 2), "title": title, "risk": risk, "normal": normal, "check": check}


def rows_of(data):
    if isinstance(data, dict):
        for key in ("response", "data", "assemblyCharts", "items"):
            if isinstance(data.get(key), list):
                return data[key]
    return data if isinstance(data, list) else []


def shape(label, rows, log):
    """В журнал только названия полей и количество: по ним видно, что iiko отдаёт именно то, что ожидается."""
    first = rows[0] if rows and isinstance(rows[0], dict) else {}
    items = first.get("items") or []
    log(label, "записей", len(rows), "поля", sorted(first), "строки", sorted(items[0]) if items and isinstance(items[0], dict) else [])


# ---------- акты списания ----------
def writeoffs(iiko, ctx):
    docs = rows_of(iiko.get("/api/v2/documents/writeoff", dateFrom=ctx["a"], dateTo=ctx["b"]).json())
    shape("списания", docs, ctx["log"])
    out, repeats = [], defaultdict(lambda: [0, 0.0])
    for d in docs:
        when = str(d.get("dateIncoming") or "")
        if d.get("status") == "DELETED" or not ctx["a"] <= when[:10] <= ctx["b"]:
            continue
        items = d.get("items") or []
        total = sum(abs(num(i.get("cost"))) for i in items)
        parts = []
        for i in sorted(items, key=lambda i: -abs(num(i.get("cost")))):
            name = ctx["product"](i.get("productId"))
            repeats[name][0] += 1
            repeats[name][1] += abs(num(i.get("cost")))
            parts.append(f"{name} × {qty(num(i.get('amount')))}" + (f" ({money(abs(num(i.get('cost'))))})" if num(i.get("cost")) else ""))
        comment = (d.get("comment") or "").strip()
        level = 3 if total >= 30000 or (not comment and total >= 10000) else 2 if total >= 5000 or not comment else 1
        title = (f"Списание №{d.get('documentNumber') or '—'} со склада «{ctx['store'](d.get('storeId'))}»"
                 f" на счёт «{ctx['account'](d.get('accountId'))}»: {', '.join(parts[:5])}"
                 + (f" и ещё {len(parts) - 5}" if len(parts) > 5 else "") + ". "
                 + (f"Комментарий: «{comment}»." if comment else "Комментария нет.")
                 + (" Акт не проведён." if d.get("status") == "NEW" else ""))
        out.append(finding(level, "Акт списания", "Склад", when, total, title,
                           "Продукты могли унести или продать мимо кассы, а затем списать, чтобы не было недостачи.",
                           "Порча, бой, проработка блюда, питание персонала.",
                           "Попросить фото или причину, спросить, кто видел испорченное; сравнить с обычным объёмом списаний."))
    for name, (count, total) in sorted(repeats.items(), key=lambda x: -x[1][1]):
        if count >= 3:
            out.append(finding(2, "Списывают одно и то же", "Склад", ctx["b"], total,
                               f"«{name}» списывали {count} раз за период" + (f" на {money(total)}." if total else "."),
                               "Регулярное списание может прикрывать постоянный вынос этого продукта.",
                               "Продукт с коротким сроком, бывает отход по технологии.",
                               "Проверить нормы отхода и кто составляет эти акты."))
    return out


# ---------- инвентаризация и ручные проводки ----------
def olap(iiko, ctx, groups):
    columns = iiko.get("/api/v2/reports/olap/columns", reportType="TRANSACTIONS").json()
    body = {"reportType": "TRANSACTIONS", "buildSummary": False,
            "groupByRowFields": [g for g in groups if g in columns], "aggregateFields": ["Sum.Incoming", "Sum.Outgoing"],
            "filters": {"DateTime.DateTyped": {"filterType": "DateRange", "periodType": "CUSTOM", "from": ctx["a"],
                        "to": (date.fromisoformat(ctx["b"]) + timedelta(days=1)).isoformat(),
                        "includeLow": True, "includeHigh": False}}}
    r = requests.post(f"{iiko.url}/api/v2/reports/olap", params={"key": iiko.key}, json=body, verify=iiko.verify, timeout=150)
    if not r.ok:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
    return r.json().get("data") or []


def inventory(iiko, ctx):
    rows = olap(iiko, ctx, ["DateTime.DateTyped", "Account.Name", "Product.Name"])
    short = defaultdict(lambda: [0.0, set()])
    for r in rows:
        account = str(r.get("Account.Name") or "").lower()
        value = num(r.get("Sum.Incoming")) - num(r.get("Sum.Outgoing"))
        if "недостача инвентаризации" in account and value > 0:
            entry = short[r.get("Product.Name") or "без названия"]
            entry[0] += value
            entry[1].add(str(r.get("DateTime.DateTyped") or "")[:10])
    ctx["log"]("инвентаризация: строк", len(rows), "позиций с недостачей", len(short))
    out, small = [], [0, 0.0]
    for name, (total, days) in sorted(short.items(), key=lambda x: -x[1][0]):
        repeated = len(days) >= 2
        if total < 1000 and not repeated:
            small = [small[0] + 1, small[1] + total]
            continue
        level = 3 if total >= 20000 or (repeated and total >= 5000) else 2 if total >= 5000 or repeated else 1
        out.append(finding(level, "Недостача на складе", "Склад", max(days), total,
                           f"«{name}»: недостача по инвентаризации {money(total)}"
                           + (f", повторялась в {len(days)} разных днях." if repeated else "."),
                           "Продукт могли унести или продать без чека.",
                           "Ошибка подсчёта, неверная техкарта, пересорт, не внесённая накладная.",
                           "Пересчитать остаток, проверить техкарты и накладные по этому продукту."))
    if small[0]:
        out.append(finding(1, "Недостача на складе", "Склад", ctx["b"], small[1], f"Ещё {small[0]} позиций с мелкой недостачей.",
                           "По отдельности суммы малы.", "Погрешности взвешивания.", "Смотреть, не растёт ли от раза к разу."))
    return out


def manual(iiko, ctx):
    rows = olap(iiko, ctx, ["DateTime.DateTyped", "TransactionType", "Account.Name", "Comment"])
    ctx["log"]("проводки: строк", len(rows), "типы", sorted({str(r.get("TransactionType")) for r in rows})[:40])
    out = []
    for r in rows:
        value = num(r.get("Sum.Incoming"))
        if str(r.get("TransactionType")) != "CUSTOM" or value <= 0:
            continue
        comment = str(r.get("Comment") or "").strip()
        out.append(finding(3 if value >= 100000 or not comment else 2, "Ручная проводка", "Деньги", r.get("DateTime.DateTyped"), value,
                           f"Ручная проводка на счёт «{r.get('Account.Name')}» на {money(value)}. "
                           + (f"Комментарий: «{comment}»." if comment else "Комментария нет."),
                           "Ручной проводкой можно скрыть недостачу денег или записать расход, которого не было.",
                           "Расход с банка, перевод между счетами, исправление ошибки.",
                           "Найти чек, выписку или расписку на эту сумму."))
    return out


# ---------- накладные ----------
def invoices(iiko, ctx):
    since = (date.fromisoformat(ctx["a"]) - timedelta(days=90)).isoformat()
    content = iiko.get("/api/documents/export/incomingInvoice", **{"from": since, "to": ctx["b"]}).content
    docs = []
    for d in ET.fromstring(content).iter("document"):
        if (d.findtext("status") or "").upper() == "DELETED":
            continue
        lines = []
        for i in d.iter("item"):
            pid = i.findtext("product") or i.findtext("productId")
            amount = num(i.findtext("actualAmount") or i.findtext("amount"))
            total = num(i.findtext("sum"))
            if pid and amount > 0 and total > 0:
                lines.append((pid, total / amount, amount, total))
        docs.append({"day": str(d.findtext("dateIncoming") or d.findtext("incomingDate") or "")[:10],
                     "number": d.findtext("documentNumber") or "—", "supplier": d.findtext("supplier") or "", "lines": lines})
    ctx["log"]("накладные: документов", len(docs), "строк", sum(len(d["lines"]) for d in docs))
    docs.sort(key=lambda d: d["day"])
    out, prices, seen = [], defaultdict(list), defaultdict(list)
    for d in docs:
        inside = ctx["a"] <= d["day"] <= ctx["b"]
        total = round(sum(x[3] for x in d["lines"]), 2)
        if inside and total:
            for other in seen[(d["supplier"], total)]:
                if (date.fromisoformat(d["day"]) - date.fromisoformat(other["day"])).days <= 2:
                    out.append(finding(3 if total >= 20000 else 2, "Похожая накладная дважды", "Склад", d["day"], total,
                                       f"Накладные №{other['number']} от {other['day']} и №{d['number']} от {d['day']} "
                                       f"({ctx['supplier'](d['supplier'])}) на одну сумму {money(total)}.",
                                       "Одну поставку могли внести и оплатить два раза.",
                                       "Две одинаковые поставки по регулярному заказу.", "Найти обе бумажные накладные с подписями."))
                    break
        seen[(d["supplier"], total)].append(d)
        for pid, price, amount, line in d["lines"]:
            history = prices[pid]
            if inside and history:
                usual = median(history)
                extra = (price - usual) * amount
                if price > usual * 1.2 and extra >= 1000:
                    out.append(finding(3 if extra >= 10000 else 2, "Дорогая закупка", "Склад", d["day"], extra,
                                       f"Накладная №{d['number']} ({ctx['supplier'](d['supplier'])}): «{ctx['product'](pid)}» по "
                                       f"{money(price)} вместо обычных {money(usual)} (+{(price / usual - 1):.0%}), количество {qty(amount)}.",
                                       "Цену могли завысить по договорённости с поставщиком или внести не по накладной.",
                                       "Подорожание, другая фасовка или сорт, разовая срочная покупка.",
                                       "Сверить с бумажной накладной и ценой у других поставщиков."))
            history.append(price)
    return out


# ---------- техкарты ----------
def recipes(iiko, ctx):
    since = (date.fromisoformat(ctx["a"]) - timedelta(days=365)).isoformat()
    charts = rows_of(iiko.get("/api/v2/assemblyCharts/getAll", dateFrom=since, dateTo=ctx["b"],
                              includePreparedCharts="false").json())
    shape("техкарты", charts, ctx["log"])
    by_product = defaultdict(list)
    for c in charts:
        by_product[c.get("assembledProductId")].append(c)
    out = []
    for pid, versions in by_product.items():
        versions.sort(key=lambda c: str(c.get("dateFrom") or ""))
        for old, new in zip(versions, versions[1:]):
            when = str(new.get("dateFrom") or "")[:10]
            if not ctx["a"] <= when <= ctx["b"]:
                continue
            before = {i.get("productId"): num(i.get("amountIn")) for i in old.get("items") or []}
            changes, worst = [], 0.0
            for i in new.get("items") or []:
                part, now = i.get("productId"), num(i.get("amountIn"))
                was = before.get(part, 0)
                if now > was * 1.05 + 1e-9:
                    changes.append(f"{ctx['product'](part)}: " + (f"{qty(was)} → {qty(now)}" if was else f"добавлен, {qty(now)}"))
                    worst = max(worst, (now - was) / was if was else 1)
            if changes:
                out.append(finding(3 if worst >= 0.2 else 2, "Изменена техкарта", "Склад", when, 0,
                                   f"«{ctx['product'](pid)}»: норма расхода увеличена. {'; '.join(changes[:6])}.",
                                   "Завышенная норма списывает лишний продукт при каждой продаже, и его можно забрать без недостачи.",
                                   "Изменили рецепт или выход, исправили ошибку.",
                                   "Спросить шефа, кто и зачем менял; проверить фактическую отдачу блюда."))
    return out


# ---------- отрицательные остатки ----------
def negative(iiko, ctx):
    moment = min(date.fromisoformat(ctx["b"]), date.today()).isoformat() + "T23:59:59"
    rows = rows_of(iiko.get("/api/v2/reports/balance/stores", timestamp=moment).json())
    shape("остатки складов", rows, ctx["log"])
    bad = sorted((r for r in rows if num(r.get("amount")) < -0.001), key=lambda r: num(r.get("sum")))
    if not bad:
        return []
    total = sum(abs(num(r.get("sum"))) for r in bad)
    listed = "; ".join(f"{ctx['product'](r.get('product'))} ({ctx['store'](r.get('store'))}): {qty(num(r.get('amount')))}" for r in bad[:15])
    return [finding(2 if total >= 20000 else 1, "Отрицательные остатки", "Склад", moment[:10], total,
                    f"{len(bad)} позиций в минусе. Самые крупные: {listed}.",
                    "Когда учёт в минусе, пропажу на складе не видно.",
                    "Накладную внесли позже продажи, ошибка в техкарте.",
                    "Внести недостающие накладные, исправить техкарты, провести инвентаризацию.")]


SOURCES = (("Акты списания", writeoffs), ("Инвентаризация", inventory), ("Накладные", invoices),
           ("Техкарты", recipes), ("Отрицательные остатки", negative), ("Ручные проводки", manual))


def collect(iiko, a, b, progress, log):
    """(находки, что не удалось проверить). Сбой одного источника не мешает остальным."""
    found, errors, cache = [], [], {}

    def lookup(key, load):
        if key not in cache:
            try:
                cache[key] = load()
            except Exception as e:
                log("справочник не загрузился", key, ui.scrub(e)[:150])
                cache[key] = {}
        return cache[key]

    def accounts():
        return shifts.chart_names()

    ctx = {"a": a, "b": b, "log": log,
           "product": lambda i: lookup("products", lambda: {p["id"]: p["name"] for p in iiko.get(
               "/api/v2/entities/products/list", includeDeleted="true").json()}).get(i, "товар без названия"),
           "store": lambda i: lookup("stores", lambda: dict(iiko.stores())).get(i, "склад"),
           "supplier": lambda i: lookup("suppliers", lambda: {s["id"]: s["name"] for s in iiko.suppliers()}).get(i, "поставщик"),
           "account": lambda i: lookup("accounts", accounts).get(i, "не определён")}
    for label, source in SOURCES:
        progress(label)
        try:
            found += source(iiko, ctx)
        except Exception as e:
            log(label, "ошибка", ui.scrub(e)[:300])
            errors.append(f"{label}: не удалось проверить ({ui.scrub(e)[:120]})")
    return found, errors
