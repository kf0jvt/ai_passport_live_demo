from flask import Blueprint, render_template

from erphero.db import get_db
from erphero.repositories import requisitions, work_notes
from erphero.routes import first_or_404
from erphero.services.chain import chain_for_requisition

bp = Blueprint("requisitions", __name__, url_prefix="/requisitions")


@bp.route("/")
def index():
    return render_template("requisitions.html", rows=requisitions.list_requisitions(get_db()))


@bp.route("/<int:record_id>")
def detail(record_id):
    conn = get_db()
    req = first_or_404(requisitions.get_requisition(conn, record_id))
    return render_template(
        "requisition.html", req=req, lines=requisitions.get_requisition_lines(conn, record_id),
        chain=chain_for_requisition(conn, record_id),
        notes=work_notes.get_notes(conn, "requisition", record_id),
    )
