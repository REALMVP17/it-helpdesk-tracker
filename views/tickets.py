"""Ticket queue: create tickets with auto-triage, work them, and close them out."""

from __future__ import annotations

import streamlit as st

from helpdesk import db, rules, triage
from views.common import SLA_ICONS, flash, now, show_flash, sim_banner


def _new_ticket(conn) -> None:
    if st.session_state.pop("_clear_new", False):
        for k in ("new_subject", "new_desc"):
            st.session_state.pop(k, None)

    st.markdown("Type the problem first. The app suggests a category and priority as you go.")
    subject = st.text_input("Subject", key="new_subject", placeholder="Locked out of my account")
    desc = st.text_area("Description", key="new_desc",
                        placeholder="I typed my password wrong too many times and now I'm locked out.")
    guess = triage.suggest(subject, desc)
    if subject or desc:
        if guess.category:
            st.caption(f"Suggested: **{guess.category}**, **{guess.priority}** priority "
                       f"(confidence {guess.confidence:.0%}; matched: {', '.join(guess.matched)})")
        else:
            st.caption("No keywords matched. Pick a category yourself.")
        if guess.needs_review:
            st.warning("Low confidence. Check the category before saving.", icon="⚠️")

    employees = db.list_employees(conn)
    names = dict(zip(employees["employee_id"], employees["full_name"] + " · " + employees["department"]))
    with st.form("new_ticket"):
        c1, c2, c3 = st.columns(3)
        requester = c1.selectbox("Requester", list(names), format_func=names.get)
        cat_idx = db.CATEGORIES.index(guess.category) if guess.category else 0
        category = c2.selectbox("Category", db.CATEGORIES, index=cat_idx)
        priority = c3.selectbox("Priority", db.PRIORITIES, index=db.PRIORITIES.index(guess.priority))
        if st.form_submit_button("Create ticket", type="primary"):
            if not subject.strip():
                st.error("Add a subject first.")
            else:
                source = "Auto" if (category == guess.category and priority == guess.priority) else "Manual"
                ticket_id = db.create_ticket(conn, rules.fmt_ts(now()), requester, subject.strip(),
                                             desc.strip() or subject.strip(), category, priority,
                                             triage_source=source)
                st.session_state["_clear_new"] = True
                flash(f"Ticket #{ticket_id} created ({category}, {priority}).")


def _work_ticket(conn, open_t) -> None:
    if open_t.empty:
        st.success("No open tickets.")
        return
    labels = {int(r.ticket_id): f"#{r.ticket_id} · {r.priority} · {r.subject} ({r.requester})"
              for r in open_t.itertuples(index=False)}
    ticket_id = st.selectbox("Ticket", list(labels), format_func=labels.get, key="work_id")
    row = open_t[open_t["ticket_id"] == ticket_id].iloc[0]
    st.caption(f"{row['description']}  \nOpened {row['opened_at']} · Resolve by {row['resolve_due']} · "
               f"{SLA_ICONS[row['sla_state']]}")

    techs = db.list_technicians(conn)
    tech_names = dict(zip(techs["employee_id"], techs["full_name"]))
    tech_ids = [None] + list(tech_names)
    current = int(row["assigned_to"]) if row["assigned_to"] == row["assigned_to"] and row["assigned_to"] else None
    with st.form("work_ticket"):
        c1, c2 = st.columns(2)
        status = c1.selectbox("Status", db.STATUSES, index=db.STATUSES.index(row["status"]))
        tech = c2.selectbox("Technician", tech_ids, index=tech_ids.index(current) if current in tech_ids else 0,
                            format_func=lambda i: "Unassigned" if i is None else tech_names[i])
        note = st.text_input("Resolution note (when resolving)")
        if st.form_submit_button("Update ticket", type="primary"):
            if status in ("Resolved", "Closed") and not note.strip():
                st.error("Add a short resolution note so the fix is documented.")
            else:
                db.update_ticket(conn, ticket_id, status, tech, rules.fmt_ts(now()), note.strip())
                flash(f"Ticket #{ticket_id} updated to {status}.")


def render(conn) -> None:
    st.title("Ticket queue")
    sim_banner()
    show_flash()
    if db.is_empty(conn):
        st.info("No data yet. Go to About & data and reset to load simulated data.")
        return

    tickets = rules.add_sla(db.list_tickets(conn), now())
    open_t = tickets[tickets["is_open"]]

    queue, work, new, history = st.tabs(["Open queue", "Work a ticket", "New ticket", "All tickets"])
    with queue:
        c1, c2 = st.columns(2)
        pri = c1.multiselect("Priority", db.PRIORITIES, key="q_pri")
        cat = c2.multiselect("Category", db.CATEGORIES, key="q_cat")
        view = open_t
        if pri:
            view = view[view["priority"].isin(pri)]
        if cat:
            view = view[view["category"].isin(cat)]
        st.dataframe(
            view.assign(SLA=view["sla_state"].map(SLA_ICONS))[
                ["ticket_id", "SLA", "priority", "category", "subject", "requester", "technician",
                 "status", "opened_at", "resolve_due"]],
            hide_index=True, width="stretch",
            column_config={"ticket_id": st.column_config.NumberColumn("#", format="%d"),
                           "priority": "Priority", "category": "Category", "subject": "Subject",
                           "requester": "Requester", "technician": "Technician", "status": "Status",
                           "opened_at": "Opened", "resolve_due": "Resolve by"},
        )
    with work:
        _work_ticket(conn, open_t)
    with new:
        _new_ticket(conn)
    with history:
        search = st.text_input("Search subject or requester", key="hist_q")
        view = tickets
        if search:
            mask = (view["subject"].str.contains(search, case=False) |
                    view["requester"].str.contains(search, case=False))
            view = view[mask]
        st.dataframe(
            view[["ticket_id", "opened_at", "priority", "category", "subject", "requester",
                  "technician", "status", "sla_state", "triage_source", "resolution_note"]],
            hide_index=True, width="stretch",
            column_config={"ticket_id": st.column_config.NumberColumn("#", format="%d"),
                           "opened_at": "Opened", "priority": "Priority", "category": "Category",
                           "subject": "Subject", "requester": "Requester", "technician": "Technician",
                           "status": "Status", "sla_state": "SLA", "triage_source": "Triage",
                           "resolution_note": "Resolution"},
        )
