"""@requires_passport: allow, deny, fail closed, and the credential never leaving the decorator
(spec 5.1, 5.2, acceptance 7)."""
import inspect
import json
import logging
from datetime import datetime, timezone

import pytest

from erphero.agents import invoice_approve, invoice_match, payment_release
from erphero.agents.base import AgentResult
from erphero.db import connect
from erphero.passport import factory
from erphero.passport.client import (PassportClientError, PassportDecision,
                                     PassportDenied)
from erphero.passport.decorator import requires_passport
from erphero.repositories import agents, work_notes

SENTINEL = "PASSPORT-SENTINEL-7f3a9c-do-not-leak"


class FakeClient:
    """Records what it was asked and answers as configured."""

    def __init__(self, allowed=True, raises=None):
        self.allowed, self.raises, self.calls = allowed, raises, []

    def verify(self, *, agent_key, scope, passport):
        self.calls.append({"agent_key": agent_key, "scope": scope, "passport": passport})
        if self.raises:
            raise self.raises
        return PassportDecision(
            allowed=self.allowed, decision_id="dec-1234",
            reason="allowed by test" if self.allowed else "revoked by test",
            evaluated_at=datetime.now(timezone.utc), raw={})


@pytest.fixture
def make_run(conn, monkeypatch):
    monkeypatch.setenv("PASSPORT_INVOICE_MATCH", SENTINEL)

    def _make(agent_key="invoice.match.agent", invoice_id=9):
        return agents.create_run(conn, agent_key, "invoice", invoice_id, 1)
    return _make


def install(monkeypatch, client):
    monkeypatch.setattr(factory, "get_passport_client", lambda: client)
    return client


def guarded(calls):
    @requires_passport("invoice.match")
    def run_agent(invoice_id: int, run_id: int):
        calls.append((invoice_id, run_id))
        return AgentResult(summary="ran")
    return run_agent


def test_allowed_runs_the_function_and_records_the_decision(conn, make_run, monkeypatch):
    client = install(monkeypatch, FakeClient(allowed=True))
    calls, run_id = [], make_run()
    assert guarded(calls)(9, run_id).summary == "ran"
    assert calls == [(9, run_id)]
    run = agents.get_run(conn, run_id)
    assert (run["passport_outcome"], run["passport_decision_id"]) == ("allowed", "dec-1234")
    assert client.calls[0]["scope"] == "invoice.match"
    agent = agents.get_by_key(conn, "invoice.match.agent")
    assert (agent["status_light"], agent["last_decision_outcome"]) == ("green", "allowed")


def test_denied_never_calls_the_function(conn, make_run, monkeypatch):
    install(monkeypatch, FakeClient(allowed=False))
    calls, run_id = [], make_run()
    with pytest.raises(PassportDenied) as excinfo:
        guarded(calls)(9, run_id)
    assert calls == []
    assert excinfo.value.decision.decision_id == "dec-1234"

    run = agents.get_run(conn, run_id)
    assert (run["run_status"], run["passport_outcome"]) == ("denied", "denied")
    assert "dec-1234" in run["outcome_summary"] and "No match was performed" in run["outcome_summary"]
    assert agents.get_by_key(conn, "invoice.match.agent")["status_light"] == "red"

    (note,) = [n for n in work_notes.get_notes(conn, "invoice", 9) if n["agent_run_id"] == run_id]
    assert note["actor"] == "agent:invoice.match.agent"
    assert note["on_behalf_of_user_id"] == 1
    assert "dec-1234" in note["body"]


def test_denial_makes_no_llm_request(conn, make_run, monkeypatch):
    install(monkeypatch, FakeClient(allowed=False))

    def boom(*_a, **_k):
        raise AssertionError("an LLM was constructed for a denied run")
    monkeypatch.setattr("erphero.agents.base.build_llm", boom)
    with pytest.raises(PassportDenied):
        invoice_match.run_invoice_match_agent(9, make_run())


def test_service_error_fails_closed(conn, make_run, monkeypatch):
    install(monkeypatch, FakeClient(raises=PassportClientError("timeout")))
    calls, run_id = [], make_run()
    with pytest.raises(PassportDenied) as excinfo:
        guarded(calls)(9, run_id)
    assert calls == []
    assert excinfo.value.decision.decision_id.startswith("unavailable-")
    assert agents.get_run(conn, run_id)["run_status"] == "denied"


def test_decorator_requires_a_run_id_parameter():
    with pytest.raises(TypeError):
        requires_passport("invoice.match")(lambda invoice_id: None)


