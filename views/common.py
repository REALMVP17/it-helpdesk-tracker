"""Shared UI helpers used by every page."""

from __future__ import annotations

import math
from datetime import datetime

import streamlit as st

SIM_NOTICE = (
    "**Simulated data.** Every employee, account, device and ticket in this app is randomly "
    "generated for demonstration. None of it is real company or employee data."
)

SLA_ICONS = {"Breached": "🔴 Breached", "At risk": "🟠 At risk", "On track": "🟢 On track", "Met": "✅ Met"}


def now() -> datetime:
    return datetime.now().replace(second=0, microsecond=0)


def sim_banner() -> None:
    st.info(SIM_NOTICE, icon="🧪")


def fmt_pct(v) -> str:
    return "n/a" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:.0f}%"


def fmt_hours(v) -> str:
    return "n/a" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:.1f} hrs"


def flash(message: str) -> None:
    """Show a message after the rerun that refreshes the page's data."""
    st.session_state["_flash"] = message
    st.rerun()


def show_flash() -> None:
    message = st.session_state.pop("_flash", None)
    if message:
        st.success(message)
