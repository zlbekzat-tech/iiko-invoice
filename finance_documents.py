"""Finance service-document workspace for iiko Cloud API."""
import json
from flask import render_template_string, request, redirect, url_for, flash


PAGE = """<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>COSTERA · Финансовые документы</title><style>
*{box-sizing:border-box}body{margin:0;background:#f3f6f7;color:#172b3d;font:14px/1.5 Inter,system-ui,sans-serif}.wrap{max-width:1150px;margin:auto;padding:22px 16px 55px}.back{color:#0e9e95;text-decoration:none;font-weight:700}h1{font-size:30px;margin:22px 0 4px}.muted{color:#718397}.card{background:white;border:1px solid #e3eaee;border-radius:16px;padding:18px;margin:14px 0}.row{display:flex;gap:10px;align-items:end;flex-wrap:wrap}.field{flex:1;min-width:160px}label{display:block;font-size:12px;color:#667085;margin:0 0 5px}input,select,textarea{width:100%;padding:10px;border:1px solid #dce5e9;border-radius:9px;font:inherit;background:white}textarea{min-height:280px;font:12px/1.5 ui-monospace,monospace}button{border:0;background:#0e9e95;color:white;padding:10px 14px;border-radius:9px;font-weight:700;cursor:pointer}.secondary{background:#e5f5f3;color:#0e9e95}.danger{background:#fff1f0;color:#b42318}.err{padding:12px;background:#fff1f0;color:#912018;border-radius:10px;margin:12px 0}.ok{padding:12px;background:#ecfdf3;color:#116044;border-radius:10px;margin:12px 0}.table{overflow:auto}table{border-collapse:collapse;width:100%;min-width:680px}th,td{text-align:left;padding:10px 8px;border-bottom:1px solid #edf0f4;vertical-align:top}th{font-size:11px;text-transform:uppercase;color:#718397}td{font-size:13px}.actions{display:flex;gap:6px;flex-wrap:wrap}.hint{font-size:12px;color:#718397}@media(max-width:600px){.wrap{padding:18px 12px}}.brand-lockup{display:inline-flex;align-items:center;gap:11px;text-decoration:none;color:#172b3d}.brand-mark{display:inline-grid;place-items:center;width:42px;height:42px;padding:7px;border-radius:13px;background:#102536;box-shadow:0 5px 16px #1025361c}.brand-mark svg{width:100%;height:100%;display:block}.brand-name{font-size:21px;font-weight:850;letter-spacing:.075em}.site-head{display:flex;align-items:center;justify-content:space-between;gap:18px;padding:13px 17px;margin:10px 0 28px;background:#fff;border:1px solid #e4eaf0;border-radius:17px;box-shadow:0 8px 24px #1025360a}.site-head nav{display:flex;gap:18px;align-items:center;flex-wrap:wrap}.site-head nav a{color:#526779;text-decoration:none;font-size:13px;font-weight:650}button{background:#0e9e95!important;border-radius:10px!important;box-shadow:0 5px 13px #0e9e9520}input,select,textarea{border-radius:10px!important;border-color:#dce5e9!important}.card,.metric{box-shadow:0 8px 26px #10253608!important;border-radius:17px!important;border-color:#e3eaee!important}@media(max-width:620px){.site-head{align-items:flex-start;flex-direction:column}.brand-name{font-size:19px}}</style></head><body><main class="wrap"><header class="site-head"><div class="brand-lockup"><span class="brand-mark"><svg viewBox="0 0 64 64" aria-hidden="true"><path d="M32 4 55 18 32 32 9 18Z" fill="#F7FAFC"/><path d="m9 24 23 14 23-14v12L32 50 9 36Z" fill="#16B6A7"/><path d="m9 42 23 14 23-14v9L32 64 9 51Z" fill="#F7FAFC"/></svg></span><span class="brand-name">COSTERA</span></div><nav><a href="/manager">Кабинет</a><a href="/finance">Финансы</a><a href="/cash-shifts">Кассовые смены</a></nav></header>
<a class="back" href="/finance">← Финансы</a><h1>Финансовые документы</h1><p class="muted">Доходы и расходы iiko: создание, изменение, проведение, отмена проведения и отмена документа.</p>
{% for m in messages %}<div class="ok">{{m}}</div>{% endfor %}{% for e in errors %}<div class="err">{{e}}</div>{% endfor %}
<section class="card"><h2>Список документов</h2><form method="post" action="/finance-documents/list" class="row">
<div class="field"><label>Тип</label><select name="kind"><option value="incoming_service" {% if kind=='incoming_service' %}selected{% endif %}>Доход (incoming_service)</option><option value="outgoing_service" {% if kind=='outgoing_service' %}selected{% endif %}>Расход (outgoing_service)</option></select></div>
<div class="field"><label>С даты</label><input type="date" name="from" value="{{date_from}}"></div><div class="field"><label>По дату</label><input type="date" name="to" value="{{date_to}}"></div>
<div class="field"><label>Организация ID</label><input name="organizationId" value="{{org_id}}" placeholder="ID организации"></div><button>Загрузить</button></form>
{% if docs %}<div class="table"><table><tr><th>ID</th><th>Дата</th><th>Номер</th><th>Сумма</th><th>Статус</th><th>Выбрать</th></tr>{% for d in docs %}<tr><td>{{d.id or d.documentId or '—'}}</td><td>{{d.date or d.documentDate or '—'}}</td><td>{{d.number or '—'}}</td><td>{{d.sum or d.amount or '—'}}</td><td>{{d.status or d.state or '—'}}</td><td><form method="post" action="/finance-documents/get"><input type="hidden" name="kind" value="{{kind}}"><input type="hidden" name="id" value="{{d.id or d.documentId or ''}}"><button class="secondary">Открыть</button></form></td></tr>{% endfor %}</table></div>{% elif loaded %}<p class="hint">Документы не найдены. Проверьте период, организацию и права API.</p>{% endif %}</section>
<section class="card"><h2>{% if selected_id %}Документ {{selected_id}}{% else %}Новый документ{% endif %}</h2>
<p class="hint">JSON передаётся в API без подмены полей. Заполните обязательные поля по схеме вашей версии iiko. Пример ниже содержит только организацию, дату, сумму и комментарий, остальные реквизиты добавьте из справочника API.</p>
<form method="post" action="/finance-documents/{{'update' if selected_id else 'create'}}">
<input type="hidden" name="kind" value="{{kind}}"><input type="hidden" name="id" value="{{selected_id}}">
<label>Тело документа JSON</label><textarea name="payload" spellcheck="false">{{payload}}</textarea>
<div class="actions" style="margin-top:12px"><button>{{'Сохранить изменения' if selected_id else 'Создать документ'}}</button></div></form>
{% if selected_id %}<div class="actions" style="margin-top:12px">
{% for action,label,cls in [('post','Провести',''),('unpost','Отменить проведение','secondary'),('cancel','Отменить документ','danger')] %}
<form method="post" action="/finance-documents/action"><input type="hidden" name="kind" value="{{kind}}"><input type="hidden" name="id" value="{{selected_id}}"><input type="hidden" name="action" value="{{action}}"><button class="{{cls}}" onclick="return confirm('Подтвердить действие: {{label}}?')">{{label}}</button></form>{% endfor %}
</div>{% endif %}
</section>
{% if response %}<section class="card"><h2>Ответ iiko</h2><pre>{{response}}</pre></section>{% endif %}
</main></body></html>"""


