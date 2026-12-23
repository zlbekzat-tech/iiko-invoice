"""Разовый технический сбор образцов данных при запуске (только чтение). Вывод идёт в журнал сервиса."""
import json
import os
from datetime import date, timedelta

import requests


def run(core):
    target = os.getenv("COSTERA_PROBE_DATE", "").strip()
    if target:
        return run_day(core, target)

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


def run_day(core, day_text):
    """Разовая сверка кассовых смен и OLAP за конкретную дату. Только чтение."""
    from collections import defaultdict
    import iiko_cloud

    def log(*a):
        print("DAY_PROBE", *a, flush=True)

    try:
        target = date.fromisoformat(day_text)
    except ValueError:
        log("invalid_date", day_text)
        return

    day = target.isoformat()
    start = (target - timedelta(days=1)).isoformat()
    finish = (target + timedelta(days=1)).isoformat()

    try:
        with core.Iiko() as iiko:
            raw = iiko.get("/api/v2/cashshifts/list",
                           openDateFrom=start, openDateTo=finish, status="ANY").json()
            shifts = raw if isinstance(raw, list) else raw.get("cashShifts", []) if isinstance(raw, dict) else []
            selected = [s for s in shifts if
                        str(s.get("openDate") or "")[:10] == day or
                        str(s.get("closeDate") or "")[:10] == day]
            log("date", day, "shift_count", len(selected))
            for brief in selected:
                sid = brief.get("id")
                try:
                    shift = iiko.get(f"/api/v2/cashshifts/byId/{sid}").json()
                    pays = iiko.get(f"/api/v2/cashshifts/payments/list/{sid}",
                                    hideAccepted="false").json()
                    doc = iiko.get(f"/api/v2/cashshifts/closedSessionDocument/{sid}").json()
                    shift = shift if isinstance(shift, dict) else brief
                    pays = pays if isinstance(pays, dict) else {}
                    doc = doc if isinstance(doc, dict) else {}
                    summary = {
                        "session": shift.get("sessionNumber"),
                        "id": sid,
                        "openDate": shift.get("openDate"),
                        "closeDate": shift.get("closeDate"),
                        "status": shift.get("sessionStatus"),
                        "salesCash": shift.get("salesCash"),
                        "salesCard": shift.get("salesCard"),
                        "salesCredit": shift.get("salesCredit"),
                        "payIn": shift.get("payIn"),
                        "payOut": shift.get("payOut"),
                        "cashRemain": shift.get("cashRemain"),
                        "cashDiff": shift.get("cashDiff"),
                        "acceptDate": shift.get("acceptDate"),
                    }
                    log("shift_summary", json.dumps(summary, ensure_ascii=False))
                    for kind, keys in (
                        ("payout", ("payOutsRecords", "payOutRecords")),
                        ("payin", ("payInRecords",)),
                        ("cashless", ("cashlessRecords",)),
                    ):
                        records = next((pays.get(k) for k in keys if isinstance(pays.get(k), list)), [])
                        cleaned = []
                        for r in records:
                            if not isinstance(r, dict):
                                continue
                            info = r.get("info") or {}
                            amount = r.get("actualSum")
                            if amount is None:
                                amount = info.get("sum")
                            cleaned.append({
                                "sum": amount,
                                "comment": info.get("comment") or r.get("editableComment"),
                                "status": r.get("status"),
                                "accountId": r.get("editedPayAccountId") or info.get("accountId"),
                                "paymentTypeId": info.get("paymentTypeId"),
                                "date": info.get("creationDate") or info.get("date"),
                                "transactionId": info.get("id"),
                            })
                        totals = defaultdict(float)
                        for r in cleaned:
                            try:
                                totals[str(r.get("accountId") or "—")] += float(r.get("sum") or 0)
                            except (TypeError, ValueError):
                                pass
                        log("payment_group", kind, "count", len(cleaned),
                            "by_account", json.dumps(dict(totals), ensure_ascii=False),
                            "records", json.dumps(cleaned, ensure_ascii=False)[:7000])
                    items = doc.get("items") or []
                    doc_rows = [{
                        "num": x.get("num"),
                        "transactionId": x.get("transactionId"),
                        "sumReal": x.get("sumReal"),
                        "accountOverrideId": x.get("accountOverrideId"),
                        "counteragentOverrideId": x.get("counteragentOverrideId"),
                        "status": x.get("status"),
                        "comment": x.get("comment"),
                    } for x in items if isinstance(x, dict)]
                    log("closed_document", "id", doc.get("id"),
                        "items_count", len(doc_rows),
                        "shortage", doc.get("shortageSum"),
                        "surplus", doc.get("surplusSum"),
                        "items", json.dumps(doc_rows, ensure_ascii=False)[:7000])
                except Exception as e:
                    log("shift_error", sid, str(e)[:350])
    except Exception as e:
        log("iikoweb_error", str(e)[:500])

    try:
        orgs = iiko_cloud.organizations()
        preferred = "f79de614-7251-4114-895f-03f6b9c9fb0d"
        org = next((x for x in orgs if str(x.get("id", "")).lower() == preferred), None)
        if org is None and len(orgs) == 1:
            org = orgs[0]
        if not org:
            log("cloud_orgs", json.dumps(
                [{"id": x.get("id"), "name": x.get("name")} for x in orgs],
                ensure_ascii=False))
            return
        org_id = org.get("id")
        log("cloud_org", org.get("name"), org_id)
        try:
            postings = iiko_cloud.finance_postings(org_id, day, day)
            if isinstance(postings, dict):
                posting_rows = next((postings.get(k) for k in
                                     ("items", "data", "rows", "accountPostings", "transactions")
                                     if isinstance(postings.get(k), list)), [])
            elif isinstance(postings, list):
                posting_rows = postings
            else:
                posting_rows = []
            relevant_postings = [x for x in posting_rows if isinstance(x, dict) and
                                 "предоплат" in json.dumps(x, ensure_ascii=False).lower()]
            log("account_postings", "total", len(posting_rows),
                "prepayment_rows", json.dumps(relevant_postings[:100], ensure_ascii=False)[:18000],
                "sample", json.dumps(posting_rows[:8], ensure_ascii=False)[:7000])
        except Exception as e:
            log("account_postings_error", str(e)[:900])

        for report_type in ("SALES", "TRANSACTIONS"):
            try:
                cols = iiko_cloud.olap_columns(report_type)
                available = {x.get("name"): x for x in cols
                             if isinstance(x, dict) and x.get("name")}
                relevant = [x for x in cols if isinstance(x, dict) and
                            any(t in str(x.get("name", "")).lower()
                                for t in ("order", "prepay", "payment", "sum", "date", "account"))]
                log("columns", report_type, json.dumps(
                    [{"name": x.get("name"), "displayName": x.get("displayName"),
                      "canGroup": x.get("canGroup"), "canAggregate": x.get("canAggregate"),
                      "canFilter": x.get("canFilter")} for x in relevant[:100]],
                    ensure_ascii=False)[:9000])

                if report_type == "SALES":
                    group_candidates = ("OpenDate.Typed", "OrderNum", "Order.Id", "OrderType")
                    aggregate_candidates = (
                        "DishDiscountSumInt", "DishAmountInt", "OrderSum",
                        "PrepaySum", "PrepaymentSum", "OrderPrepaySum",
                        "PaymentSum", "IncreaseSum", "DishSumInt"
                    )
                    groups = [n for n in group_candidates
                              if n in available and available[n].get("canGroup")]
                    aggs = [n for n in aggregate_candidates
                            if n in available and available[n].get("canAggregate")]
                    filters = [{
                        "name": "OpenDate.Typed", "filterType": "DateRange",
                        "periodType": "CUSTOM", "from": day, "to": day,
                        "includeLow": True, "includeHigh": True
                    }, {
                        "name": "Organization.Id", "filterType": "IncludeValues",
                        "values": [org_id]
                    }]
                    for n in ("DeletedWithWriteoff", "OrderDeleted"):
                        if n in available and available[n].get("canFilter"):
                            filters.append({"name": n, "filterType": "IncludeValues",
                                            "values": ["NOT_DELETED"]})
                else:
                    group_candidates = ("Account.Name", "Account.Type")
                    aggregate_candidates = ("Sum.ResignedSum", "Sum.Incoming", "Sum.Outgoing")
                    groups = [n for n in group_candidates
                              if n in available and available[n].get("canGroup")]
                    aggs = [n for n in aggregate_candidates
                            if n in available and available[n].get("canAggregate")]
                    filters = [{
                        "name": "DateTime.DateTyped", "filterType": "DateRange",
                        "periodType": "CUSTOM", "from": day, "to": day,
                        "includeLow": True, "includeHigh": True
                    }]
                    if "Organization.Id" in available and available["Organization.Id"].get("canFilter"):
                        filters.append({"name": "Organization.Id",
                                        "filterType": "IncludeValues", "values": [org_id]})

                if groups and aggs:
                    payload = {"reportType": report_type, "filters": filters,
                               "groupByRowFields": groups, "aggregateFields": aggs,
                               "buildSummary": True}
                    result = iiko_cloud.post("/api/reporting/v1/olap/get", payload)
                    rows = iiko_cloud._olap_rows(result)
                    summary = result.get("summary") if isinstance(result, dict) else None
                    log("olap_result", report_type, "groups", groups, "aggregates", aggs,
                        "row_count", len(rows), "summary",
                        json.dumps(summary, ensure_ascii=False)[:3000],
                        "rows", json.dumps(rows[:100], ensure_ascii=False)[:12000])
                else:
                    log("olap_skipped", report_type, "groups", groups, "aggregates", aggs)
            except Exception as e:
                log("olap_error", report_type, str(e)[:700])
    except Exception as e:
        log("cloud_error", str(e)[:500])
