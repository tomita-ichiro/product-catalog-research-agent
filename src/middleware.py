"""Model-wrapping AgentMiddleware for state grounding, clarification lock, and telemetry.

Implements both `wrap_model_call` and `awrap_model_call` so the agent works
identically under sync `.invoke()` and async `.ainvoke()` (required for async tools).
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage

logger = logging.getLogger(__name__)

CLARIFICATION_LOCK_DIRECTIVE = (
    "\n\n[CLARIFICATION LOCK]\n"
    "The previous search_products call returned status='needs_clarification'. "
    "Present the choices from the tool's clarification_prompt clearly to the user "
    "(including distinguishing descriptions where names match, e.g., Nylon vs Brass) "
    "and stop. Do NOT invent additional follow-up questions beyond what the tool asked, "
    "and do NOT call another tool until the user chooses."
)


@dataclass(frozen=True)
class ModelCallMetric:
    step: int
    mode: str
    latency_ms: float
    message_count: int
    clarification_locked: bool


def _ai_calls_since_last_human(messages: list[BaseMessage]) -> int:
    count = 0
    for msg in reversed(messages):
        if isinstance(msg, HumanMessage):
            break
        if isinstance(msg, AIMessage):
            count += 1
    return count


def _is_clarification_pending(messages: list[BaseMessage]) -> bool:
    if not messages:
        return False
    last_msg = messages[-1]
    if not isinstance(last_msg, ToolMessage):
        return False
    raw_content = last_msg.content
    if not isinstance(raw_content, str):
        return False
    try:
        parsed = json.loads(raw_content)
    except (ValueError, TypeError):
        return False
    return isinstance(parsed, dict) and parsed.get("status") == "needs_clarification"


def _format_runtime_state_context(state: Any) -> str:
    if not isinstance(state, dict):
        return ""
    lines: list[str] = []
    selected = state.get("selected_product")
    if isinstance(selected, dict) and selected.get("id"):
        lines.append(
            f"- Selected product: [{selected['id']}] {selected.get('name', '')} "
            f"(SKU: {selected.get('code', '')})"
        )
    shortlist = state.get("shortlist") or []
    if shortlist:
        total_units = sum(int(item.get("quantity", 0)) for item in shortlist)
        lines.append(
            f"- Active shortlist: {len(shortlist)} distinct item(s), {total_units} total unit(s)."
        )
    if not lines:
        return ""
    return "\n\n[RUNTIME STATE]\n" + "\n".join(lines)


class CatalogAgentMiddleware(AgentMiddleware):
    """Wraps every LLM call with state context, clarification lock, telemetry, and loop cap."""

    def __init__(self, *, max_model_calls_per_turn: int = 12) -> None:
        super().__init__()
        self._max_model_calls_per_turn = max_model_calls_per_turn
        self.metrics: list[ModelCallMetric] = []
        self.last_augmented_prompt: str | None = None

    def _prepare_request(self, request: ModelRequest) -> tuple[ModelRequest, bool]:
        messages = list(request.messages or [])
        prior_ai_calls = _ai_calls_since_last_human(messages)
        if prior_ai_calls >= self._max_model_calls_per_turn:
            raise RuntimeError(
                f"Exceeded max model calls per turn ({self._max_model_calls_per_turn}). "
                "Stopping to prevent an infinite tool-calling loop."
            )

        clarification_locked = _is_clarification_pending(messages)
        base_prompt = request.system_prompt or ""
        augmented = base_prompt + _format_runtime_state_context(request.state)
        if clarification_locked:
            augmented += CLARIFICATION_LOCK_DIRECTIVE

        self.last_augmented_prompt = augmented
        return request.override(system_prompt=augmented), clarification_locked

    def _record_metric(
        self,
        *,
        mode: str,
        start_time: float,
        message_count: int,
        clarification_locked: bool,
    ) -> None:
        latency_ms = round((time.perf_counter() - start_time) * 1000.0, 2)
        metric = ModelCallMetric(
            step=len(self.metrics) + 1,
            mode=mode,
            latency_ms=latency_ms,
            message_count=message_count,
            clarification_locked=clarification_locked,
        )
        self.metrics.append(metric)
        logger.info(
            "model_call step=%d mode=%s latency_ms=%.2f messages=%d clarification_locked=%s",
            metric.step,
            metric.mode,
            metric.latency_ms,
            metric.message_count,
            metric.clarification_locked,
        )

    def wrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], ModelResponse],
    ) -> ModelResponse:
        updated_request, clarification_locked = self._prepare_request(request)
        start = time.perf_counter()
        response = handler(updated_request)
        self._record_metric(
            mode="sync",
            start_time=start,
            message_count=len(updated_request.messages),
            clarification_locked=clarification_locked,
        )
        return response

    async def awrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], Awaitable[ModelResponse]],
    ) -> ModelResponse:
        updated_request, clarification_locked = self._prepare_request(request)
        start = time.perf_counter()
        response = await handler(updated_request)
        self._record_metric(
            mode="async",
            start_time=start,
            message_count=len(updated_request.messages),
            clarification_locked=clarification_locked,
        )
        return response
