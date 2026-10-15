"""Agent framework: LLM construction, run lifecycle, background execution, reasoning log.

Authorization is NOT handled here. Each agent's runner function carries @requires_passport
(spec 5.1); this module only starts it on a thread and records how it ended. Nothing in this
module ever sees the passport credential (spec 5.2).

Tracing: each agent's runner is decorated, innermost, as
    @requires_passport("invoice.match")
    @traceable(name="invoice.match.agent", run_type="chain")
    def run_invoice_match_agent(invoice_id, run_id): ...
so a denied run (the wrapped function never called) produces no trace, the runner's arguments
are only ids, and the LLM and tool calls inside nest under it automatically. LangSmith itself
is switched on by the LANGSMITH_* variables in .env.
"""
import json
import logging
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Callable

from erphero.config import settings
from erphero.db import connect, utc_now
from erphero.passport.client import PassportDenied
from erphero.repositories import agents, work_notes

log = logging.getLogger(__name__)

# Tool results can be large (a PO with receipts); keep the stored log readable.
_MAX_LOGGED_CHARS = 4000


@dataclass(frozen=True)
class AgentResult:
    """What a runner returns: a one-line conclusion and the structured LLM output."""
    summary: str
    raw: dict = field(default_factory=dict)


@dataclass(frozen=True)
class AgentSpec:
    agent_key: str
    target_type: str
    # (target_id, run_id) -> AgentResult. Must be wrapped in @requires_passport.
    runner: Callable[[int, int], AgentResult]


_REGISTRY: dict[str, AgentSpec] = {}


def register(agent_key: str, target_type: str, runner: Callable[[int, int], AgentResult]) -> None:
    _REGISTRY[agent_key] = AgentSpec(agent_key, target_type, runner)


def get_spec(agent_key: str) -> AgentSpec | None:
    return _REGISTRY.get(agent_key)


class ReasoningLog:
    """Append-only step records, persisted after every step so the browser can poll progress.

    Step kinds: `info`, `narration`, `tool_call`, `tool_result`, `verdict`.
    """

    def __init__(self, conn, run_id: int):
        self._conn, self._run_id, self._steps = conn, run_id, []

    def add(self, kind: str, **fields) -> None:
        self._steps.append({"at": utc_now(), "kind": kind, **fields})
        agents.update_run(self._conn, self._run_id, reasoning_log=json.dumps(self._steps, default=str))


@dataclass
class RunContext:
    """Everything an agent's tools and chain need for one run. Never holds the passport."""
    conn: object
    run_id: int
    agent_key: str
    target_type: str
    target_id: int
    user_id: int
    log: ReasoningLog

    @property
    def actor(self) -> str:
        return f"agent:{self.agent_key}"


@contextmanager
def run_context(run_id: int):
    """Open a thread-local connection and build the RunContext for an existing run row."""
    conn = connect(shared_across_threads=True)
    try:
        run = agents.get_run(conn, run_id)
        yield RunContext(conn, run_id, run["agent_key"], run["target_type"], run["target_id"],
                         run["triggered_by_user_id"], ReasoningLog(conn, run_id))
    finally:
        conn.close()


def build_llm():
    """ChatOpenAI pointed at OpenRouter. Swapping models is an .env change (spec 9.1)."""
    from langchain_openai import ChatOpenAI

    if not settings.openrouter_api_key:
        raise RuntimeError("OPENROUTER_API_KEY is not set; add it to .env to run agents.")
    return ChatOpenAI(model=settings.openrouter_model, api_key=settings.openrouter_api_key,
                      base_url=settings.openrouter_base_url, temperature=0)


def run_chain(ctx: RunContext, *, system_prompt: str, task: str, tools: list, output_schema):
    """Run a LangChain tool-calling agent, streaming each step into the reasoning log.

    Returns the validated `output_schema` instance. The model decides which tools to call and
    what the verdict is; this function only observes and records.
    """
    from langchain.agents import create_agent

    agent = create_agent(build_llm(), tools=tools, system_prompt=system_prompt,
                         response_format=output_schema)
    ctx.log.add("info", text="Run started. The agent is reading the record and deciding what to check.")
    seen, final_state = 0, {}
    for state in agent.stream({"messages": [("user", task)]}, stream_mode="values"):
        final_state = state
        messages = state["messages"]
        for message in messages[seen:]:
            _log_message(ctx.log, message)
        seen = len(messages)
    verdict = final_state.get("structured_response")
    if verdict is None:
        raise RuntimeError("The model finished without returning the required structured verdict.")
    ctx.log.add("verdict", output=verdict.model_dump())
    return verdict


def _log_message(rlog: ReasoningLog, message) -> None:
    kind = getattr(message, "type", "")
    if kind == "ai":
        text = message.content if isinstance(message.content, str) else json.dumps(message.content)
        if text.strip():
            rlog.add("narration", text=text.strip())
        for call in message.tool_calls or []:
            rlog.add("tool_call", tool=call["name"], arguments=call["args"])
    elif kind == "tool":
        text = message.content if isinstance(message.content, str) else json.dumps(message.content)
        rlog.add("tool_result", tool=message.name, result=text[:_MAX_LOGGED_CHARS],
                 truncated=len(text) > _MAX_LOGGED_CHARS)


# --- Run lifecycle ---

class RunRefused(Exception):
    """A run could not be started (unknown agent, wrong target, or one already in flight)."""


def start_run(agent_key: str, target_id: int, user_id: int) -> int:
    """Create the pending run row and execute it on a background thread (spec 4.7)."""
    spec = get_spec(agent_key)
    if spec is None:
        raise RunRefused(f"Agent {agent_key} is not available in this build.")
    conn = connect()
    try:
        if agents.has_active_run(conn, spec.target_type, target_id):
            raise RunRefused("An agent run is already in progress for this record.")
        run_id = agents.create_run(conn, agent_key, spec.target_type, target_id, user_id)
    finally:
        conn.close()
    threading.Thread(target=_execute, args=(spec, target_id, run_id), daemon=True,
                     name=f"agent-run-{run_id}").start()
    return run_id


def _execute(spec: AgentSpec, target_id: int, run_id: int) -> None:
    """Thread body. Always leaves the run in a terminal state."""
    conn = connect()
    started = time.monotonic()
    try:
        agents.update_run(conn, run_id, run_status="running", started_at=utc_now(),
                          model=settings.openrouter_model)
        try:
            result = spec.runner(target_id, run_id)
        except PassportDenied:
            return  # The decorator already recorded the denial, the note and the red light.
        agents.update_run(
            conn, run_id, run_status="succeeded", finished_at=utc_now(),
            duration_ms=int((time.monotonic() - started) * 1000),
            outcome_summary=result.summary, raw_response=json.dumps(result.raw, default=str))
    except Exception as exc:  # noqa: BLE001 - a run must never die silently
        log.exception("agent run %s failed", run_id)
        run = agents.get_run(conn, run_id)
        agents.update_run(
            conn, run_id, run_status="failed", finished_at=utc_now(),
            duration_ms=int((time.monotonic() - started) * 1000), error=str(exc),
            outcome_summary=f"Run failed: {exc}")
        work_notes.add_note(
            conn, run["target_type"], run["target_id"], f"agent:{spec.agent_key}",
            f"Run {run['run_number']} failed before completing: {exc}",
            on_behalf_of_user_id=run["triggered_by_user_id"], agent_run_id=run_id)
    finally:
        conn.close()
