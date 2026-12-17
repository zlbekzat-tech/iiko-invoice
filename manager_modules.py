"""Manager workspaces: live iiko sales analytics and cash-shift register."""
from datetime import date
from flask import render_template_string, request


ANALYTICS_PAGE = """<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>COSTERA · Аналитика</title><style>
*{box-sizing:border-box}body{margin:0;background:#f3f6f8;color:#142b43;font:14px/1.5 Inter,system-ui,sans-serif}.wrap{max-width:1180px;margin:auto;padding:22px 16px 55px}.back{color:#118f8a;text-decoration:none;font-weight:700}h1{font-size:32px;letter-spacing:-.04em;margin:22px 0 3px;text-align:center}.muted{color:#77869a}.grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin:18px 0}.metric,.card{background:white;border:1px solid #e3eaf0;border-radius:18px;padding:19px;box-shadow:0 8px 26px #142b4a08}.metric small{color:#77869a}.metric strong{display:block;font-size:24px;letter-spacing:-.04em;margin-top:7px}.card{margin:14px 0}.card h2{font-size:16px;margin:0 0 14px}.row{display:flex;gap:9px;flex-wrap:wrap;align-items:end}.field{flex:1;min-width:160px}label{display:block;font-size:12px;color:#667085;margin:0 0 5px}input,select{width:100%;padding:10px;border:1px solid #d8e3e9;border-radius:9px;font:inherit;background:white}button{border:0;background:#118f8a;color:white;padding:11px 16px;border-radius:11px;font-weight:750;cursor:pointer;box-shadow:0 5px 12px #118f8a22;transition:.18s}button:hover{transform:translateY(-1px);filter:brightness(.96)}.table{overflow:auto}table{border-collapse:collapse;width:100%;min-width:600px}th,td{text-align:left;padding:10px 8px;border-bottom:1px solid #edf0f4}th{font-size:11px;text-transform:uppercase;color:#77869a}td{font-size:13px}.empty{color:#77869a}.err{padding:12px;background:#fff1f0;color:#912018;border-radius:10px;margin:12px 0}.barline{display:grid;grid-template-columns:100px 1fr 125px;gap:10px;align-items:center;margin:10px 0;font-size:13px}.bartrack{height:11px;background:#eef1f6;border-radius:20px;overflow:hidden}.bar{height:100%;background:#118f8a;border-radius:20px;min-width:2px}.right{text-align:right;font-variant-numeric:tabular-nums}@media(max-width:800px){.grid{grid-template-columns:repeat(2,minmax(0,1fr))}}@media(max-width:560px){.grid{grid-template-columns:1fr}.wrap{padding:18px 12px}.barline{grid-template-columns:72px 1fr 95px;gap:6px;font-size:12px}}
.brand-lockup{display:inline-flex;align-items:center;gap:11px;text-decoration:none;color:#172b3d}.brand-mark{display:inline-grid;place-items:center;width:42px;height:42px;padding:7px;border-radius:13px;background:#102536;box-shadow:0 5px 16px #1025361c}.brand-mark svg{width:100%;height:100%;display:block}.brand-name{font-size:21px;font-weight:850;letter-spacing:.075em}.site-head{display:flex;align-items:center;justify-content:space-between;gap:18px;padding:13px 17px;margin:10px 0 28px;background:#fff;border:1px solid #e4eaf0;border-radius:17px;box-shadow:0 8px 24px #1025360a}.site-head nav{display:flex;gap:18px;align-items:center;flex-wrap:wrap}.site-head nav a{color:#526779;text-decoration:none;font-size:13px;font-weight:650}button{background:#0e9e95!important;border-radius:10px!important;box-shadow:0 5px 13px #0e9e9520}input,select,textarea{border-radius:10px!important;border-color:#dce5e9!important}.card,.metric{box-shadow:0 8px 26px #10253608!important;border-radius:17px!important;border-color:#e3eaee!important}@media(max-width:620px){.site-head{align-items:flex-start;flex-direction:column}.brand-name{font-size:19px}}</style></head><body><main class="wrap"><header class="site-head"><div class="brand-lockup"><span class="brand-mark"><svg viewBox="0 0 64 64" aria-hidden="true"><path d="M32 4 55 18 32 32 9 18Z" fill="#F7FAFC"/><path d="m9 24 23 14 23-14v12L32 50 9 36Z" fill="#16B6A7"/><path d="m9 42 23 14 23-14v9L32 64 9 51Z" fill="#F7FAFC"/></svg></span><span class="brand-name">COSTERA</span></div><nav><a href="/manager">Кабинет</a><a href="/finance">Финансы</a><a href="/invoices">Накладные</a></nav></header><a class="back" href="/manager">← Кабинет</a><div style="text-align:center;margin:7px 0 18px"><div class="brand-lockup"><span class="brand-mark"><svg viewBox="0 0 64 64" aria-hidden="true"><path d="M32 4 55 18 32 32 9 18Z" fill="#F7FAFC"/><path d="m9 24 23 14 23-14v12L32 50 9 36Z" fill="#16B6A7"/><path d="m9 42 23 14 23-14v9L32 64 9 51Z" fill="#F7FAFC"/></svg></span><span class="brand-name">COSTERA</span></div></div><h1>Аналитика продаж</h1><p class="muted">Реальные данные OLAP из iiko. Удалённые позиции и заказы исключаются, если поля доступны в схеме.</p>
{% if error %}<div class="err">{{ error }}</div>{% endif %}
<form class="card row" method="get"><div class="field"><label>Организация</label><select name="org">{% for o in organizations %}<option value="{{ o.id }}" {% if o.id == org_id %}selected{% endif %}>{{ o.name }}</option>{% endfor %}</select></div><div class="field"><label>С даты</label><input type="date" name="from" value="{{ date_from }}"></div><div class="field"><label>По дату</label><input type="date" name="to" value="{{ date_to }}"></div><button>Показать</button></form>
{% if loaded %}<div class="grid"><div class="metric"><small>Выручка</small><strong>{{ revenue_text }}</strong></div><div class="metric"><small>Количество блюд</small><strong>{{ quantity_text }}</strong></div><div class="metric"><small>{{ count_label }}</small><strong>{{ count_text }}</strong></div><div class="metric"><small>{{ average_label }}</small><strong>{{ average_text }}</strong></div></div>
<section class="card"><h2>Выручка по дням</h2>{% if daily %}{% for row in daily %}<div class="barline"><span>{{ row.label }}</span><div class="bartrack"><div class="bar" style="width:{{ row.width }}%"></div></div><span class="right">{{ row.value_text }}</span></div>{% endfor %}{% else %}<p class="empty">За выбранный период iiko не вернул строк.</p>{% endif %}</section>
<section class="card"><h2>Популярные позиции по выручке</h2>{% if top %}<div class="table"><table><tr><th>Позиция</th><th class="right">Продано</th><th class="right">Выручка</th></tr>{% for row in top %}<tr><td>{{ row.name }}</td><td class="right">{{ row.quantity_text }}</td><td class="right">{{ row.revenue_text }}</td></tr>{% endfor %}</table></div>{% else %}<p class="empty">Нет данных по позициям или поле номенклатуры недоступно.</p>{% endif %}</section>{% endif %}
</main></body></html>"""