def register_finance_document_routes(app, cloud):
    state = {"kind": "incoming_service", "docs": [], "loaded": False, "selected_id": "",
             "payload": "{}", "response": None, "org_id": "", "date_from": "", "date_to": ""}

    def render(errors=None, messages=None):
        return render_template_string(PAGE, **state, errors=errors or [], messages=messages or [])

    def parse_payload():
        raw = request.form.get("payload", "").strip()
        try:
            obj = json.loads(raw)
        except Exception as exc:
            raise ValueError("Некорректный JSON: " + str(exc))
        if not isinstance(obj, dict):
            raise ValueError("Тело документа должно быть JSON-объектом.")
        return obj

    @app.get("/finance-documents")
    def finance_documents():
        return render()

    @app.post("/finance-documents/list")
    def finance_documents_list():
        state.update(kind=request.form.get("kind", "incoming_service"),
                     date_from=request.form.get("from", ""), date_to=request.form.get("to", ""),
                     org_id=request.form.get("organizationId", ""), selected_id="", response=None)
        if state["kind"] not in ("incoming_service", "outgoing_service"):
            return render(["Недопустимый тип документа."])
        payload = {"from": state["date_from"], "to": state["date_to"]}
        if state["org_id"]:
            payload["organizationId"] = state["org_id"]
        try:
            result = cloud.post("/api/finance/v1/" + state["kind"] + "/list", payload)
            state["docs"] = result if isinstance(result, list) else next((result[k] for k in ("items","documents","data") if isinstance(result,dict) and isinstance(result.get(k),list)), [])
            state["loaded"] = True
            state["response"] = json.dumps(result, ensure_ascii=False, indent=2)
            return render()
        except Exception as exc:
            return render([str(exc)])

    @app.post("/finance-documents/get")
    def finance_documents_get():
        kind, doc_id = request.form.get("kind"), request.form.get("id")
        if kind not in ("incoming_service", "outgoing_service") or not doc_id:
            return render(["Нужен тип документа и ID."])
        state.update(kind=kind, selected_id=doc_id, response=None)
        try:
            result = cloud.post("/api/finance/v1/" + kind + "/get", {"id": doc_id})
            state["payload"] = json.dumps(result, ensure_ascii=False, indent=2)
            state["response"] = state["payload"]
            return render()
        except Exception as exc:
            return render([str(exc)])

    @app.post("/finance-documents/create")
    def finance_documents_create():
        kind = request.form.get("kind")
        if kind not in ("incoming_service", "outgoing_service"):
            return render(["Недопустимый тип документа."])
        try:
            payload = parse_payload()
            result = cloud.post("/api/finance/v1/" + kind + "/create", payload)
            state.update(kind=kind, payload=json.dumps(payload, ensure_ascii=False, indent=2),
                         response=json.dumps(result, ensure_ascii=False, indent=2),
                         selected_id=str(result.get("id") or "") if isinstance(result, dict) else "")
            return render(messages=["Запрос создания отправлен в iiko. Проверьте ответ и статус документа."])
        except Exception as exc:
            return render([str(exc)])

    @app.post("/finance-documents/update")
    def finance_documents_update():
        kind, doc_id = request.form.get("kind"), request.form.get("id")
        if kind not in ("incoming_service", "outgoing_service") or not doc_id:
            return render(["Для изменения нужен ID документа и тип."])
        try:
            payload = parse_payload()
            payload["id"] = doc_id
            result = cloud.post("/api/finance/v1/" + kind + "/update", payload)
            state.update(kind=kind, selected_id=doc_id, payload=json.dumps(payload, ensure_ascii=False, indent=2),
                         response=json.dumps(result, ensure_ascii=False, indent=2))
            return render(messages=["Изменение отправлено в iiko."])
        except Exception as exc:
            return render([str(exc)])

    @app.post("/finance-documents/action")
    def finance_documents_action():
        kind, doc_id, action = request.form.get("kind"), request.form.get("id"), request.form.get("action")
        if kind not in ("incoming_service", "outgoing_service") or not doc_id or action not in ("post", "unpost", "cancel"):
            return render(["Недопустимое действие или отсутствует ID документа."])
        try:
            result = cloud.post("/api/finance/v1/" + kind + "/" + action, {"id": doc_id})
            state.update(kind=kind, selected_id=doc_id, response=json.dumps(result, ensure_ascii=False, indent=2))
            return render(messages=["Команда отправлена в iiko."])
        except Exception as exc:
            return render([str(exc)])
