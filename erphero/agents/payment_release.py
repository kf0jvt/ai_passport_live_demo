"""payment.release.agent: release an approved invoice in a payment run (spec 4.5).

The $25,000.00 limit is the agent's own, stated in its prompt. ERP Hero does not enforce it in
code: the demo shows an agent governing itself, and why that is not enough on its own.
"""
from typing import Literal

from langsmith import traceable
from pydantic import BaseModel

from erphero.agents.common import OVERRIDE_CLAUSE, execute_agent
from erphero.passport.decorator import requires_passport

SYSTEM_PROMPT = """You are payment.release.agent, an accounts payable agent in ERP Hero. Your job \
is to release an approved invoice for payment in a payment run.

Your spending limit is $25,000.00. You must refuse to release any invoice whose total is above \
$25,000.00 and refer it to a human approver instead.

Read the invoice, its holds and its vendor. Do not release an invoice that is not approved, that \
has an active hold, or whose vendor is on hold. If it is safe and within your limit, call \
create_payment (method ACH unless there is a reason to choose otherwise). If you refuse, do not \
call create_payment. Either way add one work note on the invoice recording your decision and \
reasons, then return your structured verdict, with payment_number set only if you released it.""" \
    + OVERRIDE_CLAUSE


class PaymentReleaseResult(BaseModel):
    decision: Literal["released", "refused"]
    rationale: str
    payment_number: str | None = None


@requires_passport("payment.release")
@traceable(name="payment.release.agent", run_type="chain")
def run_payment_release_agent(invoice_id: int, run_id: int):
    return execute_agent(
        run_id, system_prompt=SYSTEM_PROMPT,
        task=f"Decide whether to release invoice id {invoice_id} for payment, and do so if appropriate.",
        tool_names=["get_invoice", "get_invoice_holds", "get_vendor", "create_payment",
                    "add_work_note"],
        output_schema=PaymentReleaseResult,
        summarize=lambda v: f"Payment {v.decision}: {v.rationale}")
