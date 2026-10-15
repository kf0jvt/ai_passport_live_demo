"""Requisitions: the parent record of the whole document chain."""
from erphero.db import execute, query_all, query_one


def list_requisitions(conn, status: str | None = None) -> list[dict]:
    sql = """SELECT r.*, u.full_name AS requester_name FROM requisitions r
             JOIN users u ON u.id = r.requester_user_id"""
    params: tuple = ()
    if status:
        sql += " WHERE r.status = ?"
        params = (status,)
    return query_all(conn, sql + " ORDER BY r.id", params)


def get_requisition(conn, requisition_id: int) -> dict | None:
    return query_one(
        conn,
        """SELECT r.*, u.full_name AS requester_name FROM requisitions r
           JOIN users u ON u.id = r.requester_user_id WHERE r.id = ?""",
        (requisition_id,),
    )


def get_requisition_lines(conn, requisition_id: int) -> list[dict]:
    return query_all(
        conn,
        "SELECT * FROM requisition_lines WHERE requisition_id = ? ORDER BY line_number",
        (requisition_id,),
    )


def set_status(conn, requisition_id: int, status: str) -> None:
    execute(conn, "UPDATE requisitions SET status = ? WHERE id = ?", (status, requisition_id))
