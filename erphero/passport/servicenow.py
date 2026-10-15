"""ServiceNow AI Control Tower client. Skeleton only: the endpoint spec does not exist yet (spec 5.3).

Configuration and the error contract are fixed now; the request/response body is not.
Error contract: any transport, auth or parsing failure must raise PassportClientError so the
decorator fails closed. A well-formed refusal is NOT an error; it is a PassportDecision(allowed=False).
"""
from erphero.passport.client import PassportClientError, PassportDecision  # noqa: F401


class ServiceNowPassportClient:
    def __init__(self, instance_url: str, verify_path: str, auth_token: str):
        if not (instance_url and verify_path):
            raise PassportClientError(
                "PASSPORT_PROVIDER=servicenow requires SERVICENOW_INSTANCE_URL and "
                "SERVICENOW_PASSPORT_VERIFY_PATH to be set.")
        self._url = instance_url.rstrip("/") + "/" + verify_path.lstrip("/")
        self._auth_token = auth_token

    def verify(self, *, agent_key: str, scope: str, passport: str) -> PassportDecision:
        # TODO(phase 2): POST the passport to self._url (Authorization from self._auth_token),
        # parse the response into a PassportDecision, wrap failures in PassportClientError.
        # Never log `passport`; log only the returned decision_id.
        raise NotImplementedError("ServiceNow AI Control Tower endpoint specification pending.")
