"""Business rules: SLA tracking, asset health and security checks.

Pure functions: DataFrames in, DataFrames (or dicts) out. No Streamlit and no
SQL here, so every rule is easy to unit test. Thresholds live in ``Rules``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import pandas as pd

TS_FORMAT = "%Y-%m-%d %H:%M"
OPEN_STATUSES = {"New", "In progress", "Waiting on user"}


@dataclass(frozen=True)
class Rules:
    at_risk_fraction: float = 0.75          # open ticket has used 75% of its resolve window
    password_max_days: int = 90
    access_review_days: int = 90            # admin rights must be re-approved this often
    inactive_login_days: int = 60
    patch_max_days: int = 30
    warranty_warning_days: int = 60
    replace_after_years: dict = field(default_factory=lambda: {
        "Laptop": 4, "Desktop": 5, "Phone": 3, "Monitor": 6})


DEFAULT_RULES = Rules()

SLA_BREACHED = "Breached"
SLA_AT_RISK = "At risk"
SLA_ON_TRACK = "On track"
SLA_MET = "Met"


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _missing(value) -> bool:
    return value is None or (isinstance(value, float) and math.isnan(value)) or pd.isna(value)


def parse_ts(value) -> datetime | None:
    return None if _missing(value) else datetime.strptime(str(value), TS_FORMAT)


def fmt_ts(value: datetime) -> str:
    return value.strftime(TS_FORMAT)


def _days_since(value, today: date) -> float:
    if _missing(value):
        return math.inf                     # never happened = infinitely long ago
    return (today - date.fromisoformat(str(value)[:10])).days


# --------------------------------------------------------------------------- #
# SLA
# --------------------------------------------------------------------------- #
def sla_status(opened_at, first_response_at, resolved_at, status, response_hours,
               resolve_hours, now: datetime, rules: Rules = DEFAULT_RULES) -> dict:
    """Work out one ticket's SLA position at a given moment."""
    opened = parse_ts(opened_at)
    responded = parse_ts(first_response_at)
    resolved = parse_ts(resolved_at)
    response_due = opened + timedelta(hours=response_hours)
    resolve_due = opened + timedelta(hours=resolve_hours)

    # A clock that hasn't stopped yet is measured against "now".
    response_breached = (responded or now) > response_due
    resolve_breached = (resolved or now) > resolve_due
    is_open = status in OPEN_STATUSES
    elapsed = ((resolved or now) - opened).total_seconds() / 3600

    if response_breached or resolve_breached:
        state = SLA_BREACHED
    elif is_open and elapsed >= rules.at_risk_fraction * resolve_hours:
        state = SLA_AT_RISK
    elif is_open:
        state = SLA_ON_TRACK
    else:
        state = SLA_MET

    return {
        "response_due": fmt_ts(response_due),
        "resolve_due": fmt_ts(resolve_due),
        "response_breached": response_breached,
        "resolve_breached": resolve_breached,
        "hours_open": round(elapsed, 1),
        "response_hours_taken": round((responded - opened).total_seconds() / 3600, 1) if responded else math.nan,
        "sla_state": state,
        "is_open": is_open,
    }


def add_sla(tickets: pd.DataFrame, now: datetime, rules: Rules = DEFAULT_RULES) -> pd.DataFrame:
    df = tickets.copy()
    cols = ["response_due", "resolve_due", "response_breached", "resolve_breached",
            "hours_open", "response_hours_taken", "sla_state", "is_open"]
    if df.empty:
        for c in cols:
            df[c] = pd.Series(dtype=object)
        return df
    rows = [
        sla_status(r.opened_at, r.first_response_at, r.resolved_at, r.status,
                   r.response_hours, r.resolve_hours, now, rules)
        for r in df.itertuples(index=False)
    ]
    extra = pd.DataFrame(rows, index=df.index)
    return pd.concat([df, extra], axis=1)


