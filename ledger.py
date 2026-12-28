"""Проводки по одной статье плана счетов (только чтение): OLAP-отчёт TRANSACTIONS из iiko."""
import time
from datetime import date, datetime
from zoneinfo import ZoneInfo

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
_columns = {}
_data = {}  # (заведение, счёт, с, по) -> (время, проводки, баланс); сбрасывается после любой записи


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


def norm(name):
    """Название без лишних пробелов и регистра: в iiko они бывают записаны по-разному."""
    return " ".join(str(name or "").split()).casefold()


def exact_names(iiko, account, a, b):
    """Названия счёта так, как они записаны в iiko."""
    found = {str(x.get("Account.Name") or "") for x in olap(iiko, a, b, ["Account.Name"])}
    return sorted(n for n in found if norm(n) == norm(account)) or [account]


def balance(iiko, account):
    """Остаток счёта: сумма всех проводок за всё время."""
    data = olap(iiko, date(2015, 1, 1), date.today() + pnl.timedelta(days=2), ["Account.Name"])
    return sum(float(x.get("Sum.ResignedSum") or 0) for x in data if norm(x.get("Account.Name")) == norm(account))


def fetch(iiko, account, a, b):
    """Проводки по счёту за [a, b): список словарей, новые сверху."""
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


def load(core, account, a, b):
    key = (tenant.key(), account, a, b)
    hit = _data.get(key)
    if not hit or time.time() - hit[0] > 60:
        with core.Iiko() as iiko:
            found = (fetch(iiko, account, a, b), balance(iiko, account))
        if len(_data) > 40:
            _data.clear()
        hit = _data[key] = (time.time(), *found)
    return [dict(r) for r in hit[1]], hit[2]


PAGE = """<style>.undo{display:inline-flex;align-items:center;justify-content:center;width:36px;height:36px;min-height:36px;padding:0;border:0;border-radius:50%;background:#f2f2f2!important;color:#151515;cursor:pointer}
.undo:active{background:#e6e6e6!important}
.tx{display:flex;align-items:flex-start!important;gap:12px;padding:11px 0;border-bottom:1px solid var(--line)}.row>input,.all>input{flex:none!important;width:22px!important;min-width:22px;height:22px!important;min-height:22px!important;margin:0;padding:0}
.all{display:flex;flex-direction:row!important;align-items:center;gap:12px;margin:0;padding:12px 0;border-bottom:1px solid var(--line);font-weight:600;font-size:14px!important;color:#151515!important;text-transform:none!important;letter-spacing:0!important;cursor:pointer}
.movebar{position:fixed;left:12px;right:12px;bottom:92px;z-index:30;max-width:520px;margin:0 auto;display:flex;align-items:center;justify-content:space-between;gap:12px;padding:10px 10px 10px 16px;background:#fff;border:1px solid #e6e6e6;border-radius:18px;box-shadow:0 8px 28px #0000001f}
.movebar[hidden]{display:none}.movebar small{display:block;color:#888}.movebar b{font-size:17px;white-space:nowrap}
@media(min-width:821px){.movebar{bottom:20px}}.undo svg{width:16px;height:16px;fill:none;stroke:currentColor;stroke-width:2.2;stroke-linecap:round;stroke-linejoin:round}</style>
<p><a href="{{ back }}">← Назад</a></p><div class="ph"><h1>{{ account }}</h1></div>
{{ button }}
{% if err %}<div class="note err">{{ err }}</div>{% else %}
<div class="card">{% if bal is not none %}<div class="check"><div style="flex:1;font-weight:700;font-size:17px">Баланс</div><b style="white-space:nowrap;font-size:19px">{{ bal|money }} ₸</b></div>{% endif %}<div class="check"><div style="flex:1">Итого, проводок: {{ count }}</div><b style="white-space:nowrap">{{ total|money }} ₸</b></div></div>
<div class="card">{% if targets and rows %}<label class="all"><input type="checkbox" id="all">Выбрать все</label>{% endif %}{% for r in rows %}<div class="tx">{% if targets %}<input type="checkbox" name="sel" value="{{ r.sum }}" form="move" aria-label="Выбрать {{ r.sum|money }}">{% endif %}
<div style="min-width:0;flex:1"><b>{{ r.date }}{% if r.time %} {{ r.time }}{% endif %}</b>
<br><small class="muted">{{ r.kind }}{% if r.doc %} № {{ r.doc }}{% endif %}{% if r.other %}<br>{{ r.other }}{% endif %}{% if r.comment %}<br>{{ r.comment }}{% endif %}</small></div>
<div style="text-align:right;white-space:nowrap"><div class="num">{{ r.sum|money }}</div>
{% if r.state in ('sent', 'send_unknown') and allow %}<form method="post" action="/finance/expense/{{ r.own }}/cancel" data-busy="Отменяю проводку…" style="margin-top:6px">{{ csrf() }}<input type="hidden" name="next" value="{{ here }}"><button class="undo" aria-label="Отменить" title="Отменить"><svg viewBox="0 0 24 24"><path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H10"/></svg></button></form>
{% elif r.state == 'cancelled' %}<span class="pill">Отменено</span>{% elif r.state in ('cancelling', 'cancel_unknown') %}<span class="pill bad">Проверьте в iikoOffice</span>{% endif %}</div></div>{% else %}<p class="muted">За этот период проводок нет.</p>{% endfor %}
{% if count > rows|length %}<p class="muted">Показаны последние {{ rows|length }}. Чтобы увидеть остальные, выберите период короче.</p>{% endif %}</div>{% endif %}
{% if targets and rows %}<div style="height:90px"></div><div class="movebar" id="bar" hidden><div><small id="cnt"></small><b id="tot"></b></div><button type="button" class="btn" id="give">Выдать деньги</button></div>
<dialog class="sheet" id="movedlg"><h2>Выдать деньги</h2><p class="muted" id="what"></p>
<form method="post" action="/finance/move" id="move" data-busy="Провожу в iiko…">{{ csrf() }}{{ once() }}<input type="hidden" name="next" value="{{ here }}"><input type="hidden" name="source" value="{{ account }}">
<label>Корр. счет<select name="target" required><option value="">Выберите счёт</option>{% for group, items in targets %}<optgroup label="{{ group }}">{% for a in items %}<option value="{{ a.id }}">{{ a.name }}</option>{% endfor %}</optgroup>{% endfor %}</select></label>
<label style="margin-top:12px">Дата и время<input type="datetime-local" name="occurred_at" value="{{ now }}" required></label>
<label style="margin-top:12px">Комментарий <span class="muted">(необязательно)</span><input name="comment" maxlength="500"></label>
<button class="btn full" style="margin-top:16px">Выдать деньги</button>
<button type="button" class="btn sec full" style="margin-top:8px" onclick="this.closest('dialog').close()">Отмена</button></form></dialog>
<script>(function(){var boxes=[].slice.call(document.querySelectorAll('input[name=sel]')),all=document.getElementById('all'),bar=document.getElementById('bar'),give=document.getElementById('give'),d=document.getElementById('movedlg');
function sum(){var n=0,t=0;boxes.forEach(function(b){if(b.checked){n++;t+=Math.round(parseFloat(b.value)*100);}});
var text=(t/100).toLocaleString('ru-RU',{minimumFractionDigits:2,maximumFractionDigits:2})+' ₸';
bar.hidden=!n;document.getElementById('cnt').textContent='Выбрано: '+n;document.getElementById('tot').textContent=text;give.disabled=t<=0;
document.getElementById('what').textContent='Проводок: '+n+', сумма '+text;all.checked=n===boxes.length;}
boxes.forEach(function(b){b.addEventListener('change',sum);});all.addEventListener('change',function(){boxes.forEach(function(b){b.checked=all.checked;});sum();});
give.addEventListener('click',function(){d.showModal();});sum();})();</script>{% endif %}"""


