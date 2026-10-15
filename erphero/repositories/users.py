"""Users: reference data only. No login; one user is the configured current user."""
from erphero.db import query_all, query_one


def list_users(conn) -> list[dict]:
    return query_all(conn, "SELECT * FROM users ORDER BY id")


def get_user(conn, user_id: int) -> dict | None:
    return query_one(conn, "SELECT * FROM users WHERE id = ?", (user_id,))


def get_current_user(conn) -> dict:
    return query_one(conn, "SELECT * FROM users WHERE is_current_user = 1")
