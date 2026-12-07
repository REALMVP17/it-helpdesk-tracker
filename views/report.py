"""Weekly report: preview and download the same report the scheduled job writes."""

from __future__ import annotations

import streamlit as st

from helpdesk import db, report
from views.common import now, sim_banner


def render(conn) -> None:
    st.title("Weekly report")
    sim_banner()
    if db.is_empty(conn):
        st.info("No data yet. Go to About & data and reset to load simulated data.")
        return
    t_now = now()
    md = report.build_report(conn, t_now)
    st.download_button("Download report (.md)", md.encode("utf-8"),
                       file_name=f"helpdesk_weekly_report_{t_now:%Y-%m-%d}_SIMULATED.md",
                       mime="text/markdown")
    st.caption("A scheduled GitHub Actions job also writes this report every Monday to "
               "reports/weekly_report.md in the repository.")
    st.divider()
    st.markdown(md)
