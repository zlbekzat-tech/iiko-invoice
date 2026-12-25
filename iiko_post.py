"""Ручная проводка в iiko: тот же запрос, что отправляет iikoOffice (accounts.updateRegisterRecords).

Метод неофициальный: после обновления iiko он может перестать работать. Отправляется только по кнопке
с подтверждением, одна проводка за раз."""
import hashlib
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

import requests

import db
import tenant

TZ = ZoneInfo("Asia/Almaty")
FIRST_REVISION = "751819"  # с какого номера изменений просить обновления, пока своего нет


class Rejected(RuntimeError):
    """iiko ответила отказом: проводка не создана."""


class Unknown(RuntimeError):
    """Ответа нет или он непонятен: проводка могла создаться."""


def stamp(moment):
    return moment.isoformat(timespec="milliseconds")


def body(record_id, call_id, revision, source, article, amount, when, comment, department, now):
    """source: счёт, с которого уходят деньги; article: статья расхода. Расход записывается со знаком минус."""
    fields = (("entities-version", revision), ("client-type", "BACK"), ("enable-warnings", "false"),
              ("client-call-id", call_id), ("request-watchdog-check-results", "false"), ("use-raw-entities", "true"),
              ("account", source))
    record = (("balance", "0"), ("editable", "true"), ("toFlag", "false"), ("id", record_id), ("date", stamp(when)),
              ("number", ""), ("type", "CUSTOM"), ("account", article), ("sum", f"{-amount:.2f}"),
              ("comment", comment), ("dateSecondary", stamp(now)), ("dateCreated", stamp(now)))
    xml = lambda pairs: "".join(f"<{k}>{escape(str(v))}</{k}>" if v != "" else f"<{k} />" for k, v in pairs)
    return ('<?xml version="1.0" encoding="utf-8"?><args>' + xml(fields) + "<recordsToUpdate /><recordsToAdd><i>"
            + xml(record) + f'<department cls="Department">{escape(department)}</department></i></recordsToAdd></args>')


def department_id(iiko):
    root = ET.fromstring(iiko.get("/api/corporation/departments").content)
    found = [i.findtext("id") for i in root.iter("corporateItemDto") if (i.findtext("type") or "") == "DEPARTMENT"]
    if len(found) != 1:
        raise Rejected(f"Нужно ровно одно подразделение, а iiko вернула {len(found)}.")
    return found[0]


def revision():
    row = db.q("SELECT v FROM kv WHERE k='iiko_revision'")
    return row[0]["v"] if row else FIRST_REVISION


def send(expense):
    """Отправляет расход проводкой. Возвращает id записи; бросает Rejected или Unknown."""
    from iiko_invoice import Iiko
    record_id = str(uuid.uuid5(uuid.NAMESPACE_URL, "costera:expense:" + expense["id"]))
    call_id = str(uuid.uuid4())
    when = datetime.fromisoformat(expense["occurred_at"]).replace(tzinfo=TZ)
    with Iiko() as iiko:
        data = body(record_id, call_id, revision(), expense["financial_account_id"], expense["expense_account_id"],
                    round(float(expense["amount"]), 2), when, expense["comment"] or "", department_id(iiko), datetime.now(TZ))
        headers = {"Content-Type": "text/xml", "X-Resto-CorrelationId": call_id,
                   "X-Resto-LoginName": tenant.cfg("IIKO_LOGIN"),
                   "X-Resto-PasswordHash": hashlib.sha1(tenant.cfg("IIKO_PASSWORD").encode()).hexdigest(),
                   "X-Resto-BackVersion": tenant.cfg("IIKO_BACK_VERSION", "9.5.7018.0"),
                   "X-Resto-AuthType": "BACK", "X-Resto-ServerEdition": "RMS", "Accept-Language": "ru"}
        try:
            r = requests.post(f"{iiko.url}/services/accounts", params={"methodName": "updateRegisterRecords"},
                              data=data.encode("utf-8"), headers=headers, verify=iiko.verify, timeout=60,
                              allow_redirects=False)
        except requests.RequestException as exc:
            print("POSTING network", type(exc).__name__, flush=True)
            raise Unknown("Связь с iiko оборвалась.")
    if r.status_code in (400, 401, 403, 404):
        print("POSTING http", r.status_code, r.text[:300], flush=True)
        raise Rejected(f"iiko не приняла запрос (HTTP {r.status_code}): {r.text[:160]}")
    try:
        result = ET.fromstring(r.content)
        success = result.findtext("success")
    except ET.ParseError:
        success = None
    if success == "true":
        new = result.findtext("entitiesUpdate/revision")
        if new and new.isdigit():
            db.ex("INSERT INTO kv (k, v) VALUES ('iiko_revision', :v) ON CONFLICT (k) DO UPDATE SET v=:v", v=new)
        print("POSTING ok", record_id, flush=True)
        return record_id
    if success == "false":
        reason = (result.findtext("errorString") or result.findtext("resultStatus") or "без объяснения").strip()
        print("POSTING refused", result.findtext("resultStatus"), reason[:300], flush=True)
        raise Rejected("iiko отказала: " + reason[:250])
    print("POSTING unclear", r.status_code, r.text[:300], flush=True)
    raise Unknown(f"iiko ответила непонятно (HTTP {r.status_code}).")