CASH_SHIFTS_PAGE = """<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>COSTERA · Кассовые смены</title><style>
*{box-sizing:border-box}body{margin:0;background:#f3f6f8;color:#142b43;font:14px/1.5 Inter,system-ui,sans-serif}.wrap{max-width:1200px;margin:auto;padding:22px 16px 55px}.back{color:#118f8a;text-decoration:none;font-weight:700}h1{font-size:32px;letter-spacing:-.04em;margin:22px 0 3px}.muted{color:#77869a}.card{background:white;border:1px solid #e3eaf0;border-radius:16px;padding:17px;margin:14px 0}.row{display:flex;gap:9px;flex-wrap:wrap;align-items:end}.field{flex:1;min-width:150px}label{display:block;font-size:12px;color:#667085;margin:0 0 5px}input,select{width:100%;padding:10px;border:1px solid #d8e3e9;border-radius:9px;font:inherit;background:white}button{border:0;background:#118f8a;color:white;padding:10px 14px;border-radius:9px;font-weight:700;cursor:pointer}.table{overflow:auto}table{border-collapse:collapse;width:100%;min-width:980px}th,td{text-align:left;padding:10px 8px;border-bottom:1px solid #edf0f4;vertical-align:middle}th{font-size:11px;text-transform:uppercase;color:#77869a}td{font-size:13px}.num{text-align:right;font-variant-numeric:tabular-nums}.link{color:#118f8a;text-decoration:none;font-weight:700}.err{padding:12px;background:#fff1f0;color:#912018;border-radius:10px;margin:12px 0}.empty{color:#77869a}.pill{display:inline-block;padding:4px 8px;border-radius:20px;background:#e7f5f3;color:#118f8a;font-size:11px;font-weight:700}@media(max-width:600px){.wrap{padding:18px 12px}}
</style></head><body><main class="wrap"><a class="back" href="/manager">← Кабинет</a><div style="text-align:center;margin:7px 0 18px"><div class="brand-lockup"><span class="brand-mark"><svg viewBox="0 0 64 64" aria-hidden="true"><path d="M32 4 55 18 32 32 9 18Z" fill="#F7FAFC"/><path d="m9 24 23 14 23-14v12L32 50 9 36Z" fill="#16B6A7"/><path d="m9 42 23 14 23-14v9L32 64 9 51Z" fill="#F7FAFC"/></svg></span><span class="brand-name">COSTERA</span></div></div><h1>Кассовые смены</h1><p class="muted">Данные iikoServer. Просмотр не создаёт документы приёма и не меняет данные.</p>
{% if error %}<div class="err">{{ error }}</div>{% endif %}
<form class="card row" method="get"><div class="field"><label>С даты</label><input type="date" name="from" value="{{ date_from }}"></div><div class="field"><label>По дату</label><input type="date" name="to" value="{{ date_to }}"></div><div class="field"><label>Статус</label><select name="status">{% for value,label in statuses %}<option value="{{ value }}" {% if status == value %}selected{% endif %}>{{ label }}</option>{% endfor %}</select></div><button>Показать смены</button></form>
{% if loaded %}<section class="card"><p class="muted">Найдено смен: <b>{{ shifts|length }}</b></p>{% if shifts %}<div class="table"><table><tr><th>Смена</th><th>Открыта</th><th>Закрыта</th><th>Ответственный</th><th>Точка</th><th>Наличные</th><th>Карта</th><th>Кредит</th><th>Остаток</th><th>Разница</th><th>Статус</th></tr>{% for s in shifts %}<tr><td><a class="link" href="/cash-shifts/{{ s.id }}?from={{ date_from }}&to={{ date_to }}&status={{ status }}">№{{ s.sessionNumber or s.fiscalNumber or "—" }}</a></td><td>{{ s.openDate or "—" }}</td><td>{{ s.closeDate or "Открыта" }}</td><td>{{ s.responsibleUser or s.managerId or "—" }}</td><td>{{ s.pointOfSale or "—" }}</td><td class="num">{{ s.salesCash if s.salesCash is not none else "—" }}</td><td class="num">{{ s.salesCard if s.salesCard is not none else "—" }}</td><td class="num">{{ s.salesCredit if s.salesCredit is not none else "—" }}</td><td class="num">{{ s.cashRemain if s.cashRemain is not none else "—" }}</td><td class="num">{{ s.cashDiff if s.cashDiff is not none else "—" }}</td><td><span class="pill">{{ s.sessionStatus or "—" }}</span></td></tr>{% endfor %}</table></div>{% else %}<p class="empty">iiko не вернул кассовые смены за этот период.</p>{% endif %}</section>{% endif %}
</main></body></html>"""


