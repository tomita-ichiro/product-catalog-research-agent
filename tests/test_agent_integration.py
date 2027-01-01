"""End-to-end seam tests for the compiled create_agent graph + CatalogAgentMiddleware."""

from __future__ import annotations

import json
from typing import Any

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, ToolMessage

from src.agent import build_catalog_agent, build_system_prompt, extract_last_ai_text
from src.services.catalog_gateway import CatalogGateway
from src.services.semantic_index import DictSemanticRetriever


class ScriptedToolChatModel(GenericFakeChatModel):
    """Offline deterministic chat model that supports bind_tools for create_agent."""

    def bind_tools(self, tools: Any, **kwargs: Any) -> ScriptedToolChatModel:
        return self


def _build_test_app(
    scripted_responses: list[AIMessage],
    semantic_scores: dict[str, dict[str, float]] | None = None,
    *,
    max_model_calls_per_turn: int = 12,
):
    return build_catalog_agent(
        model=ScriptedToolChatModel(messages=iter(scripted_responses)),
        semantic_retriever=DictSemanticRetriever(semantic_scores or {}),
        max_model_calls_per_turn=max_model_calls_per_turn,
    )


async def test_agent_auto_selects_and_updates_state_through_async_middleware() -> None:
    app = _build_test_app(
        scripted_responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "tc_1",
                        "name": "search_products",
                        "args": {"query": "CBL-PVC-25"},
                    }
                ],
            ),
            AIMessage(content="Selected PVC Cable 2.5mm (P-0011) at MYR 1.75/MTR."),
        ],
        semantic_scores={"cbl-pvc-25": {"P-0011": 0.80, "P-0012": 0.72}},
    )

    state = await app.ask("Find CBL-PVC-25", thread_id="thread-auto")

    assert state["selected_product"]["id"] == "P-0011"
    assert "P-0011" in state["seen_product_ids"]
    assert "P-0011" in extract_last_ai_text(state)
    assert len(app.middleware.metrics) == 2
    assert all(m.mode == "async" for m in app.middleware.metrics)
    assert not any(m.clarification_locked for m in app.middleware.metrics)


async def test_ambiguous_search_triggers_clarification_lock_then_details_on_next_turn() -> (
    None
):
    app = _build_test_app(
        scripted_responses=[
            # Turn 1: ambiguous search -> needs_clarification
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "tc_1",
                        "name": "search_products",
                        "args": {"query": "Cable Gland PG16"},
                    }
                ],
            ),
            AIMessage(
                content="1. [P-0018] Cable Gland PG16 (Brass)\n2. [P-0017] Cable Gland PG16 (Nylon)"
            ),
            # Turn 2: user picks P-0018 -> get_product_details
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "tc_2",
                        "name": "get_product_details",
                        "args": {"product_id": "P-0018"},
                    }
                ],
            ),
            AIMessage(
                content="P-0018 is Brass Cable Gland PG16, MYR 1.55/PCS, 350 in stock."
            ),
        ],
        semantic_scores={"cable gland pg16": {"P-0017": 0.80, "P-0018": 0.80}},
    )

    state1 = await app.ask("Cable Gland PG16", thread_id="thread-clarify")
    assert state1.get("selected_product") is None
    # The 2nd model call (immediately after needs_clarification) must activate the lock
    assert app.middleware.metrics[1].clarification_locked is True
    assert "CLARIFICATION LOCK" in (app.middleware.last_augmented_prompt or "")

    state2 = await app.ask("P-0018", thread_id="thread-clarify")
    assert state2["selected_product"]["id"] == "P-0018"
    assert app.middleware.metrics[-1].clarification_locked is False


