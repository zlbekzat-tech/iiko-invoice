"""Проводки по одной статье плана счетов (только чтение): OLAP-отчёт TRANSACTIONS из iiko."""
import time
from datetime import date

import requests
from flask import redirect, request

import pnl
import tenant
import ui

DATE_FIELDS = ("DateTime.Typed", "DateTime.DateTyped")
# какие подробности спрашивать; берутся только те, что iiko отдаёт в этом отчёте
EXTRA = ("Document", "TransactionType", "Contr-Account.Name", "Counteragent.Name", "Comment")
TYPES = {"CUSTOM": "Проводка", "INVOICE": "Приходная накладная", "OUTGOING_INVOICE": "Расходная накладная", "WRITEOFF": "Списание",
         "PAYOUT": "Изъятие из кассы", "PAYIN": "Внесение в кассу", "CASH_ORDER": "Кассовый ордер", "PAYMENT": "Оплата",
         "INVENTORY_CORRECTION": "Инвентаризация", "SESSION_ACCEPTANCE": "Приём смены", "OPENING_BALANCE": "Начальный остаток"}
LIMIT = 300
MONTHS = ("Январь", "Февраль", "Март", "Апрель", "Май", "Июнь", "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь")
_columns = {}


def columns(iiko):
    hit = _columns.get(tenant.key())
    if not hit or time.time() - hit[0] > 3600:
        hit = _columns[tenant.key()] = (time.time(), iiko.get("/api/v2/reports/olap/columns", reportType="TRANSACTIONS").json())
    return hit[1]


def olap(iiko, a, b, group, names=None):
    filters = {"DateTime.DateTyped": {"filterType": "DateRange", "periodType": "CUSTOM", "from": a.isoformat(), "to": b.isoformat(),
                                      "includeLow": "true", "includeHigh": "false"}}
    if names:
        filters["Account.Name"] = {"filterType": "IncludeValues", "values": names}
    body = {"reportType": "TRANSACTIONS", "buildSummary": "false", "groupByColFields": [], "groupByRowFields": group,
            "aggregateFields": ["Sum.ResignedSum"], "filters": filters}
    r = requests.post(f"{iiko.url}/api/v2/reports/olap", params={"key": iiko.key}, json=body, verify=iiko.verify, timeout=150)
    if not r.ok:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
    return r.json().get("data") or []


def exact_names(iiko, account, a, b):
    """Названия счёта так, как они записаны в iiko (с лишними пробелами, другим регистром)."""
    want = " ".join(account.split()).casefold()
    found = {str(x.get("Account.Name") or "") for x in olap(iiko, a, b, ["Account.Name"])}
    return sorted(n for n in found if " ".join(n.split()).casefold() == want) or [account]


def months(core, account, today):
    """Помесячно за последний год: [(месяц, число дней с проводками, сумма)] — подсказка, когда за период пусто."""
    a, b = pnl.add_months(today.replace(day=1), -11), today + pnl.timedelta(days=1)
    with core.Iiko() as iiko:
        data = olap(iiko, a, b, ["DateTime.DateTyped"], exact_names(iiko, account, a, b))
    out = {}
    for x in data:
        key = str(x.get("DateTime.DateTyped") or "").replace(".", "-")[:7]
        if len(key) == 7:
            days, total = out.get(key, (0, 0.0))
            out[key] = (days + 1, total + float(x.get("Sum.ResignedSum") or 0))
    return [(k, v[1]) for k, v in sorted(out.items(), reverse=True)]


def fetch(core, account, a, b):
    """Проводки по счёту за [a, b): список словарей, новые сверху."""
    with core.Iiko() as iiko:
        known = columns(iiko)
        ok = lambda f: isinstance(known.get(f), dict) and known[f].get("groupingAllowed", True)
        when = next((f for f in DATE_FIELDS if ok(f)), "DateTime.DateTyped")
        extra = [f for f in EXTRA if ok(f)]
        data = olap(iiko, a, b, [when] + extra, exact_names(iiko, account, a, b))
    rows = []
    for x in data:
        stamp = str(x.get(when) or "").replace(".", "-")
        day = stamp[:10]
        kind = str(x.get("TransactionType") or "")
        rows.append({"stamp": stamp, "date": f"{day[8:10]}.{day[5:7]}.{day[:4]}" if len(day) == 10 else day,
                     "time": stamp[11:16] if len(stamp) > 11 else "", "doc": x.get("Document") or "",
                     "kind": TYPES.get(kind, kind), "other": " · ".join(str(v) for v in (x.get("Contr-Account.Name"), x.get("Counteragent.Name")) if v),
                     "comment": x.get("Comment") or "", "sum": float(x.get("Sum.ResignedSum") or 0)})
    rows.sort(key=lambda r: r["stamp"], reverse=True)
    return rows


