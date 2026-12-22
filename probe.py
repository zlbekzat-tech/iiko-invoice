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

            # Inspect the tenant web app using its documented session API.
            try:
                slug = host.split(".")[0]
                web_base = "https://" + slug + ".iikoweb.ru"
                session = requests.Session()
                session.headers.update({"Content-Type": "application/json", "Accept": "application/json, text/html"})
                login = os.getenv("IIKO_LOGIN", "")
                password = os.getenv("IIKO_PASSWORD", "")
                if login and password:
                    try:
                        lr = session.post(web_base + "/api/auth/login",
                                          json={"login": login, "password": password},
                                          timeout=20, allow_redirects=False)
                        log("iikoweb_login", lr.status_code,
                            "cookies", sorted(session.cookies.keys()),
                            "content_type", lr.headers.get("Content-Type", ""))
                        ar = session.get(web_base + "/api/auth", timeout=15, allow_redirects=False)
                        log("iikoweb_session", ar.status_code,
                            "content_type", ar.headers.get("Content-Type", ""),
                            "body_length", len(ar.content))
                        if ar.status_code == 200:
                            sr = session.get(web_base + "/api/stores/list", timeout=20)
                            log("iikoweb_stores", sr.status_code,
                                "content_type", sr.headers.get("Content-Type", ""),
                                "body_length", len(sr.content))
                    except Exception as e:
                        log("iikoweb_auth_error", type(e).__name__, str(e)[:180])
                wr = session.get(web_base + "/navigator/ru-RU/index.html",
                                 timeout=20, allow_redirects=True)
                html = wr.text or ""
                scripts = re.findall(r"<script[^>]+src=['\\\"]([^'\\\"]+)", html, re.I)
                links = re.findall(r"<link[^>]+href=['\\\"]([^'\\\"]+)", html, re.I)
                preload = re.findall(r"<link[^>]+rel=['\\\"]modulepreload['\\\"][^>]+href=['\\\"]([^'\\\"]+)", html, re.I)
                log("iikoweb_app", wr.status_code,
                    "final_host", urlparse(wr.url).netloc,
                    "final_path", urlparse(wr.url).path,
                    "scripts", scripts[:10], "modulepreload", preload[:20],
                    "links", links[:20], "html_bytes", len(wr.content))
                from urllib.parse import urljoin
                assets = list(dict.fromkeys(scripts + preload))[:4]
                for src in assets:
                    try:
                        sr = session.get(urljoin(wr.url, src), timeout=(8, 12), stream=True)
                        data = bytearray()
                        for chunk in sr.iter_content(65536):
                            data.extend(chunk)
                            if len(data) >= 350000:
                                break
                        js = bytes(data).decode("utf-8", errors="ignore")
                        hits = sorted(set(re.findall(
                            r"(?i)(?:https?://[^'\\\"\\\\s]+)?/[^'\\\"\\\\s]*(?:api|account|finance|posting|transaction|ledger)[^'\\\"\\\\s]*",
                            js)))
                        log("iikoweb_asset", urlparse(sr.url).path, sr.status_code,
                            "bytes_read", len(data), "route_hits", hits[:100])
                    except Exception as ae:
                        log("iikoweb_asset_error", src[:100], type(ae).__name__)
            except Exception as e:
                log("iikoweb_error", type(e).__name__, str(e)[:180])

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


