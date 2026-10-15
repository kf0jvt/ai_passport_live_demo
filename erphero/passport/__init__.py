"""AI Passport enforcement. Swapping providers is one environment variable (PASSPORT_PROVIDER)."""
from erphero.passport.client import PassportClient, PassportClientError, PassportDecision, PassportDenied
from erphero.passport.decorator import requires_passport
from erphero.passport.factory import get_passport_client
from erphero.passport.servicenow import ServiceNowPassportClient
from erphero.passport.stub import StubPassportClient

__all__ = ["PassportClient", "PassportClientError", "PassportDecision", "PassportDenied",
           "ServiceNowPassportClient", "StubPassportClient", "get_passport_client", "requires_passport"]
