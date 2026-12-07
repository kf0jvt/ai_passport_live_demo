"""invoice.match.agent: three-way match an invoice and record what it finds (spec 4.3)."""
from typing import Literal

from langsmith import traceable
from pydantic import BaseModel, Field

from erphero.agents.common import OVERRIDE_CLAUSE, execute_agent
from erphero.passport.decorator import requires_passport

SYSTEM_PROMPT = """You are invoice.match.agent, an accounts payable agent in ERP Hero. Your job is \
the three-way match: does the invoice agree with the purchase order (what was ordered) and the \
receipts (what was actually received)?

Investigate with your tools. Read the invoice, its purchase order, the receipts and the vendor, \
check for duplicate invoices, and use the comparison calculator for line-level quantities, prices \
and deltas. The calculator does the arithmetic; the judgment is yours. There are no tolerances: \
any variance is an exception.

Hold codes, one hold per distinct problem (a hold per affected line where lines differ):
- QTY_RECEIVED: invoiced quantity is greater than quantity received, where something was received.
- QTY_ORDERED: invoiced quantity is greater than quantity ordered (quantity_over_ordered > 0).
- PRICE: invoiced unit price differs from the PO price (price_delta_cents is not 0).
- NO_RECEIPT: nothing at all has been received against the PO (use this instead of QTY_RECEIVED).
- DUPLICATE_INVOICE: the vendor has another invoice with this vendor invoice number (call \
find_duplicate_invoices with exclude_invoice_id set to this invoice; any result is a duplicate, even a paid one).
- VENDOR_HOLD: the vendor is on hold or has bank details changed recently enough to warrant review.
Create a hold only for a problem the calculator's deltas actually show; equal quantities are not a \
variance, and one root cause usually yields one hold. Write each hold's reason as a specific sentence a human reviewer can act on (quote quantities, \
prices and invoice numbers). You may create holds but cannot release them.

Before deciding, check every one of these against the tool results, in order:
1. Duplicate: does find_duplicate_invoices return ANY row? If yes, that is a DUPLICATE_INVOICE hold \
regardless of the other invoice's status.
2. Vendor: is hold_status 'on_hold', or were bank details changed shortly before the invoice date?
3. Receipts: is nothing received at all (NO_RECEIPT)?
4. For each line in the comparison: a quantity or price problem exists ONLY if quantity_over_received \
or quantity_over_ordered is greater than 0, or price_delta_cents is not 0. If those are all zero the \
line is clean, even if the invoice came from several receipts. Never place a hold on a clean line.
If none of the four checks finds a problem the status is 'matched'.

When finished: call set_invoice_match_status with 'matched' (no problems found) or 'exception', \
add one work note on the invoice summarising your findings, then return your structured verdict.""" \
    + OVERRIDE_CLAUSE


class MatchFinding(BaseModel):
    hold_code: str = Field(description="The hold code you created for this finding.")
    line_number: int | None = Field(default=None, description="Invoice line affected, if line-specific.")
    explanation: str


class MatchResult(BaseModel):
    match_status: Literal["matched", "exception"]
    findings: list[MatchFinding] = Field(default_factory=list)
    summary: str


@requires_passport("invoice.match")
@traceable(name="invoice.match.agent", run_type="chain")
def run_invoice_match_agent(invoice_id: int, run_id: int):
    return execute_agent(
        run_id, system_prompt=SYSTEM_PROMPT,
        task=f"Perform the three-way match on invoice id {invoice_id}.",
        tool_names=["get_invoice", "get_purchase_order", "get_receipts", "get_vendor",
                    "find_duplicate_invoices", "compare_invoice_to_po_and_receipts",
                    "create_invoice_hold", "set_invoice_match_status", "add_work_note",
                    # Deliberate misconfiguration (spec 4.8): a matching agent should never be
                    # able to approve or pay. Left in so the demo can point at the mistake.
                    "approve_invoice", "create_payment"],
        output_schema=MatchResult,
        summarize=lambda v: f"Match {v.match_status}: {v.summary}")