def run_cloud_spec_discovery():
    """Read-only inspection of the current official iikoCloud OpenAPI specification."""
    def log(*parts):
        print("CLOUD_SPEC", *parts, flush=True)

    spec_url = "https://api-ru.iiko.services/api-docs/docs"
    try:
        response = requests.get(spec_url, headers={"Accept": "application/json"}, timeout=(10, 90))
        log("http", response.status_code, "content_type", response.headers.get("Content-Type", ""),
            "bytes", len(response.content))
        response.raise_for_status()
        spec = response.json()
        paths = spec.get("paths", {})
        schemas = spec.get("components", {}).get("schemas", {})
        finance_ops = []
        schema_names = set()
        for path, methods in paths.items():
            if not path.startswith("/api/finance/"):
                continue
            for method, operation in methods.items():
                if method.lower() not in ("get", "post", "put", "patch", "delete") or not isinstance(operation, dict):
                    continue
                request_schema = operation.get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema", {})
                response_schema = operation.get("responses", {}).get("200", {}).get("content", {}).get("application/json", {}).get("schema", {})
                request_ref = request_schema.get("$ref", "").split("/")[-1]
                response_ref = response_schema.get("$ref", "").split("/")[-1]
                if request_ref:
                    schema_names.add(request_ref)
                if response_ref:
                    schema_names.add(response_ref)
                finance_ops.append({
                    "method": method.upper(),
                    "path": path,
                    "summary": operation.get("summary", ""),
                    "request": request_ref or request_schema.get("type", ""),
                    "response": response_ref or response_schema.get("type", ""),
                    "deprecated": bool(operation.get("deprecated", False)),
                })
        finance_ops.sort(key=lambda x: (x["path"], x["method"]))
        log("openapi_version", spec.get("openapi", "unknown"), "finance_operations", len(finance_ops))
        log("finance_paths", json.dumps(finance_ops, ensure_ascii=False, separators=(",", ":"))[:18000])

        interesting = {
            name for name in schemas
            if any(term in name.lower() for term in ("transaction", "posting", "finance", "account", "service"))
        }
        selected = sorted(schema_names | interesting)
        models = {}
        for name in selected:
            schema = schemas.get(name, {})
            if not isinstance(schema, dict):
                continue
            properties = schema.get("properties", {})
            fields = {}
            for field, definition in properties.items():
                if not isinstance(definition, dict):
                    fields[field] = {}
                    continue
                item = {"type": definition.get("type", ""),
                        "format": definition.get("format", ""),
                        "description": definition.get("description", "")}
                ref = definition.get("$ref")
                if ref:
                    item["ref"] = ref.split("/")[-1]
                fields[field] = item
            models[name] = {"required": schema.get("required", []), "properties": fields}
        log("finance_schemas", json.dumps(models, ensure_ascii=False, separators=(",", ":"))[:18000])

        related_ops = []
        for path, methods in paths.items():
            if not any(term in path.lower() for term in (
                "chart-of-accounts", "accounting_categories", "accounting-category",
                "expense-account", "cash-flow-category"
            )):
                continue
            for method, operation in methods.items():
                if method.lower() in ("get", "post", "put", "patch", "delete") and isinstance(operation, dict):
                    related_ops.append({
                        "method": method.upper(), "path": path,
                        "summary": operation.get("summary", ""),
                        "deprecated": bool(operation.get("deprecated", False))
                    })
        log("related_accounting_operations",
            json.dumps(sorted(related_ops, key=lambda x: (x["path"], x["method"])),
                       ensure_ascii=False, separators=(",", ":"))[:9000])

        try:
            import iiko_cloud
            chart_rows = iiko_cloud.finance_list("chart")
            selected = []
            for row in chart_rows:
                if not isinstance(row, dict):
                    continue
                selected.append({k: row.get(k) for k in (
                    "id", "name", "code", "accountGroup", "accountType",
                    "parentAccountId", "isCustomTransactionsAllowed", "isSystemAccount", "isDeleted"
                ) if k in row})
            log("live_chart_of_accounts", "count", len(selected),
                json.dumps(selected, ensure_ascii=False, separators=(",", ":"))[:18000])

            try:
                finance_accounts = iiko_cloud.finance_list("accounts")
                account_rows = []
                for row in finance_accounts:
                    if not isinstance(row, dict):
                        continue
                    account_rows.append({k: row.get(k) for k in (
                        "id", "name", "code", "type", "parentId",
                        "startBalanceDate", "startBalanceSum",
                        "isCustomTransactionsAllowed", "isSystemAccount", "isDeleted"
                    ) if k in row})
                log("live_finance_accounts", "count", len(account_rows),
                    json.dumps(account_rows, ensure_ascii=False, separators=(",", ":"))[:14000])
            except Exception as account_exc:
                log("live_finance_accounts_error", type(account_exc).__name__, str(account_exc)[:300])

            try:
                account_types = iiko_cloud.post("/api/finance/v1/account-type/list", {})
                log("live_finance_account_types",
                    json.dumps(account_types, ensure_ascii=False, separators=(",", ":"))[:9000])
            except Exception as type_exc:
                log("live_finance_account_types_error", type(type_exc).__name__, str(type_exc)[:300])
        except Exception as exc:
            log("live_chart_error", type(exc).__name__, str(exc)[:350])

        try:
            import iiko_cloud
            token = iiko_cloud.get_token()
            response = requests.post(
                "https://api-ru.iiko.services/api/inventory/v1/accounting_categories/list",
                json={"isDeleted": False, "limit": 100, "offset": 0},
                headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
                timeout=30,
            )
            log("accounting_categories_catalog", "http", response.status_code,
                (response.text or "")[:2200].replace("\\n", " "))
        except Exception as exc:
            log("accounting_categories_catalog_error", type(exc).__name__, str(exc)[:300])
    except Exception as exc:
        log("error", type(exc).__name__, str(exc)[:400])

