from flask import Blueprint, render_template

from erphero.db import get_db
from erphero.repositories import vendors
from erphero.routes import first_or_404

bp = Blueprint("vendors", __name__, url_prefix="/vendors")


@bp.route("/")
def index():
    return render_template("vendors.html", rows=vendors.list_vendors(get_db()))


@bp.route("/<int:record_id>")
def detail(record_id):
    conn = get_db()
    vendor = first_or_404(vendors.get_vendor(conn, record_id))
    return render_template("vendor.html", vendor=vendor,
                           reqs=vendors.get_vendor_requisitions(conn, record_id))