PAGE = """<style>.undo{display:inline-flex;align-items:center;justify-content:center;width:36px;height:36px;min-height:36px;padding:0;border:0;border-radius:50%;background:#f2f2f2!important;color:#151515;cursor:pointer}
.undo:active{background:#e6e6e6!important}.undo svg{width:16px;height:16px;fill:none;stroke:currentColor;stroke-width:2.2;stroke-linecap:round;stroke-linejoin:round}</style>
<p><a href="{{ back }}">← Назад</a></p><div class="ph"><h1>{{ account }}</h1></div>
{{ button }}
{% if err %}<div class="note err">{{ err }}</div>{% else %}
<div class="card"><div class="check"><div style="flex:1">Итого, проводок: {{ count }}</div><b style="white-space:nowrap">{{ total|money }} ₸</b></div></div>
<div class="card">{% for r in rows %}<div style="display:flex;justify-content:space-between;gap:12px;padding:11px 0;border-bottom:1px solid var(--line)">
<div style="min-width:0"><b>{{ r.date }}{% if r.time %} {{ r.time }}{% endif %}</b>
<br><small class="muted">{{ r.kind }}{% if r.doc %} № {{ r.doc }}{% endif %}{% if r.other %}<br>{{ r.other }}{% endif %}{% if r.comment %}<br>{{ r.comment }}{% endif %}</small></div>
<div style="text-align:right;white-space:nowrap"><div class="num">{{ r.sum|money }}</div>
{% if r.state in ('sent', 'send_unknown') and allow %}<form method="post" action="/finance/expense/{{ r.own }}/cancel" data-busy="Отменяю проводку…" style="margin-top:6px">{{ csrf() }}<input type="hidden" name="next" value="{{ here }}"><button class="undo" aria-label="Отменить" title="Отменить"><svg viewBox="0 0 24 24"><path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H10"/></svg></button></form>
{% elif r.state == 'cancelled' %}<span class="pill">Отменено</span>{% elif r.state in ('cancelling', 'cancel_unknown') %}<span class="pill bad">Проверьте в iikoOffice</span>{% endif %}</div></div>{% else %}<p class="muted">За этот период проводок нет.</p>{% if other %}<p><b>Есть в другие месяцы:</b></p>{% for label, url, sum in other %}<a href="{{ url }}" style="display:flex;justify-content:space-between;gap:12px;padding:10px 0;color:inherit;text-decoration:none;border-bottom:1px solid var(--line)"><span>{{ label }}</span><span style="white-space:nowrap">{{ sum|money }} ₸ ›</span></a>{% endfor %}{% elif searched %}<p class="muted">За последние 12 месяцев iiko тоже не отдаёт проводок по этому счёту.</p>{% endif %}{% endfor %}
{% if count > rows|length %}<p class="muted">Показаны последние {{ rows|length }}. Чтобы увидеть остальные, выберите период короче.</p>{% endif %}</div>{% endif %}"""


def mark_own(rows, account):
    """Отмечает проводки, заведённые с сайта: только их можно отменить отсюда (для них известны оба счёта)."""
    import db
    mine = db.q("SELECT * FROM finance_expense_requests WHERE expense_account_name=:a AND status IN ('sent','send_unknown','cancelled','cancelling','cancel_unknown')", a=account)
    for row in rows:
        for m in mine:
            size = min(16, len(row["stamp"]))
            if m["occurred_at"][:size] == row["stamp"][:size] and abs(float(m["amount"]) - row["sum"]) < 0.005 and (m["comment"] or "") == row["comment"]:
                row["own"], row["state"] = m["id"], m["status"]
                mine.remove(m)
                break


def register(app, core):
    @app.get("/ledger")
    def ledger_page():
        account = (request.args.get("acc") or "").strip()[:200]
        if not account:
            return redirect("/pnl")
        args = request.args.to_dict()
        args.setdefault("p", "c" if "from" in args else "m0")
        p, _, a, b = pnl.period(args)
        source = "money" if args.get("src") == "money" else "list" if args.get("src") == "list" else "pnl"
        keep = [("acc", account), ("src", source)]
        last = b - pnl.timedelta(days=1)
        button = ui.period_button(ui.span(a, last), [(name, "/ledger?" + pnl.urlencode(keep + [("p", k)]), p == k) for k, name in pnl.PERIODS],
                                  "/ledger", a.isoformat(), last.isoformat(), keep + [("p", "c")])
        back = {"money": "/finance?tab=money", "list": "/finance?tab=list&" + pnl.urlencode({"p": p, "from": a.isoformat(), "to": last.isoformat()})}.get(
            source, "/pnl?" + pnl.urlencode({"p": p, "from": a.isoformat(), "to": last.isoformat()}))
        rows, err, other, searched = [], None, [], False
        try:
            rows = fetch(core, account, a, b)
            mark_own(rows, account)
            if not rows:
                for key, total in months(core, account, date.today()):
                    y, m = int(key[:4]), int(key[5:])
                    end = pnl.add_months(date(y, m, 1), 1) - pnl.timedelta(days=1)
                    other.append((f"{MONTHS[m - 1]} {y}", "/ledger?" + pnl.urlencode(keep + [("p", "c"), ("from", f"{key}-01"), ("to", end.isoformat())]), total))
                searched = True
        except Exception as exc:
            print("LEDGER error", ui.scrub(exc)[:300], flush=True)
            err = "Не удалось получить проводки из iiko: " + ui.scrub(exc)[:300]
        return ui.render(PAGE, "pnl", account, account=account, button=button, back=back, err=err,
                         rows=rows[:LIMIT], other=other, searched=searched, allow=tenant.can_write(), here=request.full_path, count=len(rows), total=sum(r["sum"] for r in rows))