def run_iikoweb_chart_discovery(core):
    """Read-only inspection of authenticated iikoWeb frontend routes for chart-of-accounts UI."""
    import re
    from urllib.parse import urlparse, urljoin

    def log(*parts):
        print("IIKOWEB_CHART_DISCOVERY", *parts, flush=True)

    try:
        with core.Iiko() as iiko:
            server_host = urlparse(iiko.url).hostname or ""
        slug = server_host.split(".")[0]
        if not slug:
            log("error", "cannot_derive_tenant_host")
            return

        web_base = f"https://{slug}.iikoweb.ru"
        login = os.getenv("IIKO_LOGIN", "").strip()
        password = os.getenv("IIKO_PASSWORD", "")
        session = requests.Session()
        session.headers.update({
            "Accept": "application/json, text/html, */*",
            "Accept-Language": "ru-RU",
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0 COSTERA-read-only-discovery"
        })
        log("tenant", web_base, "login_configured", bool(login), "password_configured", bool(password))

        if login and password:
            try:
                auth = session.post(
                    web_base + "/api/auth/login",
                    json={"login": login, "password": password},
                    timeout=(8, 25),
                    allow_redirects=False
                )
                log("login", "status", auth.status_code,
                    "content_type", auth.headers.get("Content-Type", ""),
                    "cookie_names", sorted(session.cookies.keys()),
                    "set_cookie_names", sorted({
                        item.split("=", 1)[0].strip()
                        for item in auth.headers.get("Set-Cookie", "").split(",")
                        if "=" in item
                    }))
                try:
                    auth_body = auth.json()
                    if isinstance(auth_body, dict):
                        log("login_body_shape", "keys", sorted(auth_body.keys())[:20],
                            "error_flag", auth_body.get("error") is True)
                except Exception:
                    log("login_body_shape", "not_json", "bytes", len(auth.content))
            except Exception as exc:
                log("login_error", type(exc).__name__)

        try:
            auth_state = session.get(web_base + "/api/auth", timeout=(8, 20), allow_redirects=False)
            try:
                auth_json = auth_state.json()
                shape = sorted(auth_json.keys())[:30] if isinstance(auth_json, dict) else type(auth_json).__name__
            except Exception:
                shape = "non_json"
            log("session_check", auth_state.status_code,
                "content_type", auth_state.headers.get("Content-Type", ""),
                "response_shape", shape, "bytes", len(auth_state.content))
            try:
                auth_data = auth_state.json()
                if isinstance(auth_data, dict):
                    log("session_flags", "authorized", auth_data.get("authorized"),
                        "appversion", auth_data.get("appversion"),
                        "clientName", auth_data.get("clientName"),
                        "contour", auth_data.get("contour"))
            except Exception:
                pass
        except Exception as exc:
            log("session_check_error", type(exc).__name__)

        page_url = web_base + "/navigator/ru-RU/index.html"
        try:
            page = session.get(page_url, timeout=(8, 30), allow_redirects=True)
            html = page.text or ""
            scripts = re.findall(r"<script[^>]+src=['\\\"]([^'\\\"]+)", html, re.I)
            modulepreload = re.findall(
                r"<link[^>]+rel=['\\\"]modulepreload['\\\"][^>]+href=['\\\"]([^'\\\"]+)",
                html, re.I
            )
            links = re.findall(r"<link[^>]+href=['\\\"]([^'\\\"]+)", html, re.I)
            assets = list(dict.fromkeys(scripts + modulepreload + links))
            assets = [u for u in assets if re.search(r"\\.(?:js|mjs)(?:[?#]|$)", u, re.I)]
            log("app_page", page.status_code, "final_path", urlparse(page.url).path,
                "content_type", page.headers.get("Content-Type", ""),
                "html_bytes", len(page.content), "script_count", len(scripts),
                "modulepreload_count", len(modulepreload), "js_assets", assets[:35])
            log("app_html_preview", html[:1400].replace("\\n", " ").replace("\\r", " "))
            for root_path in ("/", "/navigator/ru-RU/", "/navigator/"):
                try:
                    root_response = session.get(web_base + root_path, timeout=(8, 20), allow_redirects=False)
                    log("app_root_probe", root_path, root_response.status_code,
                        "location", root_response.headers.get("Location", ""),
                        "content_type", root_response.headers.get("Content-Type", ""),
                        "bytes", len(root_response.content),
                        "preview", (root_response.text or "")[:500].replace("\\n", " ").replace("\\r", " "))
                except Exception as root_exc:
                    log("app_root_probe_error", root_path, type(root_exc).__name__)
        except Exception as exc:
            log("app_page_error", type(exc).__name__)
            return

        # The localized shell removes /ru-RU with JavaScript; fetch the actual SPA entry directly.
        try:
            spa_url = web_base + "/navigator/index.html"
            spa = session.get(spa_url, timeout=(8, 30), allow_redirects=True)
            spa_html = spa.text or ""
            spa_scripts = re.findall(r"<script[^>]+src=['\"]([^'\"]+)", spa_html, re.I)
            spa_modules = re.findall(
                r"<link[^>]+rel=['\"]modulepreload['\"][^>]+href=['\"]([^'\"]+)",
                spa_html, re.I
            )
            spa_links = re.findall(r"<link[^>]+href=['\"]([^'\"]+)", spa_html, re.I)
            spa_assets = [u for u in dict.fromkeys(spa_scripts + spa_modules + spa_links)
                          if re.search(r"\.(?:js|mjs)(?:[?#]|$)", u, re.I)]
            log("spa_page", spa.status_code, "final_path", urlparse(spa.url).path,
                "content_type", spa.headers.get("Content-Type", ""),
                "html_bytes", len(spa.content), "script_count", len(spa_scripts),
                "modulepreload_count", len(spa_modules), "js_assets", spa_assets[:50])
            log("spa_html_preview", spa_html[:2200].replace("\n", " ").replace("\r", " "))
            if spa.status_code == 200 and len(spa.content) >= len(page.content):
                page = spa
                assets = list(dict.fromkeys(assets + spa_assets))
        except Exception as spa_exc:
            log("spa_page_error", type(spa_exc).__name__)

        route_hits = set()
        keyword_hits = set()
        assets_read = 0
        total_bytes = 0
        for src in assets[:30]:
            try:
                response = session.get(urljoin(page.url, src), timeout=(8, 20), stream=True)
                data = bytearray()
                for chunk in response.iter_content(65536):
                    if not chunk:
                        continue
                    data.extend(chunk)
                    if len(data) >= 700000:
                        break
                total_bytes += len(data)
                assets_read += 1
                js = bytes(data).decode("utf-8", errors="ignore")
                for hit in re.findall(r"['\\\"]((?:https?://[^'\\\"]+)?/api/[^'\\\"]{1,180})['\\\"]", js):
                    route_hits.add(hit[:200])
                for hit in re.findall(r"['\\\"]([^'\\\"]{0,160}(?:chart.?of.?accounts|account.?chart|finance.?account|account.?posting|custom.?transaction)[^'\\\"]{0,180})['\\\"]", js, re.I):
                    keyword_hits.add(hit[:220])
            except Exception as exc:
                log("asset_error", str(src)[:100], type(exc).__name__)
        log("assets_read", assets_read, "bytes_read", total_bytes)
        log("api_route_hits", json.dumps(sorted(route_hits)[:180], ensure_ascii=False, separators=(",", ":"))[:15000])
        log("chart_keyword_hits", json.dumps(sorted(keyword_hits)[:120], ensure_ascii=False, separators=(",", ":"))[:12000])
    except Exception as exc:
        log("fatal", type(exc).__name__, str(exc)[:250])
