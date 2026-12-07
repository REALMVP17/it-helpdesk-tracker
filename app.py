"""IT Help Desk Ticket & Asset Tracker: Streamlit entry point.

Run locally:   streamlit run app.py
"""

from __future__ import annotations

import streamlit as st

from helpdesk import db, seed
from views import about, assets, dashboard, report, security, tickets

st.set_page_config(page_title="IT Help Desk Tracker", page_icon="🛠️", layout="wide")


@st.cache_resource
def get_conn():
    """One shared connection, created once. Fills itself with simulated data on first run."""
    conn = db.get_connection()
    db.init_db(conn)
    if db.is_empty(conn):
        seed.seed_database(conn)
    return conn


PAGES = {
    "Dashboard": dashboard.render,
    "Ticket queue": tickets.render,
    "Assets": assets.render,
    "Security & access": security.render,
    "Weekly report": report.render,
    "About & data": about.render,
}

with st.sidebar:
    st.markdown("### 🛠️ IT Help Desk Tracker")
    choice = st.radio("Go to", list(PAGES), label_visibility="collapsed")
    st.divider()
    st.caption("🧪 All data is **simulated** for demonstration.")
    st.caption("Built with Python · SQLite · Streamlit")

PAGES[choice](get_conn())
