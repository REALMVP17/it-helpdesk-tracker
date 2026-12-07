"""Security & access: find risky accounts and fix them."""

from __future__ import annotations

import streamlit as st

from helpdesk import db, rules
from views.common import flash, now, show_flash, sim_banner

SEV_ICON = {"High": "🔴 High", "Medium": "🟠 Medium", "Low": "⚪ Low"}


def render(conn) -> None:
    st.title("Security & access")
    sim_banner()
    show_flash()

    today = now().date()
    accounts = db.list_accounts(conn)
    findings = rules.security_findings(accounts, today)

    c1, c2, c3 = st.columns(3)
    for col, sev in zip((c1, c2, c3), ("High", "Medium", "Low")):
        col.metric(f"{sev} findings", int((findings["severity"] == sev).sum()), border=True)

    st.subheader("Findings")
    sev = st.multiselect("Severity", ["High", "Medium", "Low"], default=["High", "Medium"], key="s_sev")
    view = findings[findings["severity"].isin(sev)] if sev else findings
    st.dataframe(
        view.assign(severity=view["severity"].map(SEV_ICON))[
            ["severity", "full_name", "username", "department", "finding", "action"]],
        hide_index=True, width="stretch",
        column_config={"severity": "Severity", "full_name": "Person", "username": "Username",
                       "department": "Dept", "finding": "Finding",
                       "action": st.column_config.TextColumn("What to do", width="large")},
    )

    st.subheader("Fix it")
    left, right = st.columns(2)
    with left:
        gaps = findings[findings["finding"].str.startswith("Former employee")]
        st.markdown("**Offboarding:** disable accounts of people who have left.")
        if gaps.empty:
            st.success("No former employees with active accounts.")
        else:
            labels = dict(zip(gaps["account_id"], gaps["full_name"] + " (" + gaps["username"] + ")"))
            picked = st.multiselect("Accounts to disable", list(labels), format_func=labels.get,
                                    default=list(labels), key="s_disable")
            if st.button("Disable selected", disabled=not picked, type="primary"):
                db.disable_accounts(conn, picked)
                flash(f"Disabled {len(picked)} account(s).")
    with right:
        stale = findings[findings["finding"].str.startswith("Admin rights")]
        st.markdown("**Access review:** record that a manager re-approved admin rights.")
        if stale.empty:
            st.success("All admin accounts reviewed in the last 90 days.")
        else:
            labels = dict(zip(stale["account_id"], stale["full_name"] + " (" + stale["username"] + ")"))
            picked = st.multiselect("Admins re-approved", list(labels), format_func=labels.get, key="s_review")
            if st.button("Record review", disabled=not picked):
                db.mark_access_reviewed(conn, picked, today.isoformat())
                flash(f"Recorded access review for {len(picked)} admin(s).")

    st.caption(f"Rules: passwords older than {rules.DEFAULT_RULES.password_max_days} days, admin reviews "
               f"every {rules.DEFAULT_RULES.access_review_days} days, inactive after "
               f"{rules.DEFAULT_RULES.inactive_login_days} days without sign-in.")
