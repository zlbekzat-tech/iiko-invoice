"""Расходы: запись с телефона, остатки по денежным счетам, статьи расходов."""
import time
from datetime import date, timedelta

import requests
from flask import redirect, request

import iiko_cloud  # сразу при запуске: подгрузка на ходу из фоновых потоков ломала раздел
import iiko_post
import tenant
import ui

_cache = {}


def pick(item, keys):
    for key in keys:
        value = item.get(key)
        if value not in (None, "") and not isinstance(value, (dict, list)):
            return str(value)
    return ""


def is_expense_account(item):
    """Only active expense accounts from the iiko chart of accounts."""
    account_type = pick(item, ("accountType", "type", "kind")).strip().upper()
    account_group = pick(item, ("accountGroup", "group")).strip().upper()
    return account_type == "EXPENSES" and account_group in ("", "INCOME_EXPENSES") and not item.get("isDeleted", False)


def expense_accounts():
    return [item for item in load("chart") if is_expense_account(item)]


def load(kind, force=False):
    hit = _cache.get(kind)
    if not force and hit and time.time() - hit[0] < 180:
        return hit[1]
    orgs = iiko_cloud.organizations()
    org = orgs[0].get("id") if orgs and isinstance(orgs[0], dict) else None
    items = [i for i in iiko_cloud.finance_list(kind, org) if isinstance(i, dict)]
    _cache[kind] = (time.time(), items)
    return items


def money_accounts():
    """Счета, с которых уходят деньги: кассы, наличные, банк из плана счетов и финансовые счета."""
    found = [i for i in load("chart") if pick(i, ("accountType", "type")).upper() in ("CASH", "BANK") and not i.get("isDeleted")]
    found += [i for i in load("accounts") if pick(i, ("accountType", "type")).upper() in ("CASH", "BANK") and not i.get("isDeleted")]
    unique = {}
    for item in named(found):
        unique.setdefault(item["name"].lower(), item)
    return sorted(unique.values(), key=lambda x: x["name"].lower())


def named(items):
    return sorted(({"id": pick(i, ("id", "productId")), "name": pick(i, ("name",))} for i in items
                   if pick(i, ("id", "productId")) and pick(i, ("name",))), key=lambda x: x["name"].lower())


def balances():
    """Остатки денежных счетов по учёту iiko: сумма всех проводок (только чтение)."""
    hit = _cache.get("balances")
    if hit and time.time() - hit[0] < 180:
        return hit[1]
    from iiko_invoice import Iiko
    wanted = {a["name"].strip().lower() for a in money_accounts()}
    body = {"reportType": "TRANSACTIONS", "buildSummary": False, "groupByRowFields": ["Account.Name"],
            "aggregateFields": ["Sum.ResignedSum"],
            "filters": {"DateTime.DateTyped": {"filterType": "DateRange", "periodType": "CUSTOM", "from": "2015-01-01",
                        "to": (date.today() + timedelta(days=2)).isoformat(), "includeLow": True, "includeHigh": False}}}
    with Iiko() as iiko:
        r = requests.post(f"{iiko.url}/api/v2/reports/olap", params={"key": iiko.key}, json=body, verify=iiko.verify, timeout=150)
        if not r.ok:
            raise RuntimeError(f"iiko не отдал отчёт по проводкам (HTTP {r.status_code}).")
        data = r.json().get("data") or []
    rows = [{"name": x.get("Account.Name"), "sum": float(x.get("Sum.ResignedSum") or 0)} for x in data
            if str(x.get("Account.Name") or "").strip().lower() in wanted]
    rows.sort(key=lambda x: -x["sum"])
    _cache["balances"] = (time.time(), rows)
    return rows


