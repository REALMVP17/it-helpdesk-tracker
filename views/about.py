"""About & data: rules, auto-triage accuracy, exports and reset."""

from __future__ import annotations

from dataclasses import asdict

import pandas as pd
import streamlit as st

from helpdesk import db, rules, seed, triage
from views.common import SIM_NOTICE, flash, show_flash


def render(conn) -> None:
    st.title("About & data")
    show_flash()
    st.warning(SIM_NOTICE, icon="🧪")
    st.markdown(
        "A portfolio project: an IT help desk tool that tracks tickets against response and "
        "resolution targets (SLAs), suggests a category and priority for new tickets, keeps a "
        "device inventory, and flags account security risks. Not affiliated with any company."
    )

    st.subheader("SLA targets")
    st.dataframe(db.get_sla_policies(conn), hide_index=True, width="stretch",
                 column_config={"priority": "Priority", "response_hours": "First response (hrs)",
                                "resolve_hours": "Resolve (hrs)"})

    st.subheader("Other rules")
    r = asdict(rules.DEFAULT_RULES)
    replace = r.pop("replace_after_years")
    rows = [(k.replace("_", " ").capitalize(), v) for k, v in r.items()]
    rows += [(f"Replace {k.lower()}s after (years)", v) for k, v in replace.items()]
    st.dataframe(pd.DataFrame(rows, columns=["Rule", "Value"]).astype(str), hide_index=True, width="stretch")

    st.subheader("How accurate is auto-triage?")
    tickets = db.list_tickets(conn)
    if not tickets.empty:
        guesses = [triage.suggest(s, d) for s, d in zip(tickets["subject"], tickets["description"])]
        cat_ok = sum(g.category == c for g, c in zip(guesses, tickets["category"])) / len(tickets)
        pri_ok = sum(g.priority == p for g, p in zip(guesses, tickets["priority"])) / len(tickets)
        c1, c2 = st.columns(2)
        c1.metric("Category matches the final category", f"{cat_ok:.0%}", border=True)
        c2.metric("Priority matches the final priority", f"{pri_ok:.0%}", border=True)
        st.caption("Measured against every ticket's final, technician-confirmed values. "
                   "Priority is harder: urgency often depends on context the words don't show.")

    st.subheader("Export data (CSV)")
    cols = st.columns(3)
    for i, table in enumerate(["tickets", "assets", "accounts", "employees", "sla_policies"]):
        csv = db.export_table(conn, table).to_csv(index=False).encode("utf-8")
        cols[i % 3].download_button(table, csv, file_name=f"{table}_SIMULATED.csv", mime="text/csv",
                                    key=f"dl_{table}")

    st.subheader("Reset simulated data")
    st.caption(f"Generated {db.get_meta(conn, 'seeded_at')} with random seed {db.get_meta(conn, 'random_seed')}.")
    confirm = st.checkbox("I understand this deletes everything entered in the app")
    if st.button("Reset and regenerate", disabled=not confirm):
        db.reset_db(conn)
        seed.seed_database(conn)
        flash("Database rebuilt with fresh simulated data.")
