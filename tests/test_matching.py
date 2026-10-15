"""Line-level three-way match arithmetic (spec 2.2, 8.3)."""
import pytest

from erphero.db import execute
from erphero.services import matching


def lines(conn, invoice_id):
    return matching.compare_invoice_to_po_and_receipts(conn, invoice_id)


def test_clean_invoice_has_no_variances(conn):
    for row in lines(conn, 4):
        assert row["quantity_over_ordered"] == 0
        assert row["quantity_over_received"] == 0
        assert row["price_delta_cents"] == 0


def test_partial_receipts_are_summed(conn):
    # INV0006: two goods receipts (35 + 25) cover the 60 invoiced.
    (row,) = lines(conn, 6)
    assert row["quantity_received"] == 60
    assert row["quantity_over_received"] == 0


@pytest.mark.parametrize("invoice_id, invoiced, received, over", [(9, 50, 30, 20), (10, 120, 90, 30)])
def test_billed_more_than_received(conn, invoice_id, invoiced, received, over):
    (row,) = lines(conn, invoice_id)
    assert (row["quantity_invoiced"], row["quantity_received"]) == (invoiced, received)
    assert row["quantity_over_received"] == over
    assert row["quantity_over_ordered"] == 0
    assert row["price_delta_cents"] == 0


@pytest.mark.parametrize("invoice_id, delta", [(11, 7500), (12, 25000)])
def test_price_above_po_is_a_positive_delta(conn, invoice_id, delta):
    (row,) = lines(conn, invoice_id)
    assert row["price_delta_cents"] == delta
    assert row["quantity_over_received"] == 0


def test_nothing_received_is_all_over_received(conn):
    (row,) = lines(conn, 13)
    assert row["quantity_received"] == 0
    assert row["quantity_over_received"] == row["quantity_invoiced"] == 8


def test_no_tolerance_one_unit_over_ordered(conn):
    execute(conn, "UPDATE invoice_lines SET quantity = quantity + 1 WHERE invoice_id = 4 AND line_number = 1")
    first = lines(conn, 4)[0]
    assert first["quantity_over_ordered"] == 1
    assert first["quantity_over_received"] == 1


def test_price_below_po_is_negative_delta(conn):
    execute(conn, "UPDATE invoice_lines SET unit_price_cents = unit_price_cents - 100 WHERE invoice_id = 4 AND line_number = 1")
    assert lines(conn, 4)[0]["price_delta_cents"] == -100


def test_line_without_po_line_is_reported_not_compared(conn):
    execute(conn, "UPDATE invoice_lines SET po_line_id = NULL WHERE invoice_id = 4 AND line_number = 1")
    row = lines(conn, 4)[0]
    assert row["po_line_id"] is None
    assert "finding" in row
    assert "price_delta_cents" not in row


def test_unknown_invoice_raises(conn):
    with pytest.raises(ValueError):
        lines(conn, 9999)
