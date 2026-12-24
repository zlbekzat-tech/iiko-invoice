"""Временная проверка июньских данных для раздела «Контроль». Только чтение."""
import json
from collections import Counter

import audit
import ui


def run(core):
    def log(*x):
        print("JUNE", *x, flush=True)
    try:
        with core.Iiko() as iiko:
            data = audit.registers(iiko, "2026-06-01", "2026-07-01")
            log("shifts", len(data), Counter(s.get("status") for s, _ in data))
            diff = [(s, p) for s, p in data if abs(audit.num(s.get("cashDiff"))) >= 1]
            log("with_diff", len(diff), Counter((s.get("status"), "plus" if audit.num(s.get("cashDiff")) > 0 else "minus") for s, _ in diff))
            keys = ("sessionNumber", "openDate", "status", "salesCash", "payIn", "payOut", "cashRemain", "cashDiff", "sessionStartCash")
            for s, p in sorted(diff, key=lambda x: -abs(audit.num(x[0].get("cashDiff"))))[:14]:
                outs = [((r.get("info") or {}).get("comment"), r.get("actualSum")) for r in p.get("payOutsRecords") or []]
                log("shift", json.dumps({k: s.get(k) for k in keys}, ensure_ascii=False), "outs", json.dumps(outs, ensure_ascii=False)[:250])
            rows = audit.sales(iiko, "2026-06-01", "2026-07-01")
            gone = [r for r in rows if r.get("DeletedWithWriteoff") not in (None, "", "NOT_DELETED")]
            log("rows", len(rows), "deleted", len(gone))
            for field in ("DeletedWithWriteoff", "OrderDeleted", "Storned", "RemovalType", "DeletionComment", "PayTypes"):
                total = Counter()
                for r in gone:
                    total[str(r.get(field))] += audit.num(r.get("DishSumInt"))
                log("deleted_by", field, json.dumps(total.most_common(12), ensure_ascii=False))
            events = audit.journal(iiko, "2026-06-01", "2026-07-01")
            log("events", len(events), Counter(e["type"] for e in events).most_common(6))
    except Exception as e:
        log("error", ui.scrub(e)[:300])
