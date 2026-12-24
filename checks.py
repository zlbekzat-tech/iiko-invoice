"""Выгрузка чеков и безналичных операций iiko за день в Excel. Только чтение."""
import io
from datetime import date

import requests
from flask import Response, request

import shifts
import ui

# Берутся только те поля, что есть в OLAP этого сервера.
GROUPS = ["OrderNum", "FiscalChequeNumber", "OpenTime", "CloseTime", "PayTypes", "Storned", "OrderDeleted",
          "CashRegisterName", "SessionNum", "Cashier", "OrderWaiter.Name", "OrderComment"]
DISH = ["OrderNum", "CloseTime", "DishName", "Storned", "DeletedWithWriteoff"]
SUMS = ["DishDiscountSumInt", "DishAmountInt"]

PAGE = """<div class="ph"><h1>Чеки за день</h1></div>
{% if err %}<div class="note err">{{ err }}</div>{% endif %}
<form class="card" method="get" action="/checks.xlsx"><label>Дата<input type="date" name="date" value="{{ day }}" required></label>
<button class="full btn" style="margin-top:16px" type="submit">Скачать в Excel</button></form>"""


def olap(iiko, columns, groups, day):
    body = {"reportType": "SALES", "buildSummary": "false", "groupByColFields": [],
            "groupByRowFields": [g for g in groups if g in columns], "aggregateFields": [s for s in SUMS if s in columns],
            "filters": {"OpenDate.Typed": {"filterType": "DateRange", "periodType": "CUSTOM", "from": day, "to": day,
                                           "includeLow": "true", "includeHigh": "true"}}}
    r = requests.post(f"{iiko.url}/api/v2/reports/olap", params={"key": iiko.key}, json=body, verify=iiko.verify, timeout=120)
    if not r.ok:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
    names = body["groupByRowFields"] + body["aggregateFields"]
    titles = [columns[n].get("name") or n for n in names]
    return titles, [[row.get(n) for n in names] for row in r.json().get("data") or []]


def operations(iiko, day):
    """Все безналичные операции кассовых смен, открытых в этот день (включая отмены)."""
    raw = iiko.get("/api/v2/cashshifts/list", openDateFrom=day, openDateTo=day, status="ANY").json()
    out = []
    for s in shifts.rows_of(raw):
        if str(s.get("openDate") or "")[:10] != day:
            continue
        pays = iiko.get(f"/api/v2/cashshifts/payments/list/{s['id']}", hideAccepted="false").json()
        for p in pays.get("cashlessRecords") or []:
            info = p.get("info") or {}
            amount = p.get("actualSum") if p.get("actualSum") is not None else info.get("sum")
            out.append([s.get("sessionNumber"), info.get("creationDate") or info.get("date"), float(amount or 0),
                        info.get("type"), info.get("paymentTypeId"), info.get("comment") or p.get("editableComment")])
    return ["Смена", "Время", "Сумма", "Тип операции", "ID типа оплаты", "Комментарий"], sorted(out, key=lambda r: str(r[1]))


def workbook(core, day):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    with core.Iiko() as iiko:
        columns = iiko.get("/api/v2/reports/olap/columns", reportType="SALES").json()
        sheets = [("Чеки", olap(iiko, columns, GROUPS, day)), ("Блюда", olap(iiko, columns, DISH, day)),
                  ("Безнал", operations(iiko, day))]
    wb = Workbook()
    wb.remove(wb.active)
    for title, (head, rows) in sheets:
        ws = wb.create_sheet(title)
        ws.append(head)
        for row in rows:
            ws.append(row)
        for row in ws.iter_rows():
            for c in row:
                if c.data_type == "f":  # текст из iiko не должен стать формулой
                    c.data_type = "s"
        for c in ws[1]:
            c.font = Font(bold=True)
        for i in range(len(head)):
            ws.column_dimensions[ws.cell(1, i + 1).column_letter].width = 22
        ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def register(app, core):
    @app.get("/checks")
    def checks_page():
        return ui.render(PAGE, "checks", "Чеки", err=None, day=date.today().isoformat())

    @app.get("/checks.xlsx")
    def checks_xlsx():
        day = request.args.get("date", "")
        try:
            day = date.fromisoformat(day).isoformat()
            data = workbook(core, day)
        except Exception as e:
            return ui.render(PAGE, "checks", "Чеки", err="Не удалось выгрузить: " + ui.scrub(e)[:300], day=day)
        return Response(data, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="checks_{day}.xlsx"'})