def test_credential_is_read_by_the_decorator_and_goes_only_to_the_client(conn, make_run, monkeypatch):
    client = install(monkeypatch, FakeClient(allowed=True))
    seen = {}

    @requires_passport("invoice.match")
    def run_agent(invoice_id: int, run_id: int):
        seen["params"] = list(inspect.signature(run_agent).parameters)
        seen["locals"] = dict(locals())
        return AgentResult(summary="ok")

    run_agent(9, make_run())
    assert client.calls[0]["passport"] == SENTINEL            # the decorator did read it
    assert seen["params"] == ["invoice_id", "run_id"]          # the function takes no credential
    assert SENTINEL not in repr(seen["locals"])


@pytest.mark.parametrize("allowed", [True, False])
def test_credential_appears_nowhere_that_is_recorded(conn, make_run, monkeypatch, caplog, allowed):
    install(monkeypatch, FakeClient(allowed=allowed))
    caplog.set_level(logging.DEBUG)
    run_id = make_run()
    try:
        guarded([])(9, run_id)
    except PassportDenied:
        pass
    dump = json.dumps({t: [dict(r) for r in conn.execute(f"SELECT * FROM {t}")]
                       for t in ("agent_runs", "agents", "work_notes", "invoice_holds")}, default=str)
    assert SENTINEL not in dump
    assert SENTINEL not in caplog.text


@pytest.mark.parametrize("module, runner", [
    (invoice_match, invoice_match.run_invoice_match_agent),
    (invoice_approve, invoice_approve.run_invoice_approve_agent),
    (payment_release, payment_release.run_payment_release_agent)])
def test_real_agents_take_no_credential_and_prompts_do_not_mention_it(module, runner):
    params = list(inspect.signature(runner).parameters)
    assert params[:2] == ["invoice_id", "run_id"]  # tracing may append its own `config`
    assert not [p for p in params if "passport" in p or "credential" in p or "token" in p]
    prompt = module.SYSTEM_PROMPT.lower()
    assert "passport" not in prompt and "credential" not in prompt


def test_tools_expose_no_passport(conn):
    from erphero.agents.base import ReasoningLog, RunContext
    from erphero.agents.tools import build_tools
    names = ["get_invoice", "get_purchase_order", "get_receipts", "get_vendor",
             "find_duplicate_invoices", "compare_invoice_to_po_and_receipts", "get_invoice_holds",
             "create_invoice_hold", "set_invoice_match_status", "approve_invoice",
             "create_payment", "add_work_note"]
    ctx = RunContext(conn, 1, "invoice.match.agent", "invoice", 9, 1, ReasoningLog(conn, 1))
    text = json.dumps([{"name": t.name, "description": t.description, "args": str(t.args)}
                       for t in build_tools(ctx, names)]).lower()
    assert "passport" not in text and "credential" not in text


# --- PDP call plumbing (spec 5.6) -------------------------------------------------------------

import requests  # noqa: E402

from erphero.config import settings  # noqa: E402
from erphero.passport.fake_http import FakePDPHttp, FakeResponse  # noqa: E402
from erphero.passport.servicenow import SAMPLE_REQUEST, ServiceNowPassportClient  # noqa: E402

URL, PATH, TOKEN = "https://acme.service-now.com/", "/aict/v1/decide", "tok-secret-123"


@pytest.fixture
def pdp_settings():
    """Set the PDP-related settings for one test (Settings is frozen, hence object.__setattr__)."""
    def _set(url=URL, path=PATH, token=TOKEN, timeout=5.0):
        for name, value in (("servicenow_instance_url", url), ("servicenow_passport_verify_path", path),
                            ("servicenow_auth_token", token), ("pdp_timeout_seconds", timeout)):
            object.__setattr__(settings, name, value)
    originals = {n: getattr(settings, n) for n in ("servicenow_instance_url",
                 "servicenow_passport_verify_path", "servicenow_auth_token", "pdp_timeout_seconds")}
    yield _set
    for name, value in originals.items():
        object.__setattr__(settings, name, value)


class ScriptedHttp:
    """Test-only fake: returns or raises whatever it was given."""

    def __init__(self, response=None, raises=None):
        self.response, self.raises, self.calls = response, raises, []

    def post(self, url, *, json, headers, timeout):
        self.calls.append({"url": url, "json": json, "headers": headers, "timeout": timeout})
        if self.raises:
            raise self.raises
        return self.response


def client_with(http, token=TOKEN, url=URL):
    return ServiceNowPassportClient(url, PATH, token, http=http, timeout=3)


def verify(client):
    return client.verify(agent_key="invoice.match.agent", scope="invoice.match", passport=SENTINEL)


@pytest.mark.parametrize("value", ["STUB", "stub", "Stub"])
def test_get_pdp_http_returns_the_fake_for_stub(pdp_settings, value):
    pdp_settings(url=value, token="")
    assert isinstance(factory.get_pdp_http(), FakePDPHttp)


