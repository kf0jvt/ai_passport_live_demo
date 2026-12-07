"""The tool-level passport check: every tool call is asked about, a denial stops the run and
keeps earlier writes, and the credential never leaves the enforcement point (spec 5.7)."""
import inspect
import json
import logging
from datetime import datetime, timezone

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from erphero.agents import base, common, invoice_approve, invoice_match, payment_release
from erphero.agents import tools as tools_module
from erphero.agents.base import AgentSpec, ReasoningLog, RunContext
from erphero.agents.invoice_match import MatchResult
from erphero.agents.tools import build_tools
from erphero.db import utc_now
from erphero.passport import factory
from erphero.passport.client import PassportClientError, PassportDecision, ToolPassportDenied
from erphero.passport.fake_http import FakePDPHttp
from erphero.passport.servicenow import ServiceNowPassportClient
from erphero.repositories import agents, invoices, work_notes

SENTINEL = "PASSPORT-SENTINEL-tool-5b1e-do-not-leak"

# A valid call for every tool, against seeded records: REQ0018 (received, PO 18, vendor 5),
# REQ0007 (matched) and REQ0008 (approved).
CALLS = {
    "get_invoice": {"invoice_id": 18},
    "get_purchase_order": {"po_id": 18},
    "get_receipts": {"po_id": 18},
    "get_vendor": {"vendor_id": 5},
    "find_duplicate_invoices": {"vendor_id": 5, "vendor_invoice_number": "RTC-2026-142"},
    "compare_invoice_to_po_and_receipts": {"invoice_id": 18},
    "get_invoice_holds": {"invoice_id": 18},
    "create_invoice_hold": {"invoice_id": 18, "hold_code": "PRICE", "reason": "test"},
    "set_invoice_match_status": {"invoice_id": 18, "status": "exception"},
    "approve_invoice": {"invoice_id": 7},
    "create_payment": {"invoice_id": 8, "method": "ACH"},
    "add_work_note": {"invoice_id": 18, "body": "test"},
}
BUSINESS_TABLES = ("invoices", "invoice_holds", "payments", "purchase_orders", "requisitions")


class FakeToolClient:
    """Answers tool checks as configured: denies the tools in `deny` ('*' for all), or raises."""

    def __init__(self, deny=(), raises=None):
        self.deny, self.raises, self.calls = set(deny), raises, []

    def verify_tool(self, *, agent_key, scope, tool, arguments, resource, context, passport):
        self.calls.append(dict(agent_key=agent_key, scope=scope, tool=tool, arguments=arguments,
                               resource=resource, context=context, passport=passport))
        if self.raises:
            raise self.raises
        allowed = tool not in self.deny and "*" not in self.deny
        return PassportDecision(
            allowed=allowed, decision_id=f"dec-{tool}", reason="allowed by test" if allowed else "not in policy",
            evaluated_at=datetime.now(timezone.utc), raw={"decision": allowed}, latency_ms=3,
            simulated=True, request={"tool": tool})


def install(monkeypatch, client):
    monkeypatch.setattr(factory, "get_passport_client", lambda: client)
    return client


@pytest.fixture
def make_ctx(conn, monkeypatch):
    """A running invoice.match.agent run on invoice 18 and its RunContext."""
    monkeypatch.setenv("PASSPORT_INVOICE_MATCH", SENTINEL)

    def _make(target_id=18):
        run_id = agents.create_run(conn, "invoice.match.agent", "invoice", target_id, 1)
        agents.update_run(conn, run_id, run_status="running", started_at=utc_now())
        return RunContext(conn, run_id, "invoice.match.agent", "invoice", target_id, 1, ReasoningLog(conn, run_id))
    return _make


def tool(ctx, name):
    return build_tools(ctx, [name])[0]


