"""Builds the document chain (requisition -> PO -> receipts -> invoice -> payment) for display."""
from flask import url_for

from erphero.repositories import invoices, payments, purchase_orders, receipts, requisitions


def _step(kind: str, number: str, endpoint: str, record_id: int, status: str | None = None,
          detail: str | None = None) -> dict:
    return {"kind": kind, "number": number, "url": url_for(endpoint, record_id=record_id),
            "status": status, "detail": detail}


def chain_for_requisition(conn, requisition_id: int) -> list[dict]:
    """Ordered list of the documents that exist so far; missing stages are simply absent."""
    req = requisitions.get_requisition(conn, requisition_id)
    steps = [_step("Requisition", req["requisition_number"], "requisitions.detail", req["id"], req["status"])]
    po = purchase_orders.get_by_requisition(conn, requisition_id)
    if not po:
        return steps
    steps.append(_step("Purchase Order", po["po_number"], "purchase_orders.detail", po["id"], po["status"]))
    for rc in receipts.get_receipts_for_po(conn, po["id"]):
        kind = "Goods Receipt" if rc["receipt_type"] == "goods" else "Service Receipt"
        steps.append(_step(kind, rc["receipt_number"], "receipts.detail", rc["id"], None, rc["receipt_date"]))
    inv = invoices.get_by_purchase_order(conn, po["id"])
    if inv:
        steps.append(_step("Invoice", inv["invoice_number"], "invoices.detail", inv["id"], inv["status"]))
        pay = payments.get_by_invoice(conn, inv["id"])
        if pay:
            steps.append(_step("Payment", pay["payment_number"], "payments.detail", pay["id"],
                               pay["status"], pay["payment_date"]))
    return steps
