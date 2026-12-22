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
    """Денежные поля отчёта по проводкам для ОПиУ (только чтение)."""
    def log(*a):
        print("PROBE", *a, flush=True)

    try:
        with core.Iiko() as iiko:
            first = date.today().replace(day=1)
            d1, d2 = (first - timedelta(days=1)).replace(day=1).isoformat(), first.isoformat()
            period = {"filterType": "DateRange", "periodType": "CUSTOM", "from": d1, "to": d2, "includeLow": "true", "includeHigh": "false"}
            pnl_types = {"filterType": "IncludeValues", "values": ["INCOME", "EXPENSES", "COST_OF_GOODS_SOLD"]}
            tests = [
                ("итог по типам, Sum.ResignedSum", ["Account.Group", "Account.Type"], ["Sum.ResignedSum"], {"DateTime.DateTyped": period}),
                ("итог по типам, Incoming/Outgoing", ["Account.Group", "Account.Type"], ["Sum.Incoming", "Sum.Outgoing"], {"DateTime.DateTyped": period}),
                ("статьи ОПиУ", ["Account.Type", "Account.AccountHierarchyTop", "Account.Name"], ["Sum.ResignedSum"],
                 {"DateTime.DateTyped": period, "Account.Type": pnl_types}),
            ]
            for title, group, agg, flt in tests:
                body = {"reportType": "TRANSACTIONS", "buildSummary": "false", "groupByRowFields": group, "groupByColFields": [], "aggregateFields": agg, "filters": flt}
                r = requests.post(f"{iiko.url}/api/v2/reports/olap", params={"key": iiko.key}, json=body, verify=iiko.verify, timeout=120)
                log("pnl3", title, "HTTP", r.status_code, len(r.content), r.text[:2200].replace("\n", " "))
    except Exception as e:
        log("pnl3 error", str(e).split("key=")[0][:300])


def run_service(core):
    """Надбавка за обслуживание: на какие категории блюд она начислялась (только чтение, отчёт по продажам)."""
    def log(*a):
        print("PROBE", *a, flush=True)

    try:
        with core.Iiko() as iiko:
            keys = sorted(iiko.get("/api/v2/reports/olap/columns", reportType="SALES").json())
            log("svc поля надбавок:", [k for k in keys if any(w in k for w in ("Increase", "Surcharge", "Service", "Fee"))][:40])
            log("svc поля блюд/сумм:", [k for k in keys if k.startswith(("Dish", "Discount", "fullSum", "Order.", "OrderType", "OrderIncrease"))][:60])
            first = date.today().replace(day=1)
            d1, d2 = (first - timedelta(days=1)).replace(day=1).isoformat(), first.isoformat()
            flt = {"OpenDate.Typed": {"filterType": "DateRange", "periodType": "CUSTOM", "from": d1, "to": d2, "includeLow": "true", "includeHigh": "false"},
                   "DeletedWithWriteoff": {"filterType": "IncludeValues", "values": ["NOT_DELETED"]},
                   "OrderDeleted": {"filterType": "IncludeValues", "values": ["NOT_DELETED"]}}
            tests = [("по типам надбавок", ["OrderIncrease.Type"], ["IncreaseSum", "DishDiscountSumInt"]),
                     ("по категориям блюд", ["DishCategory"], ["IncreaseSum", "DishDiscountSumInt"]),
                     ("по группам блюд", ["DishGroup"], ["IncreaseSum", "DishDiscountSumInt"])]
            for title, group, agg in tests:
                body = {"reportType": "SALES", "buildSummary": "false", "groupByRowFields": group, "groupByColFields": [], "aggregateFields": agg, "filters": flt}
                r = requests.post(f"{iiko.url}/api/v2/reports/olap", params={"key": iiko.key}, json=body, verify=iiko.verify, timeout=180)
                log("svc", title, "HTTP", r.status_code, len(r.content), r.text[:2400].replace("\n", " "))
    except Exception as e:
        log("svc error", str(e).split("key=")[0][:300])



