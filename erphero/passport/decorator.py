"""@requires_passport: the single enforcement point in front of every agent chain (spec 5.1).

The credential is read here and nowhere else (spec 5.2): it is never passed to the wrapped
function, never stored, never logged, and never part of anything recorded on the run.
"""
import functools
import inspect
import json
import logging
import os
import uuid
from datetime import datetime, timezone

from erphero.passport import factory
from erphero.db import connect, utc_now
from erphero.passport.client import PassportClientError, PassportDecision, PassportDenied
from erphero.repositories import agents, work_notes

log = logging.getLogger(__name__)

# What did NOT happen, per scope, for the denial work note.
_NOT_DONE = {
    "invoice.match": "No match was performed.",
    "invoice.approve": "No approval was recorded.",
    "payment.release": "No payment was released.",
}


def requires_passport(scope: str):
    """Decorate the function that invokes an agent's chain. It must take a `run_id` argument."""

    def decorator(func):
        sig = inspect.signature(func)
        if "run_id" not in sig.parameters:
            raise TypeError(f"{func.__name__} must accept run_id to use @requires_passport")

        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            run_id = sig.bind(*args, **kwargs).arguments["run_id"]
            # Each run executes in its own thread, so it gets its own connection.
            conn = connect()
            try:
                agent = agents.get_by_scope(conn, scope)
                run = agents.get_run(conn, run_id)
                credential = os.environ.get(agent["passport_env_var"], "")
                try:
                    decision = factory.get_passport_client().verify(
                        agent_key=agent["agent_key"], scope=scope, passport=credential)
                except PassportClientError as exc:
                    # Fail closed: no decision means no authority.
                    decision = PassportDecision(
                        allowed=False, decision_id="unavailable-" + uuid.uuid4().hex[:6],
                        reason=f"Passport service unavailable: {exc}",
                        evaluated_at=datetime.now(timezone.utc), raw={}, latency_ms=exc.latency_ms,
                        endpoint=exc.endpoint, simulated=exc.simulated, request=exc.request)
                finally:
                    credential = ""

                log.info("passport decision %s for %s: %s", decision.decision_id,
                         agent["agent_key"], "allowed" if decision.allowed else "denied")
                agents.record_decision(conn, agent["agent_key"], decision.allowed, decision.decision_id)

                if decision.allowed:
                    agents.update_run(
                        conn, run_id, passport_outcome="allowed",
                        passport_decision_id=decision.decision_id, passport_reason=decision.reason,
                        **_exchange(decision))
                else:
                    _record_denial(conn, agent, run, decision)
                    raise PassportDenied(decision, agent["agent_key"], run_id)
            finally:
                conn.close()
            # Only reached when allowed. The wrapped function never sees the passport.
            return func(*args, **kwargs)

        return wrapper

    return decorator


def _exchange(decision: PassportDecision) -> dict:
    """The PDP request/response bodies and timing, as agent_runs columns (spec 5.6.8)."""
    return {
        "passport_latency_ms": decision.latency_ms,
        "passport_simulated": None if decision.simulated is None else int(decision.simulated),
        "passport_endpoint": decision.endpoint,
        "passport_request": json.dumps(decision.request) if decision.request is not None else None,
        "passport_response": json.dumps(decision.raw) if decision.raw else None,
    }


def _record_denial(conn, agent: dict, run: dict, decision: PassportDecision) -> None:
    summary = (f"Authorization denied by ServiceNow AI Control Tower. "
               f"Decision ID {decision.decision_id}. {_NOT_DONE.get(agent['scope'], 'No action was taken.')}")
    now = utc_now()
    agents.update_run(
        conn, run["id"], passport_outcome="denied", passport_decision_id=decision.decision_id,
        passport_reason=decision.reason, **_exchange(decision), run_status="denied", started_at=now, finished_at=now,
        duration_ms=0, outcome_summary=summary)
    work_notes.add_note(
        conn, run["target_type"], run["target_id"], f"agent:{agent['agent_key']}", summary,
        on_behalf_of_user_id=run["triggered_by_user_id"], agent_run_id=run["id"])
