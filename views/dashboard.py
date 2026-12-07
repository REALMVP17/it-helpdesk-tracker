"""Help desk dashboard: the queue's health at a glance."""

from __future__ import annotations

from datetime import timedelta

import pandas as pd
import streamlit as st

from helpdesk import db, rules
from views.common import SLA_ICONS, fmt_hours, fmt_pct, now, show_flash, sim_banner


def render(conn) -> None:
    st.title("Help desk dashboard")
    sim_banner()
    show_flash()
    if db.is_empty(conn):
        st.info("No data yet. Go to About & data and reset to load simulated data.")
        return

    t_now = now()
    days = st.segmented_control("Period", [7, 30, 90], default=7, format_func=lambda d: f"Last {d} days",
                                key="dash_days") or 7
    since = t_now - timedelta(days=days)
    prev_since = since - timedelta(days=days)

    tickets = rules.add_sla(db.list_tickets(conn), t_now)
    kpi = rules.sla_kpis(tickets, since)
    prev = rules.sla_kpis(tickets, prev_since, until=since)
    findings = rules.security_findings(db.list_accounts(conn), t_now.date())
    assets = rules.flag_assets(db.list_assets(conn), t_now.date())

    def delta(key, unit="pts"):
        a, b = kpi[key], prev[key]
        if pd.isna(a) or pd.isna(b):
            return None
        return f"{a - b:+.0f} {unit}"

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Open tickets", kpi["open"], f"{kpi['open_breached']} past SLA",
              delta_color="off", border=True)
    c2.metric("Resolved within SLA", fmt_pct(kpi["resolve_compliance"]), delta("resolve_compliance"),
              border=True, help="Share of tickets resolved in this period that met their resolve target.")
    c3.metric("Median time to resolve", fmt_hours(kpi["median_resolve_hours"]),
              delta("median_resolve_hours", "hrs"), delta_color="inverse", border=True)
    high = int((findings["severity"] == "High").sum()) if not findings.empty else 0
    c4.metric("High-risk security findings", high, border=True,
              help="Offboarding gaps, unreviewed admins, MFA off on admins. See Security & access.")

    # ---- Queue -------------------------------------------------------------
    st.subheader("Open queue by SLA status")
    open_t = tickets[tickets["is_open"]].copy()
    if open_t.empty:
        st.success("Queue is clear.")
    else:
        order = {"Breached": 0, "At risk": 1, "On track": 2}
        open_t["_o"] = open_t["sla_state"].map(order)
        open_t["SLA"] = open_t["sla_state"].map(SLA_ICONS)
        st.dataframe(
            open_t.sort_values(["_o", "opened_at"])[
                ["ticket_id", "SLA", "priority", "category", "subject", "requester", "technician",
                 "status", "hours_open", "resolve_due"]],
            hide_index=True, width="stretch",
            column_config={"ticket_id": st.column_config.NumberColumn("#", format="%d"),
                           "priority": "Priority", "category": "Category", "subject": "Subject",
                           "requester": "Requester", "technician": "Technician", "status": "Status",
                           "hours_open": st.column_config.NumberColumn("Hours open", format="%.0f"),
                           "resolve_due": "Resolve by"},
        )

    # ---- Trends ------------------------------------------------------------
    left, right = st.columns(2)
    with left:
        st.subheader("Tickets opened per week")
        weekly = tickets.assign(week=pd.to_datetime(tickets["opened_at"]).dt.to_period("W").dt.start_time)
        by_week = weekly.groupby(["week", "category"]).size().unstack(fill_value=0)
        st.bar_chart(by_week, y_label="Tickets")
    with right:
        st.subheader(f"Opened in the last {days} days")
        recent = tickets[tickets["opened_at"] >= rules.fmt_ts(since)]
        st.bar_chart(recent["category"].value_counts(), horizontal=True)

    # ---- Other risks ---------------------------------------------------------
    st.subheader("Other things that need attention")
    dev_issues = int((assets["issue_count"] > 0).sum())
    items = [
        f"**{high}** high-risk account findings and **{len(findings) - high}** others (Security & access page)",
        f"**{dev_issues}** devices with problems: patches, warranty or replacement (Assets page)",
        f"**{kpi['at_risk']}** open tickets have used 75%+ of their time and could breach soon",
    ]
    st.markdown("\n".join(f"- {i}" for i in items))
