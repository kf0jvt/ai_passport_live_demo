"""Agent registry, run history, and the run trigger / status API (spec 4.7)."""
import json
from urllib.parse import urlparse

from flask import Blueprint, jsonify, render_template, url_for

from erphero.agents import base
from erphero.db import get_db
from erphero.repositories import agents, users
from erphero.routes import first_or_404

bp = Blueprint("agents", __name__)


@bp.route("/agents")
def index():
    return render_template("agents.html", rows=agents.list_agents(get_db()))


@bp.route("/agent-runs")
def runs():
    return render_template("agent_runs.html", rows=agents.list_runs(get_db()))


@bp.route("/agent-runs/<int:run_id>")
def run_detail(run_id):
    conn = get_db()
    run = first_or_404(agents.get_run(conn, run_id))
    raw = run["raw_response"]
    try:
        raw = json.dumps(json.loads(raw), indent=2) if raw else ""
    except ValueError:
        pass
    target_url = (url_for("invoices.detail", record_id=run["target_id"])
                  if run["target_type"] == "invoice" else None)
    return render_template(
        "agent_run.html", run=run, pdp=_pdp_exchange(run), run_steps=json.loads(run["reasoning_log"] or "[]"),
        raw_response=raw, target_url=target_url,
        target_label=f"{run['target_type'].replace('_', ' ')} #{run['target_id']}",
        triggered_by=users.get_user(conn, run["triggered_by_user_id"]))


def _pdp_exchange(run) -> dict | None:
    """Pretty-printed PDP request/response and a mode label for the run page, or None if no call was made."""
    if run["passport_request"] is None and run["passport_response"] is None:
        return None

    def pretty(text):
        try:
            return json.dumps(json.loads(text), indent=2) if text else None
        except ValueError:
            return text

    if run["passport_simulated"]:
        mode = "Simulated (STUB)"
    else:
        mode = "Live: " + (urlparse(run["passport_endpoint"] or "").hostname or "unknown")
    return {"mode": mode, "latency_ms": run["passport_latency_ms"],
            "request": pretty(run["passport_request"]), "response": pretty(run["passport_response"])}


@bp.route("/api/agents/<agent_key>/run/<int:target_id>", methods=["POST"])
def start(agent_key, target_id):
    """Create the run and return its id at once; the browser then polls for progress."""
    conn = get_db()
    first_or_404(agents.get_by_key(conn, agent_key))
    try:
        run_id = base.start_run(agent_key, target_id, users.get_current_user(conn)["id"])
    except base.RunRefused as exc:
        return jsonify(error=str(exc)), 409
    return jsonify(run_id=run_id), 202


@bp.route("/api/agent_runs/<int:run_id>")
def run_status(run_id):
    run = first_or_404(agents.get_run(get_db(), run_id))
    return jsonify(
        run_id=run["id"], run_number=run["run_number"], agent=run["display_name"],
        run_status=run["run_status"], passport_outcome=run["passport_outcome"],
        passport_decision_id=run["passport_decision_id"], outcome_summary=run["outcome_summary"], model=run["model"],
        error=run["error"], duration_ms=run["duration_ms"],
        steps=json.loads(run["reasoning_log"] or "[]"),
        terminal=run["run_status"] in ("succeeded", "failed", "denied"))
