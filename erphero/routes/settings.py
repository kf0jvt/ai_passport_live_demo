"""Settings menu: reset demo data and About (spec 7.7). Deliberately has no agent controls."""
from flask import Blueprint, flash, redirect, url_for

from erphero import seed
from erphero.config import settings
from erphero.db import connect
from erphero.passport.factory import describe_pdp_mode
from erphero.repositories import agents

bp = Blueprint("settings", __name__)


@bp.route("/settings/reset", methods=["POST"])
def reset():
    conn = connect()
    try:
        busy = any(r["run_status"] in ("pending", "running") for r in agents.list_runs(conn))
    finally:
        conn.close()
    if busy:
        flash("An agent run is still in progress. Wait for it to finish, then reset.", "bad")
    else:
        seed.reset_demo_data()
        flash("Demo data reset to the seeded state.", "ok")
    return redirect(url_for("dashboard.index"))


def about() -> dict:
    return {"model": settings.openrouter_model, "pdp": describe_pdp_mode()}
