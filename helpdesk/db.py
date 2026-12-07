"""Database layer.

Every SQL statement in the app lives here, and every query uses ``?``
placeholders (parameterized queries) so user input is never pasted into SQL.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "helpdesk.db"
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"

# Allowed values; these mirror the CHECK constraints in schema.sql.
CATEGORIES = ["Access", "Hardware", "Software", "Network", "Email", "Security"]
PRIORITIES = ["Critical", "High", "Medium", "Low"]
STATUSES = ["New", "In progress", "Waiting on user", "Resolved", "Closed"]
OPEN_STATUSES = ["New", "In progress", "Waiting on user"]
ASSET_TYPES = ["Laptop", "Desktop", "Phone", "Monitor"]
ASSET_STATUSES = ["In use", "In stock", "Repair", "Retired"]
DEPARTMENTS = ["Operations", "Finance", "Sales", "HR", "Customer Service", "IT"]

DEFAULT_SLA = [  # priority, response hours, resolve hours
    ("Critical", 1, 4),
    ("High", 4, 24),
    ("Medium", 8, 72),
    ("Low", 24, 120),
]

TABLES = ["tickets", "assets", "accounts", "employees", "sla_policies", "app_meta"]


# --------------------------------------------------------------------------- #
# Setup
# --------------------------------------------------------------------------- #
def get_connection(db_path: str | Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    db_path = str(db_path)
    if db_path != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    conn.executemany(
        "INSERT OR IGNORE INTO sla_policies (priority, response_hours, resolve_hours) VALUES (?, ?, ?)",
        DEFAULT_SLA,
    )
    conn.commit()


def reset_db(conn: sqlite3.Connection) -> None:
    conn.execute("DROP VIEW IF EXISTS v_ticket_detail")
    for table in TABLES:  # constant names, never user input
        conn.execute(f"DROP TABLE IF EXISTS {table}")
    conn.commit()
    init_db(conn)


def is_empty(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT COUNT(*) FROM employees").fetchone()[0] == 0


def get_meta(conn, key: str) -> str | None:
    row = conn.execute("SELECT value FROM app_meta WHERE key = ?", (key,)).fetchone()
    return row[0] if row else None


def set_meta(conn, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO app_meta (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
    conn.commit()


def _df(conn, sql: str, params: list | tuple = ()) -> pd.DataFrame:
    return pd.read_sql_query(sql, conn, params=list(params))


# --------------------------------------------------------------------------- #
# People
# --------------------------------------------------------------------------- #
def list_employees(conn, active_only: bool = True) -> pd.DataFrame:
    sql = "SELECT * FROM employees"
    if active_only:
        sql += " WHERE status = 'Active'"
    return _df(conn, sql + " ORDER BY full_name")


def list_technicians(conn) -> pd.DataFrame:
    return _df(conn, "SELECT employee_id, full_name FROM employees "
                     "WHERE is_it_staff = 1 AND status = 'Active' ORDER BY full_name")


# --------------------------------------------------------------------------- #
# Tickets
# --------------------------------------------------------------------------- #
def list_tickets(conn, since: str | None = None, status: list[str] | None = None) -> pd.DataFrame:
    sql = "SELECT * FROM v_ticket_detail WHERE 1 = 1"
    params: list = []
    if since:
        sql += " AND opened_at >= ?"
        params.append(since)
    if status:
        sql += f" AND status IN ({', '.join('?' for _ in status)})"
        params.extend(status)
    return _df(conn, sql + " ORDER BY opened_at DESC", params)


def get_sla_policies(conn) -> pd.DataFrame:
    return _df(conn, "SELECT * FROM sla_policies ORDER BY response_hours")


def create_ticket(conn, opened_at, requester_id, subject, description, category, priority,
                  asset_id=None, triage_source="Manual") -> int:
    cur = conn.execute(
        """INSERT INTO tickets (opened_at, requester_id, asset_id, subject, description,
                                category, priority, triage_source)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (opened_at, int(requester_id), int(asset_id) if asset_id else None, subject,
         description, category, priority, triage_source),
    )
    conn.commit()
    return cur.lastrowid


def update_ticket(conn, ticket_id: int, status: str, assigned_to: int | None, now: str,
                  resolution_note: str | None = None) -> None:
    """Change status/owner. Stamps first response and resolution times automatically."""
    row = conn.execute(
        "SELECT first_response_at, resolved_at FROM tickets WHERE ticket_id = ?", (int(ticket_id),)
    ).fetchone()
    if row is None:
        raise ValueError(f"No ticket {ticket_id}")
    first_response, resolved = row
    if first_response is None and status != "New":
        first_response = now                       # first time anyone touched it
    if status in ("Resolved", "Closed"):
        resolved = resolved or now
    else:
        resolved = None                            # reopened
    conn.execute(
        """UPDATE tickets SET status = ?, assigned_to = ?, first_response_at = ?,
                              resolved_at = ?, resolution_note = COALESCE(?, resolution_note)
           WHERE ticket_id = ?""",
        (status, int(assigned_to) if assigned_to else None, first_response, resolved,
         resolution_note or None, int(ticket_id)),
    )
    conn.commit()


# --------------------------------------------------------------------------- #
# Assets and accounts
# --------------------------------------------------------------------------- #
def list_assets(conn) -> pd.DataFrame:
    return _df(conn, """
        SELECT a.*, e.full_name AS assigned_name, e.department, e.status AS employee_status
        FROM assets a
        LEFT JOIN employees e ON e.employee_id = a.assigned_to
        ORDER BY a.asset_tag
    """)


def record_patch(conn, asset_ids: list[int], patch_date: str) -> int:
    conn.executemany("UPDATE assets SET last_patch_date = ? WHERE asset_id = ?",
                     [(patch_date, int(i)) for i in asset_ids])
    conn.commit()
    return len(asset_ids)


def list_accounts(conn) -> pd.DataFrame:
    return _df(conn, """
        SELECT ac.*, e.full_name, e.department, e.status AS employee_status, e.termination_date
        FROM accounts ac
        JOIN employees e ON e.employee_id = ac.employee_id
        ORDER BY e.full_name
    """)


def disable_accounts(conn, account_ids: list[int]) -> int:
    conn.executemany("UPDATE accounts SET is_enabled = 0 WHERE account_id = ?",
                     [(int(i),) for i in account_ids])
    conn.commit()
    return len(account_ids)


def mark_access_reviewed(conn, account_ids: list[int], review_date: str) -> int:
    conn.executemany("UPDATE accounts SET last_access_review = ? WHERE account_id = ?",
                     [(review_date, int(i)) for i in account_ids])
    conn.commit()
    return len(account_ids)


def export_table(conn, table: str) -> pd.DataFrame:
    if table not in TABLES:  # whitelist: table names can't be parameterized
        raise ValueError(f"Unknown table: {table}")
    return _df(conn, f"SELECT * FROM {table}")
