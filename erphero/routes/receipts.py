from flask import Blueprint, render_template

from erphero.db import get_db
from erphero.repositories import purchase_orders, receipts
from erphero.routes import first_or_404
from erphero.services.chain import chain_for_requisition

bp = Blueprint("receipts", __name__, url_prefix="/receipts")


@bp.route("/")
def index():
    return render_template("receipts.html", rows=receipts.list_receipts(get_db()))


@bp.route("/<int:record_id>")
def detail(record_id):
    conn = get_db()
    receipt = first_or_404(receipts.get_receipt(conn, record_id))
    po = purchase_orders.get_purchase_order(conn, receipt["purchase_order_id"])
    return render_template("receipt.html", receipt=receipt, po=po,
                           lines=receipts.get_receipt_lines(conn, record_id),
                           chain=chain_for_requisition(conn, po["requisition_id"]))