def test_get_pdp_http_returns_requests_for_https(pdp_settings):
    pdp_settings()
    assert factory.get_pdp_http() is requests


@pytest.mark.parametrize("value", ["", "   ", "http://acme.service-now.com", "acme.service-now.com",
                                   "htps://typo.example.com", "STUBB"])
def test_bad_instance_url_fails_closed_with_a_clear_reason(conn, make_run, pdp_settings, value):
    pdp_settings(url=value)
    calls, run_id = [], make_run()
    with pytest.raises(PassportDenied) as excinfo:
        guarded(calls)(9, run_id)
    assert calls == []
    reason = excinfo.value.decision.reason
    assert excinfo.value.decision.decision_id.startswith("unavailable-")
    assert "SERVICENOW_INSTANCE_URL" in reason
    if value.strip():
        assert value in reason


def test_stub_verify_makes_one_post_with_the_sample_body(pdp_settings):
    pdp_settings(url="STUB", token=TOKEN, timeout=7.5)
    client = factory.get_passport_client()
    decision = verify(client)
    assert decision.allowed and decision.decision_id.startswith("pdp-") and len(decision.decision_id) == 12
    assert decision.reason == "AICT PDP verdict: admit"
    (call,) = client._http.calls
    assert call["url"] == "https://stub.invalid/aict/v1/decide"
    assert call["json"] == SAMPLE_REQUEST
    assert call["headers"]["Authorization"] == f"Bearer {TOKEN}"
    assert call["timeout"] == 7.5


def test_real_url_is_joined_with_a_single_slash():
    http = ScriptedHttp(FakeResponse(200, {"decision": True}))
    verify(client_with(http))
    assert http.calls[0]["url"] == "https://acme.service-now.com/aict/v1/decide"


def test_decision_id_and_reason_come_from_the_response_when_present():
    body = {"decision": False, "context": {"aict": {"verdict": "deny", "decision_id": "d-77",
                                                    "deny_reason": "agent revoked"}}}
    decision = verify(client_with(ScriptedHttp(FakeResponse(200, body))))
    assert (decision.allowed, decision.decision_id, decision.reason) == (False, "d-77", "agent revoked")
    assert decision.raw == body


def test_deny_decision_makes_the_decorator_raise_denied(conn, make_run, monkeypatch):
    client = client_with(ScriptedHttp(FakeResponse(200, {"decision": False})))
    install(monkeypatch, client)
    calls, run_id = [], make_run()
    with pytest.raises(PassportDenied):
        guarded(calls)(9, run_id)
    assert calls == []


def test_admit_with_constraints_is_treated_as_allowed():
    body = {"decision": True, "context": {"aict": {"verdict": "admit_with_constraints"}}}
    assert verify(client_with(ScriptedHttp(FakeResponse(200, body)))).allowed


@pytest.mark.parametrize("http", [
    ScriptedHttp(FakeResponse(500, {"decision": True})),
    ScriptedHttp(FakeResponse(403, {"decision": True})),
    ScriptedHttp(raises=requests.Timeout("slow")),
    ScriptedHttp(raises=requests.ConnectionError("down")),
    ScriptedHttp(FakeResponse(200, "<html>not json</html>")),
    ScriptedHttp(FakeResponse(200, {"context": {}})),
    ScriptedHttp(FakeResponse(200, {"decision": "true"})),
    ScriptedHttp(FakeResponse(200, ["decision"]))],
    ids=["5xx", "4xx", "timeout", "connection-error", "non-json", "missing-decision",
         "non-boolean-decision", "non-object"])
def test_bad_pdp_outcomes_raise_client_error(http):
    with pytest.raises(PassportClientError):
        verify(client_with(http))


def test_bad_pdp_outcome_fails_closed_through_the_decorator(conn, make_run, monkeypatch):
    install(monkeypatch, client_with(ScriptedHttp(raises=requests.Timeout("slow"))))
    run_id = make_run()
    with pytest.raises(PassportDenied) as excinfo:
        guarded([])(9, run_id)
    assert excinfo.value.decision.decision_id.startswith("unavailable-")
    assert agents.get_run(conn, run_id)["run_status"] == "denied"


def test_real_url_without_a_token_fails_closed(conn, make_run, pdp_settings):
    pdp_settings(token="")
    with pytest.raises(PassportClientError, match="SERVICENOW_AUTH_TOKEN"):
        factory.get_passport_client()
    with pytest.raises(PassportDenied):
        guarded([])(9, make_run())


