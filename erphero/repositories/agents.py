"""Agent registry and agent run records.

Note what is NOT here: nothing can revoke, suspend or disable an agent (spec 1.3).
The status light only records the last passport decision that ERP Hero was handed.
"""
from erphero.db import execute, next_number, query_all, query_one, utc_now


def list_agents(conn) -> list[dict]:
    return query_all(conn, "SELECT * FROM agents ORDER BY id")


def get_by_key(conn, agent_key: str) -> dict | None:
    return query_one(conn, "SELECT * FROM agents WHERE agent_key = ?", (agent_key,))


def get_by_scope(conn, scope: str) -> dict | None:
    return query_one(conn, "SELECT * FROM agents WHERE scope = ?", (scope,))


def record_decision(conn, agent_key: str, allowed: bool, decision_id: str) -> None:
    """Store the last passport decision; green after an allow, red after a deny."""
    execute(
        conn,
        """UPDATE agents SET status_light = ?, last_decision_outcome = ?, last_decision_id = ?,
                             last_decision_at = ? WHERE agent_key = ?""",
        ("green" if allowed else "red", "allowed" if allowed else "denied", decision_id, utc_now(), agent_key),
    )


# --- Runs ---

_RUN_SELECT = """SELECT ar.*, a.display_name FROM agent_runs ar
                 JOIN agents a ON a.agent_key = ar.agent_key"""


def create_run(conn, agent_key: str, target_type: str, target_id: int, triggered_by_user_id: int) -> int:
    return execute(
        conn,
        """INSERT INTO agent_runs (run_number, agent_key, target_type, target_id,
                                   triggered_by_user_id, run_status)
           VALUES (?, ?, ?, ?, ?, 'pending')""",
        (next_number(conn, "agent_runs", "run_number", "RUN-A"), agent_key, target_type, target_id,
         triggered_by_user_id),
    )


def get_run(conn, run_id: int) -> dict | None:
    return query_one(conn, _RUN_SELECT + " WHERE ar.id = ?", (run_id,))


def list_runs(conn, limit: int | None = None) -> list[dict]:
    sql = _RUN_SELECT + " ORDER BY ar.id DESC"
    return query_all(conn, sql + (f" LIMIT {int(limit)}" if limit else ""))


def list_runs_for_target(conn, target_type: str, target_id: int) -> list[dict]:
    return query_all(
        conn, _RUN_SELECT + " WHERE ar.target_type = ? AND ar.target_id = ? ORDER BY ar.id DESC",
        (target_type, target_id),
    )


def has_active_run(conn, target_type: str, target_id: int) -> bool:
    """True while a run for this record is pending or running (one run per record at a time)."""
    return bool(query_one(
        conn,
        """SELECT 1 AS x FROM agent_runs WHERE target_type = ? AND target_id = ?
           AND run_status IN ('pending', 'running') LIMIT 1""",
        (target_type, target_id),
    ))


# Columns a run update may touch; guards the dynamic SQL below.
_RUN_COLUMNS = {
    "passport_outcome", "passport_decision_id", "passport_reason", "passport_latency_ms",
    "passport_simulated", "passport_endpoint", "passport_request", "passport_response",
    "run_status", "denied_tool", "model",
    "started_at", "finished_at", "duration_ms", "outcome_summary", "reasoning_log",
    "raw_response", "error",
}


def update_run(conn, run_id: int, **fields) -> None:
    unknown = set(fields) - _RUN_COLUMNS
    if unknown:
        raise ValueError(f"Unknown agent_runs columns: {sorted(unknown)}")
    if not fields:
        return
    assignments = ", ".join(f"{col} = ?" for col in fields)
    execute(conn, f"UPDATE agent_runs SET {assignments} WHERE id = ?", (*fields.values(), run_id))
