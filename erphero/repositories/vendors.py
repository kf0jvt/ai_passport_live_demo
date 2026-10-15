"""Vendors."""
from erphero.db import query_all, query_one


def list_vendors(conn) -> list[dict]:
    return query_all(conn, "SELECT * FROM vendors ORDER BY id")


def get_vendor(conn, vendor_id: int) -> dict | None:
    return query_one(conn, "SELECT * FROM vendors WHERE id = ?", (vendor_id,))


def get_vendor_requisitions(conn, vendor_id: int) -> list[dict]:
    """Requisitions that resulted in a purchase order with this vendor."""
    return query_all(
        conn,
        """SELECT r.*, po.po_number FROM requisitions r
           JOIN purchase_orders po ON po.requisition_id = r.id
           WHERE po.vendor_id = ? ORDER BY r.id""",
        (vendor_id,),
    )