def PAGE():
    return """<div class="ph"><h1>Расходы</h1></div>
<nav class="tabseg">{% for k, n in (('new','Новый расход'),('money','Денежные средства'),('list','Реестр расходов')) %}<a class="{{ 'on' if view == k }}" href="/finance?tab={{ k }}">{{ n }}</a>{% endfor %}</nav>
{% if err %}<div class="note err">{{ err }}</div>{% endif %}
{% if view == 'new' %}<div class="card">
<form method="post" action="/finance/expense/save" id="expense" data-busy="Провожу в iiko…">{{ csrf() }}
<label>Дата и время проводки<input type="datetime-local" name="occurred_at" value="{{ datetime_local }}" required></label>
<label style="display:block;margin-top:14px">Откуда деньги<select name="financial_account_id" required><option value="">Выберите счёт</option>{% for a in money_list %}<option value="{{ a.id }}">{{ a.name }}</option>{% endfor %}</select></label>
<label style="display:block;margin-top:14px">Статья расхода<select name="expense_account_id" required data-add="article" data-add-text="Новая статья расхода"><option value="">Выберите статью</option>{% for a in chart_accounts %}<option value="{{ a.id }}" {{ 'selected' if a.id == picked }}>{{ a.name }}{% if a.code %} · {{ a.code }}{% endif %}</option>{% endfor %}</select></label>
<label style="display:block;margin-top:14px">Сумма, ₸<input type="number" name="amount" min="0.01" step="0.01" required></label>
<label style="display:block;margin-top:14px">Комментарий <span class="muted">(необязательно)</span><input name="comment" maxlength="500"></label>
<button class="btn full" style="margin-top:16px">{{ 'Провести расход' if allow else 'Сохранить расход' }}</button></form></div>
<dialog class="sheet" id="article"><h2>Новая статья расхода</h2>
<form method="post" action="/finance/chart/create">{{ csrf() }}
<label>Название статьи<input name="name" required maxlength="120" placeholder="Например, Реклама"></label>
<label style="margin-top:12px">Родительская статья <span class="muted">(необязательно)</span><select name="parent_id"><option value="">Без родительской статьи</option>{% for a in chart_accounts %}<option value="{{ a.id }}">{{ a.name }}{% if a.code %} · {{ a.code }}{% endif %}</option>{% endfor %}</select></label>
<button class="btn full" style="margin-top:16px">Создать статью в iiko</button>
<button type="button" class="btn sec full" style="margin-top:8px" onclick="this.closest('dialog').close()">Отмена</button></form></dialog>
<script>(function(){var f=document.getElementById('expense'),d=document.getElementById('article'),names=['occurred_at','financial_account_id','amount','comment'],K='costera-expense';
/* пока создаётся статья, уже набранное в расходе не теряется */
try{var v=JSON.parse(sessionStorage.getItem(K)||'null');if(v)names.forEach(function(n){if(v[n])f.elements[n].value=v[n];});sessionStorage.removeItem(K);}catch(e){}
d.querySelector('form').addEventListener('submit',function(){var v={};names.forEach(function(n){v[n]=f.elements[n].value;});try{sessionStorage.setItem(K,JSON.stringify(v));}catch(e){}});})();</script>
{% elif view == 'money' %}<div class="card">
{% for r in balance or [] %}<a class="check" href="/ledger?{{ {'acc': r.name, 'src': 'money'}|urlencode }}" style="color:inherit;text-decoration:none"><div style="flex:1;min-width:0">{{ r.name }}</div><b>{{ r.sum|money }} ₸</b><span style="color:#bbb">›</span></a>{% endfor %}
{% if balance %}<div class="check" style="border-top:1px solid var(--line);margin-top:6px;padding-top:12px;font-size:17px"><div style="flex:1"><b>Итого</b></div><b>{{ balance|sum(attribute='sum')|money }} ₸</b></div>{% endif %}</div>
{% else %}<div style="display:flex;flex-direction:column">
<section>{{ button }}<div class="card">{% for name, total in articles %}<a class="check" href="/ledger?{{ {'acc': name.split(' / ', 1)|last, 'src': 'list', 'p': period[0], 'from': period[1], 'to': period[2]}|urlencode }}" style="color:inherit;text-decoration:none;align-items:center;padding:12px 0;border-bottom:1px solid var(--line)"><div style="flex:1;min-width:0">{{ name }}</div><b style="white-space:nowrap">{{ total|money }} ₸</b><span style="color:#bbb">›</span></a>{% else %}<p class="muted">Статей расходов нет.</p>{% endfor %}</div></section>
<section style="order:{{ -1 if expense_requests|selectattr('status', 'in', ('saved_local_only', 'sending', 'send_unknown', 'cancelling', 'cancel_unknown'))|list else 1 }}"><h2>Записано с сайта</h2>
<div class="card">
{% if expense_requests %}<p><a class="btn sec full" href="/finance/expenses.xlsx">Скачать в Excel</a></p>
{% for r in expense_requests %}<div class="check"><div style="flex:1;min-width:0"><b>{{ r.expense_account_name }}</b> · {{ r.amount|money }} ₸<br><small class="muted">{{ r.occurred_at[8:10] }}.{{ r.occurred_at[5:7] }} {{ r.occurred_at[11:16] }} · {{ r.financial_account_name }}{% if r.comment %} · {{ r.comment }}{% endif %}</small><br>
{% if r.status == 'saved_local_only' %}<span class="pill warn">Не проведено</span><br>{% if allow %}<form method="post" action="/finance/expense/{{ r.id }}/send" style="display:inline" data-busy="Провожу в iiko…">{{ csrf() }}<button class="btn sm">Провести</button></form> {% endif %}<form method="post" action="/finance/expense/{{ r.id }}/delete" style="display:inline">{{ csrf() }}<button class="btn sec sm">Удалить</button></form>
{% elif r.status == 'cancel_unknown' or r.status == 'cancelling' %}<span class="pill bad">Отмена: проверьте в iikoOffice</span><br><form method="post" action="/finance/expense/{{ r.id }}/undone" style="display:inline">{{ csrf() }}<button class="btn sec sm">Отмена прошла</button></form> <form method="post" action="/finance/expense/{{ r.id }}/kept" style="display:inline">{{ csrf() }}<button class="btn sec sm">Отмены нет</button></form>
{% elif r.status in ('sending', 'send_unknown') %}<span class="pill bad">Проверьте в iikoOffice</span><br><form method="post" action="/finance/expense/{{ r.id }}/found" style="display:inline">{{ csrf() }}<button class="btn sec sm">Проводка есть</button></form> <form method="post" action="/finance/expense/{{ r.id }}/missing" style="display:inline" onsubmit="return confirm('Точно нет в iikoOffice? Иначе будет двойная проводка.')">{{ csrf() }}<button class="btn sec sm">Проводки нет</button></form>
{% elif r.status == 'cancelled' %}<span class="pill">Отменено</span>
{% else %}<span class="pill ok">{{ {'iiko_draft': 'Акт создан в iiko', 'sent': 'Проведено в iiko'}.get(r.status, 'Отмечен как внесённый вручную') }}</span>{% if r.status == 'sent' and allow %} <form method="post" action="/finance/expense/{{ r.id }}/cancel" style="display:inline" data-busy="Отменяю проводку…">{{ csrf() }}<button class="btn sec sm">Отменить</button></form>{% endif %}{% if r.status == 'entered' %} <form method="post" action="/finance/expense/{{ r.id }}/undo" style="display:inline">{{ csrf() }}<button class="btn sec sm">Отменить отметку</button></form>{% endif %}{% endif %}</div></div>{% endfor %}
{% else %}<p class="muted">Пока нет расходов.</p>{% endif %}</div></section></div>{% endif %}"""