CASH_SHIFT_DETAIL_PAGE = """<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>COSTERA · Смена</title><style>
*{box-sizing:border-box}body{margin:0;background:#f3f6f8;color:#142b43;font:14px/1.5 Inter,system-ui,sans-serif}.wrap{max-width:950px;margin:auto;padding:22px 16px 55px}.back{color:#118f8a;text-decoration:none;font-weight:700}h1{font-size:30px;margin:22px 0 4px;text-align:center}.muted{color:#77869a}.card{background:white;border:1px solid #e3eaf0;border-radius:16px;padding:17px;margin:14px 0}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}.item{padding:9px 0;border-bottom:1px solid #edf0f4}.item small{display:block;color:#77869a}.item b{font-size:16px}.err{padding:12px;background:#fff1f0;color:#912018;border-radius:10px;margin:12px 0}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px;background:#f7f8fb;padding:12px;border-radius:10px}@media(max-width:600px){.wrap{padding:18px 12px}.grid{grid-template-columns:1fr}}
</style></head><body><main class="wrap"><a class="back" href="/cash-shifts?from={{ date_from }}&to={{ date_to }}&status={{ status }}">← К списку смен</a><div style="text-align:center;margin:7px 0 18px"><div class="brand-lockup"><span class="brand-mark"><svg viewBox="0 0 64 64" aria-hidden="true"><path d="M32 4 55 18 32 32 9 18Z" fill="#F7FAFC"/><path d="m9 24 23 14 23-14v12L32 50 9 36Z" fill="#16B6A7"/><path d="m9 42 23 14 23-14v9L32 64 9 51Z" fill="#F7FAFC"/></svg></span><span class="brand-name">COSTERA</span></div></div><h1>Кассовая смена №{{ shift.sessionNumber or shift.fiscalNumber or "—" }}</h1><p class="muted">{{ shift.pointOfSale or "Касса" }} · {{ shift.openDate or "—" }}</p>{% if error %}<div class="err">{{ error }}</div>{% endif %}
<section class="card"><div class="grid">{% for label,value in fields %}<div class="item"><small>{{ label }}</small><b>{{ value if value is not none and value != "" else "—" }}</b></div>{% endfor %}</div></section>
<section class="card"><h2>Платежи и внесения / изъятия</h2>{% if payments %}<pre>{{ payments|tojson(indent=2) }}</pre>{% else %}<p class="muted">Детализация платежей не вернулась от iiko.</p>{% endif %}</section></main></body></html>"""


