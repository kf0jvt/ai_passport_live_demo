"""ServiceNow AI Control Tower client: POSTs an AuthZEN request to the AICT Policy Decision Point
(spec 5.3, 5.6).

The HTTP transport is injected, so this code is identical in STUB mode (a fake transport) and
against a live instance (the `requests` module).

Error contract: any transport, auth or parsing failure raises PassportClientError so the
decorator fails closed. A well-formed refusal is NOT an error; it is a PassportDecision(allowed=False).
"""
import logging
import time
import uuid
from datetime import datetime, timezone
from urllib.parse import urlparse

import requests

from erphero.passport.client import PassportClientError, PassportDecision

log = logging.getLogger(__name__)

STUB = "STUB"
STUB_BASE_URL = "https://stub.invalid"

# Iteration 1: a fixed sample (the guide's "Your First PDP Call"). agent_key, scope and the
# passport are deliberately not part of it yet.
SAMPLE_REQUEST = {
    "subject": {
        "type": "sn_agent",
        "id": "sn:agent:hr-intake-v2",
        "properties": {
            "initiator": "hr-intake-v2",
            "roles": ["agent"],
            "groups": ["HR-Agents"],
            "tools": ["send_notification", "create_ticket"],
            "trust_tier": "L2",
        },
    },
    "resource": {
        "type": "sn_tool",
        "id": "send_notification",
        "properties": {
            "operation": "execute",
            "channel": "email",
            "recipient_domain": "acme.com",
            "sensitivity_ceiling": "internal",
        },
    },
    "action": {"name": "execute"},
    "context": {},
}


def is_stub(instance_url: str) -> bool:
    return (instance_url or "").strip().upper() == STUB


def validate_instance_url(instance_url: str) -> str:
    """Return the usable base URL, or raise PassportClientError for a blank or malformed value."""
    value = (instance_url or "").strip()
    if not value:
        raise PassportClientError(
            "SERVICENOW_INSTANCE_URL is not set. Set it to STUB (simulated) or an https:// "
            "instance URL.")
    if is_stub(value):
        return STUB_BASE_URL
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.hostname:
        raise PassportClientError(
            f"SERVICENOW_INSTANCE_URL {value!r} is invalid. Use STUB or an https:// instance URL.")
    return value


class ServiceNowPassportClient:
    def __init__(self, instance_url: str, verify_path: str, auth_token: str, *, http,
                 timeout: float = 5):
        base = validate_instance_url(instance_url)
        if not (verify_path or "").strip():
            raise PassportClientError("SERVICENOW_PASSPORT_VERIFY_PATH is not set.")
        self._simulated = is_stub(instance_url)
        if not self._simulated and not auth_token:
            raise PassportClientError(
                "SERVICENOW_AUTH_TOKEN is required when SERVICENOW_INSTANCE_URL is a real instance.")
        self._url = base.rstrip("/") + "/" + verify_path.strip().lstrip("/")
        self._auth_token = auth_token
        self._http = http
        self._timeout = timeout

    def verify(self, *, agent_key: str, scope: str, passport: str) -> PassportDecision:
        return self._decide(SAMPLE_REQUEST)

    def verify_tool(self, *, agent_key: str, scope: str, tool: str, arguments: dict,
                    resource: dict, context: dict, passport: str) -> PassportDecision:
        """Ask whether this agent may make this tool call (spec 5.7.3). Unlike `verify`, the body is
        built from the call. The passport is not placed in it yet, as for `verify` (spec 5.6.3)."""
        body = {
            "subject": {"type": "sn_agent", "id": f"sn:agent:{agent_key}",
                        "properties": {"agent_key": agent_key, "scope": scope}},
            "resource": {"type": "sn_tool", "id": tool,
                         "properties": {"operation": "execute", "arguments": arguments, **resource}},
            "action": {"name": "execute"},
            "context": context,
        }
        return self._decide(body)

    def _decide(self, request_body: dict) -> PassportDecision:
        headers = {"Content-Type": "application/json"}
        if self._auth_token:
            headers["Authorization"] = f"Bearer {self._auth_token}"
        # Never log headers (bearer token) or the passport.
        log.debug("AICT PDP request body: %s", request_body)
        started = time.monotonic()
        try:
            response = self._http.post(self._url, json=request_body, headers=headers,
                                       timeout=self._timeout)
        except requests.RequestException as exc:
            raise self._error(f"PDP request failed: {type(exc).__name__}", started, request_body) from exc
        latency_ms = round((time.monotonic() - started) * 1000)
        if not 200 <= response.status_code < 300:
            raise self._error(f"PDP returned HTTP {response.status_code}", started, request_body)
        try:
            body = response.json()
        except ValueError as exc:
            raise self._error("PDP response was not valid JSON", started, request_body) from exc
        if not isinstance(body, dict) or not isinstance(body.get("decision"), bool):
            raise self._error("PDP response had no boolean 'decision'", started, request_body)

        context = body.get("context")
        aict = context.get("aict") if isinstance(context, dict) else None
        aict = aict if isinstance(aict, dict) else {}
        verdict = aict.get("verdict")
        decision_id = aict.get("decision_id") or "pdp-" + uuid.uuid4().hex[:8]
        reason = aict.get("deny_reason") or f"AICT PDP verdict: {verdict}"
        log.info("AICT PDP call to %s (simulated=%s): verdict=%s decision_id=%s",
                 self._url, self._simulated, verdict, decision_id)
        return PassportDecision(
            allowed=body["decision"], decision_id=str(decision_id), reason=str(reason),
            evaluated_at=datetime.now(timezone.utc), raw=body, latency_ms=latency_ms,
            endpoint=self._url, simulated=self._simulated, request=request_body)

    def _error(self, message: str, started: float, request_body: dict) -> PassportClientError:
        return PassportClientError(
            message, latency_ms=round((time.monotonic() - started) * 1000), endpoint=self._url,
            simulated=self._simulated, request=request_body)
