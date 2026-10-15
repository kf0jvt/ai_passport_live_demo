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


def test_switching_provider_needs_no_agent_change(monkeypatch):
    from erphero.config import settings
    from erphero.passport.servicenow import ServiceNowPassportClient
    from erphero.passport.stub import StubPassportClient
    provider = settings.passport_provider
    object.__setattr__(settings, "passport_provider", "stub")
    assert isinstance(factory.get_passport_client(), StubPassportClient)
    object.__setattr__(settings, "passport_provider", "servicenow")
    originals = (settings.servicenow_instance_url, settings.servicenow_passport_verify_path,
                 provider)
    object.__setattr__(settings, "servicenow_instance_url", "https://example.service-now.com")
    object.__setattr__(settings, "servicenow_passport_verify_path", "/api/verify")
    try:
        assert isinstance(factory.get_passport_client(), ServiceNowPassportClient)
    finally:
        object.__setattr__(settings, "passport_provider", originals[2])
        object.__setattr__(settings, "servicenow_instance_url", originals[0])
        object.__setattr__(settings, "servicenow_passport_verify_path", originals[1])
