"""Invoice holds. Agents may create holds; only humans release them."""
from erphero.db import execute, query_all, query_one, utc_now


def get_holds(conn, invoice_id: int, active_only: bool = False) -> list[dict]:
    sql = "SELECT * FROM invoice_holds WHERE invoice_id = ?"
    if active_only:
        sql += " AND is_active = 1"
    return query_all(conn, sql + " ORDER BY id", (invoice_id,))


def get_hold(conn, hold_id: int) -> dict | None:
    return query_one(conn, "SELECT * FROM invoice_holds WHERE id = ?", (hold_id,))


def create_hold(conn, invoice_id: int, hold_code: str, reason: str, actor: str,
                on_behalf_of_user_id: int | None = None) -> int:
    return execute(
        conn,
        """INSERT INTO invoice_holds (invoice_id, hold_code, reason, created_by_actor,
                                      created_on_behalf_of_user_id, created_at, is_active)
           VALUES (?, ?, ?, ?, ?, ?, 1)""",
        (invoice_id, hold_code, reason, actor, on_behalf_of_user_id, utc_now()),
    )


def release_hold(conn, hold_id: int, actor: str) -> None:
    """Release a hold. Callers must pass a human actor ('user:USR0001'); agents cannot release."""
    if not actor.startswith("user:"):
        raise PermissionError("Only a human user can release an invoice hold.")
    execute(
        conn,
        """UPDATE invoice_holds SET is_active = 0, released_by_actor = ?, released_at = ?
           WHERE id = ? AND is_active = 1""",
        (actor, utc_now(), hold_id),
    )


def has_active_holds(conn, invoice_id: int) -> bool:
    return bool(query_one(
        conn, "SELECT 1 AS x FROM invoice_holds WHERE invoice_id = ? AND is_active = 1 LIMIT 1", (invoice_id,)
    ))
