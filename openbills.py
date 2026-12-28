"""Открытые счета сейчас (только чтение): iiko Cloud, заказы по столам. В отчёте о продажах их нет."""
import time

import fresh
import iiko_cloud
import tenant
import ui

_cache = {}
_layout = {}  # столы зала: меняются редко, держим 10 минут


class Unavailable(RuntimeError):
    pass


def log(*a):
    print("OPEN", *a, flush=True)


def layout():
    hit = _layout.get("main")
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    orgs = iiko_cloud.organizations()
    if not orgs:
        raise Unavailable("iiko Cloud не вернул заведение.")
    org = orgs[0]["id"]
    data = iiko_cloud.post("/api/1/terminal_groups", {"organizationIds": [org]})
    groups = [i["id"] for g in data.get("terminalGroups") or [] for i in g.get("items") or []]
    if not groups:
        raise Unavailable("В iiko Cloud не подключена ни одна касса.")
    data = iiko_cloud.post("/api/1/reserve/available_restaurant_sections", {"terminalGroupIds": groups})
    tables = {}  # стол → (номер, касса)
    for section in data.get("restaurantSections") or []:
        for t in section.get("tables") or []:
            tables[t["id"]] = (str(t.get("number") or t.get("name") or ""), section.get("terminalGroupId"))
    log("организаций", len(orgs), "касс", len(groups), "столов", len(tables))
    if not tables:
        raise Unavailable("iiko Cloud не отдал столы зала.")
    _layout["main"] = (time.time(), (org, tables))
    return org, tables


def when(v):
    s = str(v or "")
    return f"{s[8:10]}.{s[5:7]} {s[11:16]}" if len(s) >= 16 else ""


def parse(entry, tables):
    o = entry.get("order") or {}
    if o.get("status") not in ("New", "Bill") or entry.get("creationStatus") == "Error":
        return None
    items = []
    for i in o.get("items") or []:
        if i.get("deleted"):
            continue
        name = (i.get("product") or {}).get("name") or i.get("name") or "—"
        amount = float(i.get("amount") or 1)
        total = i.get("resultSum")
        items.append((name, int(amount) if amount == int(amount) else amount, float(total if total is not None else (i.get("price") or 0) * amount)))
    pays = [((p.get("paymentType") or {}).get("name") or "Оплата", float(p.get("sum") or 0)) for p in o.get("payments") or []]
    waiter = o.get("waiter") or {}
    name = waiter.get("name") or " ".join(x for x in (waiter.get("firstName"), waiter.get("lastName")) if x)
    created = str(o.get("whenCreated") or "")
    return {"id": str(entry.get("id") or ""), "num": str(o.get("number") or "—"), "stamp": created, "opened": when(created), "closed": "",
            "waiter": name or "официант не указан", "table": ", ".join(tables.get(t, ("", None))[0] for t in o.get("tableIds") or []),
            "sum": float(o.get("sum") or 0), "pays": pays, "open": True, "bill": o.get("status") == "Bill", "dishes": items}


def fetch():
    """Открытые счета сейчас, новые сверху. Ошибка не превращается в «ноль счетов»."""
    if not tenant.is_main():
        raise Unavailable("Для этого заведения не подключён iiko Cloud.")
    hit = _cache.get("main")
    if hit and time.time() - hit[0] < 45:
        fresh.used(hit[0])
        return hit[1]
    org, tables = layout()
    ids = list(tables)
    by_group = {}
    for t, (_, group) in tables.items():
        by_group.setdefault(group, []).append(t)
    for group, chunk in by_group.items():  # просим кассу прислать в облако заказы, заведённые на ней
        try:
            iiko_cloud.post("/api/1/order/init_by_table", {"organizationId": org, "terminalGroupId": group, "tableIds": chunk})
        except Exception as exc:
            log("init", ui.scrub(exc)[:250])
    time.sleep(1.5)
    entries = []
    for i in range(0, len(ids), 100):
        data = iiko_cloud.post("/api/1/order/by_table", {"organizationIds": [org], "tableIds": ids[i:i + 100], "statuses": ["New", "Bill"]})
        entries += data.get("orders") or []
    found = sorted(filter(None, (parse(e, tables) for e in entries)), key=lambda o: o["stamp"], reverse=True)
    sample = (entries[0].get("order") or {}) if entries else {}
    log("заказов от облака", len(entries), "открытых", len(found), "поля", sorted(sample), "официант", sorted(sample.get("waiter") or {}))
    _cache["main"] = (time.time(), found)
    fresh.used(time.time())
    return found