def register(app):
    @app.get("/finance")
    def finance_page():
        from zoneinfo import ZoneInfo
        from datetime import datetime as dt
        import db
        datetime_local = dt.now(ZoneInfo("Asia/Almaty")).strftime("%Y-%m-%dT%H:%M")
        err, balance, chart_accounts, money_list, expense_requests = None, [], [], [], []
        tab = request.args.get("tab") if request.args.get("tab") in ("money", "list") else "new"
        button, articles, period = "", [], ()
        try:
            if tab == "list":
                expense_requests = db.q("SELECT * FROM finance_expense_requests ORDER BY occurred_at DESC LIMIT 100")
                import iiko_invoice
                import pnl
                args = request.args.to_dict()
                args.setdefault("p", "c" if "from" in args else "m0")
                p, _, a, b = pnl.period(args)
                last = b - timedelta(days=1)
                period = (p, a.isoformat(), last.isoformat())
                button = ui.period_button(ui.span(a, last), [(n, f"/finance?tab=list&p={k}", p == k) for k, n in pnl.PERIODS],
                                          "/finance", period[1], period[2], [("tab", "list"), ("p", "c")])
                totals = pnl.fetch(iiko_invoice, [(a, b)])[0]["EXPENSES"]
                moved = {k.split(" / ", 1)[-1] for k in totals}
                shown = dict(totals)
                shown.update({n: 0.0 for n in (pick(i, ("name",)) for i in expense_accounts()) if n and n not in moved})
                articles = sorted(shown.items(), key=lambda x: (-abs(x[1]), x[0].lower()))
            elif tab == "money":
                balance = balances()
                if not balance:
                    err = "iiko не вернул остатки по денежным счетам."
            else:
                chart = expense_accounts()
                chart_accounts = [{"id": pick(i, ("id",)), "name": pick(i, ("name",)), "code": pick(i, ("code",))} for i in chart]
                chart_accounts.sort(key=lambda x: x["name"].lower())
                money_list = money_accounts()
        except Exception as exc:
            err = "Ошибка iiko: " + ui.scrub(exc)[:500]
            print("FINANCE error", ui.scrub(exc)[:300], flush=True)
        return ui.render(PAGE(), "finance", "Расходы", view=tab, err=err, balance=balance, datetime_local=datetime_local,
                         picked=request.args.get("article", ""), chart_accounts=chart_accounts, money_list=money_list,
                         expense_requests=expense_requests, allow=tenant.can_write(), button=button, articles=articles, period=period)

    @app.post("/finance/chart/create")
    def finance_chart_create():
        ui.check_csrf()
        from datetime import datetime as dt
        from zoneinfo import ZoneInfo
        import db
        f = request.form
        made = ""
        try:
            name = f.get("name", "").strip()
            code = f.get("code", "").strip()
            description = f.get("description", "").strip()[:250]
            parent_id = f.get("parent_id", "").strip()

            if not name:
                raise ValueError("Укажите название статьи.")
            if len(name) > 120:
                raise ValueError("Название статьи не должно превышать 120 символов.")
            if len(code) > 30:
                raise ValueError("Код счёта не должен превышать 30 символов.")

            chart = load("chart", force=True)
            expenses = [item for item in chart if is_expense_account(item)]
            normalized_name = name.casefold()
            if any(pick(item, ("name", "title")).strip().casefold() == normalized_name for item in expenses):
                raise ValueError("Статья с таким названием уже есть в плане счетов.")
            if code and any(pick(item, ("code",)).strip().casefold() == code.casefold() for item in chart):
                raise ValueError("Такой код уже используется в плане счетов.")

            parent = None
            if parent_id:
                parent = next((item for item in expenses if pick(item, ("id",)) == parent_id), None)
                if parent is None:
                    raise ValueError("Родительская статья не найдена или относится к другому типу счетов.")

            start_date = dt.now(ZoneInfo("Asia/Almaty")).date().isoformat()
            payload = {
                "name": name,
                "description": description or name,
                "type": "EXPENSES",
                "startBalanceDate": start_date,
                "startBalanceSum": 0,
                "isCustomTransactionsAllowed": True,
            }
            if code:
                payload["code"] = code
            if parent_id:
                payload["parentId"] = parent_id

            result = iiko_cloud.finance_write("accounts", "create", payload)
            _cache.pop("chart", None)
            _cache.pop("accounts", None)
            refreshed = load("chart", force=True)
            created = next((
                item for item in refreshed
                if pick(item, ("name", "title")).strip().casefold() == normalized_name
                and pick(item, ("accountType", "type")).strip().upper() == "EXPENSES"
                and (not code or pick(item, ("code",)).strip() == code)
            ), None)

            audit_details = {
                "name": name,
                "code": code or None,
                "account_type": "EXPENSES",
                "parent_id": parent_id or None,
                "parent_name": pick(parent, ("name", "title")) if parent else None,
                "account_id": pick(created, ("id",)) if created else None,
                "start_balance_date": start_date,
                "start_balance_sum": 0,
                "custom_transactions_allowed": True,
                "verified_in_chart": created is not None,
                "api_result": result,
            }
            db.audit("admin", "Создана статья расходов плана счетов iiko",
                     "chart_of_accounts", pick(created, ("id",)) if created else "", audit_details)

            if created is None:
                ui.flash("err", "iiko принял запрос, но новая статья пока не появилась в списке. Обновите план счетов, прежде чем создавать её снова.")
            else:
                made = pick(created, ("id",))
                ui.flash("ok", f"Статья «{name}» создана в плане счетов iiko.")
        except Exception as exc:
            ui.flash("err", "Не удалось создать статью: " + ui.scrub(exc)[:450])
        return redirect("/finance" + (f"?article={made}" if made else ""))

    @app.post("/finance/expense/save")
    def finance_expense_save():
        ui.check_csrf()
        from datetime import datetime as dt
        import db
        f = request.form
        try:
            when = dt.strptime(f.get("occurred_at", "").strip(), "%Y-%m-%dT%H:%M")
            amount = round(float(f.get("amount", "")), 2)
            if not 0 < amount < 1e11:
                raise ValueError("Проверьте сумму.")
            source = next((i for i in money_accounts() if i["id"] == f.get("financial_account_id")), None)
            article = next((i for i in named(expense_accounts()) if i["id"] == f.get("expense_account_id")), None)
            if not source or not article:
                raise ValueError("Выберите счёт и статью из списка.")
            eid = db.uid()
            db.ex(
                """INSERT INTO finance_expense_requests
                   (id, organization_id, occurred_at, financial_account_id, financial_account_name,
                    expense_account_id, expense_account_name, amount, comment, usr, status, created_at)
                   VALUES (:id, '', :occurred, :faid, :faname, :eaid, :eaname, :amount, :comment, :usr, 'saved_local_only', :created)""",
                id=eid, occurred=when.isoformat(timespec="minutes"), faid=source["id"], faname=source["name"],
                eaid=article["id"], eaname=article["name"], amount=amount,
                comment=f.get("comment", "").strip()[:500], usr=tenant.user(), created=db.now(),
            )
        except Exception as exc:
            ui.flash("err", "Не удалось сохранить расход: " + ui.scrub(exc)[:300])
            return redirect("/finance")
        if tenant.can_write():
            post_expense(eid)
        else:
            ui.flash("ok", "Расход записан на сайте. В iiko его ещё нет.")
        return redirect("/finance?tab=list")

    def pending(eid):
        import db
        rows = db.q("SELECT * FROM finance_expense_requests WHERE id=:i AND status='saved_local_only'", i=eid)
        return rows[0] if rows else None

    def post_expense(eid):
        import db
        row = pending(eid)
        if not row:
            ui.flash("err", "Этот расход уже проведён или удалён.")
            return
        with db.conn() as c:  # занять запись: двойное нажатие не создаст две проводки
            taken = c.execute(db.text("UPDATE finance_expense_requests SET status='sending' WHERE id=:i AND status='saved_local_only'"),
                              {"i": eid}).rowcount
        if not taken:
            return
        status, record = "send_unknown", ""
        try:
            record = iiko_post.send(row)
            status = "sent"
            _cache.pop("balances", None)
            ui.flash("ok", "Проведено в iiko.")
        except iiko_post.Rejected as exc:
            status = "saved_local_only"
            ui.flash("err", ui.scrub(exc)[:300])
        except iiko_post.Unknown as exc:
            ui.flash("err", f"{exc} Проверьте в iikoOffice, появилась ли проводка, и не проводите повторно без проверки.")
        except Exception as exc:  # не дошло до отправки: например, не открылся вход в iiko
            status = "saved_local_only"
            print("POSTING error", ui.scrub(exc)[:300], flush=True)
            ui.flash("err", "Не проведено: " + ui.scrub(exc)[:250])
        db.ex("UPDATE finance_expense_requests SET status=:s WHERE id=:i", s=status, i=eid)
        db.audit(tenant.user(), "Расход: проведение в iiko (" + status + ")", "expense", record or eid,
                 {"сумма": float(row["amount"]), "откуда": row["financial_account_name"], "статья": row["expense_account_name"]})

    @app.get("/finance/expense/<eid>/send")
    def finance_expense_old_link(eid):
        return redirect("/finance?tab=list")

    @app.post("/finance/expense/<eid>/send")
    def finance_expense_send(eid):
        ui.check_csrf()
        if tenant.can_write():
            post_expense(eid)
        return redirect("/finance?tab=list")

    @app.post("/finance/expense/<eid>/cancel")
    def finance_expense_cancel(eid):
        """Отмена с сайта: вторая проводка с той же датой и обратным знаком (сторно)."""
        ui.check_csrf()
        import db
        if not tenant.can_write():
            return redirect("/finance?tab=list")
        with db.conn() as c:  # двойное нажатие не создаст два сторно
            taken = c.execute(db.text("UPDATE finance_expense_requests SET status='cancelling' WHERE id=:i AND status='sent'"),
                              {"i": eid}).rowcount
        if not taken:
            return redirect("/finance?tab=list")
        row = dict(db.q("SELECT * FROM finance_expense_requests WHERE id=:i", i=eid)[0])
        back = {**row, "id": row["id"] + ":storno", "amount": -float(row["amount"]),
                "comment": ("Отмена расхода с сайта. " + (row["comment"] or "")).strip()[:500]}
        status, record = "cancel_unknown", ""
        try:
            record = iiko_post.send(back)
            status = "cancelled"
            _cache.pop("balances", None)
            ui.flash("ok", "Отменено: в iiko добавлена обратная проводка.")
        except iiko_post.Rejected as exc:
            status = "sent"
            ui.flash("err", "Не отменено. " + ui.scrub(exc)[:300])
        except iiko_post.Unknown as exc:
            ui.flash("err", f"{exc} Проверьте в iikoOffice, появилась ли обратная проводка.")
        except Exception as exc:
            status = "sent"
            print("POSTING error", ui.scrub(exc)[:300], flush=True)
            ui.flash("err", "Не отменено: " + ui.scrub(exc)[:250])
        db.ex("UPDATE finance_expense_requests SET status=:s WHERE id=:i", s=status, i=eid)
        db.audit(tenant.user(), "Расход: отмена в iiko (" + status + ")", "expense", record or eid,
                 {"сумма": float(row["amount"]), "откуда": row["financial_account_name"], "статья": row["expense_account_name"]})
        return redirect("/finance?tab=list")

    @app.post("/finance/expense/<eid>/<action>")
    def finance_expense_change(eid, action):
        ui.check_csrf()
        import db
        if action == "done":
            db.ex("UPDATE finance_expense_requests SET status='entered' WHERE id=:i AND status='saved_local_only'", i=eid)
        elif action == "undo":
            db.ex("UPDATE finance_expense_requests SET status='saved_local_only' WHERE id=:i AND status='entered'", i=eid)
        elif action == "delete":
            db.ex("DELETE FROM finance_expense_requests WHERE id=:i AND status='saved_local_only'", i=eid)
        elif action == "undone":
            db.ex("UPDATE finance_expense_requests SET status='cancelled' WHERE id=:i AND status IN ('cancelling','cancel_unknown')", i=eid)
        elif action == "kept":
            db.ex("UPDATE finance_expense_requests SET status='sent' WHERE id=:i AND status IN ('cancelling','cancel_unknown')", i=eid)
        elif action == "found":
            db.ex("UPDATE finance_expense_requests SET status='sent' WHERE id=:i AND status IN ('sending','send_unknown')", i=eid)
        elif action == "missing":
            db.ex("UPDATE finance_expense_requests SET status='saved_local_only' WHERE id=:i AND status IN ('sending','send_unknown')", i=eid)
        else:
            if action != "delete":
                return redirect("/finance?tab=list")
        db.audit(tenant.user(), "Расход: " + {"done": "отмечен внесённым вручную", "undo": "отметка снята", "found": "проводка найдена в iiko",
                                              "missing": "проводки в iiko нет",
                                              "undone": "отмена найдена в iiko", "kept": "отмены в iiko нет"}.get(action, "удалён"), "expense", eid)
        return redirect("/finance?tab=list")

    @app.get("/finance/expenses.xlsx")
    def finance_expenses_xlsx():
        import io
        import db
        from flask import send_file
        from openpyxl import Workbook
        book = Workbook()
        sheet = book.active
        sheet.title = "Расходы"
        sheet.append(["Дата и время", "Откуда деньги", "Статья расхода", "Сумма", "Комментарий", "Внесено в iiko"])
        for r in db.q("SELECT * FROM finance_expense_requests ORDER BY occurred_at"):
            sheet.append([r["occurred_at"][:16].replace("T", " "), r["financial_account_name"], r["expense_account_name"],
                          float(r["amount"]), r["comment"], {"saved_local_only": "нет", "sending": "проверить", "send_unknown": "проверить", "cancelled": "отменено",
                                                                                          "cancelling": "проверить", "cancel_unknown": "проверить"}.get(r["status"], "да")])
            if str(sheet.cell(sheet.max_row, 5).value or "").startswith("="):
                sheet.cell(sheet.max_row, 5).data_type = "s"  # комментарий не должен стать формулой
        for col, width in zip("ABCDEF", (18, 24, 30, 14, 40, 16)):
            sheet.column_dimensions[col].width = width
        out = io.BytesIO()
        book.save(out)
        out.seek(0)
        return send_file(out, as_attachment=True, download_name="расходы.xlsx")
