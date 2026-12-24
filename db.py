"""Хранилище COSTERA. Postgres, если задана DATABASE_URL, иначе файл SQLite (на бесплатном Render он временный)."""
import json
import os
import re
import secrets
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from sqlalchemy import create_engine, text

import tenant

URL = os.getenv("DATABASE_URL", "").strip()
if URL.startswith("postgres://"):
    URL = URL.replace("postgres://", "postgresql+psycopg2://", 1)
elif URL.startswith("postgresql://"):
    URL = URL.replace("postgresql://", "postgresql+psycopg2://", 1)
PERSISTENT = bool(URL)
if not URL:
    URL = "sqlite:///" + str(Path(os.getenv("DATA_DIR", ".")) / "costera.db")
engine = create_engine(URL, pool_pre_ping=True)

SCHEMA = [
    "CREATE TABLE IF NOT EXISTS audit (id TEXT PRIMARY KEY, ts TEXT, usr TEXT, action TEXT, entity TEXT, entity_id TEXT, details TEXT)",
    "CREATE TABLE IF NOT EXISTS shift_meta (session_id TEXT PRIMARY KEY, review TEXT, assignee TEXT, updated_by TEXT, updated_at TEXT)",
    "CREATE TABLE IF NOT EXISTS shift_notes (id TEXT PRIMARY KEY, session_id TEXT, ts TEXT, usr TEXT, body TEXT)",
    "CREATE TABLE IF NOT EXISTS shift_expenses (id TEXT PRIMARY KEY, session_id TEXT, article TEXT, account TEXT, counterparty TEXT, "
    "amount NUMERIC(14,2), comment TEXT, usr TEXT, ts TEXT)",
    "CREATE TABLE IF NOT EXISTS refs (id TEXT PRIMARY KEY, kind TEXT, name TEXT, archived INTEGER DEFAULT 0)",
    "CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT)",
    "CREATE TABLE IF NOT EXISTS mapping (k TEXT PRIMARY KEY, product_id TEXT)",
    "CREATE TABLE IF NOT EXISTS invoices_log (id TEXT PRIMARY KEY, ts TEXT, usr TEXT, supplier_id TEXT, supplier_name TEXT, number TEXT, inv_date TEXT, total NUMERIC(14,2), status TEXT, message TEXT)",
    "CREATE TABLE IF NOT EXISTS price_history (id TEXT PRIMARY KEY, product_id TEXT, supplier_id TEXT, ts TEXT, price NUMERIC(14,4))",
    "CREATE TABLE IF NOT EXISTS finance_expense_requests (id TEXT PRIMARY KEY, organization_id TEXT, occurred_at TEXT, financial_account_id TEXT, financial_account_name TEXT, expense_account_id TEXT, expense_account_name TEXT, amount NUMERIC(14,2), comment TEXT, usr TEXT, status TEXT, created_at TEXT)",
]


PLATFORM = [  # общие таблицы платформы: учётные записи и подключения
    "CREATE TABLE IF NOT EXISTS accounts (id TEXT PRIMARY KEY, login TEXT UNIQUE, pass_hash TEXT, max_places INTEGER, disabled INTEGER, must_change INTEGER, created TEXT)",
    "CREATE TABLE IF NOT EXISTS places (id TEXT PRIMARY KEY, owner TEXT, name TEXT, url TEXT, login TEXT, secret TEXT, store_id TEXT, created TEXT)",
]
_files = {}  # без Postgres у каждого заведения свой файл


def _file_engine(pid):
    if pid not in _files:
        _files[pid] = create_engine("sqlite:///" + str(Path(os.getenv("DATA_DIR", ".")) / f"costera-{pid}.db"))
    return _files[pid]


@contextmanager
def conn(pid=None):
    """Соединение с данными текущего заведения. Своё («main») лежит там же, где и раньше."""
    pid = pid or tenant.key()
    if pid != "main" and not re.fullmatch(r"[0-9a-f]{32}", pid):
        raise RuntimeError("заведение не выбрано")
    eng = engine if pid == "main" or PERSISTENT else _file_engine(pid)
    with eng.begin() as c:
        if pid != "main" and PERSISTENT:
            c.execute(text(f'SET LOCAL search_path TO "place_{pid}"'))  # действует до конца транзакции
        yield c


def init():
    with engine.begin() as c:
        for s in SCHEMA + PLATFORM:
            c.execute(text(s))


def session_key():
    pex("INSERT INTO kv (k, v) VALUES ('session_key', :v) ON CONFLICT (k) DO NOTHING", v=secrets.token_hex(32))
    return pq("SELECT v FROM kv WHERE k='session_key'")[0]["v"]


def create_place_storage(pid):
    if not re.fullmatch(r"[0-9a-f]{32}", pid):
        raise ValueError("неверный идентификатор")
    if PERSISTENT:
        with engine.begin() as c:
            c.execute(text(f'CREATE SCHEMA IF NOT EXISTS "place_{pid}"'))
    with conn(pid) as c:
        for s in SCHEMA:
            c.execute(text(s))


def uid():
    return uuid.uuid4().hex


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def q(sql, **p):
    with conn() as c:
        return [dict(r._mapping) for r in c.execute(text(sql), p)]


def ex(sql, **p):
    with conn() as c:
        c.execute(text(sql), p)


def pq(sql, **p):
    with conn("main") as c:
        return [dict(r._mapping) for r in c.execute(text(sql), p)]


def pex(sql, **p):
    with conn("main") as c:
        c.execute(text(sql), p)


def audit(user, action, entity="", entity_id="", details=None):
    ex("INSERT INTO audit (id, ts, usr, action, entity, entity_id, details) VALUES (:i,:t,:u,:a,:e,:ei,:d)",
       i=uid(), t=now(), u=user, a=action, e=entity, ei=str(entity_id),
       d=json.dumps(details, ensure_ascii=False) if details is not None else "")
