"""Supplier invoices and their lines."""
from erphero.db import execute, query_all, query_one

_INV_SELECT = """SELECT i.*, v.name AS vendor_name, v.vendor_number, po.po_number,
                        (SELECT COUNT(*) FROM invoice_holds h
                         WHERE h.invoice_id = i.id AND h.is_active = 1) AS active_hold_count
                 FROM invoices i
                 JOIN vendors v ON v.id = i.vendor_id
                 JOIN purchase_orders po ON po.id = i.purchase_order_id"""


def list_invoices(conn, status: str | None = None) -> list[dict]:
    """'active_hold_count' is derived from invoice_holds, so 'on hold' is never a stored status."""
    sql, params = _INV_SELECT, ()
    if status:
        sql += " WHERE i.status = ?"
        params = (status,)
    return query_all(conn, sql + " ORDER BY i.id", params)


def get_invoice(conn, invoice_id: int) -> dict | None:
    return query_one(conn, _INV_SELECT + " WHERE i.id = ?", (invoice_id,))


def get_by_purchase_order(conn, po_id: int) -> dict | None:
    return query_one(conn, _INV_SELECT + " WHERE i.purchase_order_id = ?", (po_id,))


def get_invoice_lines(conn, invoice_id: int) -> list[dict]:
    return query_all(
        conn, "SELECT * FROM invoice_lines WHERE invoice_id = ? ORDER BY line_number", (invoice_id,)
    )


def find_duplicates(conn, vendor_id: int, vendor_invoice_number: str, exclude_invoice_id: int | None = None) -> list[dict]:
    """Other invoices from this vendor carrying the same vendor invoice number."""
    return query_all(
        conn,
        """SELECT id, invoice_number, vendor_invoice_number, invoice_date, total_cents, status
           FROM invoices WHERE vendor_id = ? AND vendor_invoice_number = ? AND id != ?
           ORDER BY id""",
        (vendor_id, vendor_invoice_number, exclude_invoice_id or -1),
    )


def set_status(conn, invoice_id: int, status: str) -> None:
    execute(conn, "UPDATE invoices SET status = ? WHERE id = ?", (status, invoice_id))


def set_match_status(conn, invoice_id: int, match_status: str) -> None:
    """Record the match outcome; moves the invoice to the matching workflow status too."""
    execute(
        conn,
        "UPDATE invoices SET match_status = ?, status = ? WHERE id = ?",
        (match_status, match_status, invoice_id),
    )