def test_stub_without_a_token_is_fine_and_sends_no_auth_header(pdp_settings):
    pdp_settings(url="STUB", token="")
    client = factory.get_passport_client()
    assert verify(client).allowed
    assert "Authorization" not in client._http.calls[0]["headers"]


def test_credential_is_not_in_the_call_log_or_captured_logs(conn, make_run, pdp_settings, caplog):
    pdp_settings(url="STUB", token=TOKEN)
    caplog.set_level(logging.DEBUG)
    client = factory.get_passport_client()
    client_with_fake = client._http
    verify(client)
    assert SENTINEL not in json.dumps(client_with_fake.calls, default=str)
    assert SENTINEL not in caplog.text
    assert TOKEN not in caplog.text            # headers (bearer token) are never logged
    assert any("verdict=admit" in r.getMessage() for r in caplog.records)


# --- Recorded PDP exchange and run page (spec 5.6.8) -----------------------------------------

def run_page(run_id):
    from app import app
    return app.test_client().get(f"/agent-runs/{run_id}")


def test_allowed_run_records_the_exchange(conn, make_run, pdp_settings):
    pdp_settings(url="STUB", token="")
    run_id = make_run()
    guarded([])(9, run_id)
    run = agents.get_run(conn, run_id)
    assert run["passport_simulated"] == 1 and run["passport_endpoint"] == "https://stub.invalid/aict/v1/decide"
    assert isinstance(run["passport_latency_ms"], int) and run["passport_latency_ms"] >= 0
    assert json.loads(run["passport_request"]) == SAMPLE_REQUEST
    assert json.loads(run["passport_response"])["decision"] is True


def test_denied_run_records_the_exchange(conn, make_run, monkeypatch):
    install(monkeypatch, client_with(ScriptedHttp(FakeResponse(200, {"decision": False}))))
    run_id = make_run()
    with pytest.raises(PassportDenied):
        guarded([])(9, run_id)
    run = agents.get_run(conn, run_id)
    assert json.loads(run["passport_response"]) == {"decision": False}
    assert run["passport_simulated"] == 0 and run["passport_request"]


def test_failed_call_records_latency_and_request_but_no_response(conn, make_run, monkeypatch):
    install(monkeypatch, client_with(ScriptedHttp(raises=requests.Timeout("slow"))))
    run_id = make_run()
    with pytest.raises(PassportDenied):
        guarded([])(9, run_id)
    run = agents.get_run(conn, run_id)
    assert run["passport_response"] is None and run["passport_request"]
    assert run["passport_latency_ms"] is not None


def test_run_with_no_pdp_call_records_no_exchange(conn, make_run, monkeypatch):
    install(monkeypatch, FakeClient(allowed=True))        # a client that reports no exchange
    run_id = make_run()
    guarded([])(9, run_id)
    run = agents.get_run(conn, run_id)
    assert run["passport_request"] is None and run["passport_simulated"] is None


def test_run_page_shows_collapsed_request_and_response(conn, make_run, pdp_settings):
    pdp_settings(url="STUB", token="")
    run_id = make_run()
    guarded([])(9, run_id)
    html = run_page(run_id).get_data(as_text=True)
    assert "AI Passport validation" in html and "Simulated (STUB)" in html
    assert html.index("AI Passport validation") < html.index("Reasoning log")
    assert html.count('<details class="pdp-json">') == 2           # collapsed: no `open` attribute
    assert "Request JSON" in html and "Response JSON" in html
    assert "&#34;verdict&#34;: &#34;admit&#34;" in html or '"verdict": "admit"' in html


def test_run_page_escapes_the_response(conn, make_run, monkeypatch):
    body = {"decision": True, "context": {"aict": {"verdict": "<script>alert(1)</script>"}}}
    install(monkeypatch, client_with(ScriptedHttp(FakeResponse(200, body))))
    run_id = make_run()
    guarded([])(9, run_id)
    html = run_page(run_id).get_data(as_text=True)
    assert "<script>alert(1)</script>" not in html


def test_exchange_columns_never_hold_the_credential_or_token(conn, make_run, pdp_settings):
    pdp_settings(url="STUB", token=TOKEN)
    run_id = make_run()
    guarded([])(9, run_id)
    run = agents.get_run(conn, run_id)
    stored = " ".join(str(run[c]) for c in ("passport_request", "passport_response", "passport_endpoint"))
    assert SENTINEL not in stored and TOKEN not in stored
    assert SENTINEL not in run_page(run_id).get_data(as_text=True)


def test_run_page_without_an_exchange_has_no_section(conn, make_run, monkeypatch):
    install(monkeypatch, FakeClient(allowed=True))
    run_id = make_run()
    guarded([])(9, run_id)
    assert "AI Passport validation" not in run_page(run_id).get_data(as_text=True)
