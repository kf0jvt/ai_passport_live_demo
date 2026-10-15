"""Purchase orders and their lines."""
from erphero.db import execute, query_all, query_one

_PO_SELECT = """SELECT po.*, v.name AS vendor_name, v.vendor_number, u.full_name AS buyer_name,
                       r.requisition_number
                FROM purchase_orders po
                JOIN vendors v ON v.id = po.vendor_id
                JOIN users u ON u.id = po.buyer_user_id
                JOIN requisitions r ON r.id = po.requisition_id"""


def list_purchase_orders(conn, status: str | None = None) -> list[dict]:
    sql, params = _PO_SELECT, ()
    if status:
        sql += " WHERE po.status = ?"
        params = (status,)
    return query_all(conn, sql + " ORDER BY po.id", params)


def get_purchase_order(conn, po_id: int) -> dict | None:
    return query_one(conn, _PO_SELECT + " WHERE po.id = ?", (po_id,))


def get_by_requisition(conn, requisition_id: int) -> dict | None:
    return query_one(conn, _PO_SELECT + " WHERE po.requisition_id = ?", (requisition_id,))


def get_po_lines(conn, po_id: int) -> list[dict]:
    """PO lines with derived received and invoiced quantities (never stored)."""
    return query_all(
        conn,
        """SELECT pl.*,
                  COALESCE((SELECT SUM(rl.quantity_received) FROM receipt_lines rl
                            WHERE rl.po_line_id = pl.id), 0) AS quantity_received,
                  COALESCE((SELECT SUM(il.quantity) FROM invoice_lines il
                            WHERE il.po_line_id = pl.id), 0) AS quantity_invoiced
           FROM po_lines pl WHERE pl.purchase_order_id = ? ORDER BY pl.line_number""",
        (po_id,),
    )


def set_status(conn, po_id: int, status: str) -> None:
    execute(conn, "UPDATE purchase_orders SET status = ? WHERE id = ?", (status, po_id))