def sla_kpis(with_sla: pd.DataFrame, since: datetime, until: datetime | None = None) -> dict:
    """Headline numbers for the dashboard and the weekly report.

    ``since``/``until`` set the period for opened/resolved counts and SLA rates.
    "Open" counts are always as of now.
    """
    if with_sla.empty:
        return {"open": 0, "open_breached": 0, "at_risk": 0, "opened": 0, "resolved": 0,
                "resolve_compliance": math.nan, "response_compliance": math.nan,
                "median_resolve_hours": math.nan, "auto_triaged_pct": math.nan}
    open_ = with_sla[with_sla["is_open"]]
    since_s = fmt_ts(since)
    until_s = fmt_ts(until) if until else "9999"
    opened = with_sla[(with_sla["opened_at"] >= since_s) & (with_sla["opened_at"] < until_s)]
    done = with_sla["resolved_at"].fillna("")
    resolved = with_sla[(done >= since_s) & (done < until_s)]
    responded = opened[opened["first_response_at"].notna()]
    return {
        "open": len(open_),
        "open_breached": int((open_["sla_state"] == SLA_BREACHED).sum()),
        "at_risk": int((open_["sla_state"] == SLA_AT_RISK).sum()),
        "opened": len(opened),
        "resolved": len(resolved),
        "resolve_compliance": (100 * (~resolved["resolve_breached"]).mean()) if len(resolved) else math.nan,
        "response_compliance": (100 * (~responded["response_breached"]).mean()) if len(responded) else math.nan,
        "median_resolve_hours": float(resolved["hours_open"].median()) if len(resolved) else math.nan,
        "auto_triaged_pct": (100 * (opened["triage_source"] == "Auto").mean()) if len(opened) else math.nan,
    }


# --------------------------------------------------------------------------- #
# Assets
# --------------------------------------------------------------------------- #
def flag_assets(assets: pd.DataFrame, today: date, rules: Rules = DEFAULT_RULES) -> pd.DataFrame:
    df = assets.copy()
    if df.empty:
        for c, dtype in (("age_years", float), ("issues", object), ("issue_count", int)):
            df[c] = pd.Series(dtype=dtype)
        df["issues"] = df["issues"].astype(str)
        return df
    issues_col, ages = [], []
    for r in df.itertuples(index=False):
        found = []
        age_years = _days_since(r.purchase_date, today) / 365.25
        ages.append(round(age_years, 1))
        active = r.status in ("In use", "In stock")
        if active:
            days_left = (date.fromisoformat(r.warranty_end) - today).days
            if days_left < 0:
                found.append("Warranty expired")
            elif days_left <= rules.warranty_warning_days:
                found.append(f"Warranty ending soon ({days_left} days)")
            limit = rules.replace_after_years.get(r.asset_type)
            if limit and age_years >= limit:
                found.append(f"Replacement due ({age_years:.1f} yrs old)")
        if r.status == "In use" and r.asset_type != "Monitor":
            if _days_since(r.last_patch_date, today) > rules.patch_max_days:
                found.append("Patches overdue")
        if r.status == "In use" and getattr(r, "employee_status", None) == "Terminated":
            found.append("Assigned to a former employee")
        issues_col.append(found)
    df["age_years"] = ages
    df["issues"] = [", ".join(f) for f in issues_col]
    df["issue_count"] = [len(f) for f in issues_col]
    return df


# --------------------------------------------------------------------------- #
# Security and access
# --------------------------------------------------------------------------- #
SEVERITY_ORDER = {"High": 0, "Medium": 1, "Low": 2}


def security_findings(accounts: pd.DataFrame, today: date, rules: Rules = DEFAULT_RULES) -> pd.DataFrame:
    """One row per problem found, with a severity and the fix."""
    rows = []
    for a in accounts.itertuples(index=False):
        if not a.is_enabled:
            continue
        who = (a.account_id, a.full_name, a.username, a.department)
        if a.employee_status == "Terminated":
            rows.append((*who, "High", "Former employee still has an active account",
                         "Disable the account today (offboarding gap)"))
            continue  # every other check is moot until this is fixed
        if a.is_admin and _days_since(a.last_access_review, today) > rules.access_review_days:
            rows.append((*who, "High", "Admin rights not reviewed in 90+ days",
                         "Confirm with their manager that admin access is still needed"))
        if not a.mfa_enabled:
            sev = "High" if a.is_admin else "Medium"
            rows.append((*who, sev, "Multi-factor authentication is off",
                         "Enroll the user in MFA"))
        if _days_since(a.last_password_change, today) > rules.password_max_days:
            rows.append((*who, "Medium", "Password older than 90 days",
                         "Require a password change at next sign-in"))
        if _days_since(a.last_login, today) > rules.inactive_login_days:
            rows.append((*who, "Low", "No sign-in for 60+ days",
                         "Check whether the account is still needed"))
    out = pd.DataFrame(rows, columns=["account_id", "full_name", "username", "department",
                                      "severity", "finding", "action"])
    out["_o"] = out["severity"].map(SEVERITY_ORDER)
    return out.sort_values(["_o", "full_name"]).drop(columns="_o").reset_index(drop=True)
