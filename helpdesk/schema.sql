-- IT Help Desk Ticket & Asset Tracker: database schema (SQLite)
-- All rows in this database are SIMULATED for demonstration purposes.
--
-- Design notes
--   * Timestamps are ISO-8601 text ('YYYY-MM-DD HH:MM'); dates are 'YYYY-MM-DD'.
--     ISO text sorts correctly as a string and is easy to read in exports.
--   * SLA targets live in their own table (sla_policies) instead of being
--     hard-coded, so a manager can change them without touching the code.
--   * CHECK constraints keep categories, priorities and statuses valid even
--     if data comes in from somewhere other than the UI.

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS app_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS employees (
    employee_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_code    TEXT NOT NULL UNIQUE,      -- e.g. SIM-E101
    full_name        TEXT NOT NULL,
    department       TEXT NOT NULL CHECK (department IN
                     ('Operations', 'Finance', 'Sales', 'HR', 'Customer Service', 'IT')),
    job_title        TEXT NOT NULL,
    is_it_staff      INTEGER NOT NULL DEFAULT 0 CHECK (is_it_staff IN (0, 1)),
    status           TEXT NOT NULL DEFAULT 'Active' CHECK (status IN ('Active', 'Terminated')),
    termination_date TEXT
);

-- One login account per employee (identity and access data).
CREATE TABLE IF NOT EXISTS accounts (
    account_id           INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id          INTEGER NOT NULL UNIQUE REFERENCES employees(employee_id) ON DELETE CASCADE,
    username             TEXT NOT NULL UNIQUE,
    is_enabled           INTEGER NOT NULL DEFAULT 1 CHECK (is_enabled IN (0, 1)),
    is_admin             INTEGER NOT NULL DEFAULT 0 CHECK (is_admin IN (0, 1)),
    mfa_enabled          INTEGER NOT NULL DEFAULT 1 CHECK (mfa_enabled IN (0, 1)),
    last_password_change TEXT NOT NULL,
    last_login           TEXT,
    last_access_review   TEXT                    -- admins should be reviewed regularly
);

CREATE TABLE IF NOT EXISTS assets (
    asset_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_tag       TEXT NOT NULL UNIQUE,        -- e.g. SIM-LT-0001
    asset_type      TEXT NOT NULL CHECK (asset_type IN ('Laptop', 'Desktop', 'Phone', 'Monitor')),
    model           TEXT NOT NULL,               -- generic description, not a real product
    assigned_to     INTEGER REFERENCES employees(employee_id) ON DELETE SET NULL,
    purchase_date   TEXT NOT NULL,
    warranty_end    TEXT NOT NULL,
    last_patch_date TEXT,                        -- NULL for devices that don't get patches
    status          TEXT NOT NULL DEFAULT 'In use' CHECK (status IN ('In use', 'In stock', 'Repair', 'Retired'))
);

CREATE TABLE IF NOT EXISTS sla_policies (
    priority       TEXT PRIMARY KEY CHECK (priority IN ('Critical', 'High', 'Medium', 'Low')),
    response_hours REAL NOT NULL CHECK (response_hours > 0),
    resolve_hours  REAL NOT NULL CHECK (resolve_hours >= response_hours)
);

CREATE TABLE IF NOT EXISTS tickets (
    ticket_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    opened_at         TEXT NOT NULL,
    requester_id      INTEGER NOT NULL REFERENCES employees(employee_id),
    asset_id          INTEGER REFERENCES assets(asset_id) ON DELETE SET NULL,
    subject           TEXT NOT NULL,
    description       TEXT NOT NULL,
    category          TEXT NOT NULL CHECK (category IN
                      ('Access', 'Hardware', 'Software', 'Network', 'Email', 'Security')),
    priority          TEXT NOT NULL REFERENCES sla_policies(priority),
    status            TEXT NOT NULL DEFAULT 'New' CHECK (status IN
                      ('New', 'In progress', 'Waiting on user', 'Resolved', 'Closed')),
    assigned_to       INTEGER REFERENCES employees(employee_id),
    first_response_at TEXT,
    resolved_at       TEXT,
    triage_source     TEXT NOT NULL DEFAULT 'Manual' CHECK (triage_source IN ('Auto', 'Manual')),
    resolution_note   TEXT
);

CREATE INDEX IF NOT EXISTS idx_tickets_opened   ON tickets(opened_at);
CREATE INDEX IF NOT EXISTS idx_tickets_status   ON tickets(status);
CREATE INDEX IF NOT EXISTS idx_assets_assigned  ON assets(assigned_to);

-- Tickets joined to people and their SLA targets, ready for reporting.
CREATE VIEW IF NOT EXISTS v_ticket_detail AS
SELECT
    t.ticket_id,
    t.opened_at,
    t.subject,
    t.description,
    t.category,
    t.priority,
    t.status,
    t.triage_source,
    t.first_response_at,
    t.resolved_at,
    t.resolution_note,
    t.requester_id,
    r.full_name   AS requester,
    r.department  AS department,
    t.assigned_to,
    tech.full_name AS technician,
    t.asset_id,
    a.asset_tag,
    s.response_hours,
    s.resolve_hours
FROM tickets t
JOIN employees r          ON r.employee_id = t.requester_id
LEFT JOIN employees tech  ON tech.employee_id = t.assigned_to
LEFT JOIN assets a        ON a.asset_id = t.asset_id
JOIN sla_policies s       ON s.priority = t.priority;
