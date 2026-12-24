"""Финансовый кабинет COSTERA: справочники, остатки и движения iiko Cloud."""
import json
import time
from datetime import date, timedelta

from flask import redirect, request

import iiko_cloud  # сразу при запуске: подгрузка на ходу из фоновых потоков ломала раздел
import tenant
import ui

TABS = [("overview", "Обзор"), ("expenses", "Расходы"), ("chart", "План счетов"), ("accounts", "Финансовые счета"), ("categories", "Статьи движения денег")]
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


def list_rows(data):
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if isinstance(data, dict):
        for key in ("items", "data", "rows", "accounts", "categories", "cashFlowCategories", "chartOfAccounts", "accountPostings", "transactions"):
            if isinstance(data.get(key), list):
                return [x for x in data[key] if isinstance(x, dict)]
    return []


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


def cloud_list(name):
    """Контрагенты и номенклатура из iiko Cloud, с кэшем на 3 минуты."""
    hit = _cache.get(name)
    if hit and time.time() - hit[0] < 180:
        return hit[1]
    items = getattr(iiko_cloud, name)()
    _cache[name] = (time.time(), items)
    return items


def named(items):
    return sorted(({"id": pick(i, ("id", "productId")), "name": pick(i, ("name",))} for i in items
                   if pick(i, ("id", "productId")) and pick(i, ("name",))), key=lambda x: x["name"].lower())


def suppliers():
    return named(i for i in cloud_list("inventory_counteragents") if i.get("supplier"))


def services():
    """Услуги из номенклатуры: только их можно указать в акте приёма услуг."""
    return named(i for i in cloud_list("nomenclature_products")
                 if pick(i, ("type", "productType")).upper() == "SERVICE" and not (i.get("isDeleted") or i.get("deleted")))


def service_act(oid, when, supplier, service, account, amount, vat, comment, number):
    """Тело запроса /api/finance/v1/incoming_service/create."""
    body = {"organizationId": oid, "date": when.isoformat(timespec="milliseconds"), "counteragent": supplier,
            "revenueAccount": account,
            "items": [{"num": 1, "product": service, "amount": 1, "price": amount, "sum": amount,
                       "vatPercent": vat, "revenueAccount": account}]}
    if comment:
        body["comment"] = comment
    if number:
        body["incomingDocumentNumber"] = number
        body["incomingDate"] = when.date().isoformat()
    return body


def org_id():
    orgs = iiko_cloud.organizations()
    if not orgs or not isinstance(orgs[0], dict) or not orgs[0].get("id"):
        raise iiko_cloud.IikoCloudError("iiko Cloud не вернул организацию.")
    return orgs[0]["id"]


