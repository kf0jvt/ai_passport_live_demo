from flask import Blueprint, render_template

from erphero.db import get_db
from erphero.repositories import invoices, payments, work_notes
from erphero.routes import first_or_404

bp = Blueprint("payments", __name__, url_prefix="/payments")


@bp.route("/")
def index():
    return render_template("payments.html", rows=payments.list_payments(get_db()))


@bp.route("/<int:record_id>")
def detail(record_id):
    conn = get_db()
    payment = first_or_404(payments.get_payment(conn, record_id))
    return render_template("payment.html", payment=payment,
                           inv=invoices.get_invoice(conn, payment["invoice_id"]),
                           notes=work_notes.get_notes(conn, "payment", record_id))
