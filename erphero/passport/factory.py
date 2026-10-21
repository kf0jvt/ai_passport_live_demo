"""Chooses the PDP HTTP transport from SERVICENOW_INSTANCE_URL. The only place implementations are named."""
from urllib.parse import urlparse

import requests

from erphero.config import settings
from erphero.passport.client import PassportClient
from erphero.passport.fake_http import FakePDPHttp
from erphero.passport.servicenow import ServiceNowPassportClient, validate_instance_url


def get_pdp_http():
    """FakePDPHttp for STUB, the `requests` module for an https:// URL; anything else is an error."""
    validate_instance_url(settings.servicenow_instance_url)
    return FakePDPHttp() if settings.pdp_simulated else requests


def get_passport_client() -> PassportClient:
    return ServiceNowPassportClient(
        settings.servicenow_instance_url, settings.servicenow_passport_verify_path,
        settings.servicenow_auth_token, http=get_pdp_http(),
        timeout=settings.pdp_timeout_seconds)


def describe_pdp_mode() -> str:
    """Human-readable PDP mode for the startup log and settings menu. Never raises."""
    if settings.pdp_simulated:
        return "STUB (simulated)"
    parsed = urlparse(settings.servicenow_instance_url.strip())
    if parsed.scheme == "https" and parsed.hostname:
        return parsed.hostname
    return "NOT CONFIGURED (runs fail closed)"
