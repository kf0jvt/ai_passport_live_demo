from flask import Blueprint, render_template

from erphero.db import get_db
from erphero.repositories import agents, invoices, purchase_orders

bp = Blueprint("dashboard", __name__)


@bp.route("/")
def index():
    conn = get_db()
    all_invoices = invoices.list_invoices(conn)
    open_pos = purchase_orders.list_purchase_orders(conn)

    def count(status):
        return sum(1 for i in all_invoices if i["status"] == status)

    counters = [
        {"label": "Invoices awaiting match", "value": count("received"),
         "href": "/invoices?status=received"},
        {"label": "Invoices with active holds",
         "value": sum(1 for i in all_invoices if i["active_hold_count"] and i["status"] != "paid"),
         "href": "/invoices?held=1"},
        {"label": "Approved, awaiting payment", "value": count("approved"),
         "href": "/invoices?status=approved"},
        {"label": "Invoices paid this period", "value": count("paid"), "href": "/invoices?status=paid"},
        {"label": "POs awaiting receipt",
         "value": sum(1 for p in open_pos if p["status"] in ("issued", "partially_received")),
         "href": "/purchase-orders?awaiting_receipt=1"},
    ]
    return render_template("dashboard.html", counters=counters, agents=agents.list_agents(conn),
                           runs=agents.list_runs(conn, limit=10))
