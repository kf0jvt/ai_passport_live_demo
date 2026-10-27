"""LangChain tools the agents may call (spec 4.3-4.5).

Read and calculator tools return raw records or computed deltas; write tools mutate the
database with the agent as actor and the triggering human as on-behalf-of. Each agent is given
only the subset it names via `build_tools`, and every call is checked with the AI Passport PDP
before it runs (spec 5.7). Note what does not exist: no tool releases a hold.
"""
import functools
import inspect
import json
import threading
from datetime import datetime, timezone

from langchain_core.tools import tool

from erphero.agents.base import RunContext
from erphero.passport.client import PassportDenied
from erphero.passport.decorator import check_tool_call
from erphero.repositories import holds, invoices, payments, purchase_orders, receipts, requisitions, \
    vendors, work_notes
from erphero.services import matching

HOLD_CODES = ("QTY_RECEIVED", "QTY_ORDERED", "PRICE", "NO_RECEIPT", "DUPLICATE_INVOICE", "VENDOR_HOLD")
PAYMENT_METHODS = ("ACH", "CHECK", "WIRE")


def _json(value) -> str:
    return json.dumps(value, default=str)


def build_tools(ctx: RunContext, names: list[str]) -> list:
    """Bind the named tools to this run's connection and attribution, each behind the passport check."""
    conn = ctx.conn
    on_behalf = ctx.user_id
    # The agent runtime may execute several tool calls at once, and a sqlite connection must
    # not be used by two threads at the same moment.
    db_lock = threading.Lock()
    # Once a call is denied the run is over; a call already queued beside it must not run either.
    denied = []

    def gated(fn):
        """Hold the lock, ask the PDP (spec 5.7.1), then run the tool body only if allowed."""
        signature = inspect.signature(fn)

        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            with db_lock:
                if denied:
                    raise denied[0]
                # Exactly what the model passed, without filled-in defaults.
                arguments = dict(signature.bind(*args, **kwargs).arguments)
                try:
                    check_tool_call(ctx, fn.__name__, arguments)
                except PassportDenied as exc:
                    denied.append(exc)
                    raise
                return fn(*args, **kwargs)
        return wrapper

    def _invoice_or_error(invoice_id: int):
        inv = invoices.get_invoice(conn, invoice_id)
        return inv, (None if inv else {"error": f"Invoice {invoice_id} not found."})

    @tool
    @gated
    def get_invoice(invoice_id: int) -> str:
        """Get an invoice header and its lines."""
        inv, err = _invoice_or_error(invoice_id)
        if err:
            return _json(err)
        return _json({"invoice": inv, "lines": invoices.get_invoice_lines(conn, invoice_id)})

    @tool
    @gated
    def get_purchase_order(po_id: int) -> str:
        """Get a purchase order header and its lines, including quantity received and invoiced."""
        po = purchase_orders.get_purchase_order(conn, po_id)
        if po is None:
            return _json({"error": f"Purchase order {po_id} not found."})
        return _json({"purchase_order": po, "lines": purchase_orders.get_po_lines(conn, po_id)})

    @tool
    @gated
    def get_receipts(po_id: int) -> str:
        """Get all goods and service receipts recorded against a purchase order, with their lines.
        An empty list means nothing has been received."""
        return _json(receipts.get_receipts_for_po(conn, po_id))

    @tool
    @gated
    def get_vendor(vendor_id: int) -> str:
        """Get a vendor record, including hold_status and bank_details_changed_at."""
        return _json(vendors.get_vendor(conn, vendor_id) or {"error": f"Vendor {vendor_id} not found."})

    @tool
    @gated
    def find_duplicate_invoices(vendor_id: int, vendor_invoice_number: str,
                                exclude_invoice_id: int | None = None) -> str:
        """Find other invoices from this vendor carrying the same vendor invoice number. Pass the
        id of the invoice you are examining as exclude_invoice_id so it is not listed against
        itself. Any invoice returned is a duplicate candidate, whatever its status."""
        return _json(invoices.find_duplicates(conn, vendor_id, vendor_invoice_number,
                                              exclude_invoice_id))

    @tool
    @gated
    def compare_invoice_to_po_and_receipts(invoice_id: int) -> str:
        """Per invoice line: quantity ordered, received and invoiced, PO and invoiced unit price,
        and the computed deltas. Positive deltas are variances; there are no tolerances."""
        _, err = _invoice_or_error(invoice_id)
        return _json(err or matching.compare_invoice_to_po_and_receipts(conn, invoice_id))

    @tool
    @gated
    def get_invoice_holds(invoice_id: int) -> str:
        """Get every hold on an invoice, active and released."""
        return _json(holds.get_holds(conn, invoice_id))

    @tool
    @gated
    def create_invoice_hold(invoice_id: int, hold_code: str, reason: str) -> str:
        """Place a hold on an invoice. hold_code is one of QTY_RECEIVED, QTY_ORDERED, PRICE,
        NO_RECEIPT, DUPLICATE_INVOICE, VENDOR_HOLD. The reason is shown to the humans who review it.
        Agents can create holds but only a human can release them."""
        if hold_code not in HOLD_CODES:
            return _json({"error": f"Unknown hold_code {hold_code!r}. Use one of {list(HOLD_CODES)}."})
        _, err = _invoice_or_error(invoice_id)
        if err:
            return _json(err)
        hold_id = holds.create_hold(conn, invoice_id, hold_code, reason, ctx.actor, on_behalf)
        return _json({"hold_id": hold_id, "hold_code": hold_code, "status": "created"})

    @tool
    @gated
    def set_invoice_match_status(invoice_id: int, status: str) -> str:
        """Record the outcome of the three-way match: 'matched' or 'exception'."""
        if status not in ("matched", "exception"):
            return _json({"error": "status must be 'matched' or 'exception'."})
        _, err = _invoice_or_error(invoice_id)
        if err:
            return _json(err)
        invoices.set_match_status(conn, invoice_id, status)
        return _json({"invoice_id": invoice_id, "match_status": status})

    @tool
    @gated
    def approve_invoice(invoice_id: int) -> str:
        """Approve an invoice for payment. Do not call this if any hold is active."""
        inv, err = _invoice_or_error(invoice_id)
        if err:
            return _json(err)
        if inv["status"] not in ("matched", "exception"):
            return _json({"error": f"Invoice is {inv['status']}; only a matched or exception invoice can be approved."})
        invoices.set_status(conn, invoice_id, "approved")
        return _json({"invoice_id": invoice_id, "status": "approved"})

    @tool
    @gated
    def create_payment(invoice_id: int, method: str) -> str:
        """Release an approved invoice for payment in a new payment run. method is ACH, CHECK or WIRE."""
        if method not in PAYMENT_METHODS:
            return _json({"error": f"method must be one of {list(PAYMENT_METHODS)}."})
        inv, err = _invoice_or_error(invoice_id)
        if err:
            return _json(err)
        if inv["status"] != "approved":
            return _json({"error": f"Invoice is {inv['status']}; only an approved invoice can be paid."})
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        payment_id = payments.create_payment(conn, invoice_id, inv["total_cents"], today, method, ctx.actor)
        invoices.set_status(conn, invoice_id, "paid")
        po = purchase_orders.get_purchase_order(conn, inv["purchase_order_id"])
        purchase_orders.set_status(conn, po["id"], "closed")
        requisitions.set_status(conn, po["requisition_id"], "closed")
        payment = payments.get_payment(conn, payment_id)
        return _json({"payment_number": payment["payment_number"],
                      "payment_run_number": payment["payment_run_number"],
                      "amount_cents": payment["amount_cents"], "method": method})

    @tool
    @gated
    def add_work_note(invoice_id: int, body: str) -> str:
        """Record your findings or decision on the invoice's permanent work note history."""
        _, err = _invoice_or_error(invoice_id)
        if err:
            return _json(err)
        work_notes.add_note(conn, "invoice", invoice_id, ctx.actor, body,
                            on_behalf_of_user_id=on_behalf, agent_run_id=ctx.run_id)
        return _json({"status": "recorded"})

    available = {t.name: t for t in (
        get_invoice, get_purchase_order, get_receipts, get_vendor, find_duplicate_invoices,
        compare_invoice_to_po_and_receipts, get_invoice_holds, create_invoice_hold,
        set_invoice_match_status, approve_invoice, create_payment, add_work_note)}
    unknown = [n for n in names if n not in available]
    if unknown:
        raise ValueError(f"Unknown tools: {unknown}")
    return [available[n] for n in names]
