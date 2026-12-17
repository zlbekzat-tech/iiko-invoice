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
    if not response.ok:
        raise IikoCloudError(f"iiko Cloud API: запрос {path} завершился с HTTP {response.status_code}")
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
