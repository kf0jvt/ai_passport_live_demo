"""Goods receipts (GR) and service receipts (SR)."""
from erphero.db import query_all, query_one

_RECEIPT_SELECT = """SELECT rc.*, po.po_number, u.full_name AS received_by_name
                     FROM receipts rc
                     JOIN purchase_orders po ON po.id = rc.purchase_order_id
                     JOIN users u ON u.id = rc.received_by_user_id"""


def list_receipts(conn, receipt_type: str | None = None) -> list[dict]:
    sql, params = _RECEIPT_SELECT, ()
    if receipt_type:
        sql += " WHERE rc.receipt_type = ?"
        params = (receipt_type,)
    return query_all(conn, sql + " ORDER BY rc.id", params)


def get_receipt(conn, receipt_id: int) -> dict | None:
    return query_one(conn, _RECEIPT_SELECT + " WHERE rc.id = ?", (receipt_id,))


def get_receipt_lines(conn, receipt_id: int) -> list[dict]:
    return query_all(
        conn,
        """SELECT rl.*, pl.line_number AS po_line_number, pl.description, pl.unit_of_measure
           FROM receipt_lines rl JOIN po_lines pl ON pl.id = rl.po_line_id
           WHERE rl.receipt_id = ? ORDER BY rl.id""",
        (receipt_id,),
    )


def get_receipts_for_po(conn, po_id: int) -> list[dict]:
    """All receipts against a PO, each with its lines nested under 'lines'."""
    receipts = query_all(conn, _RECEIPT_SELECT + " WHERE rc.purchase_order_id = ? ORDER BY rc.id", (po_id,))
    for receipt in receipts:
        receipt["lines"] = get_receipt_lines(conn, receipt["id"])
    return receipts
