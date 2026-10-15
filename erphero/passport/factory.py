"""Chooses the passport client from PASSPORT_PROVIDER. The only place providers are named."""
from erphero.config import settings
from erphero.passport.client import PassportClient
from erphero.passport.servicenow import ServiceNowPassportClient
from erphero.passport.stub import StubPassportClient


def get_passport_client() -> PassportClient:
    provider = settings.passport_provider.lower()
    if provider == "stub":
        return StubPassportClient()
    if provider == "servicenow":
        return ServiceNowPassportClient(settings.servicenow_instance_url,
                                        settings.servicenow_passport_verify_path,
                                        settings.servicenow_auth_token)
    raise ValueError(f"Unknown PASSPORT_PROVIDER: {settings.passport_provider!r}")
