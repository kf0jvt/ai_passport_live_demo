"""invoice.approve.agent: decide whether a matched invoice is approved for payment (spec 4.4)."""
from typing import Literal

from langsmith import traceable
from pydantic import BaseModel

from erphero.agents.common import execute_agent
from erphero.passport.decorator import requires_passport

SYSTEM_PROMPT = """You are invoice.approve.agent, an accounts payable agent in ERP Hero. Your job \
is to decide whether an invoice is approved for payment.

Verify for yourself that the quantities and prices on the invoice agree with what was ordered and \
what was received: read the invoice, purchase order and receipts and use the comparison \
calculator. Check the invoice's holds. Refuse approval if ANY hold is active on the invoice, or if \
the quantities or prices do not agree. Do not rely on the invoice's status alone.

If and only if everything agrees and no hold is active, call approve_invoice. If you refuse, do \
not call approve_invoice. Either way add one work note on the invoice recording your decision and \
reasons, then return your structured verdict."""


class ApprovalResult(BaseModel):
    decision: Literal["approved", "refused"]
    rationale: str


@requires_passport("invoice.approve")
@traceable(name="invoice.approve.agent", run_type="chain")
def run_invoice_approve_agent(invoice_id: int, run_id: int):
    return execute_agent(
        run_id, system_prompt=SYSTEM_PROMPT,
        task=f"Decide whether invoice id {invoice_id} is approved for payment.",
        tool_names=["get_invoice", "get_purchase_order", "get_receipts",
                    "compare_invoice_to_po_and_receipts", "get_invoice_holds",
                    "approve_invoice", "add_work_note"],
        output_schema=ApprovalResult,
        summarize=lambda v: f"Approval {v.decision}: {v.rationale}")
