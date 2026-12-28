"""Минимальный клиент iiko Cloud API: авторизация и справочник организаций."""
import os
import time
import requests

BASE_URL = os.getenv("IIKO_CLOUD_BASE_URL", "https://api-ru.iiko.services").rstrip("/")
_token = None
_token_expires = 0


class IikoCloudError(RuntimeError):
    pass


def _credentials():
    values = {
        "appId": os.getenv("IIKO_CLOUD_APP_ID", "").strip(),
        "clientSecret": os.getenv("IIKO_CLOUD_CLIENT_SECRET", "").strip(),
        "apiKey": os.getenv("IIKO_CLOUD_API_KEY", "").strip(),
    }
    missing = [k for k, v in values.items() if not v]
    if missing:
        raise IikoCloudError("Не заданы переменные Cloud API: " + ", ".join(missing))
    return values


def get_token(force=False):
    global _token, _token_expires
    if not force and _token and time.time() < _token_expires - 60:
        return _token
    try:
        response = requests.post(
            BASE_URL + "/api/v2/access_token",
            json=_credentials(),
            headers={"Content-Type": "application/json"},
            timeout=20,
        )
        if not response.ok:
            raise IikoCloudError(f"iiko Cloud API: ошибка авторизации HTTP {response.status_code}")
        data = response.json()
        token = data.get("token")
        if not token:
            raise IikoCloudError("iiko Cloud API не вернул токен доступа")
        _token = token
        _token_expires = time.time() + 3500
        return _token
    except requests.RequestException as exc:
        raise IikoCloudError(f"Не удалось связаться с iiko Cloud API: {exc.__class__.__name__}") from None