def run_finance_discovery(core):
    """Read-only discovery of the connected iikoServer UI/API metadata."""
    import re
    import requests
    from urllib.parse import urlparse

    def log(*parts):
        print("FINANCE_DISCOVERY", *parts, flush=True)

    try:
        with core.Iiko() as iiko:
            host = urlparse(iiko.url).netloc
            log("server", host, "base_path", urlparse(iiko.url).path)
            try:
                r = requests.get(iiko.url + "/", params={"key": iiko.key},
                                 verify=iiko.verify, timeout=20, allow_redirects=True)
                ctype = r.headers.get("Content-Type", "")
                html = r.text[:25000] if "text" in ctype or "html" in ctype else ""
                scripts = re.findall(r"<script[^>]+src=['\"]([^'\"]+)", html, re.I)
                log("root", r.status_code, ctype, "final_path", urlparse(r.url).path,
                    "scripts", scripts[:20])
            except Exception as e:
                log("root_error", type(e).__name__)

            # Only GET routes that expose API metadata; no writes or guessed transaction calls.
            paths = (
                "/swagger-ui.html", "/swagger-ui/index.html", "/v2/api-docs",
                "/api-docs", "/swagger.json", "/api/swagger.json",
                "/api/v2/swagger.json", "/openapi.json", "/api/openapi.json",
                "/api/docs", "/api"
            )
            for path in paths:
                try:
                    r = requests.get(iiko.url + path, params={"key": iiko.key},
                                     verify=iiko.verify, timeout=12, allow_redirects=False)
                    ctype = r.headers.get("Content-Type", "")
                    body = (r.text or "")[:1200].replace("\\n", " ").replace("\\r", " ")
                    if r.status_code == 200 or "json" in ctype.lower():
                        log("metadata", path, r.status_code, ctype, body[:700])
                    else:
                        log("metadata", path, r.status_code, ctype)
                except Exception as e:
                    log("metadata_error", path, type(e).__name__)

            # Check the matching iikoWeb tenant hostname without sending credentials.
            try:
                slug = host.split(".")[0]
                web_host = slug + ".iikoweb.ru"
                wr = requests.get("https://" + web_host + "/", timeout=15,
                                  allow_redirects=True)
                title = re.search(r"<title[^>]*>(.*?)</title>", wr.text or "", re.I | re.S)
                title_text = re.sub(r"\\s+", " ", title.group(1)).strip()[:120] if title else ""
                forms = re.findall(r"<form[^>]*>", (wr.text or "")[:50000], re.I)
                inputs = re.findall(r"<input[^>]*>", (wr.text or "")[:50000], re.I)
                safe_inputs = []
                for tag in inputs[:20]:
                    nm = re.search(r"name=['\\\"]([^'\\\"]+)", tag, re.I)
                    typ = re.search(r"type=['\\\"]([^'\\\"]+)", tag, re.I)
                    safe_inputs.append((nm.group(1) if nm else "", typ.group(1) if typ else ""))
                scripts = re.findall(r"<script[^>]+src=['\\\"]([^'\\\"]+)", wr.text or "", re.I)
                links = re.findall(r"<link[^>]+href=['\\\"]([^'\\\"]+)", wr.text or "", re.I)
                log("iikoweb_candidate", web_host, wr.status_code,
                    "final_host", urlparse(wr.url).netloc,
                    "final_path", urlparse(wr.url).path,
                    "title", title_text, "forms", len(forms),
                    "inputs", safe_inputs, "scripts", scripts[:20],
                    "links", links[:20])
                from urllib.parse import urljoin
                for src in scripts[:12]:
                    try:
                        sr = requests.get(urljoin(wr.url, src), timeout=20)
                        js = sr.text[:800000] if sr.status_code == 200 else ""
                        hits = sorted(set(re.findall(
                            r"(?i)(?:https?://[^'\\\"\\\\s]+)?/[^'\\\"\\\\s]*(?:api|account|finance|posting|transaction|ledger)[^'\\\"\\\\s]*",
                            js)))
                        log("iikoweb_bundle", urlparse(sr.url).path, sr.status_code,
                            "bytes", len(sr.content), "route_hits", hits[:120])
                    except Exception as be:
                        log("iikoweb_bundle_error", src[:100], type(be).__name__)
            except Exception as e:
                log("iikoweb_candidate_error", type(e).__name__, str(e)[:180])

            # Accounts are read-only here; report only whether manual transactions are enabled.
            try:
                r = iiko.get("/api/v2/entities/accounts/list", includeDeleted="false")
                data = r.json()
                accounts = data if isinstance(data, list) else []
                log("accounts", "count", len(accounts),
                    "custom_transactions_allowed", sum(1 for a in accounts if a.get("customTransactionsAllowed")),
                    "account_types", sorted({a.get("type", "") for a in accounts if isinstance(a, dict)}))
            except Exception as e:
                log("account_read_error", str(e).split("key=")[0][:250])
    except Exception as e:
        log("connection_error", str(e).split("key=")[0][:300])
