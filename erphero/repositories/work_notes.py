"""Work notes: the permanent activity trail on any record."""
from erphero.db import execute, query_all, utc_now


def get_notes(conn, record_type: str, record_id: int) -> list[dict]:
    """Notes oldest first, with the actor's on-behalf-of user name resolved."""
    return query_all(
        conn,
        """SELECT w.*, u.full_name AS on_behalf_of_name, u.department AS on_behalf_of_department
           FROM work_notes w LEFT JOIN users u ON u.id = w.on_behalf_of_user_id
           WHERE w.record_type = ? AND w.record_id = ? ORDER BY w.id""",
        (record_type, record_id),
    )


def add_note(conn, record_type: str, record_id: int, actor: str, body: str,
             on_behalf_of_user_id: int | None = None, agent_run_id: int | None = None) -> int:
    return execute(
        conn,
        """INSERT INTO work_notes (record_type, record_id, actor, on_behalf_of_user_id, body,
                                   agent_run_id, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (record_type, record_id, actor, on_behalf_of_user_id, body, agent_run_id, utc_now()),
    )
