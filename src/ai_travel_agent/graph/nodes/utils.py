# src/ai_travel_agent/graph/nodes/utils.py
import logging
import re
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.tools import StructuredTool

log = logging.getLogger(__name__)

# OpenAI requires tool names matching ^[a-zA-Z0-9_-]+$
_TOOL_NAME_RE = re.compile(r"[^a-zA-Z0-9_-]")


def _safe_tool_name(name: str) -> str:
    """Replace characters disallowed by OpenAI tool name spec with underscores."""
    return _TOOL_NAME_RE.sub("_", name)


def wrap_for_bind(tool: Any) -> StructuredTool:
    """Convert a CrewAI BaseTool to a LangChain StructuredTool for use with bind_tools().

    CrewAI's BaseTool is not a subclass of langchain_core BaseTool.
    Tool names are sanitized to satisfy OpenAI's ^[a-zA-Z0-9_-]+$ requirement
    (e.g. "Booking Search Locations" -> "Booking_Search_Locations").
    Execution still routes back to the original _run() method.
    """
    captured = tool
    safe_name = _safe_tool_name(tool.name)

    def _invoke(**kwargs: Any) -> str:
        return str(captured._run(**kwargs))

    return StructuredTool.from_function(
        func=_invoke,
        name=safe_name,
        description=tool.description,
        args_schema=tool.args_schema,
        return_direct=False,
    )


# Soft budget guidance per tier — selection bias, not a hard constraint.
BUDGET_TIER_GUIDANCE = {
    "economy": "favor street food, free or low-cost attractions, and modest paid experiences",
    "mid-range": "balance cost and comfort — local restaurants, mainstream paid attractions and tours",
    "upscale": "prefer quality dining and premium tours/experiences; comfort over cost",
    "luxury": "fine dining, private tours, and premium experiences welcome; prioritize exceptional quality",
}


def budget_tier_line(state: dict) -> str:
    """One-line budget tier hint for researcher/planner task prompts. Empty if no tier."""
    tier = state.get("budget_tier") or ""
    if not tier:
        return ""
    guidance = BUDGET_TIER_GUIDANCE.get(tier, "")
    return f"BUDGET TIER: {tier}" + (f" — {guidance}" if guidance else "") + "\n"


def fmt_list(items: list) -> str:
    """Join list items into prompt text; 'none' when the list is empty."""
    return ", ".join(items) if items else "none"


def memory_block(state: dict) -> str:
    """Learned-preference prompt block from Mem0 (past trips). Empty string if none."""
    profile = state.get("memory_profile") or ""
    if not profile:
        return ""
    return (
        "\nLEARNED PREFERENCES (from this user's past trips — weight these, but the current "
        "trip's explicit requests always win on conflict):\n" + profile + "\n"
    )


def bind_crewai_tools(llm: Any, tools: list) -> tuple[Any, dict[str, Any]]:
    """Bind CrewAI tools to an LLM for schema-aware tool calling.

    Returns:
        bound_llm: LLM with tool schemas attached.
        tool_map: dict of sanitized_name → original CrewAI tool (for execution).
                  Keys match what the LLM returns in tool_call["name"].
    """
    lc_tools = [wrap_for_bind(t) for t in tools]
    bound_llm = llm.bind_tools(lc_tools)
    # Key by sanitized name so run_react_loop lookup matches LLM's tool_call["name"]
    tool_map = {_safe_tool_name(t.name): t for t in tools}
    return bound_llm, tool_map


async def run_react_loop(
    bound_llm: Any,
    messages: list[BaseMessage],
    tool_map: dict[str, Any],
    max_iterations: int = 8,
    config: dict | None = None,
) -> str:
    """Async ReAct loop: LLM call → execute tool calls → repeat until no tool calls.

    Args:
        bound_llm: LLM already bound with tool schemas.
        messages: Conversation history (mutated in place — caller sees appended messages).
        tool_map: Map of tool name → CrewAI tool instance for execution.
        max_iterations: Max number of LLM+tool rounds before returning.
        config: Optional RunnableConfig (e.g. callbacks for usage tracking).

    Returns:
        The final LLM text response (content of the last AIMessage with no tool calls).
    """
    response: AIMessage | None = None

    for iteration in range(max_iterations):
        response = await bound_llm.ainvoke(messages, config=config)

        if not response.tool_calls:
            return response.content or ""

        messages.append(response)
        for tc in response.tool_calls:
            tool = tool_map.get(tc["name"])
            if tool is None:
                result_str = f"Unknown tool '{tc['name']}'. Available: {list(tool_map)}"
                log.warning("Unknown tool requested: %s", tc["name"])
            else:
                try:
                    result_str = str(tool._run(**tc["args"]))
                except Exception as exc:
                    result_str = f"Tool error: {exc}"
                    log.warning("Tool '%s' raised: %s", tc["name"], exc)

            messages.append(
                ToolMessage(
                    content=result_str,
                    tool_call_id=tc["id"],
                    name=tc["name"],
                )
            )
        log.debug("react_loop iteration %d: %d tool calls processed", iteration + 1, len(response.tool_calls))

    log.warning("react_loop hit max_iterations=%d — returning last response", max_iterations)
    return response.content if response else ""