def _money(value):
    try:
        return float(str(value).replace(" ", "").replace(",", "."))
    except (TypeError, ValueError):
        return 0.0



def _short_id(value):
    """Render UUIDs as readable short identifiers, without losing ordinary names."""
    if value is None:
        return ""
    text = str(value).strip()
    if len(text) == 36 and text.count("-") == 4:
        return text[:8].upper()
    return text


def _extract_rows(data, keys=("data", "rows", "items")):
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in keys:
            if isinstance(data.get(key), list):
                return data[key]
    return []


def register_manager_routes(app, core, iiko_cloud):
    def cash_shifts():
        date_from = request.args.get("from") or date.today().isoformat()
        date_to = request.args.get("to") or date.today().isoformat()
        status = request.args.get("status") or "ANY"
        statuses = [("ANY", "Все"), ("OPEN", "Открытые"), ("CLOSED", "Закрытые")]
        shifts, error, loaded = [], None, False
        try:
            # Status is mandatory for this iikoServer endpoint.
            with core.Iiko() as iiko:
                raw = iiko.get("/api/v2/cashshifts/list",
                               openDateFrom=date_from, openDateTo=date_to,
                               status=status).json()
            shifts = _extract_rows(raw, ("cashShifts", "items", "data"))
            for item in shifts:
                if isinstance(item, dict):
                    item["responsibleDisplay"] = _short_id(item.get("responsibleUser") or item.get("managerId")) or "Не указан"
                    item["sessionStatus"] = {"ACCEPTED": "Принята", "UNACCEPTED": "Не принята", "OPEN": "Открыта"}.get(item.get("sessionStatus"), item.get("sessionStatus"))
            loaded = True
        except Exception as e:
            error = f"Не удалось получить кассовые смены из iikoServer: {e}"
        return render_template_string(CASH_SHIFTS_PAGE, shifts=shifts, error=error,
                                      loaded=loaded, date_from=date_from, date_to=date_to,
                                      status=status, statuses=statuses)

    def cash_shift_detail(session_id):
        date_from = request.args.get("from") or date.today().isoformat()
        date_to = request.args.get("to") or date.today().isoformat()
        status = request.args.get("status") or "ANY"
        shift, payments, error = {}, {}, None
        try:
            with core.Iiko() as iiko:
                shift = iiko.get(f"/api/v2/cashshifts/byId/{session_id}").json()
                try:
                    payments = iiko.get(f"/api/v2/cashshifts/payments/list/{session_id}",
                                        hideAccepted="false").json()
                except Exception:
                    payments = {}
        except Exception as e:
            error = f"Не удалось загрузить смену: {e}"
        fields = [
            ("Открыта", shift.get("openDate")), ("Закрыта", shift.get("closeDate")),
            ("Ответственный", shift.get("responsibleUser") or shift.get("managerId")),
            ("Статус", shift.get("sessionStatus")), ("Продажи наличными", shift.get("salesCash")),
            ("Продажи картой", shift.get("salesCard")), ("Продажи в кредит", shift.get("salesCredit")),
            ("Внесения", shift.get("payIn")), ("Изъятия", shift.get("payOut")),
            ("Остаток кассы", shift.get("cashRemain")), ("Расхождение", shift.get("cashDiff")),
        ]
        return render_template_string(CASH_SHIFT_DETAIL_PAGE, shift=shift, payments=payments,
                                      fields=fields, error=error, date_from=date_from,
                                      date_to=date_to, status=status)

    def analytics():
        date_from = request.args.get("from") or date.today().replace(day=1).isoformat()
        date_to = request.args.get("to") or date.today().isoformat()
        organizations, org_id = [], request.args.get("org") or ""
        error, loaded = None, False
        daily, top = [], []
        revenue = quantity = count_total = None
        count_label, average_label = "Заказы / гости", "Средний чек"
        try:
            organizations = iiko_cloud.organizations()
            if not organizations:
                raise RuntimeError("iiko Cloud не вернул доступные организации.")
            org_ids = {str(o.get("id")) for o in organizations if o.get("id")}
            if not org_id or org_id not in org_ids:
                org_id = str(organizations[0].get("id"))
            columns = iiko_cloud.olap_columns("SALES")
            available = {x.get("name"): x for x in columns if isinstance(x, dict) and x.get("name")}
            revenue_field = next((n for n in ("DishDiscountSumInt", "DishSumInt") if n in available and available[n].get("canAggregate")), None)
            quantity_field = next((n for n in ("DishAmountInt",) if n in available and available[n].get("canAggregate")), None)
            count_field = next((n for n in ("UniqOrderId", "OrderCount", "OrderNum", "GuestCount") if n in available and available[n].get("canAggregate")), None)
            if not revenue_field:
                raise RuntimeError("В схеме OLAP нет доступного показателя выручки.")
            if "OpenDate.Typed" not in available or not available["OpenDate.Typed"].get("canGroup"):
                raise RuntimeError("В схеме OLAP нет группировки по дате.")
            daily_fields = [revenue_field] + ([quantity_field] if quantity_field else []) + ([count_field] if count_field else [])
            raw_daily = iiko_cloud.olap_sales_report(org_id, date_from, date_to, ["OpenDate.Typed"], daily_fields, columns)
            raw_top = []
            if "DishName" in available and available["DishName"].get("canGroup"):
                top_fields = [revenue_field] + ([quantity_field] if quantity_field else [])
                raw_top = iiko_cloud.olap_sales_report(org_id, date_from, date_to, ["DishName"], top_fields, columns)
            revenue = sum(_money(x.get(revenue_field)) for x in raw_daily)
            quantity = sum(_money(x.get(quantity_field)) for x in raw_daily) if quantity_field else None
            count_total = sum(_money(x.get(count_field)) for x in raw_daily) if count_field else None
            count_label = "Гости" if count_field == "GuestCount" else "Заказы" if count_field else "Количество чеков"
            average = revenue / count_total if count_total else None
            max_day = max((_money(x.get(revenue_field)) for x in raw_daily), default=0)
            for row in sorted(raw_daily, key=lambda x: str(x.get("OpenDate.Typed", ""))):
                val = _money(row.get(revenue_field))
                label = str(row.get("OpenDate.Typed") or "—")
                if "T" in label:
                    label = label.split("T")[0]
                daily.append({"label": label, "value_text": f"{val:,.0f}".replace(",", " "),
                              "width": round(val / max_day * 100, 1) if max_day else 0})
            top = [{"name": str(x.get("DishName") or "Без названия"),
                    "quantity_text": f"{_money(x.get(quantity_field)):,.2f}".replace(",", " ") if quantity_field else "—",
                    "revenue_text": f"{_money(x.get(revenue_field)):,.0f}".replace(",", " ")}
                   for x in sorted(raw_top, key=lambda x: _money(x.get(revenue_field)), reverse=True)[:20]]
            loaded = True
            revenue_text = f"{revenue:,.0f} ₸".replace(",", " ")
            quantity_text = f"{quantity:,.2f}".replace(",", " ") if quantity is not None else "—"
            count_text = f"{count_total:,.0f}".replace(",", " ") if count_total is not None else "—"
            average_label = "Средний чек" if count_field and count_field != "GuestCount" else "Выручка на гостя" if count_field == "GuestCount" else "Средний чек недоступен"
            average_text = f"{average:,.0f} ₸".replace(",", " ") if average is not None else "—"
        except Exception as e:
            error = f"Не удалось построить аналитику iiko: {e}"
            revenue_text = quantity_text = count_text = average_text = "—"
            average_label = "Средний чек"
        return render_template_string(ANALYTICS_PAGE, organizations=organizations, org_id=org_id,
                                      date_from=date_from, date_to=date_to, error=error, loaded=loaded,
                                      daily=daily, top=top, revenue_text=revenue_text,
                                      quantity_text=quantity_text, count_text=count_text,
                                      count_label=count_label, average_label=average_label,
                                      average_text=average_text)

    app.add_url_rule("/cash-shifts", endpoint="manager_cash_shifts", view_func=cash_shifts, methods=["GET"])
    app.add_url_rule("/cash-shifts/<session_id>", endpoint="manager_cash_shift_detail", view_func=cash_shift_detail, methods=["GET"])
    app.add_url_rule("/analytics", endpoint="manager_analytics", view_func=analytics, methods=["GET"])
