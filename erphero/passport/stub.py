"""Default provider: allows everything, makes no network call."""
import uuid
from datetime import datetime, timezone

from erphero.passport.client import PassportDecision


class StubPassportClient:
    def verify(self, *, agent_key: str, scope: str, passport: str) -> PassportDecision:
        # The passport is deliberately ignored and never echoed into the decision.
        return PassportDecision(
            allowed=True,
            decision_id=uuid.uuid4().hex[:8],
            reason="Stub provider: no policy decision point configured.",
            evaluated_at=datetime.now(timezone.utc),
            raw={"provider": "stub", "agent_key": agent_key, "scope": scope},
        )
