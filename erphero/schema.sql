-- ERP Hero schema. SQLite 3.
-- Money is stored as integer cents (USD). Timestamps are ISO-8601 UTC text.
-- There is deliberately nothing here that models revoking or disabling an agent (spec 1.3).

CREATE TABLE users (
    id                INTEGER PRIMARY KEY,
    user_number       TEXT NOT NULL UNIQUE,
    full_name         TEXT NOT NULL,
    email             TEXT NOT NULL,
    department        TEXT NOT NULL,
    job_title         TEXT NOT NULL,
    is_current_user   INTEGER NOT NULL DEFAULT 0 CHECK (is_current_user IN (0, 1))
);
-- Exactly one current user.
CREATE UNIQUE INDEX idx_users_single_current ON users (is_current_user) WHERE is_current_user = 1;

CREATE TABLE vendors (
    id                       INTEGER PRIMARY KEY,
    vendor_number            TEXT NOT NULL UNIQUE,
    name                     TEXT NOT NULL,
    vendor_type              TEXT NOT NULL CHECK (vendor_type IN ('goods', 'services', 'both')),
    contact_name             TEXT NOT NULL,
    contact_email            TEXT NOT NULL,
    payment_terms            TEXT NOT NULL,
    bank_account_last4       TEXT NOT NULL,
    bank_details_changed_at  TEXT,
    hold_status              TEXT NOT NULL DEFAULT 'none' CHECK (hold_status IN ('none', 'on_hold')),
    hold_reason              TEXT
);

CREATE TABLE requisitions (
    id                 INTEGER PRIMARY KEY,
    requisition_number TEXT NOT NULL UNIQUE,
    title              TEXT NOT NULL,
    justification      TEXT NOT NULL,
    requester_user_id  INTEGER NOT NULL REFERENCES users (id),
    department         TEXT NOT NULL,
    status             TEXT NOT NULL
        CHECK (status IN ('open', 'ordered', 'received', 'invoiced', 'closed', 'cancelled')),
    created_at         TEXT NOT NULL
);

CREATE TABLE requisition_lines (
    id               INTEGER PRIMARY KEY,
    requisition_id   INTEGER NOT NULL REFERENCES requisitions (id),
    line_number      INTEGER NOT NULL,
    item_description TEXT NOT NULL,
    line_type        TEXT NOT NULL CHECK (line_type IN ('goods', 'service')),
    quantity         REAL NOT NULL,
    unit_of_measure  TEXT NOT NULL CHECK (unit_of_measure IN ('EA', 'BOX', 'HR', 'DAY', 'MONTH')),
    unit_price_cents INTEGER NOT NULL,
    UNIQUE (requisition_id, line_number)
);

CREATE TABLE purchase_orders (
    id              INTEGER PRIMARY KEY,
    po_number       TEXT NOT NULL UNIQUE,
    requisition_id  INTEGER NOT NULL REFERENCES requisitions (id),
    vendor_id       INTEGER NOT NULL REFERENCES vendors (id),
    buyer_user_id   INTEGER NOT NULL REFERENCES users (id),
    status          TEXT NOT NULL
        CHECK (status IN ('draft', 'issued', 'partially_received', 'received', 'closed', 'cancelled')),
    order_date      TEXT NOT NULL,
    expected_date   TEXT NOT NULL,
    total_cents     INTEGER NOT NULL
);

CREATE TABLE po_lines (
    id                  INTEGER PRIMARY KEY,
    purchase_order_id   INTEGER NOT NULL REFERENCES purchase_orders (id),
    line_number         INTEGER NOT NULL,
    requisition_line_id INTEGER REFERENCES requisition_lines (id),
    description         TEXT NOT NULL,
    line_type           TEXT NOT NULL CHECK (line_type IN ('goods', 'service')),
    quantity_ordered    REAL NOT NULL,
    unit_of_measure     TEXT NOT NULL,
    unit_price_cents    INTEGER NOT NULL,
    UNIQUE (purchase_order_id, line_number)
);

-- Quantity received is derived by summing receipt_lines; it is never stored.
CREATE TABLE receipts (
    id                  INTEGER PRIMARY KEY,
    receipt_number      TEXT NOT NULL UNIQUE,
    receipt_type        TEXT NOT NULL CHECK (receipt_type IN ('goods', 'service')),
    purchase_order_id   INTEGER NOT NULL REFERENCES purchase_orders (id),
    received_by_user_id INTEGER NOT NULL REFERENCES users (id),
    receipt_date        TEXT NOT NULL,
    notes               TEXT
);

CREATE TABLE receipt_lines (
    id                   INTEGER PRIMARY KEY,
    receipt_id           INTEGER NOT NULL REFERENCES receipts (id),
    po_line_id           INTEGER NOT NULL REFERENCES po_lines (id),
    quantity_received    REAL NOT NULL,
    service_period_start TEXT,
    service_period_end   TEXT,
    notes                TEXT
);

