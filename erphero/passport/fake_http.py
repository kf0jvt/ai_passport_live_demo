"""In-process stand-in for the `requests` module when SERVICENOW_INSTANCE_URL=STUB (spec 5.6.2).

It makes no network call and always admits. It is NOT a denial switch: failure-shaped fakes
(deny, 5xx, timeout) live in the tests only, never behind a setting a presenter could flip.
"""
import json

import requests

ADMIT_BODY = {"decision": True, "context": {"aict": {"verdict": "admit"}}}


class FakeResponse:
    """The subset of `requests.Response` the client uses, with the same semantics."""

    def __init__(self, status_code: int, body):
        self.status_code = status_code
        self._body = body

    @property
    def ok(self) -> bool:
        return self.status_code < 400

    @property
    def text(self) -> str:
        return self._body if isinstance(self._body, str) else json.dumps(self._body)

    def json(self):
        return json.loads(self.text)

    def raise_for_status(self) -> None:
        if not self.ok:
            raise requests.HTTPError(f"{self.status_code} error", response=self)


class FakePDPHttp:
    """`post()` always returns the admit body. Calls are kept in memory only, never logged."""

    def __init__(self):
        self.calls: list[dict] = []

    def post(self, url, *, json, headers, timeout) -> FakeResponse:
        self.calls.append({"url": url, "json": json, "headers": headers, "timeout": timeout})
        return FakeResponse(200, ADMIT_BODY)
