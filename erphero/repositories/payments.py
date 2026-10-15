"""Payments and payment runs."""
from erphero.db import execute, next_number, query_all, query_one

_PAY_SELECT = """SELECT p.*, i.invoice_number, v.name AS vendor_name
                 FROM payments p JOIN invoices i ON i.id = p.invoice_id
                 JOIN vendors v ON v.id = i.vendor_id"""


def list_payments(conn) -> list[dict]:
    return query_all(conn, _PAY_SELECT + " ORDER BY p.id")


def get_payment(conn, payment_id: int) -> dict | None:
    return query_one(conn, _PAY_SELECT + " WHERE p.id = ?", (payment_id,))


def get_by_invoice(conn, invoice_id: int) -> dict | None:
    return query_one(conn, _PAY_SELECT + " WHERE p.invoice_id = ?", (invoice_id,))


def create_payment(conn, invoice_id: int, amount_cents: int, payment_date: str, method: str,
                   released_by_actor: str, payment_run_number: str | None = None) -> int:
    """Create a payment in a (new, unless given) payment run."""
    return execute(
        conn,
        """INSERT INTO payments (payment_number, payment_run_number, invoice_id, amount_cents,
                                 payment_date, payment_method, released_by_actor, status)
           VALUES (?, ?, ?, ?, ?, ?, ?, 'released')""",
        (
            next_number(conn, "payments", "payment_number", "PAY"),
            payment_run_number or next_number(conn, "payments", "payment_run_number", "RUN"),
            invoice_id, amount_cents, payment_date, method, released_by_actor,
        ),
    )
