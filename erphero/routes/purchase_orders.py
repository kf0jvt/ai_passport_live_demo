from flask import Blueprint, render_template, request

from erphero.db import get_db
from erphero.repositories import invoices, purchase_orders, receipts, work_notes
from erphero.routes import first_or_404
from erphero.services.chain import chain_for_requisition

bp = Blueprint("purchase_orders", __name__, url_prefix="/purchase-orders")


@bp.route("/")
def index():
    rows = purchase_orders.list_purchase_orders(get_db())
    if request.args.get("awaiting_receipt"):
        rows = [r for r in rows if r["status"] in ("issued", "partially_received")]
    return render_template("purchase_orders.html", rows=rows)


@bp.route("/<int:record_id>")
def detail(record_id):
    conn = get_db()
    po = first_or_404(purchase_orders.get_purchase_order(conn, record_id))
    return render_template(
        "purchase_order.html", po=po, lines=purchase_orders.get_po_lines(conn, record_id),
        receipts=receipts.get_receipts_for_po(conn, record_id),
        invoice=invoices.get_by_purchase_order(conn, record_id),
        chain=chain_for_requisition(conn, po["requisition_id"]),
        notes=work_notes.get_notes(conn, "purchase_order", record_id),
    )
