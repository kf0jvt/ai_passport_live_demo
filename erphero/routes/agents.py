"""Read-only agent registry and run history. Run triggers arrive with the agent framework."""
from flask import Blueprint, render_template

from erphero.db import get_db
from erphero.repositories import agents

bp = Blueprint("agents", __name__)


@bp.route("/agents")
def index():
    return render_template("agents.html", rows=agents.list_agents(get_db()))


@bp.route("/agent-runs")
def runs():
    return render_template("agent_runs.html", rows=agents.list_runs(get_db()))
