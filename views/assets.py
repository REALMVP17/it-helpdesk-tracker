"""Asset inventory: who has which device, and which devices need attention."""

from __future__ import annotations

import streamlit as st

from helpdesk import db, rules
from views.common import flash, now, show_flash, sim_banner


def render(conn) -> None:
    st.title("Assets")
    sim_banner()
    show_flash()
    if db.is_empty(conn):
        st.info("No data yet. Go to About & data and reset to load simulated data.")
        return

    today = now().date()
    assets = rules.flag_assets(db.list_assets(conn), today)
    r = rules.DEFAULT_RULES

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Devices", len(assets), border=True)
    c2.metric("In use", int((assets["status"] == "In use").sum()), border=True)
    c3.metric("Patches overdue", int(assets["issues"].str.contains("Patches overdue").sum()), border=True,
              help=f"No updates in {r.patch_max_days}+ days.")
    c4.metric("Need replacing or warranty", int(assets["issues"].str.contains("Warranty|Replacement").sum()),
              border=True)

    c1, c2 = st.columns(2)
    types = c1.multiselect("Type", db.ASSET_TYPES, key="a_type")
    only = c2.toggle("Only devices with issues", value=True, key="a_only")
    view = assets
    if types:
        view = view[view["asset_type"].isin(types)]
    if only:
        view = view[view["issue_count"] > 0]

    st.caption("Tick devices you've just patched, then record the patch.")
    table = view.assign(patched=False)[
        ["patched", "asset_id", "asset_tag", "asset_type", "model", "assigned_name", "department",
         "status", "age_years", "warranty_end", "last_patch_date", "issues"]]
    edited = st.data_editor(
        table, hide_index=True, width="stretch", key="asset_editor",
        disabled=[c for c in table.columns if c != "patched"],
        column_config={"patched": st.column_config.CheckboxColumn("Patched?"), "asset_id": None,
                       "asset_tag": "Tag", "asset_type": "Type", "model": "Model",
                       "assigned_name": "Assigned to", "department": "Dept", "status": "Status",
                       "age_years": st.column_config.NumberColumn("Age (yrs)", format="%.1f"),
                       "warranty_end": "Warranty ends", "last_patch_date": "Last patched",
                       "issues": st.column_config.TextColumn("Issues", width="large")},
    )
    ticked = edited.loc[edited["patched"], "asset_id"].tolist()
    if st.button(f"Record patch for {len(ticked)} device(s)", disabled=not ticked, type="primary"):
        db.record_patch(conn, ticked, today.isoformat())
        flash(f"Recorded today's patch on {len(ticked)} device(s).")

    st.subheader("Devices by type and status")
    st.bar_chart(assets.groupby(["asset_type", "status"]).size().unstack(fill_value=0))
