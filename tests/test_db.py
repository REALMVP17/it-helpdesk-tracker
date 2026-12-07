"""Tests for the database layer, simulated data and weekly report."""

import sqlite3
from datetime import datetime

import pytest

from helpdesk import db, report, rules, seed

NOW = datetime(2026, 12, 7, 9, 40)


@pytest.fixture
def conn():
    c = db.get_connection(":memory:")
    db.init_db(c)
    yield c
    c.close()


@pytest.fixture
def seeded(conn):
    seed.seed_database(conn, now=NOW)
    return conn


def test_seed_shape(seeded):
    assert len(db.list_employees(seeded, active_only=False)) == 45
    assert len(db.list_technicians(seeded)) == 4
    assert len(db.list_tickets(seeded)) > 250
    assert db.get_meta(seeded, "data_source") == "SIMULATED"


def test_seed_is_reproducible():
    counts = []
    for _ in range(2):
        c = db.get_connection(":memory:")
        db.init_db(c)
        counts.append(seed.seed_database(c, now=NOW, seed=7))
    assert counts[0] == counts[1]


def test_seed_plants_every_kind_of_problem(seeded):
    tickets = rules.add_sla(db.list_tickets(seeded), NOW)
    assert tickets["is_open"].any() and (tickets["sla_state"] == rules.SLA_BREACHED).any()
    found = set(rules.security_findings(db.list_accounts(seeded), NOW.date())["finding"])
    assert "Former employee still has an active account" in found
    assert "Admin rights not reviewed in 90+ days" in found
    issues = " ".join(rules.flag_assets(db.list_assets(seeded), NOW.date())["issues"])
    assert "Patches overdue" in issues and "Assigned to a former employee" in issues


def test_no_ticket_timestamps_in_the_future(seeded):
    t = db.list_tickets(seeded)
    stamp = rules.fmt_ts(NOW)
    assert (t["opened_at"] <= stamp).all()
    assert (t["resolved_at"].dropna() <= stamp).all()


def test_update_ticket_stamps_times_and_reopen_clears(seeded):
    emp = int(db.list_employees(seeded).iloc[0]["employee_id"])
    tech = int(db.list_technicians(seeded).iloc[0]["employee_id"])
    tid = db.create_ticket(seeded, "2026-12-07 09:00", emp, "Test", "Test", "Access", "Medium")

    db.update_ticket(seeded, tid, "In progress", tech, "2026-12-07 09:15")
    db.update_ticket(seeded, tid, "Resolved", tech, "2026-12-07 10:00", "Reset password")
    row = seeded.execute("SELECT first_response_at, resolved_at, resolution_note FROM tickets "
                         "WHERE ticket_id = ?", (tid,)).fetchone()
    assert row == ("2026-12-07 09:15", "2026-12-07 10:00", "Reset password")

    db.update_ticket(seeded, tid, "In progress", tech, "2026-12-07 11:00")   # reopened
    row = seeded.execute("SELECT first_response_at, resolved_at FROM tickets WHERE ticket_id = ?",
                         (tid,)).fetchone()
    assert row == ("2026-12-07 09:15", None)   # first response kept, resolution cleared


def test_foreign_key_enforced(conn):
    with pytest.raises(sqlite3.IntegrityError):
        db.create_ticket(conn, "2026-12-07 09:00", 999, "x", "x", "Access", "Low")


def test_check_constraints(seeded):
    emp = int(db.list_employees(seeded).iloc[0]["employee_id"])
    with pytest.raises(sqlite3.IntegrityError):
        db.create_ticket(seeded, "2026-12-07 09:00", emp, "x", "x", "Printers", "Low")
    with pytest.raises(sqlite3.IntegrityError):
        db.create_ticket(seeded, "2026-12-07 09:00", emp, "x", "x", "Access", "Whenever")


def test_python_lists_match_database(seeded):
    emp = int(db.list_employees(seeded).iloc[0]["employee_id"])
    for cat in db.CATEGORIES:
        for pri in db.PRIORITIES:
            db.create_ticket(seeded, "2026-12-07 09:00", emp, "x", "x", cat, pri)


def test_disable_and_review_accounts(seeded):
    acc = db.list_accounts(seeded)
    ids = acc["account_id"].head(2).tolist()
    db.disable_accounts(seeded, ids)
    db.mark_access_reviewed(seeded, ids, "2026-12-07")
    after = db.list_accounts(seeded).set_index("account_id").loc[ids]
    assert (after["is_enabled"] == 0).all() and (after["last_access_review"] == "2026-12-07").all()


def test_export_rejects_unknown_table(seeded):
    with pytest.raises(ValueError):
        db.export_table(seeded, "tickets; DROP TABLE assets")


def test_weekly_report_has_every_section(seeded):
    md = report.build_report(seeded, NOW)
    for heading in ("# IT Help Desk Weekly Report", "## Summary", "## Open tickets past SLA",
                    "## Security and access", "## Devices", "SIMULATED"):
        assert heading in md
