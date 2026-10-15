"""Passport decision type, client protocol and the errors the enforcement point deals in.

ERP Hero is a policy *enforcement* point only (spec 6): it asks, then obeys the answer.
"""
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True)
class PassportDecision:
    allowed: bool
    decision_id: str
    reason: str
    evaluated_at: datetime
    raw: dict


class PassportClient(Protocol):
    def verify(self, *, agent_key: str, scope: str, passport: str) -> PassportDecision: ...


class PassportClientError(Exception):
    """The passport service could not give a decision (network, auth, malformed response).

    The decorator fails closed: no decision means the agent does not run.
    """


class PassportDenied(Exception):
    """Raised by @requires_passport when authorization is refused. The wrapped agent never ran."""

    def __init__(self, decision: PassportDecision, agent_key: str, run_id: int):
        self.decision = decision
        self.agent_key = agent_key
        self.run_id = run_id
        super().__init__(f"{agent_key} denied (decision {decision.decision_id}): {decision.reason}")