def PAGE():
    return """<div class="ph"><h1>Финансы</h1><p>Финансовые счета, остатки, движения и справочники iiko Cloud.</p></div>
<a class="btn sec full" href="/pnl" style="margin-bottom:12px">Отчёт о прибылях и убытках →</a>
<div class="chips">{% for k,l in ftabs %}<a class="chip {{ 'on' if k==cur }}" href="/finance?tab={{ k }}">{{ l }}</a>{% endfor %}</div>
{% if err %}<div class="note err">{{ err }}</div>{% endif %}
{% if cur == 'expenses' %}
<div class="card"><h2>Новый расход</h2>
<form method="post" action="/finance/expense/save">{{ csrf() }}
<label style="display:block;margin-top:14px">Дата и время проводки<input type="datetime-local" name="occurred_at" value="{{ datetime_local }}" required></label>
<label style="display:block;margin-top:14px">Откуда деньги<select name="financial_account_id" required><option value="">Выберите счёт</option>{% for a in money_list %}<option value="{{ a.id }}">{{ a.name }}</option>{% endfor %}</select></label>
<label style="display:block;margin-top:14px">Статья расхода<select name="expense_account_id" required><option value="">Выберите статью</option>{% for a in chart_accounts %}<option value="{{ a.id }}">{{ a.name }}{% if a.code %} · {{ a.code }}{% endif %}</option>{% endfor %}</select></label>
<label style="display:block;margin-top:14px">Сумма, ₸<input type="number" name="amount" min="0.01" step="0.01" required></label>
<label style="display:block;margin-top:14px">Комментарий <span class="muted">(необязательно)</span><input name="comment" maxlength="500"></label>
<button class="btn full" style="margin-top:12px">Сохранить расход</button></form>
<p class="muted"><b>Сайт не отправляет расход в iiko.</b> Он только записывает его в список ниже, а в iikoOffice проводку нужно внести вручную. <a href="/finance?tab=chart">Добавить статью расходов</a></p></div>
<details class="card"><summary><b>Расход от поставщика услуг (акт в iiko)</b></summary>
<p class="muted">В iiko появится акт приёма услуг, непроведённый. Проверьте его в iikoOffice и проведите: тогда расход попадёт в отчёты и в долг поставщику. Оплату сайт не проводит.</p>
{% if not service_list and not err %}<div class="note warn">В номенклатуре iiko нет ни одной услуги. Заведите её в iikoOffice (например, «Аренда», тип «Услуга»), и она появится здесь.</div>{% endif %}
<form method="post" action="/finance/expense/create" data-busy="Создаю акт в iiko…">{{ csrf() }}
<label>Дата и время<input type="datetime-local" name="occurred_at" value="{{ datetime_local }}" required></label>
<label>Поставщик<select name="supplier_id" required><option value="">Выберите поставщика</option>{% for a in supplier_list %}<option value="{{ a.id }}">{{ a.name }}</option>{% endfor %}</select></label>
<label>Услуга<select name="service_id" required><option value="">Выберите услугу</option>{% for a in service_list %}<option value="{{ a.id }}">{{ a.name }}</option>{% endfor %}</select></label>
<label>Статья расхода из плана счетов<select name="expense_account_id" required><option value="">Выберите статью</option>{% for a in chart_accounts %}<option value="{{ a.id }}">{{ a.name }}{% if a.code %} · {{ a.code }}{% endif %}</option>{% endfor %}</select></label>
<label>Сумма с НДС, ₸<input type="number" name="amount" min="0.01" step="0.01" required></label>
<label>НДС, %<input type="number" name="vat" min="0" max="99" step="0.01" value="0" required></label>
<label>Номер документа поставщика <span class="muted">(необязательно)</span><input name="number" maxlength="50"></label>
<label style="display:block;margin-top:14px">Комментарий <span class="muted">(необязательно)</span><input name="comment" maxlength="500"></label>
<button class="btn full" style="margin-top:12px">Создать акт в iiko</button></form></details>
<div class="card"><h2>Расходы</h2>
{% if expense_requests %}<p><a class="btn sec full" href="/finance/expenses.xlsx">Скачать в Excel</a></p>
{% for r in expense_requests %}<div class="check"><div style="flex:1;min-width:0"><b>{{ r.expense_account_name }}</b> · {{ r.amount|money }} ₸<br><small class="muted">{{ r.occurred_at[8:10] }}.{{ r.occurred_at[5:7] }} {{ r.occurred_at[11:16] }} · {{ r.financial_account_name }}{% if r.comment %} · {{ r.comment }}{% endif %}</small><br>
{% if r.status == 'saved_local_only' %}<span class="pill warn">В iiko ещё нет</span><br><form method="post" action="/finance/expense/{{ r.id }}/done" style="display:inline">{{ csrf() }}<button class="btn sm">Отметить: внёс вручную</button></form> <form method="post" action="/finance/expense/{{ r.id }}/delete" style="display:inline" onsubmit="return confirm('Удалить запись?')">{{ csrf() }}<button class="btn sec sm">Удалить</button></form>
{% else %}<span class="pill ok">{{ 'Акт создан в iiko' if r.status == 'iiko_draft' else 'Отмечен как внесённый вручную' }}</span>{% if r.status == 'entered' %} <form method="post" action="/finance/expense/{{ r.id }}/undo" style="display:inline">{{ csrf() }}<button class="btn sec sm">Отменить отметку</button></form>{% endif %}{% endif %}</div></div>{% endfor %}
{% else %}<p class="muted">Пока нет расходов.</p>{% endif %}</div>
{% endif %}
{% if cur == 'overview' %}
<form method="get" class="card row"><input type="hidden" name="tab" value="overview"><label>Дата остатка<input type="date" name="at" value="{{ at }}"></label><label>С даты<input type="date" name="from" value="{{ dfrom }}"></label><label>По дату<input type="date" name="to" value="{{ dto }}"></label><button>Обновить</button></form>
{% if balance %}<div class="card"><h2>Остатки на {{ at }}</h2><div class="table"><table>{% for r in balance %}<tr><td>{{ r.name }}</td><td class="num"><b>{{ r.amount }}</b></td></tr>{% endfor %}</table></div></div>{% elif not err %}<div class="card empty">Нет данных по остаткам за выбранную дату.</div>{% endif %}
<div class="card"><h2>Движения по счетам</h2><form method="get" class="row"><input type="hidden" name="tab" value="overview"><input type="hidden" name="at" value="{{ at }}"><label>Счёт<select name="account"><option value="">Все счета</option>{% for a in accounts %}<option value="{{ a.id }}" {{ 'selected' if a.id==selected_account }}>{{ a.name }}</option>{% endfor %}</select></label><button>Показать</button></form>
{% if postings %}<div class="table"><table><tr><th>Дата</th><th>Счёт</th><th>Операция</th><th>Статья</th><th class="num">Сумма</th></tr>{% for r in postings %}<tr><td>{{ r.date }}</td><td>{{ r.account }}</td><td>{{ r.name }}</td><td>{{ r.category }}</td><td class="num">{{ r.amount }}</td></tr>{% endfor %}</table></div>{% elif not err %}<p class="muted">За выбранный период движений нет.</p>{% endif %}</div>
{% elif cur == 'accounts' %}
<div class="card"><h2>Создать финансовый счёт</h2><form method="post" action="/finance/account/create">{{ csrf() }}
<label>Название<input name="name" required maxlength="120"></label><label>Описание<input name="description" maxlength="250"></label>
<label>Тип счёта iiko<input name="type" required placeholder="Например, cash"></label>
<label>Дата начального остатка<input type="date" name="startBalanceDate" value="{{ today }}" required></label><label>Начальный остаток<input name="startBalanceSum" type="number" step="0.01" value="0" required></label><button class="btn full">Создать счёт в iiko</button></form></div>
{% endif %}
{% if cur == 'chart' %}
<div class="card"><h2>Добавить статью расходов в ОПиУ</h2>
<p class="muted">Новая статья появится в плане счетов iiko в разделе «Расходы» отчёта о прибылях и убытках.</p>
<form method="post" action="/finance/chart/create">{{ csrf() }}
<label>Название статьи<input name="name" required maxlength="120" placeholder="Например, Реклама"></label>
<label>Код счёта <span class="muted">(необязательно)</span><input name="code" maxlength="30" placeholder="Например, 6.07"></label>
<label>Родительская статья <span class="muted">(необязательно)</span><select name="parent_id"><option value="">Без родительской статьи</option>{% for a in chart_parent_accounts %}<option value="{{ a.id }}">{{ a.name }}{% if a.code %} · {{ a.code }}{% endif %}</option>{% endfor %}</select></label>
<label>Описание <span class="muted">(необязательно)</span><input name="description" maxlength="250"></label>
<label>Тип счёта<input value="Расходы · EXPENSES" readonly></label>
<button class="btn full" style="margin-top:12px">Создать статью в iiko</button></form></div>
{% endif %}
{% if cur in ('chart','accounts','categories') %}<form method="get" class="card"><input type="hidden" name="tab" value="{{ cur }}"><label>Поиск<input name="q" value="{{ q }}" placeholder="Название или код" type="search"></label></form>
<div class="card list">{% for r in rows %}<div class="li"><div style="min-width:0"><b>{{ r.name }}</b><br><small class="muted">{{ r.code }}{% if r.parent %} · {{ r.parent }}{% endif %}</small></div>{% if r.type %}<span class="pill">{{ r.type }}</span>{% endif %}</div>{% else %}<div class="empty">Ничего не найдено.</div>{% endfor %}</div>{% endif %}
<details class="card"><summary>Ответ iiko API</summary><pre style="overflow:auto;font-size:12px;white-space:pre-wrap">{{ raw }}</pre></details>"""


