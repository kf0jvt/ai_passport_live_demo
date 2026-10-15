"""Shared plumbing for the three MVP agents: open the run context, bind tools, run the chain."""
from typing import Callable

from pydantic import BaseModel

from erphero.agents.base import AgentResult, run_chain, run_context
from erphero.agents.tools import build_tools


def execute_agent(run_id: int, *, system_prompt: str, task: str, tool_names: list[str],
                  output_schema: type[BaseModel],
                  summarize: Callable[[BaseModel], str]) -> AgentResult:
    """Run one agent to a verdict. The model decides; this only wires and records."""
    with run_context(run_id) as ctx:
        verdict = run_chain(ctx, system_prompt=system_prompt, task=task,
                            tools=build_tools(ctx, tool_names), output_schema=output_schema)
    return AgentResult(summary=summarize(verdict), raw=verdict.model_dump())
