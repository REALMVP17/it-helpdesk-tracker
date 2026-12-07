"""Tests for SLA, asset and security rules."""

from datetime import date, datetime

import pandas as pd
import pytest

from helpdesk import rules as r

NOW = datetime(2026, 12, 7, 12, 0)


def sla(opened, responded=None, resolved=None, status="Closed", resp_h=4, res_h=24):
    return r.sla_status(opened, responded, resolved, status, resp_h, res_h, NOW)


# ---- SLA ----------------------------------------------------------------------
def test_met_when_both_clocks_stop_in_time():
    out = sla("2026-12-01 09:00", "2026-12-01 10:00", "2026-12-01 20:00")
    assert out["sla_state"] == r.SLA_MET and not out["response_breached"]


def test_late_first_response_is_a_breach_even_if_resolved_fast():
    out = sla("2026-12-01 09:00", "2026-12-01 14:00", "2026-12-01 15:00")
    assert out["response_breached"] and out["sla_state"] == r.SLA_BREACHED


def test_open_ticket_past_due_is_breached():
    out = sla("2026-12-05 09:00", "2026-12-05 09:30", None, status="In progress")
    assert out["resolve_breached"] and out["sla_state"] == r.SLA_BREACHED


def test_open_ticket_at_80_percent_is_at_risk():
    # 24h window; opened 19h12m before NOW = 80% used.
    out = sla("2026-12-06 16:48", "2026-12-06 17:00", None, status="In progress")
    assert out["sla_state"] == r.SLA_AT_RISK


def test_open_ticket_early_is_on_track():
    out = sla("2026-12-07 11:00", None, None, status="New")
    assert out["sla_state"] == r.SLA_ON_TRACK and out["is_open"]


def test_unanswered_ticket_breaches_response_clock():
    out = sla("2026-12-07 06:00", None, None, status="New")   # 6h > 4h response target
    assert out["response_breached"]


def test_kpis_window():
    df = pd.DataFrame([
        {"opened_at": "2026-12-03 09:00", "first_response_at": "2026-12-03 09:30",
         "resolved_at": "2026-12-03 12:00", "status": "Closed", "response_hours": 4,
         "resolve_hours": 24, "triage_source": "Auto"},
        {"opened_at": "2026-12-04 09:00", "first_response_at": "2026-12-04 09:30",
         "resolved_at": "2026-12-06 09:00", "status": "Closed", "response_hours": 4,
         "resolve_hours": 24, "triage_source": "Manual"},
        {"opened_at": "2026-11-01 09:00", "first_response_at": "2026-11-01 09:30",
         "resolved_at": "2026-11-01 10:00", "status": "Closed", "response_hours": 4,
         "resolve_hours": 24, "triage_source": "Auto"},
    ])
    k = r.sla_kpis(r.add_sla(df, NOW), datetime(2026, 11, 30), until=NOW)
    assert k["opened"] == 2 and k["resolved"] == 2
    assert k["resolve_compliance"] == 50.0          # second ticket took 48h on a 24h target
    assert k["auto_triaged_pct"] == 50.0


# ---- Assets ---------------------------------------------------------------------
def asset(**kw):
    base = {"asset_type": "Laptop", "status": "In use", "purchase_date": "2025-06-01",
            "warranty_end": "2029-06-01", "last_patch_date": "2026-12-01", "employee_status": "Active"}
    base.update(kw)
    return base


@pytest.mark.parametrize("row,expected", [
    (asset(), ""),
    (asset(last_patch_date="2026-10-01"), "Patches overdue"),
    (asset(last_patch_date=None), "Patches overdue"),
    (asset(warranty_end="2026-12-01"), "Warranty expired"),
    (asset(warranty_end="2027-01-06"), "Warranty ending soon (30 days)"),
    (asset(purchase_date="2021-01-01", warranty_end="2030-01-01"), "Replacement due (5.9 yrs old)"),
    (asset(employee_status="Terminated"), "Assigned to a former employee"),
    (asset(asset_type="Monitor", last_patch_date=None), ""),          # monitors don't get patches
    (asset(status="Retired", warranty_end="2020-01-01"), ""),        # retired devices are ignored
])
def test_flag_assets(row, expected):
    out = r.flag_assets(pd.DataFrame([row]), date(2026, 12, 7))
    assert out.loc[0, "issues"] == expected


# ---- Security -------------------------------------------------------------------
def account(**kw):
    base = {"account_id": 1, "full_name": "Test User", "username": "sim.test", "department": "HR",
            "is_enabled": 1, "is_admin": 0, "mfa_enabled": 1, "last_password_change": "2026-11-01",
            "last_login": "2026-12-06", "last_access_review": None, "employee_status": "Active"}
    base.update(kw)
    return base


def findings(**kw):
    out = r.security_findings(pd.DataFrame([account(**kw)]), date(2026, 12, 7))
    return list(zip(out["severity"], out["finding"]))


def test_clean_account_has_no_findings():
    assert findings() == []


def test_former_employee_is_high_and_short_circuits():
    out = findings(employee_status="Terminated", mfa_enabled=0)
    assert out == [("High", "Former employee still has an active account")]


def test_disabled_accounts_are_skipped():
    assert findings(is_enabled=0, employee_status="Terminated") == []


def test_admin_without_mfa_or_review_is_high():
    out = findings(is_admin=1, mfa_enabled=0, last_access_review="2026-01-01")
    assert ("High", "Admin rights not reviewed in 90+ days") in out
    assert ("High", "Multi-factor authentication is off") in out


def test_old_password_and_inactive_login():
    out = findings(last_password_change="2026-06-01", last_login="2026-08-01")
    assert ("Medium", "Password older than 90 days") in out
    assert ("Low", "No sign-in for 60+ days") in out