def register(app):
    @app.get("/finance")
    def finance_page():
        tab = request.args.get("tab", "overview")
        tab = tab if tab in dict(TABS) else "overview"
        q = request.args.get("q", "").strip().lower()
        today = date.today().isoformat()
        from zoneinfo import ZoneInfo
        from datetime import datetime as dt
        datetime_local = dt.now(ZoneInfo("Asia/Almaty")).strftime("%Y-%m-%dT%H:%M")
        at = request.args.get("at", today)
        dfrom = request.args.get("from", (date.today() - timedelta(days=30)).isoformat())
        dto = request.args.get("to", today)
        err, rows, balance, postings, raw = None, [], [], [], ""
        chart_accounts = []
        chart_parent_accounts = []
        supplier_list, service_list, money_list = [], [], []
        expense_requests = []
        accounts = []
        selected_account = request.args.get("account", "")
        try:
            if tab in ("overview", "accounts"):
                accounts = load("accounts")
            if tab == "expenses":
                chart_accounts = expense_accounts()
                supplier_list, service_list, money_list = suppliers(), services(), money_accounts()
                import db
                expense_requests = db.q("SELECT * FROM finance_expense_requests ORDER BY occurred_at DESC LIMIT 100")
            if tab == "overview":
                oid = org_id()
                bal = iiko_cloud.finance_balance(oid, at)
                balance = [{"name": pick(x, ("accountName", "name", "account", "title")) or "Счёт",
                            "amount": pick(x, ("balance", "sum", "amount", "balanceSum")) or "0"}
                           for x in list_rows(bal)]
                mov = iiko_cloud.finance_postings(oid, dfrom, dto, selected_account or None)
                postings = [{"date": pick(x, ("date", "operationDate", "createdAt")),
                             "account": pick(x, ("accountName", "account", "accountTitle")),
                             "name": pick(x, ("name", "operation", "documentName", "comment")),
                             "category": pick(x, ("cashFlowCategoryName", "categoryName", "cashFlowCategory")),
                             "amount": pick(x, ("sum", "amount", "amountIn", "amountOut"))}
                            for x in list_rows(mov)]
                raw = json.dumps({"balance": bal, "postings": mov}, ensure_ascii=False, indent=2)[:12000]
            elif tab in ("chart", "accounts", "categories"):
                items = load(tab)
                if tab == "chart":
                    chart_parent_accounts = [
                        {"id": pick(i, ("id",)), "name": pick(i, ("name", "title")) or "(без названия)",
                         "code": pick(i, ("code",))}
                        for i in items
                        if is_expense_account(i) and pick(i, ("id",))
                    ]
                names = {pick(i, ("id",)): pick(i, ("name", "title")) for i in items}
                rows = [{"name": pick(i, ("name", "title")) or "(без названия)",
                         "code": pick(i, ("code", "number", "num")),
                         "type": pick(i, ("accountType", "type", "kind", "category")),
                         "parent": names.get(pick(i, ("parentId", "parentAccountId", "parent", "groupId")), "")}
                        for i in items]
                if q:
                    rows = [r for r in rows if q in (r["name"] + " " + r["code"]).lower()]
                raw = json.dumps(items[:5], ensure_ascii=False, indent=2)[:5000]
        except Exception as exc:
            err = "Ошибка iiko Cloud: " + ui.scrub(exc)[:500]
            print("FINANCE error", tab, ui.scrub(exc)[:300], flush=True)
        return ui.render(PAGE(), "finance", "Финансы", ftabs=TABS, cur=tab, q=request.args.get("q", ""),
                         err=err, rows=rows, balance=balance, postings=postings, accounts=accounts,
                         selected_account=selected_account, at=at, dfrom=dfrom, dto=dto, today=today, datetime_local=datetime_local, raw=raw, chart_accounts=chart_accounts,
                         supplier_list=supplier_list, service_list=service_list, money_list=money_list, expense_requests=expense_requests,
                         chart_parent_accounts=chart_parent_accounts)

    @app.post("/finance/account/create")
    def finance_account_create():
        ui.check_csrf()
        from datetime import date as date_type
        f = request.form
        try:
            name = f.get("name", "").strip()
            kind = f.get("type", "")
            start_date = f.get("startBalanceDate", "")
            amount = float(f.get("startBalanceSum", ""))
            if not name or not kind or amount < 0:
                raise ValueError("Проверьте название, тип и начальный остаток.")
            date_type.fromisoformat(start_date)
            result = iiko_cloud.finance_write("accounts", "create", {
                "name": name, "description": f.get("description", "").strip(),
                "type": kind, "startBalanceDate": start_date, "startBalanceSum": amount,
            })
            _cache.pop("accounts", None)
            db_details = {"name": name, "type": kind, "startBalanceSum": amount, "result": result}
            import db
            db.audit("admin", "Создан финансовый счёт iiko", "finance", "", db_details)
            ui.flash("ok", "Финансовый счёт создан в iiko.")
        except Exception as exc:
            ui.flash("err", "Не удалось создать счёт: " + ui.scrub(exc)[:350])
        return redirect("/finance?tab=accounts")

    @app.post("/finance/chart/create")
    def finance_chart_create():
        ui.check_csrf()
        from datetime import datetime as dt
        from zoneinfo import ZoneInfo
        import db
        f = request.form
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
                ui.flash("err", "Запрос отправлен в iiko, но новая статья пока не появилась в списке. Обновите план счетов перед повторной отправкой.")
            else:
                ui.flash("ok", f"Статья «{name}» создана в плане счетов iiko.")
        except Exception as exc:
            ui.flash("err", "Не удалось создать статью: " + ui.scrub(exc)[:450])
        return redirect("/finance?tab=chart")

    @app.post("/finance/expense/create")
    def finance_expense_create():
        ui.check_csrf()
        from datetime import datetime as dt
        from zoneinfo import ZoneInfo
        import db
        f = request.form
        try:
            when = dt.strptime(f.get("occurred_at", "").strip(), "%Y-%m-%dT%H:%M").replace(tzinfo=ZoneInfo("Asia/Almaty"))
            amount = round(float(f.get("amount", "")), 2)
            vat = round(float(f.get("vat", "0") or 0), 2)
            if not 0 < amount < 1e11 or not 0 <= vat < 100:
                raise ValueError("Проверьте сумму и НДС.")
            chosen = {}
            for field, items, label in (("supplier_id", suppliers(), "поставщика"), ("service_id", services(), "услугу"),
                                        ("expense_account_id", named(expense_accounts()), "статью расхода")):
                value = f.get(field, "").strip()
                chosen[field] = next((i for i in items if i["id"] == value), None)
                if not chosen[field]:
                    raise ValueError(f"Выберите {label} из списка.")
            supplier, service, account = chosen["supplier_id"], chosen["service_id"], chosen["expense_account_id"]
            comment = f.get("comment", "").strip()[:500]
            oid = org_id()
            result = iiko_cloud.post("/api/finance/v1/incoming_service/create", service_act(
                oid, when, supplier["id"], service["id"], account["id"], amount, vat, comment, f.get("number", "").strip()[:50]))
            result = result if isinstance(result, dict) else {}
            document = result.get("documentId")
            if not document:
                raise ValueError("iiko не создал акт: " + str(result.get("message") or "без объяснения")[:200])
            request_id = db.uid()
            db.ex(
                """INSERT INTO finance_expense_requests
                   (id, organization_id, occurred_at, financial_account_id, financial_account_name,
                    expense_account_id, expense_account_name, amount, comment, usr, status, created_at)
                   VALUES (:id, :org, :occurred, :faid, :faname, :eaid, :eaname, :amount, :comment, :usr, :status, :created)""",
                id=request_id, org=oid, occurred=when.isoformat(timespec="minutes"),
                faid=supplier["id"], faname=supplier["name"], eaid=account["id"], eaname=account["name"],
                amount=amount, comment=comment, usr=tenant.user(), status="iiko_draft", created=db.now(),
            )
            db.audit(tenant.user(), "Создан акт приёма услуг в iiko (не проведён)", "incoming_service", document,
                     {"номер": result.get("documentNumber"), "поставщик": supplier["name"], "статья": account["name"], "сумма": amount})
            number = result.get("documentNumber")
            ui.flash("ok", f"Акт{' № ' + str(number) if number else ''} создан в iiko. Проверьте и проведите его в iikoOffice.")
        except Exception as exc:
            ui.flash("err", "Не удалось создать расход: " + ui.scrub(exc)[:450])
        return redirect("/finance?tab=expenses")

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
            db.ex(
                """INSERT INTO finance_expense_requests
                   (id, organization_id, occurred_at, financial_account_id, financial_account_name,
                    expense_account_id, expense_account_name, amount, comment, usr, status, created_at)
                   VALUES (:id, '', :occurred, :faid, :faname, :eaid, :eaname, :amount, :comment, :usr, 'saved_local_only', :created)""",
                id=db.uid(), occurred=when.isoformat(timespec="minutes"), faid=source["id"], faname=source["name"],
                eaid=article["id"], eaname=article["name"], amount=amount,
                comment=f.get("comment", "").strip()[:500], usr=tenant.user(), created=db.now(),
            )
            ui.flash("ok", "Расход записан на сайте. В iiko его ещё нет.")
        except Exception as exc:
            ui.flash("err", "Не удалось сохранить расход: " + ui.scrub(exc)[:300])
        return redirect("/finance?tab=expenses")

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
        db.audit(tenant.user(), "Расход: " + {"done": "отмечен внесённым вручную", "undo": "отметка снята"}.get(action, "удалён"), "expense", eid)
        return redirect("/finance?tab=expenses")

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
                          float(r["amount"]), r["comment"], "нет" if r["status"] == "saved_local_only" else "да"])
            if str(sheet.cell(sheet.max_row, 5).value or "").startswith("="):
                sheet.cell(sheet.max_row, 5).data_type = "s"  # комментарий не должен стать формулой
        for col, width in zip("ABCDEF", (18, 24, 30, 14, 40, 16)):
            sheet.column_dimensions[col].width = width
        out = io.BytesIO()
        book.save(out)
        out.seek(0)
        return send_file(out, as_attachment=True, download_name="расходы.xlsx")
