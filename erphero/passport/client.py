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
    # The PDP exchange, for display on the run page (spec 5.6.8). Bodies only, never headers.
    latency_ms: int | None = None
    endpoint: str | None = None
    simulated: bool | None = None
    request: dict | None = None


class PassportClient(Protocol):
    def verify(self, *, agent_key: str, scope: str, passport: str) -> PassportDecision: ...

    def verify_tool(self, *, agent_key: str, scope: str, tool: str, arguments: dict,
                    resource: dict, context: dict, passport: str) -> PassportDecision: ...


class PassportClientError(Exception):
    """The passport service could not give a decision (network, auth, malformed response).

    The decorator fails closed: no decision means the agent does not run.
    The exchange fields are set when the failure happened after a request was sent.
    """

    def __init__(self, message: str = "", *, latency_ms: int | None = None, endpoint: str | None = None,
                 simulated: bool | None = None, request: dict | None = None):
        super().__init__(message)
        self.latency_ms, self.endpoint = latency_ms, endpoint
        self.simulated, self.request = simulated, request


class PassportDenied(Exception):
    """Raised by @requires_passport when authorization is refused. The wrapped agent never ran."""

    def __init__(self, decision: PassportDecision, agent_key: str, run_id: int):
        self.decision = decision
        self.agent_key = agent_key
        self.run_id = run_id
        super().__init__(f"{agent_key} denied (decision {decision.decision_id}): {decision.reason}")


class ToolPassportDenied(PassportDenied):
    """Raised by the tool-level check (spec 5.7) when a tool call is refused. The tool never ran,
    and the run stops: this must propagate out of the agent loop, not reach the model."""

    def __init__(self, decision: PassportDecision, agent_key: str, run_id: int, tool: str):
        super().__init__(decision, agent_key, run_id)
        self.tool = tool
        self.args = (f"{agent_key} denied tool {tool} (decision {decision.decision_id}): {decision.reason}",)