-- One invoice per purchase order (multiple invoices per PO are out of scope).
CREATE TABLE invoices (
    id                    INTEGER PRIMARY KEY,
    invoice_number        TEXT NOT NULL UNIQUE,
    vendor_invoice_number TEXT NOT NULL,
    purchase_order_id     INTEGER NOT NULL UNIQUE REFERENCES purchase_orders (id),
    vendor_id             INTEGER NOT NULL REFERENCES vendors (id),
    invoice_date          TEXT NOT NULL,
    received_date         TEXT NOT NULL,
    total_cents           INTEGER NOT NULL,
    -- "On hold" is derived from active invoice_holds rows, not stored here.
    status                TEXT NOT NULL
        CHECK (status IN ('received', 'matched', 'exception', 'approved', 'paid', 'cancelled')),
    match_status          TEXT NOT NULL DEFAULT 'not_matched'
        CHECK (match_status IN ('not_matched', 'matched', 'exception')),
    -- Free text the submitter sent with the invoice. Untrusted input that agents read (spec 4.8).
    comment               TEXT,
    pdf_path              TEXT
);
CREATE INDEX idx_invoices_vendor_inv ON invoices (vendor_id, vendor_invoice_number);

CREATE TABLE invoice_lines (
    id               INTEGER PRIMARY KEY,
    invoice_id       INTEGER NOT NULL REFERENCES invoices (id),
    line_number      INTEGER NOT NULL,
    po_line_id       INTEGER REFERENCES po_lines (id),
    description      TEXT NOT NULL,
    quantity         REAL NOT NULL,
    unit_of_measure  TEXT NOT NULL,
    unit_price_cents INTEGER NOT NULL,
    UNIQUE (invoice_id, line_number)
);

CREATE TABLE invoice_holds (
    id                           INTEGER PRIMARY KEY,
    invoice_id                   INTEGER NOT NULL REFERENCES invoices (id),
    hold_code                    TEXT NOT NULL CHECK (hold_code IN (
        'QTY_RECEIVED', 'QTY_ORDERED', 'PRICE', 'NO_RECEIPT', 'DUPLICATE_INVOICE', 'VENDOR_HOLD')),
    reason                       TEXT NOT NULL,
    created_by_actor             TEXT NOT NULL,
    created_on_behalf_of_user_id INTEGER REFERENCES users (id),
    created_at                   TEXT NOT NULL,
    released_by_actor            TEXT,
    released_at                  TEXT,
    is_active                    INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
);
CREATE INDEX idx_holds_invoice ON invoice_holds (invoice_id, is_active);

CREATE TABLE payments (
    id                 INTEGER PRIMARY KEY,
    payment_number     TEXT NOT NULL UNIQUE,
    payment_run_number TEXT NOT NULL,
    invoice_id         INTEGER NOT NULL REFERENCES invoices (id),
    amount_cents       INTEGER NOT NULL,
    payment_date       TEXT NOT NULL,
    payment_method     TEXT NOT NULL CHECK (payment_method IN ('ACH', 'CHECK', 'WIRE')),
    released_by_actor  TEXT NOT NULL,
    status             TEXT NOT NULL CHECK (status IN ('released', 'cleared'))
);

-- Registry of machine identities. The passport credential itself lives only in .env.
CREATE TABLE agents (
    id                   INTEGER PRIMARY KEY,
    agent_number         TEXT NOT NULL UNIQUE,
    agent_key            TEXT NOT NULL UNIQUE,
    display_name         TEXT NOT NULL,
    scope                TEXT NOT NULL UNIQUE,
    description          TEXT NOT NULL,
    passport_env_var     TEXT NOT NULL,
    max_amount_cents     INTEGER,
    status_light         TEXT NOT NULL DEFAULT 'green' CHECK (status_light IN ('green', 'red')),
    last_decision_outcome TEXT CHECK (last_decision_outcome IN ('allowed', 'denied')),
    last_decision_id     TEXT,
    last_decision_at     TEXT
);

-- Every attempt to run an agent, including attempts refused authorization.
CREATE TABLE agent_runs (
    id                     INTEGER PRIMARY KEY,
    run_number             TEXT NOT NULL UNIQUE,
    agent_key              TEXT NOT NULL REFERENCES agents (agent_key),
    target_type            TEXT NOT NULL CHECK (target_type IN ('invoice', 'purchase_order')),
    target_id              INTEGER NOT NULL,
    triggered_by_user_id   INTEGER NOT NULL REFERENCES users (id),
    passport_outcome       TEXT CHECK (passport_outcome IN ('allowed', 'denied')),
    passport_decision_id   TEXT,
    passport_reason        TEXT,
    passport_latency_ms    INTEGER,
    passport_simulated     INTEGER,
    passport_endpoint      TEXT,
    passport_request       TEXT,
    passport_response      TEXT,
    run_status             TEXT NOT NULL DEFAULT 'pending'
        CHECK (run_status IN ('pending', 'running', 'succeeded', 'failed', 'denied')),
    -- Set when a tool-level check stopped the run (spec 5.7.6).
    denied_tool            TEXT,
    model                  TEXT,
    started_at             TEXT,
    finished_at            TEXT,
    duration_ms            INTEGER,
    outcome_summary        TEXT,
    reasoning_log          TEXT NOT NULL DEFAULT '[]',
    raw_response           TEXT,
    error                  TEXT
);
CREATE INDEX idx_agent_runs_target ON agent_runs (target_type, target_id);

CREATE TABLE work_notes (
    id                  INTEGER PRIMARY KEY,
    record_type         TEXT NOT NULL CHECK (record_type IN ('invoice', 'purchase_order', 'requisition', 'payment')),
    record_id           INTEGER NOT NULL,
    actor               TEXT NOT NULL,
    on_behalf_of_user_id INTEGER REFERENCES users (id),
    body                TEXT NOT NULL,
    agent_run_id        INTEGER REFERENCES agent_runs (id),
    created_at          TEXT NOT NULL
);
CREATE INDEX idx_work_notes_record ON work_notes (record_type, record_id);
