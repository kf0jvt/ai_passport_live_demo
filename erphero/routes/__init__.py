"""Flask blueprints and the template filters they share. Routes stay thin: fetch, then render."""
from flask import abort, g

from erphero.db import get_db
from erphero.repositories import users


def money(cents) -> str:
    if cents is None:
        return "—"
    return f"${cents / 100:,.2f}"


def qty(value) -> str:
    if value is None:
        return "—"
    return f"{value:,.2f}".rstrip("0").rstrip(".")


def stamp(value) -> str:
    """ISO-8601 UTC timestamp -> 'YYYY-MM-DD HH:MM'."""
    return value.replace("T", " ")[:16] if value else "—"


def label(value) -> str:
    return value.replace("_", " ") if value else "—"


def first_or_404(record):
    if record is None:
        abort(404)
    return record


def current_user() -> dict:
    return users.get_current_user(get_db())


def register(app) -> None:
    from erphero.routes import (agents, dashboard, invoices, payments, purchase_orders, receipts,
                                requisitions, settings, vendors)

    app.jinja_env.filters.update(money=money, qty=qty, stamp=stamp, label=label)

    @app.context_processor
    def inject_globals():
        return {"nav_user": users.get_current_user(get_db()), "about": settings.about()}

    for module in (dashboard, requisitions, purchase_orders, receipts, invoices, payments, vendors, agents, settings):
        app.register_blueprint(module.bp)
