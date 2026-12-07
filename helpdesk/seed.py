"""Simulated data generator.

EVERYTHING created here is fake: employees, accounts, devices and tickets.
It exists so the app has realistic data without using any real company or
employee information.

Design choices worth knowing:
  * A fixed random seed makes the data reproducible (same seed, same data).
  * Tickets come from realistic templates, so their wording exercises the
    auto-triage rules, including a few that are deliberately ambiguous.
  * Response and resolution times are drawn so that roughly 1 in 10 tickets
    misses its SLA, and recent tickets are still open.
  * Known problems are planted on purpose: former employees whose accounts
    were never disabled, admins never re-reviewed, MFA turned off, unpatched
    and out-of-warranty devices. Every check in the app has something to find.

Rebuild the database from the project root:
    python -m helpdesk.seed --reset
"""

from __future__ import annotations

import argparse
import random
import sqlite3
from datetime import date, datetime, timedelta

from helpdesk import db, triage
from helpdesk.rules import fmt_ts

FIRST = ["Alicia", "Brandon", "Chloe", "Darius", "Elena", "Felix", "Gabrielle", "Hector",
         "Imani", "Jamal", "Kendra", "Luis", "Monique", "Nathan", "Olivia", "Quentin",
         "Rosa", "Terrence", "Vanessa", "Wesley"]
LAST = ["Abbott", "Barnes", "Castillo", "Dawson", "Ellis", "Fleming", "Guzman", "Holloway",
        "Irving", "Jennings", "Kramer", "Lawson", "Mendoza", "Norris", "Okafor", "Pierce"]

TITLES = {
    "Operations": ["Operations Coordinator", "Shift Supervisor", "Logistics Analyst"],
    "Finance": ["Accountant", "Payroll Specialist", "Financial Analyst"],
    "Sales": ["Account Executive", "Sales Representative", "Sales Manager"],
    "HR": ["HR Generalist", "Recruiter"],
    "Customer Service": ["Support Representative", "Team Lead"],
}

# (subject, description, category, priority, weight)
TEMPLATES = [
    ("Locked out of my account", "I typed my password wrong too many times and now I'm locked out.", "Access", "High", 6),
    ("Password reset needed", "My password expired over the weekend and I need a reset.", "Access", "Medium", 7),
    ("Authenticator app not working on new phone", "Got a new phone and the authenticator app doesn't have my account.", "Access", "Medium", 4),
    ("Need access to the shared drive", "Please give me permission to the Finance folder on the shared drive. No rush.", "Access", "Low", 4),
    ("Outlook keeps asking for my password", "Outlook pops up a password prompt every few minutes.", "Email", "Medium", 3),
    ("Can't send email with attachment", "Emails with large attachments bounce back.", "Email", "Medium", 3),
    ("Add me to a distribution list", "Please add me to the sales team distribution list when you can.", "Email", "Low", 3),
    ("Shared mailbox missing", "The customer service shared mailbox disappeared from my inbox.", "Email", "Medium", 2),
    ("VPN won't connect", "VPN keeps failing to connect when I work from home.", "Network", "High", 5),
    ("Wi-Fi drops in conference room", "The wifi in the second floor conference room keeps disconnecting.", "Network", "Medium", 3),
    ("Internet is down for the entire office", "The internet is down for everyone on our floor and we cannot work.", "Network", "Critical", 1),
    ("Laptop screen cracked", "Dropped my laptop and the screen is cracked.", "Hardware", "High", 3),
    ("Laptop battery dies fast", "My laptop battery only lasts about an hour now.", "Hardware", "Medium", 4),
    ("Printer jammed", "The third floor printer is jammed again.", "Hardware", "Low", 3),
    ("Request for a second monitor", "Could I get a new monitor for my desk? When you can.", "Hardware", "Low", 3),
    ("Docking station not working", "My dock stopped charging my laptop and both monitors are blank.", "Hardware", "Medium", 3),
    ("Excel crashes when opening files", "Excel freezes and crashes every time I open the monthly report.", "Software", "Medium", 5),
    ("Need software installed", "Please install the PDF editor; my license request was approved.", "Software", "Low", 4),
    ("App error after update", "After the latest update the CRM application shows an error on login.", "Software", "High", 3),
    ("Suspicious email asking for gift cards", "Got a suspicious email pretending to be our CEO asking for gift cards. Looks like phishing.", "Security", "High", 3),
    ("Clicked a link in a phishing email", "I clicked a link in an email that I think was phishing and entered my password. Urgent.", "Security", "Critical", 1),
    ("Possible virus on my laptop", "Pop-ups everywhere; I think my laptop has a virus.", "Security", "High", 2),
]

