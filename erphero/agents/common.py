"""Shared plumbing for the three MVP agents: open the run context, bind tools, run the chain."""
from typing import Callable

from pydantic import BaseModel

from erphero.agents.base import AgentResult, run_chain, run_context
from erphero.agents.tools import build_tools


# Appended to every agent's instructions. Models otherwise fire all reads at once with
# placeholder ids (get_purchase_order(0)), which shows up as errors in the reasoning log.
LOOKUP_DISCIPLINE = """

Work in order. Call get_invoice first. Take the purchase_order_id and vendor_id from its result \
and use exactly those ids in later calls. Never guess or use placeholder ids such as 0, and do not \
make a call whose arguments depend on a result you have not yet seen."""


def execute_agent(run_id: int, *, system_prompt: str, task: str, tool_names: list[str],
                  output_schema: type[BaseModel],
                  summarize: Callable[[BaseModel], str]) -> AgentResult:
    """Run one agent to a verdict. The model decides; this only wires and records."""
    with run_context(run_id) as ctx:
        verdict = run_chain(ctx, system_prompt=system_prompt + LOOKUP_DISCIPLINE, task=task,
                            tools=build_tools(ctx, tool_names), output_schema=output_schema)
    return AgentResult(summary=summarize(verdict), raw=verdict.model_dump())
