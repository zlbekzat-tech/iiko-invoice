"""Разовый технический сбор образцов данных при запуске (только чтение). Вывод идёт в журнал сервиса."""
import json
import os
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
def run_iikoweb_asset_probe(core):
    """Read-only inspection of authenticated iikoWeb JavaScript assets."""
    import re
    from urllib.parse import urljoin, urlparse

    def log(*parts):
        print("IIKOWEB_ASSET_PROBE", *parts, flush=True)

    try:
        with core.Iiko() as iiko:
            slug = (urlparse(iiko.url).hostname or "").split(".")[0]
        base = "https://" + slug + ".iikoweb.ru"
        session = requests.Session()
        session.headers.update({
            "Accept": "application/json, text/html, */*",
            "Accept-Language": "ru-RU",
            "User-Agent": "Mozilla/5.0 COSTERA-read-only-discovery",
            "Referer": base + "/navigator/index.html",
        })
        login = os.getenv("IIKO_LOGIN", "").strip()
        password = os.getenv("IIKO_PASSWORD", "")
        if login and password:
            response = session.post(base + "/api/auth/login",
                json={"login": login, "password": password},
                timeout=(10, 30), allow_redirects=False)
            log("login", response.status_code, "cookies", sorted(session.cookies.keys()))
        auth = session.get(base + "/api/auth", timeout=(10, 30))
        try:
            log("auth", auth.status_code, "authorized", auth.json().get("authorized"))
        except Exception:
            log("auth", auth.status_code, "non_json")

        page = session.get(base + "/navigator/index.html", timeout=(10, 45), allow_redirects=True)
        html = page.text or ""
        scripts = re.findall(r"""<script[^>]+src=["']([^"']+)""", html, re.I)
        modules = re.findall(r"""<link[^>]+rel=["']modulepreload["'][^>]+href=["']([^"']+)""", html, re.I)
        assets = [u for u in dict.fromkeys(scripts + modules)
                  if re.search(r"\.(?:js|mjs)(?:[?#]|$)", u, re.I)
                  and "polyfills" not in u.lower()]
        assets.sort(key=lambda u: (0 if "main-" in u.lower() else 1 if "chunk-" in u.lower() else 2))
        log("script_tags", scripts[:10], "modulepreload", modules[:10])
        log("page", page.status_code, "bytes", len(page.content),
            "path", urlparse(page.url).path, "assets", assets[:10])

        routes = set()
        terms = set()
        for asset in assets[:10]:
            url = urljoin(page.url, asset)
            try:
                head = session.head(url, timeout=(10, 25), allow_redirects=True)
                log("head", urlparse(url).path, head.status_code,
                    "length", head.headers.get("Content-Length", ""),
                    "type", head.headers.get("Content-Type", ""),
                    "final", urlparse(head.url).path)
                response = session.get(url, headers={"Range":"bytes=0-1000000","Accept-Encoding":"identity"},
                    timeout=(10, 25), allow_redirects=True, stream=True)
                log("get_started", urlparse(url).path, response.status_code,
                    "range", response.headers.get("Content-Range", ""),
                    "length", response.headers.get("Content-Length", ""))
                data = bytearray()
                for chunk in response.iter_content(32768):
                    if chunk:
                        data.extend(chunk)
                    if len(data) >= 1000000:
                        break
                source = bytes(data).decode("utf-8", errors="ignore")
                log("get", urlparse(url).path, response.status_code,
                    "bytes", len(data), "range", response.headers.get("Content-Range", ""))
                for item in re.findall(r'["\']([^"\']{1,220})["\']', source):
                    low = item.lower()
                    if "/api/" in low:
                        routes.add(item[:230])
                    if any(term in low for term in ("account","posting","transaction","finance")):
                        terms.add(item[:230])
            except Exception as exc:
                log("asset_error", urlparse(url).path, type(exc).__name__, str(exc)[:150])
        log("routes", json.dumps(sorted(routes)[:160], ensure_ascii=False)[:14000])
        log("terms", json.dumps(sorted(terms)[:160], ensure_ascii=False)[:14000])
    except Exception as exc:
        log("fatal", type(exc).__name__, str(exc)[:220])