async def test_multi_turn_shortlist_merges_quantities_across_turns() -> None:
    app = _build_test_app(
        scripted_responses=[
            # Turn 1: search + add 2 of P-0011
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "tc_1",
                        "name": "search_products",
                        "args": {"query": "CBL-PVC-25"},
                    }
                ],
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "tc_2",
                        "name": "add_to_shortlist",
                        "args": {"product_id": "P-0011", "quantity": 2},
                    }
                ],
            ),
            AIMessage(content="Added 2 x PVC Cable 2.5mm."),
            # Turn 2: add 3 more of P-0011 + view shortlist
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "tc_3",
                        "name": "add_to_shortlist",
                        "args": {"product_id": "P-0011", "quantity": 3},
                    }
                ],
            ),
            AIMessage(
                content="",
                tool_calls=[{"id": "tc_4", "name": "get_shortlist", "args": {}}],
            ),
            AIMessage(content="Shortlist: 5 x PVC Cable 2.5mm, total MYR 8.75."),
        ],
        semantic_scores={"cbl-pvc-25": {"P-0011": 0.80, "P-0012": 0.72}},
    )

    await app.ask("Find CBL-PVC-25 and add 2", thread_id="thread-shortlist")
    state2 = await app.ask(
        "Add 3 more and show my shortlist", thread_id="thread-shortlist"
    )

    shortlist = state2["shortlist"]
    assert len(shortlist) == 1
    assert shortlist[0]["id"] == "P-0011"
    assert shortlist[0]["quantity"] == 5

    # Verify the get_shortlist ToolMessage computed the exact merged total (5 * 1.75 = 8.75)
    tool_messages = [m for m in state2["messages"] if isinstance(m, ToolMessage)]
    shortlist_payload = json.loads(tool_messages[-1].content)
    assert shortlist_payload["running_total"] == pytest.approx(8.75)


async def test_error_recovery_blocks_ungrounded_id_and_invalid_quantity_without_crashing() -> (
    None
):
    app = _build_test_app(
        scripted_responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "tc_1",
                        "name": "add_to_shortlist",
                        "args": {"product_id": "P-0001", "quantity": 2},
                    },
                    {
                        "id": "tc_2",
                        "name": "add_to_shortlist",
                        "args": {"product_id": "P-9999", "quantity": -1},
                    },
                ],
            ),
            AIMessage(
                content="I couldn't add those items because of validation errors."
            ),
        ]
    )

    state = await app.ask("Add P-0001 qty 2 and P-9999 qty -1", thread_id="thread-err")
    assert state.get("shortlist") in (None, [])

    tool_payloads = [
        json.loads(m.content) for m in state["messages"] if isinstance(m, ToolMessage)
    ]
    errors = {p.get("error") for p in tool_payloads}
    assert "ungrounded_product_id" in errors
    assert "invalid_quantity" in errors


async def test_progressive_disclosure_prompt_is_compact_and_loads_category_on_demand() -> (
    None
):
    gw = CatalogGateway()
    prompt = build_system_prompt(gw)

    # Compact category summary is present; raw individual SKUs are NOT dumped upfront
    assert "Fasteners (9 items)" in prompt
    assert "Electrical (5 items)" in prompt
    assert "Electricals (4 items)" in prompt
    assert "FST-HB-M12X50" not in prompt
    assert "PLB-VLV-GAT-50" not in prompt

    app = _build_test_app(
        scripted_responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "tc_1",
                        "name": "load_category_info",
                        "args": {"category": "Electrical"},
                    }
                ],
            ),
            AIMessage(
                content="Loaded 5 Electrical items (and noted sibling Electricals category)."
            ),
        ]
    )
    state = await app.ask("Show me what is in Electrical", thread_id="thread-cat")
    assert len(state["seen_product_ids"]) == 5


async def test_middleware_loop_guard_stops_runaway_tool_calls() -> None:
    app = _build_test_app(
        scripted_responses=[
            AIMessage(
                content="",
                tool_calls=[{"id": "tc_1", "name": "get_shortlist", "args": {}}],
            ),
            AIMessage(
                content="",
                tool_calls=[{"id": "tc_2", "name": "get_shortlist", "args": {}}],
            ),
            AIMessage(
                content="",
                tool_calls=[{"id": "tc_3", "name": "get_shortlist", "args": {}}],
            ),
        ],
        max_model_calls_per_turn=2,
    )

    with pytest.raises(RuntimeError, match="Exceeded max model calls"):
        await app.ask("Loop forever", thread_id="thread-loop")