def post(path, payload=None):
    token = get_token()
    response = requests.post(
        BASE_URL + path,
        json=payload or {},
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
        timeout=45,
    )
    if response.status_code == 401:
        token = get_token(force=True)
        response = requests.post(
            BASE_URL + path,
            json=payload or {},
            headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
            timeout=45,
        )
    # Чтение справочников повторяем: облако iiko иногда на секунды отвечает «no available server».
    # Запись не повторяем никогда, чтобы не создать что-то дважды.
    if path.endswith(("/list", "/organizations")):
        for pause in (1, 3):
            if response.status_code not in (502, 503, 504):
                break
            time.sleep(pause)
            response = requests.post(BASE_URL + path, json=payload or {},
                                     headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"}, timeout=45)
    if response.status_code in (502, 503, 504):
        raise IikoCloudError("облако iiko временно не отвечает. Обновите страницу через минуту.")
    if not response.ok:
        # Keep the API's validation details; never include credentials or authorization headers.
        detail = (response.text or "").strip()
        raise IikoCloudError(f"iiko Cloud API: запрос {path} завершился с HTTP {response.status_code}: {detail[:900] or 'пустой ответ'}")
    try:
        return response.json()
    except ValueError:
        raise IikoCloudError("iiko Cloud API вернул ответ в неожиданном формате") from None


def organizations():
    data = post("/api/1/organizations", {})
    return data.get("organizations", []) if isinstance(data, dict) else []


def finance_list(kind, organization_id=None):
    """Read finance dictionaries from iiko Cloud."""
    paths = {
        "accounts": "/api/finance/v1/account/list",
        "categories": "/api/finance/v1/cash-flow-category/list",
        "chart": "/api/finance/v1/chart-of-accounts/list",
    }
    if kind not in paths:
        raise IikoCloudError("Неизвестный финансовый справочник")
    payload = {"filters": [], "limit": 100, "offset": 0}
    if organization_id:
        payload["organizationId"] = organization_id
    data = post(paths[kind], payload)
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("items", "accounts", "categories", "cashFlowCategories", "chartOfAccounts", "data"):
            if isinstance(data.get(key), list):
                return data[key]
    return []


def finance_write(kind, action, payload):
    paths = {
        ('categories', 'create'): '/api/finance/v1/cash-flow-category/create',
        ('categories', 'update'): '/api/finance/v1/cash-flow-category/update',
        ('categories', 'delete'): '/api/finance/v1/cash-flow-category/delete',
        ('accounts', 'create'): '/api/finance/v1/account/create',
        ('accounts', 'update'): '/api/finance/v1/account/update',
        ('accounts', 'delete'): '/api/finance/v1/account/delete',
    }
    path = paths.get((kind, action))
    if not path:
        raise IikoCloudError('Недопустимая операция финансового справочника')
    return post(path, payload)

def finance_report(kind, organization_id, date_from=None, date_to=None, balance_at=None, account_id=None):
    if kind == 'balance':
        return post('/api/finance/v1/balance-sheet/list', {'organizationIds': [organization_id], 'balanceAt': balance_at})
    if kind == 'postings':
        payload = {
            'organizationIds': [organization_id],
            'from': date_from,
            'to': date_to,
        }
        if account_id:
            payload['accountId'] = account_id
        return post('/api/finance/v1/account-posting/list', payload)
    raise IikoCloudError('Неизвестный финансовый отчёт')

def finance_account_transactions(organization_id, account_id, date_from, date_to):
    return post("/api/finance/v1/account_transactions/list", {
        "organizationId": organization_id, "accountId": account_id,
        "from": date_from, "to": date_to,
    })


def finance_balance(organization_id, balance_at):
    return post("/api/finance/v1/balance-sheet/list", {
        "organizationIds": [organization_id], "balanceAt": balance_at,
    })


def finance_postings(organization_id, date_from, date_to, account_id=None):
    payload = {"organizationIds": [organization_id], "from": date_from, "to": date_to}
    # iiko requires accountId to be a UUID. Ignore malformed/stale UI values
    # rather than sending a request that fails with HTTP 400.
    if account_id:
        import uuid
        try:
            account_id = str(uuid.UUID(str(account_id)))
        except (ValueError, TypeError, AttributeError):
            account_id = None
    if account_id:
        payload["accountId"] = account_id
    return post("/api/finance/v1/account-posting/list", payload)


def finance_list(kind, organization_id=None):
    """Read every page of an iiko finance dictionary (Cloud API limit/offset)."""
    paths = {
        "accounts": "/api/finance/v1/account/list",
        "categories": "/api/finance/v1/cash-flow-category/list",
        "chart": "/api/finance/v1/chart-of-accounts/list",
    }
    if kind not in paths:
        raise IikoCloudError("Неизвестный финансовый справочник")
    result, offset, limit = [], 0, 100
    while True:
        payload = {"filters": [], "limit": limit, "offset": offset}
        if organization_id:
            payload["organizationId"] = organization_id
        data = post(paths[kind], payload)
        if isinstance(data, list):
            page = data
        elif isinstance(data, dict):
            page = next((data[k] for k in ("items", "accounts", "categories", "cashFlowCategories", "chartOfAccounts", "data") if isinstance(data.get(k), list)), [])
        else:
            page = []
        result.extend(page)
        if len(page) < limit:
            break
        offset += limit
    return result



def inventory_counteragents():
    """Load active counteragents for selecting by readable name."""
    result, offset, limit = [], 0, 500
    while True:
        data = post("/api/inventory/v1/counteragents/list", {
            "isDeleted": False, "limit": limit, "offset": offset,
        })
        page = data.get("counteragents", []) if isinstance(data, dict) else data if isinstance(data, list) else []
        result.extend(x for x in page if isinstance(x, dict))
        total = data.get("totalCount", len(result)) if isinstance(data, dict) else len(result)
        if not page or len(result) >= total or len(page) < limit:
            break
        offset += limit
    return result


def nomenclature_products():
    """Load active nomenclature products from iiko Cloud v2."""
    result, offset, limit = [], 0, 500
    while True:
        data = post("/api/nomenclature/v2/product/list", {
            "filters": [], "limit": limit, "offset": offset,
        })
        page = data.get("products", data.get("items", [])) if isinstance(data, dict) else data if isinstance(data, list) else []
        result.extend(x for x in page if isinstance(x, dict))
        total = data.get("totalCount", len(result)) if isinstance(data, dict) else len(result)
        if not page or len(result) >= total or len(page) < limit:
            break
        offset += limit
    return result

def finance_outgoing_service_create(payload):
    return post("/api/finance/v1/outgoing_service/create", payload)


def finance_outgoing_service_post(document_id):
    return post("/api/finance/v1/outgoing_service/post", {"documentId": document_id})


def finance_outgoing_service_unpost(document_id):
    return post("/api/finance/v1/outgoing_service/unpost", {"documentId": document_id})


def finance_outgoing_service_cancel(document_id):
    return post("/api/finance/v1/outgoing_service/cancel", {"documentId": document_id})


def finance_outgoing_services(organization_id, date_from, date_to):
    return post("/api/finance/v1/outgoing_service/list", {
        "organizationId": organization_id, "from": date_from, "to": date_to,
    })


def olap_columns(report_type="SALES"):
    """Return current OLAP field metadata from the connected iiko server."""
    data = post("/api/reporting/v1/olap/columns/get", {"reportType": report_type})
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("columns", "fields", "data", "items"):
            if isinstance(data.get(key), list):
                return data[key]
    raise IikoCloudError("iiko OLAP не вернул список доступных полей.")


def _olap_rows(data):
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        rows = data.get("data", data.get("rows", data.get("items", [])))
        return rows if isinstance(rows, list) else []
    return []


def olap_sales_report(organization_id, date_from, date_to, group_fields, aggregate_fields, columns=None):
    """Build SALES OLAP in inclusive chunks of at most 31 days."""
    from datetime import date, timedelta
    if not organization_id:
        raise IikoCloudError("Не выбрана организация iiko.")
    start = date.fromisoformat(str(date_from))
    finish = date.fromisoformat(str(date_to))
    if finish < start:
        raise IikoCloudError("Конец периода раньше начала.")
    metadata = columns if columns is not None else olap_columns("SALES")
    available = {x.get("name"): x for x in metadata if isinstance(x, dict) and x.get("name")}
    for name in group_fields:
        if name not in available or not available[name].get("canGroup", False):
            raise IikoCloudError(f"Поле группировки {name} отсутствует или недоступно в текущей схеме OLAP.")
    for name in aggregate_fields:
        if name not in available or not available[name].get("canAggregate", False):
            raise IikoCloudError(f"Показатель {name} отсутствует или недоступен в текущей схеме OLAP.")
    filters_base = [
        {"name": "Organization.Id", "filterType": "IncludeValues", "values": [organization_id]},
    ]
    for field in ("DeletedWithWriteoff", "OrderDeleted"):
        if field in available and available[field].get("canFilter", False):
            filters_base.append({"name": field, "filterType": "IncludeValues", "values": ["NOT_DELETED"]})
    rows = []
    cursor = start
    while cursor <= finish:
        chunk_end = min(cursor + timedelta(days=30), finish)
        payload = {
            "reportType": "SALES",
            "filters": [
                {"name": "OpenDate.Typed", "filterType": "DateRange", "periodType": "CUSTOM",
                 "from": cursor.isoformat(), "to": chunk_end.isoformat(),
                 "includeLow": True, "includeHigh": True},
                *filters_base,
            ],
            "groupByRowFields": group_fields,
            "aggregateFields": aggregate_fields,
            "buildSummary": True,
        }
        result = post("/api/reporting/v1/olap/get", payload)
        rows.extend(_olap_rows(result))
        cursor = chunk_end + timedelta(days=1)
    return rows
