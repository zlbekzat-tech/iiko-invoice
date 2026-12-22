"""Разовый технический сбор образцов данных при запуске (только чтение). Вывод идёт в журнал сервиса."""
import json
from datetime import date, timedelta

import requests


def run(core):
    def log(*a):
        print("PROBE", *a, flush=True)

    try:
        import iiko_cloud
        orgs = iiko_cloud.organizations()
        org = orgs[0].get("id") if orgs else None
        for kind in ("chart", "accounts", "categories"):
            items = iiko_cloud.finance_list(kind, org)
            log(kind, len(items), json.dumps(items[:3], ensure_ascii=False)[:1800])
    except Exception as e:
        log("cloud error", str(e)[:300])
    try:
        with core.Iiko() as iiko:
            d2, d1 = date.today().isoformat(), (date.today() - timedelta(days=30)).isoformat()
            rows = iiko.get("/api/v2/cashshifts/list", openDateFrom=d1, openDateTo=d2, status="ANY").json()
            rows = rows if isinstance(rows, list) else []
            log("shifts за 30 дней:", len(rows))
            closed = [r for r in rows if r.get("closeDate")]
            shown = 0
            for s in closed[:40]:
                if not (s.get("payOut") or s.get("payIn")):
                    continue
                r = requests.get(f"{iiko.url}/api/v2/cashshifts/payments/list/{s.get('id')}", params={"key": iiko.key, "hideAccepted": "false"},
                                 verify=iiko.verify, timeout=60)
                data = r.json() if r.ok else {}
                log("shift", s.get("sessionNumber"), "payOut", s.get("payOut"), "payIn", s.get("payIn"), "status", s.get("sessionStatus"),
                    "кол-во записей:", {k: len(v) for k, v in data.items() if isinstance(v, list)})
                for k, v in data.items():
                    if isinstance(v, list) and v:
                        log("records", k, json.dumps(v[:3], ensure_ascii=False)[:1800])
                shown += 1
                if shown >= 2:
                    break
            for t in ("TRANSACTIONS",):
                try:
                    cols = iiko.get("/api/v2/reports/olap/columns", reportType=t).json()
                    log("olap", t, "полей:", len(cols), [k for k in cols if k.startswith("Account.")][:12])
                except Exception as e:
                    log("olap", t, "ошибка", str(e).split("key=")[0][:200])
    except Exception as e:
        log("server error", str(e).split("key=")[0][:300])


def run_accept(core):
    def log(*a):
        print("PROBE", *a, flush=True)

    try:
        with core.Iiko() as iiko:
            d2, d1 = date.today().isoformat(), (date.today() - timedelta(days=30)).isoformat()
            rows = iiko.get("/api/v2/cashshifts/list", openDateFrom=d1, openDateTo=d2, status="ANY").json()
            rows = rows if isinstance(rows, list) else []
            todo = [r for r in rows if r.get("closeDate") and r.get("sessionStatus") in ("UNACCEPTED", "HASWARNINGS")][:5]
            done = [r for r in rows if r.get("sessionStatus") == "ACCEPTED"][:2]
            log("accept: непринятых", len(todo), "принятых в выборке", len(done))
            for s in todo + done:
                for name, path, params in (("doc", f"/api/v2/cashshifts/closedSessionDocument/{s['id']}", {}),
                                           ("pays", f"/api/v2/cashshifts/payments/list/{s['id']}", {"hideAccepted": "false"})):
                    r = requests.get(f"{iiko.url}{path}", params={"key": iiko.key, **params}, verify=iiko.verify, timeout=60)
                    log("accept", name, s.get("sessionNumber"), s.get("sessionStatus"), "HTTP", r.status_code, r.headers.get("Content-Type"),
                        len(r.content), r.text[:420].replace("\n", " "))
    except Exception as e:
        log("accept error", str(e).split("key=")[0][:300])


def run_pnl(core):
    """Проверка данных для отчёта о прибылях и убытках: поля отчёта по проводкам и пробные запросы (только чтение)."""
    def log(*a):
        print("PROBE", *a, flush=True)

    try:
        with core.Iiko() as iiko:
            cols = iiko.get("/api/v2/reports/olap/columns", reportType="TRANSACTIONS").json()
            keys = sorted(cols) if isinstance(cols, dict) else []
            log("pnl2 суммы и документы:", [k for k in keys if k.startswith(("Sum", "Transaction", "Type", "Session", "Comment", "Document", "Counteragent", "Cash"))][:40])
            log("pnl2 поля с Sum/Cost/Money:", [k for k in keys if any(w in k for w in ("Sum", "Cost", "Money", "Price"))][:30])
            first = date.today().replace(day=1)
            d1, d2 = (first - timedelta(days=1)).replace(day=1).isoformat(), first.isoformat()
            flt = {"DateTime.DateTyped": {"filterType": "DateRange", "periodType": "CUSTOM", "from": d1, "to": d2, "includeLow": "true", "includeHigh": "false"}}
            for agg in ("Amount", "Sum"):
                for group in (["Account.Type", "Account.Group"], ["Account.AccountHierarchyTop", "Account.Type", "Account.Name"]):
                    body = {"reportType": "TRANSACTIONS", "buildSummary": "false", "groupByRowFields": group, "groupByColFields": [], "aggregateFields": [agg], "filters": flt}
                    r = requests.post(f"{iiko.url}/api/v2/reports/olap", params={"key": iiko.key}, json=body, verify=iiko.verify, timeout=120)
                    log("pnl2 запрос", agg, group, "HTTP", r.status_code, len(r.content), r.text[:1500].replace("\n", " "))
    except Exception as e:
        log("pnl2 error", str(e).split("key=")[0][:300])
