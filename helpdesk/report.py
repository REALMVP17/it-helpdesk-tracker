"""Weekly help desk report, written as Markdown.

Used two ways:
  * the "Weekly report" page in the app previews and downloads it, and
  * a scheduled GitHub Actions workflow runs this module every Monday and
    commits the result to reports/weekly_report.md (see .github/workflows).

Run it yourself from the project root:
    python -m helpdesk.report --out reports/weekly_report.md
"""

from __future__ import annotations

import argparse
import math
from datetime import datetime, timedelta
from pathlib import Path

from helpdesk import db, rules, seed


def _pct(v: float) -> str:
    return "n/a" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:.0f}%"


def _num(v: float, unit: str = "") -> str:
    return "n/a" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:.1f}{unit}"


def build_report(conn, now: datetime) -> str:
    week_ago = now - timedelta(days=7)
    tickets = rules.add_sla(db.list_tickets(conn), now)
    kpi = rules.sla_kpis(tickets, week_ago)
    last_week = tickets[tickets["opened_at"] >= rules.fmt_ts(week_ago)]
    open_breached = tickets[tickets["is_open"] & (tickets["sla_state"] == rules.SLA_BREACHED)]
    assets = rules.flag_assets(db.list_assets(conn), now.date())
    findings = rules.security_findings(db.list_accounts(conn), now.date())

    lines = [
        "# IT Help Desk Weekly Report",
        "",
        f"**Week ending {now:%B %d, %Y}** · Generated {now:%Y-%m-%d %H:%M}",
        "",
        "> All data in this report is SIMULATED for a portfolio project. No real company or employee data.",
        "",
        "## Summary",
        "",
        "| Measure | This week |",
        "| --- | --- |",
        f"| Tickets opened | {kpi['opened']} |",
        f"| Tickets resolved | {kpi['resolved']} |",
        f"| Resolved within SLA | {_pct(kpi['resolve_compliance'])} |",
        f"| First response within SLA | {_pct(kpi['response_compliance'])} |",
        f"| Median time to resolve | {_num(kpi['median_resolve_hours'], ' hrs')} |",
        f"| Open tickets now | {kpi['open']} ({kpi['open_breached']} past SLA) |",
        f"| Tickets auto-triaged | {_pct(kpi['auto_triaged_pct'])} |",
        "",
        "## Tickets by category",
        "",
        "| Category | Opened |",
        "| --- | --- |",
    ]
    for cat, n in last_week["category"].value_counts().items():
        lines.append(f"| {cat} | {n} |")

    lines += ["", "## Open tickets past SLA", ""]
    if open_breached.empty:
        lines.append("None.")
    else:
        lines += ["| Ticket | Priority | Subject | Hours open |", "| --- | --- | --- | --- |"]
        for r in open_breached.sort_values("hours_open", ascending=False).itertuples():
            lines.append(f"| #{r.ticket_id} | {r.priority} | {r.subject} | {r.hours_open:.0f} |")

    lines += ["", "## Security and access", ""]
    if findings.empty:
        lines.append("No findings.")
    else:
        for sev, group in findings.groupby("severity", sort=False):
            lines.append(f"- **{sev}:** {len(group)} finding(s), e.g. {group.iloc[0]['finding'].lower()}")

    lines += ["", "## Devices", ""]
    issue_list = assets.loc[assets["issue_count"] > 0, "issues"].str.split(", ").explode()
    if issue_list.empty:
        lines.append("No device issues.")
    else:
        kinds = issue_list.str.replace(r" \(.*| in \d+ days", "", regex=True).value_counts()
        for kind, n in kinds.items():
            lines.append(f"- {kind}: {n}")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Write the weekly help desk report.")
    parser.add_argument("--out", default="reports/weekly_report.md")
    args = parser.parse_args()
    now = datetime.now().replace(second=0, microsecond=0)
    conn = db.get_connection(":memory:")      # fresh simulated data, nothing saved
    db.init_db(conn)
    seed.seed_database(conn, now=now)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(build_report(conn, now), encoding="utf-8")
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
