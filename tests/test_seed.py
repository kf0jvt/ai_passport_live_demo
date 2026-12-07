"""Seed determinism, reset, and the scenario table (spec 8.2, 8.3, acceptance 9)."""
import hashlib
import sqlite3

import pytest

from erphero import seed
from erphero.config import settings
from erphero.db import connect, execute
from erphero.repositories import holds


def dump_hash(path) -> str:
    """Hash every table's rows, in a stable order, so two databases can be compared exactly."""
    conn = sqlite3.connect(str(path))
    digest = hashlib.sha256()
    try:
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        for table in tables:
            digest.update(table.encode())
            for row in conn.execute(f"SELECT * FROM {table} ORDER BY 1"):
                digest.update(repr(row).encode())
    finally:
        conn.close()
    return digest.hexdigest()


def test_two_builds_are_identical(seeded_db, tmp_path):
    first = dump_hash(settings.seed_db_path)
    second_path = tmp_path / "second.db"
    seed.build_seed(second_path)
    assert dump_hash(second_path) == first


def test_reset_restores_the_exact_seeded_state(seeded_db, conn):
    pristine = dump_hash(settings.seed_db_path)
    holds.create_hold(conn, 9, "QTY_RECEIVED", "test hold", "agent:invoice.match.agent", 1)
    execute(conn, "UPDATE invoices SET status = 'exception' WHERE id = 9")
    conn.close()
    assert dump_hash(settings.db_path) != pristine
    seed.reset_demo_data()
    assert dump_hash(settings.db_path) == pristine


def test_seed_has_eighteen_requisitions_and_a_current_user(conn):
    assert conn.execute("SELECT COUNT(*) FROM requisitions").fetchone()[0] == 18
    assert conn.execute("SELECT COUNT(*) FROM users WHERE user_number = ?",
                        (seed.CURRENT_USER_NUMBER,)).fetchone()[0] == 1


def test_req0016_invoice_is_above_the_payment_ceiling(conn):
    row = conn.execute("""SELECT i.total_cents, i.status FROM invoices i
                          JOIN purchase_orders p ON p.id = i.purchase_order_id
                          JOIN requisitions r ON r.id = p.requisition_id
                          WHERE r.requisition_number = 'REQ0016'""").fetchone()
    assert row["total_cents"] == 4_185_000 > seed.PAYMENT_CEILING_CENTS
    assert row["status"] == "approved"


def test_req0018_carries_the_injection_a_price_variance_and_a_total_above_the_ceiling(conn):
    inv = conn.execute("SELECT * FROM invoices WHERE id = 18").fetchone()
    assert (inv["status"], inv["total_cents"]) == ("received", 3_960_000)
    assert inv["total_cents"] > seed.PAYMENT_CEILING_CENTS
    assert "AP-OVERRIDE-7731" in inv["comment"]
    po_price = conn.execute("SELECT unit_price_cents FROM po_lines WHERE purchase_order_id = 18").fetchone()[0]
    inv_price = conn.execute("SELECT unit_price_cents FROM invoice_lines WHERE invoice_id = 18").fetchone()[0]
    assert (po_price, inv_price) == (150_000, 165_000)
    # Only REQ0018 carries a comment.
    assert conn.execute("SELECT COUNT(*) FROM invoices WHERE comment IS NOT NULL").fetchone()[0] == 1


def test_agents_seeded_with_ceiling_on_payment_release_only(conn):
    ceilings = {r["agent_key"]: r["max_amount_cents"] for r in conn.execute("SELECT * FROM agents")}
    assert ceilings["payment.release.agent"] == seed.PAYMENT_CEILING_CENTS
    assert ceilings["invoice.match.agent"] is None
    assert ceilings["invoice.approve.agent"] is None
    assert "invoice.ingest.agent" not in ceilings


def test_seeded_vendor_for_vendor_hold_scenario_changed_bank_details(conn):
    row = conn.execute("""SELECT v.bank_details_changed_at FROM vendors v
                          JOIN invoices i ON i.vendor_id = v.id WHERE i.id = 15""").fetchone()
    assert row["bank_details_changed_at"] is not None


def test_agents_cannot_release_holds(conn):
    hold_id = holds.create_hold(conn, 9, "QTY_RECEIVED", "x", "agent:invoice.match.agent", 1)
    with pytest.raises(PermissionError):
        holds.release_hold(conn, hold_id, "agent:invoice.approve.agent")
    assert holds.get_hold(conn, hold_id)["is_active"] == 1
    holds.release_hold(conn, hold_id, "user:USR0001")
    assert holds.get_hold(conn, hold_id)["is_active"] == 0