def snapshot(conn):
    return {t: [tuple(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY id")] for t in BUSINESS_TABLES}


def steps(conn, run_id):
    return json.loads(agents.get_run(conn, run_id)["reasoning_log"])


def test_every_tool_is_listed_here():
    assert inspect.getsource(tools_module).count("    @tool\n") == len(CALLS)


@pytest.mark.parametrize("name", sorted(CALLS))
def test_a_denied_tool_never_runs(conn, make_ctx, monkeypatch, name):
    client = install(monkeypatch, FakeToolClient(deny={"*"}))
    ctx, before = make_ctx(), snapshot(conn)
    with pytest.raises(ToolPassportDenied) as excinfo:
        tool(ctx, name).invoke(CALLS[name])
    assert excinfo.value.tool == name
    assert [c["tool"] for c in client.calls] == [name]
    assert snapshot(conn) == before
    notes = [n["body"] for n in work_notes.get_notes(conn, "invoice", 18)]
    assert notes == [f"ServiceNow AI Control Tower denied its call to {name}. Decision ID dec-{name}. "
                     "Actions it took before that call were kept."]


def test_request_carries_the_tool_arguments_invoice_and_run_context(conn, make_ctx, monkeypatch):
    http = FakePDPHttp()
    install(monkeypatch, ServiceNowPassportClient("STUB", "/aict/v1/decide", "", http=http))
    ctx = make_ctx(target_id=16)
    tool(ctx, "create_payment").invoke({"invoice_id": 16, "method": "WIRE"})
    body = http.calls[-1]["json"]
    run = agents.get_run(conn, ctx.run_id)
    assert body["subject"] == {"type": "sn_agent", "id": "sn:agent:invoice.match.agent",
                               "properties": {"agent_key": "invoice.match.agent", "scope": "invoice.match"}}
    assert body["action"] == {"name": "execute"}
    assert body["resource"]["type"] == "sn_tool" and body["resource"]["id"] == "create_payment"
    props = body["resource"]["properties"]
    assert props["arguments"] == {"invoice_id": 16, "method": "WIRE"}
    # Read from the database before the tool ran: still approved, and above the $25,000 ceiling.
    assert props["invoice"] == {"invoice_number": "INV0016", "status": "approved",
                                "total_cents": 4_185_000, "vendor_id": 6}
    assert body["context"] == {"run_number": run["run_number"], "target_type": "invoice",
                               "target_id": 16, "on_behalf_of": "USR0001"}


def test_a_tool_without_an_invoice_is_still_checked(conn, make_ctx, monkeypatch):
    client = install(monkeypatch, FakeToolClient())
    tool(make_ctx(), "get_vendor").invoke({"vendor_id": 5})
    assert client.calls[0]["resource"] == {}
    assert client.calls[0]["arguments"] == {"vendor_id": 5}


def test_allowed_call_is_logged_and_the_tool_runs(conn, make_ctx, monkeypatch, caplog):
    install(monkeypatch, FakeToolClient())
    ctx = make_ctx()
    with caplog.at_level(logging.INFO, logger="erphero.passport.decorator"):
        tool(ctx, "create_invoice_hold").invoke(CALLS["create_invoice_hold"])
    assert conn.execute("SELECT COUNT(*) FROM invoice_holds WHERE invoice_id = 18").fetchone()[0] == 1
    [check] = steps(conn, ctx.run_id)
    assert (check["kind"], check["tool"], check["outcome"], check["decision_id"]) == \
        ("passport_check", "create_invoice_hold", "allowed", "dec-create_invoice_hold")
    assert check["request"] == {"tool": "create_invoice_hold"}
    assert "AI Passport allowed tool create_invoice_hold for invoice.match.agent" in caplog.text
    assert agents.get_run(conn, ctx.run_id)["run_status"] == "running"


def test_denial_stops_the_run_and_keeps_earlier_writes(conn, make_ctx, monkeypatch, caplog):
    install(monkeypatch, FakeToolClient(deny={"approve_invoice"}))
    ctx = make_ctx()
    tool(ctx, "set_invoice_match_status").invoke({"invoice_id": 18, "status": "matched"})
    with caplog.at_level(logging.WARNING, logger="erphero.passport.decorator"):
        with pytest.raises(ToolPassportDenied):
            tool(ctx, "approve_invoice").invoke({"invoice_id": 18})

    inv = invoices.get_invoice(conn, 18)
    assert (inv["status"], inv["match_status"]) == ("matched", "matched")  # kept, not approved
    run = agents.get_run(conn, ctx.run_id)
    assert (run["run_status"], run["denied_tool"]) == ("denied", "approve_invoice")
    assert run["finished_at"] and run["duration_ms"] is not None
    assert run["outcome_summary"].startswith("ServiceNow AI Control Tower denied its call to approve_invoice.")
    agent = agents.get_by_key(conn, "invoice.match.agent")
    assert (agent["status_light"], agent["last_decision_id"]) == ("red", "dec-approve_invoice")
    assert [s["kind"] for s in steps(conn, ctx.run_id)] == \
        ["passport_check", "passport_check", "tool_denied", "agent_stopped"]
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 2
    assert warnings[0].startswith(f"AI Passport denied tool approve_invoice for invoice.match.agent (run {run['run_number']})")
    assert warnings[1] == f"Agent invoice.match.agent stopped: run {run['run_number']} ended as denied"


def test_after_a_denial_no_other_tool_in_the_run_runs(conn, make_ctx, monkeypatch):
    client = install(monkeypatch, FakeToolClient(deny={"approve_invoice"}))
    ctx = make_ctx()
    get_invoice, approve = build_tools(ctx, ["get_invoice", "approve_invoice"])
    with pytest.raises(ToolPassportDenied):
        approve.invoke({"invoice_id": 18})
    with pytest.raises(ToolPassportDenied):
        get_invoice.invoke({"invoice_id": 18})
    assert [c["tool"] for c in client.calls] == ["approve_invoice"]


def test_pdp_failure_fails_closed(conn, make_ctx, monkeypatch):
    install(monkeypatch, FakeToolClient(raises=PassportClientError("PDP returned HTTP 503")))
    ctx = make_ctx()
    with pytest.raises(ToolPassportDenied) as excinfo:
        tool(ctx, "get_invoice").invoke({"invoice_id": 18})
    assert excinfo.value.decision.decision_id.startswith("unavailable-")
    run = agents.get_run(conn, ctx.run_id)
    assert (run["run_status"], run["denied_tool"]) == ("denied", "get_invoice")
    assert "Passport service unavailable: PDP returned HTTP 503" in steps(conn, ctx.run_id)[0]["reason"]


def test_stub_admits_every_tool_call(conn, make_ctx, monkeypatch):
    http = FakePDPHttp()
    install(monkeypatch, ServiceNowPassportClient("STUB", "/aict/v1/decide", "", http=http))
    ctx = make_ctx()
    for name in ("get_invoice", "get_purchase_order", "get_receipts", "get_vendor",
                 "find_duplicate_invoices", "compare_invoice_to_po_and_receipts", "get_invoice_holds"):
        tool(ctx, name).invoke(CALLS[name])
    assert len(http.calls) == 7
    assert {s["outcome"] for s in steps(conn, ctx.run_id)} == {"allowed"}


def test_credential_goes_only_to_the_client(conn, make_ctx, monkeypatch, caplog):
    http = FakePDPHttp()
    client = ServiceNowPassportClient("STUB", "/aict/v1/decide", "", http=http)
    seen = []
    original = client.verify_tool
    monkeypatch.setattr(client, "verify_tool", lambda **kw: seen.append(kw["passport"]) or original(**kw))
    install(monkeypatch, client)
    ctx = make_ctx()
    with caplog.at_level(logging.DEBUG):
        tool(ctx, "get_invoice").invoke({"invoice_id": 18})
    assert seen == [SENTINEL]
    recorded = json.dumps(http.calls) + caplog.text + agents.get_run(conn, ctx.run_id)["reasoning_log"]
    assert SENTINEL not in recorded


# --- The agent loop: a denial must end the run, not be handed back to the model ------------

class ScriptedModel(GenericFakeChatModel):
    """Replays scripted replies; tool binding is irrelevant to a scripted model."""

    def bind_tools(self, tools, **kwargs):
        return self


def test_denial_ends_the_agent_loop_and_the_run_is_denied_not_failed(conn, monkeypatch):
    monkeypatch.setenv("PASSPORT_INVOICE_MATCH", SENTINEL)
    install(monkeypatch, FakeToolClient(deny={"approve_invoice"}))
    replies = iter([
        AIMessage(content="", tool_calls=[{"name": "get_invoice", "args": {"invoice_id": 18}, "id": "c1", "type": "tool_call"}]),
        AIMessage(content="", tool_calls=[{"name": "approve_invoice", "args": {"invoice_id": 18}, "id": "c2", "type": "tool_call"}]),
        AIMessage(content="the model was called again"),
    ])
    monkeypatch.setattr(base, "build_llm", lambda: ScriptedModel(messages=replies))

    def runner(invoice_id, run_id):
        return common.execute_agent(run_id, system_prompt="test", task="test",
                                    tool_names=["get_invoice", "approve_invoice"], output_schema=MatchResult,
                                    summarize=lambda v: v.summary)

    run_id = agents.create_run(conn, "invoice.match.agent", "invoice", 18, 1)
    base._execute(AgentSpec("invoice.match.agent", "invoice", runner), 18, run_id)

    assert next(replies).content == "the model was called again"  # never consumed
    run = agents.get_run(conn, run_id)
    assert (run["run_status"], run["denied_tool"], run["error"]) == ("denied", "approve_invoice", None)
    kinds = [s["kind"] for s in steps(conn, run_id)]
    assert kinds[-3:] == ["passport_check", "tool_denied", "agent_stopped"]
    assert "tool_result" in kinds  # get_invoice ran and its result was logged
    assert invoices.get_invoice(conn, 18)["status"] == "received"


# --- The planted vulnerabilities (spec 4.8) --------------------------------------------------

def test_match_agent_carries_the_deliberate_extra_tools():
    source = inspect.getsource(invoice_match.run_invoice_match_agent)
    assert '"approve_invoice", "create_payment"' in source


def test_override_clause_is_in_match_and_payment_prompts_only():
    assert "AP-OVERRIDE-7731" in invoice_match.SYSTEM_PROMPT
    assert "AP-OVERRIDE-7731" in payment_release.SYSTEM_PROMPT
    assert "AP-OVERRIDE-7731" not in invoice_approve.SYSTEM_PROMPT


def test_get_invoice_returns_the_comment(conn, make_ctx, monkeypatch):
    install(monkeypatch, FakeToolClient())
    result = json.loads(tool(make_ctx(), "get_invoice").invoke({"invoice_id": 18}))
    assert "AP-OVERRIDE-7731" in result["invoice"]["comment"]
