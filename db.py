"""Хранилище COSTERA. Postgres, если задана DATABASE_URL, иначе файл SQLite (на бесплатном Render он временный)."""
import json
import os
import uuid
from datetime import datetime
from pathlib import Path

from sqlalchemy import create_engine, text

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


def init():
    with engine.begin() as c:
        for s in SCHEMA:
            c.execute(text(s))


def uid():
    return uuid.uuid4().hex


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def q(sql, **p):
    with engine.connect() as c:
        return [dict(r._mapping) for r in c.execute(text(sql), p)]


def ex(sql, **p):
    with engine.begin() as c:
        c.execute(text(sql), p)


def audit(user, action, entity="", entity_id="", details=None):
    ex("INSERT INTO audit (id, ts, usr, action, entity, entity_id, details) VALUES (:i,:t,:u,:a,:e,:ei,:d)",
       i=uid(), t=now(), u=user, a=action, e=entity, ei=str(entity_id),
       d=json.dumps(details, ensure_ascii=False) if details is not None else "")
