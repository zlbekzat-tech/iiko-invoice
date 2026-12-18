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
            if closed:
                s = closed[0]
                log("shift sample", json.dumps(s, ensure_ascii=False)[:2500])
                sid = s.get("id")
                for params in ({"hideAccepted": "false"}, {"hideAccepted": "true"}, {}):
                    r = requests.get(f"{iiko.url}/api/v2/cashshifts/payments/list/{sid}", params={"key": iiko.key, **params},
                                     verify=iiko.verify, timeout=60)
                    log("payments", params, r.status_code, r.text[:1500])
    except Exception as e:
        log("server error", str(e).split("key=")[0][:300])
