import json

from flask import Blueprint, redirect, render_template, request, url_for

from erphero.db import get_db
from erphero.repositories import agents, holds, invoices, payments, purchase_orders, users, work_notes
from erphero.routes import first_or_404
from erphero.services.chain import chain_for_requisition

bp = Blueprint("invoices", __name__, url_prefix="/invoices")


@bp.route("/")
def index():
    status = request.args.get("status")
    rows = invoices.list_invoices(get_db(), status=status)
    if request.args.get("held"):
        rows = [r for r in rows if r["active_hold_count"] and r["status"] != "paid"]
    return render_template("invoices.html", rows=rows, selected_status=status)


@bp.route("/<int:record_id>")
def detail(record_id):
    conn = get_db()
    inv = first_or_404(invoices.get_invoice(conn, record_id))
    po = purchase_orders.get_purchase_order(conn, inv["purchase_order_id"])
    po_lines = {pl["id"]: pl for pl in purchase_orders.get_po_lines(conn, inv["purchase_order_id"])}
    lines = [{**line, "po_line": po_lines.get(line["po_line_id"])}
             for line in invoices.get_invoice_lines(conn, record_id)]
    all_holds = holds.get_holds(conn, record_id)
    runs = agents.list_runs_for_target(conn, "invoice", record_id)
    return render_template(
        "invoice.html", inv=inv, runs=runs, latest_run=runs[0] if runs else None,
        run_steps=json.loads(runs[0]["reasoning_log"] or "[]") if runs else [], po=po, lines=lines,
        active_holds=[h for h in all_holds if h["is_active"]],
        released_holds=[h for h in all_holds if not h["is_active"]],
        payment=payments.get_by_invoice(conn, record_id),
        chain=chain_for_requisition(conn, po["requisition_id"]),
        notes=work_notes.get_notes(conn, "invoice", record_id),
    )


@bp.route("/<int:record_id>/holds/<int:hold_id>/release", methods=["POST"])
def release_hold(record_id, hold_id):
    """Human-only: attributed to the current user. Agents have no route or tool for this."""
    conn = get_db()
    hold = first_or_404(holds.get_hold(conn, hold_id))
    if hold["invoice_id"] != record_id:
        first_or_404(None)
    user = users.get_current_user(conn)
    if hold["is_active"]:
        holds.release_hold(conn, hold_id, f"user:{user['user_number']}")
        work_notes.add_note(conn, "invoice", record_id, f"user:{user['user_number']}",
                            f"Released hold {hold['hold_code']}.", on_behalf_of_user_id=user["id"])
    return redirect(url_for("invoices.detail", record_id=record_id))