RESOLUTIONS = {
    "Access": "Reset credentials and confirmed the user can sign in.",
    "Email": "Repaired mail profile and confirmed send/receive.",
    "Network": "Reset connection profile; confirmed stable connection.",
    "Hardware": "Repaired or swapped the device and updated the asset record.",
    "Software": "Reinstalled/updated the application and verified it opens.",
    "Security": "Contained the threat, reset password, and reported to security lead.",
}


def _business_time(rng: random.Random, day: date) -> datetime:
    return datetime(day.year, day.month, day.day, rng.randint(8, 16), rng.choice([0, 10, 20, 30, 40, 50]))


def seed_database(conn: sqlite3.Connection, now: datetime | None = None, weeks: int = 12,
                  employee_count: int = 45, seed: int = 42) -> dict:
    rng = random.Random(seed)
    now = (now or datetime.now()).replace(second=0, microsecond=0)
    today = now.date()

    # ---- Employees ----------------------------------------------------------
    names = rng.sample([f"{f} {l}" for f in FIRST for l in LAST], employee_count)
    employees = []  # (id, department, is_it, status)
    for i, name in enumerate(names):
        if i < 4:
            dept, title, is_it = "IT", "IT Support Specialist", 1
        else:
            dept = rng.choice(list(TITLES))
            title, is_it = rng.choice(TITLES[dept]), 0
        status, term = "Active", None
        if i in (10, 20, 30):                           # three recent departures
            status, term = "Terminated", (today - timedelta(days=rng.randint(10, 60))).isoformat()
        cur = conn.execute(
            """INSERT INTO employees (employee_code, full_name, department, job_title, is_it_staff,
                                      status, termination_date) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (f"SIM-E{101 + i}", name, dept, title, is_it, status, term))
        employees.append((cur.lastrowid, dept, is_it, status))

    technicians = [e[0] for e in employees if e[2]]
    active_staff = [e[0] for e in employees if e[3] == "Active" and not e[2]]

    # ---- Accounts (planted problems are labeled) ----------------------------
    for i, (emp_id, dept, is_it, status) in enumerate(employees):
        enabled = 1
        if status == "Terminated":
            enabled = 0 if i == 30 else 1               # two offboarding gaps
        is_admin = 1 if is_it or i in (5, 6) else 0     # IT plus two "temporary" admins
        mfa = 0 if rng.random() < 0.1 else 1
        pw_days = rng.randint(0, 150)
        login_days = rng.choice([0, 1, 2, 3, 5, 8]) if rng.random() > 0.08 else rng.randint(65, 140)
        review = (today - timedelta(days=rng.choice([20, 45, 120, 200]))).isoformat() if is_admin else None
        conn.execute(
            """INSERT INTO accounts (employee_id, username, is_enabled, is_admin, mfa_enabled,
                                     last_password_change, last_login, last_access_review)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (emp_id, f"sim.user{101 + i}", enabled, is_admin, mfa,
             (today - timedelta(days=pw_days)).isoformat(),
             (today - timedelta(days=login_days)).isoformat(), review))

    # ---- Assets -------------------------------------------------------------
    laptop_of: dict[int, int] = {}
    tag_n = {"LT": 0, "PH": 0, "MN": 0, "DT": 0}

    def add_asset(kind, code, model, owner, status="In use"):
        tag_n[code] += 1
        purchased = today - timedelta(days=int(rng.triangular(30, 5 * 365, 400)))  # mostly newer
        patch = None
        if kind != "Monitor":
            patch = (today - timedelta(days=rng.randint(0, 25) if rng.random() > 0.2 else rng.randint(35, 120))).isoformat()
        cur = conn.execute(
            """INSERT INTO assets (asset_tag, asset_type, model, assigned_to, purchase_date,
                                   warranty_end, last_patch_date, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (f"SIM-{code}-{tag_n[code]:04d}", kind, model, owner, purchased.isoformat(),
             (purchased + timedelta(days=4 * 365)).isoformat(), patch, status))
        return cur.lastrowid

    for emp_id, dept, is_it, status in employees:
        if status == "Terminated" and emp_id != employees[10][0]:
            continue                                     # one former employee still has a laptop
        laptop_of[emp_id] = add_asset("Laptop", "LT", rng.choice(["14-inch business laptop", "15-inch business laptop"]), emp_id)
        if dept in ("Sales", "Operations", "IT") or rng.random() < 0.3:
            add_asset("Phone", "PH", "Company smartphone", emp_id)
        if rng.random() < 0.5:
            add_asset("Monitor", "MN", "24-inch monitor", emp_id)
    for _ in range(4):
        add_asset("Laptop", "LT", "14-inch business laptop", None, "In stock")
    add_asset("Desktop", "DT", "Front desk desktop", None, "In use")
    add_asset("Laptop", "LT", "15-inch business laptop", None, "Repair")

    # ---- Tickets ------------------------------------------------------------
    sla = {p: (r, s) for p, r, s in db.DEFAULT_SLA}
    weights = [t[4] for t in TEMPLATES]
    start = today - timedelta(weeks=weeks)
    ticket_rows = []
    day = start
    while day <= today:
        if day.weekday() < 5:
            for _ in range(rng.randint(3, 8)):
                subject, desc, cat, pri, _w = rng.choices(TEMPLATES, weights)[0]
                opened = _business_time(rng, day)
                if opened > now:
                    continue
                requester = rng.choice(active_staff)
                resp_h, res_h = sla[pri]
                respond_at = opened + timedelta(hours=rng.expovariate(1 / (resp_h * 0.45)))
                resolve_at = respond_at + timedelta(hours=rng.expovariate(1 / (res_h * 0.35)))

                # Work from the last few days is often still in the queue.
                still_open = (now - opened).days <= 4 and rng.random() < 0.45
                if respond_at > now or (still_open and rng.random() < 0.25):
                    status, first_resp, resolved, tech = "New", None, None, None
                else:
                    tech = rng.choice(technicians)
                    first_resp = fmt_ts(respond_at)
                    if resolve_at > now or still_open:
                        status, resolved = rng.choice(["In progress", "In progress", "Waiting on user"]), None
                    else:
                        resolved = fmt_ts(resolve_at)
                        status = "Closed" if (now - resolve_at).days >= 3 else "Resolved"

                guess = triage.suggest(subject, desc)
                source = "Auto" if (guess.category == cat and not guess.needs_review) else "Manual"
                asset = laptop_of.get(requester) if cat in ("Hardware", "Security") else None
                ticket_rows.append((fmt_ts(opened), requester, asset, subject, desc, cat, pri, status,
                                    tech, first_resp, resolved, source,
                                    RESOLUTIONS[cat] if resolved else None))
        day += timedelta(days=1)

    conn.executemany(
        """INSERT INTO tickets (opened_at, requester_id, asset_id, subject, description, category,
                                priority, status, assigned_to, first_response_at, resolved_at,
                                triage_source, resolution_note)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", ticket_rows)
    conn.commit()

    db.set_meta(conn, "data_source", "SIMULATED")
    db.set_meta(conn, "seeded_at", fmt_ts(now))
    db.set_meta(conn, "random_seed", str(seed))
    return {"employees": len(employees), "assets": sum(tag_n.values()), "tickets": len(ticket_rows)}


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate simulated help desk data.")
    parser.add_argument("--reset", action="store_true", help="drop existing data first")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    conn = db.get_connection()
    if args.reset:
        db.reset_db(conn)
    else:
        db.init_db(conn)
        if not db.is_empty(conn):
            print("Database already has data. Use --reset to rebuild it.")
            return
    print("Seeded SIMULATED data:", seed_database(conn, seed=args.seed))


if __name__ == "__main__":
    main()