def mark_own(rows, account):
    """Отмечает проводки, заведённые с сайта: только их можно отменить отсюда (для них известны оба счёта)."""
    import db
    mine = db.q("SELECT * FROM finance_expense_requests WHERE (expense_account_name=:a OR financial_account_name=:a) AND status IN ('sent','send_unknown','cancelled','cancelling','cancel_unknown')", a=account)
    for row in rows:
        for m in mine:
            size = min(16, len(row["stamp"]))
            amount = float(m["amount"]) * (1 if m["expense_account_name"] == account else -1)  # на счёте-источнике сумма с минусом
            if m["occurred_at"][:size] == row["stamp"][:size] and abs(amount - row["sum"]) < 0.005 and (m["comment"] or "") == row["comment"]:
                row["own"], row["state"] = m["id"], m["status"]
                mine.remove(m)
                break


def register(app, core):
    @app.after_request
    def forget(response):
        if request.method == "POST":
            _data.clear()
        return response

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
        back = {"money": "/finance?tab=list", "list": "/finance?tab=list&" + pnl.urlencode({"p": p, "from": a.isoformat(), "to": last.isoformat()})}.get(
            source, "/pnl?" + pnl.urlencode({"p": p, "from": a.isoformat(), "to": last.isoformat()}))
        rows, err, bal = [], None, None
        try:
            rows, bal = load(core, account, a, b)
            mark_own(rows, account)
        except Exception as exc:
            print("LEDGER error", ui.scrub(exc)[:300], flush=True)
            err = "Не удалось получить проводки из iiko: " + ui.scrub(exc)[:300]
        targets, now = [], ""
        if rows and tenant.can_write():
            try:
                import finance
                targets = finance.move_targets(account)
                now = datetime.now(ZoneInfo("Asia/Almaty")).strftime("%Y-%m-%dT%H:%M")
            except Exception as exc:
                print("LEDGER targets", ui.scrub(exc)[:300], flush=True)
        return ui.render(PAGE, "pnl", account, account=account, button=button, back=back, err=err,
                         rows=rows[:LIMIT], targets=targets, now=now, bal=bal, allow=tenant.can_write(), here=request.full_path, count=len(rows), total=sum(r["sum"] for r in rows))
