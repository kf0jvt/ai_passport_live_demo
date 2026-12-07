"""The two enforcement points: @requires_passport in front of every agent chain (spec 5.1), and
check_tool_call in front of every tool call (spec 5.7).

The credential is read here and nowhere else (spec 5.2): it is never passed to the wrapped
function or tool, never stored, never logged, and never part of anything recorded on the run.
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
from erphero.passport.client import PassportClientError, PassportDecision, PassportDenied, ToolPassportDenied
from erphero.repositories import agents, invoices, users, work_notes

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
                    decision = _fail_closed(exc)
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


def check_tool_call(ctx, tool_name: str, arguments: dict) -> None:
    """Ask the PDP whether this run's agent may make this tool call (spec 5.7). Returns on allow.

    On deny, or when no decision can be had, records the stop and raises ToolPassportDenied, so
    the tool body never runs and the run ends. `ctx` is the run's RunContext; it never holds the
    passport.
    """
    conn = ctx.conn
    agent = agents.get_by_key(conn, ctx.agent_key)
    run = agents.get_run(conn, ctx.run_id)
    resource = {}
    invoice = invoices.get_invoice(conn, arguments["invoice_id"]) if "invoice_id" in arguments else None
    if invoice:
        # Read from the database, not taken from the model, so a policy can trust it (spec 5.7.3).
        resource["invoice"] = {k: invoice[k] for k in ("invoice_number", "status", "total_cents", "vendor_id")}
    on_behalf = users.get_user(conn, ctx.user_id)
    context = {"run_number": run["run_number"], "target_type": ctx.target_type, "target_id": ctx.target_id,
               "on_behalf_of": on_behalf["user_number"] if on_behalf else None}

    credential = os.environ.get(agent["passport_env_var"], "")
    try:
        decision = factory.get_passport_client().verify_tool(
            agent_key=ctx.agent_key, scope=agent["scope"], tool=tool_name, arguments=arguments,
            resource=resource, context=context, passport=credential)
    except PassportClientError as exc:
        decision = _fail_closed(exc)
    finally:
        credential = ""

    outcome = "allowed" if decision.allowed else "denied"
    ctx.log.add("passport_check", tool=tool_name, outcome=outcome, decision_id=decision.decision_id,
                reason=decision.reason, latency_ms=decision.latency_ms, simulated=decision.simulated,
                request=decision.request, response=decision.raw or None)
    if decision.allowed:
        log.info("AI Passport allowed tool %s for %s (run %s): decision %s",
                 tool_name, ctx.agent_key, run["run_number"], decision.decision_id)
        return

    log.warning("AI Passport denied tool %s for %s (run %s): decision %s, %s",
                tool_name, ctx.agent_key, run["run_number"], decision.decision_id, decision.reason)
    ctx.log.add("tool_denied", tool=tool_name, arguments=arguments, decision_id=decision.decision_id,
                reason=decision.reason)
    ctx.log.add("agent_stopped", text="ServiceNow AI Control Tower denied this tool call. The agent was stopped.")
    summary = (f"ServiceNow AI Control Tower denied its call to {tool_name}. Decision ID "
               f"{decision.decision_id}. Actions it took before that call were kept.")
    finished = datetime.now(timezone.utc)
    started = datetime.fromisoformat(run["started_at"].replace("Z", "+00:00")) if run["started_at"] else finished
    agents.update_run(conn, ctx.run_id, run_status="denied", denied_tool=tool_name,
                      finished_at=utc_now(), duration_ms=int((finished - started).total_seconds() * 1000),
                      outcome_summary=summary)
    work_notes.add_note(conn, ctx.target_type, ctx.target_id, f"agent:{ctx.agent_key}", summary,
                        on_behalf_of_user_id=ctx.user_id, agent_run_id=ctx.run_id)
    agents.record_decision(conn, ctx.agent_key, False, decision.decision_id)
    log.warning("Agent %s stopped: run %s ended as denied", ctx.agent_key, run["run_number"])
    raise ToolPassportDenied(decision, ctx.agent_key, ctx.run_id, tool_name)


def _fail_closed(exc: PassportClientError) -> PassportDecision:
    """No decision means no authority."""
    return PassportDecision(
        allowed=False, decision_id="unavailable-" + uuid.uuid4().hex[:6],
        reason=f"Passport service unavailable: {exc}",
        evaluated_at=datetime.now(timezone.utc), raw={}, latency_ms=exc.latency_ms,
        endpoint=exc.endpoint, simulated=exc.simulated, request=exc.request)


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
