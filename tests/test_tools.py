"""Seam tests for all 4 required tools + Bonus A (load_category_info)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from langgraph.types import Command

from src.config import ScoringConfig
from src.services.catalog_gateway import CatalogGateway
from src.services.hybrid_search import HybridSearchEngine
from src.services.semantic_index import DictSemanticRetriever
from src.state import add_shortlist_items
from src.tools import build_tools


def _tool_map(
    semantic_scores: dict[str, dict[str, float]] | None = None,
) -> dict[str, Any]:
    gw = CatalogGateway()
    engine = HybridSearchEngine(
        gateway=gw,
        semantic_retriever=DictSemanticRetriever(semantic_scores or {}),
        config=ScoringConfig(),
    )
    return {t.name: t for t in build_tools(gw, engine)}


def test_injected_params_are_hidden_from_llm_schemas() -> None:
    tools = _tool_map()
    assert set(tools.keys()) == {
        "search_products",
        "get_product_details",
        "add_to_shortlist",
        "get_shortlist",
        "load_category_info",
    }
    for name, tool_obj in tools.items():
        props = tool_obj.tool_call_schema.model_json_schema().get("properties", {})
        assert "state" not in props, f"{name} leaked 'state' to LLM schema"
        assert "tool_call_id" not in props, (
            f"{name} leaked 'tool_call_id' to LLM schema"
        )


async def test_search_products_auto_select_updates_state_and_fits_budget() -> None:
    tools = _tool_map({"cbl-pvc-25": {"P-0011": 0.80, "P-0012": 0.72}})
    res = await tools["search_products"].coroutine(
        query="CBL-PVC-25", tool_call_id="tc_1"
    )

    assert isinstance(res, Command)
    assert res.update["selected_product"]["id"] == "P-0011"
    assert "P-0011" in res.update["seen_product_ids"]

    content = res.update["messages"][0].content
    assert len(content) <= 2000
    payload = json.loads(content)
    assert payload["status"] == "auto_selected"
    assert payload["product"]["code"] == "CBL-PVC-25"


async def test_search_products_ambiguous_returns_clarification_prompt_under_2000_chars() -> (
    None
):
    tools = _tool_map({"cable gland pg16": {"P-0017": 0.80, "P-0018": 0.80}})
    res = await tools["search_products"].coroutine(
        query="Cable Gland PG16", tool_call_id="tc_2"
    )

    assert isinstance(res, Command)
    assert res.update["selected_product"] is None
    assert {"P-0017", "P-0018"}.issubset(set(res.update["seen_product_ids"]))

    content = res.update["messages"][0].content
    assert len(content) <= 2000
    payload = json.loads(content)
    assert payload["status"] == "needs_clarification"
    assert len(payload["candidates"]) <= 5
    assert "clarification_prompt" in payload
    # Both Nylon and Brass distinctions must remain visible for disambiguation
    combined_descs = " ".join(c["description"].lower() for c in payload["candidates"])
    assert "nylon" in combined_descs and "brass" in combined_descs


async def test_search_products_no_results_returns_friendly_dict() -> None:
    tools = _tool_map({})
    res = await tools["search_products"].coroutine(
        query="quantum teleportation toaster", tool_call_id="tc_3"
    )

    assert isinstance(res, dict)
    assert res["status"] == "no_results"
    assert "available_categories" in res
    assert len(json.dumps(res, ensure_ascii=False)) <= 2000


def test_get_product_details_truncates_p0061_under_2000_chars_preserving_key_fields() -> (
    None
):
    tools = _tool_map()
    res = tools["get_product_details"].func(product_id="P-0061", tool_call_id="tc_4")

    assert isinstance(res, Command)
    assert res.update["selected_product"]["id"] == "P-0061"
    assert res.update["seen_product_ids"] == ["P-0061"]

    content = res.update["messages"][0].content
    assert len(content) <= 2000
    payload = json.loads(content)
    assert payload["status"] == "ok"
    assert payload["product"]["code"] == "PLB-VLV-GAT-50"
    assert payload["product"]["price"] == 88.0
    assert payload["product"]["stock"] == 95


def test_get_product_details_not_found_returns_graceful_error() -> None:
    tools = _tool_map()
    res = tools["get_product_details"].func(product_id="P-9999", tool_call_id="tc_5")

    assert isinstance(res, dict)
    assert res["status"] == "error"
    assert res["error"] == "product_not_found"


def test_add_to_shortlist_valid_grounded_product_emits_reducer_command() -> None:
    tools = _tool_map()
    state = {"messages": [], "seen_product_ids": ["P-0001"], "shortlist": []}

    res1 = tools["add_to_shortlist"].func(
        product_id="P-0001", quantity=2, state=state, tool_call_id="tc_6"
    )
    assert isinstance(res1, Command)
    assert len(res1.update["messages"][0].content) <= 2000

    # Apply through the real custom reducer twice and verify quantity merge
    shortlist = add_shortlist_items([], res1.update["shortlist"])
    res2 = tools["add_to_shortlist"].func(
        product_id="P-0001",
        quantity=3,
        state={**state, "shortlist": shortlist},
        tool_call_id="tc_7",
    )
    shortlist = add_shortlist_items(shortlist, res2.update["shortlist"])
    assert len(shortlist) == 1
    assert shortlist[0]["quantity"] == 5

    # Verify replace=True exercises the custom reducer's replace signal
    res3 = tools["add_to_shortlist"].func(
        product_id="P-0001",
        quantity=1,
        replace=True,
        state={**state, "shortlist": shortlist},
        tool_call_id="tc_8",
    )
    shortlist = add_shortlist_items(shortlist, res3.update["shortlist"])
    assert len(shortlist) == 1
    assert shortlist[0]["quantity"] == 1


def test_add_to_shortlist_rejects_ungrounded_invented_catalog_id() -> None:
    """Section 6.d guardrail: real catalog ID P-0001 is blocked if never seen in this session."""
    tools = _tool_map()
    empty_state = {
        "messages": [],
        "seen_product_ids": [],
        "selected_product": None,
        "shortlist": [],
    }

    res = tools["add_to_shortlist"].func(
        product_id="P-0001", quantity=2, state=empty_state, tool_call_id="tc_9"
    )
    assert isinstance(res, dict)
    assert res["status"] == "error"
    assert res["error"] == "ungrounded_product_id"


@pytest.mark.parametrize("bad_qty", [0, -2, True, False, 100_001])
def test_add_to_shortlist_rejects_invalid_quantities(bad_qty: Any) -> None:
    tools = _tool_map()
    state = {"messages": [], "seen_product_ids": ["P-0001"]}
    res = tools["add_to_shortlist"].func(
        product_id="P-0001", quantity=bad_qty, state=state, tool_call_id="tc_10"
    )
    assert isinstance(res, dict)
    assert res["status"] == "error"
    assert res["error"] == "invalid_quantity"


def test_add_to_shortlist_rejects_nonexistent_product_and_flags_dirty_warnings() -> (
    None
):
    tools = _tool_map()
    state = {"messages": [], "seen_product_ids": ["P-0053", "P-0028", "P-9999"]}

    missing = tools["add_to_shortlist"].func(
        product_id="P-9999", quantity=1, state=state, tool_call_id="tc_11"
    )
    assert missing["status"] == "error"
    assert missing["error"] == "product_not_found"

    unpriced = tools["add_to_shortlist"].func(
        product_id="P-0053", quantity=2, state=state, tool_call_id="tc_12"
    )
    assert isinstance(unpriced, Command)
    unpriced_payload = json.loads(unpriced.update["messages"][0].content)
    assert any("price" in w.lower() for w in unpriced_payload["warnings"])

    oos = tools["add_to_shortlist"].func(
        product_id="P-0028", quantity=1, state=state, tool_call_id="tc_13"
    )
    assert isinstance(oos, Command)
    oos_payload = json.loads(oos.update["messages"][0].content)
    assert any("out of stock" in w.lower() for w in oos_payload["warnings"])


def test_get_shortlist_reads_state_only_without_calling_catalog_and_handles_null_price() -> (
    None
):
    class _ForbiddenGateway:
        def __getattr__(self, name: str) -> Any:
            raise AssertionError(f"get_shortlist must NOT call CatalogGateway.{name}")

    engine = HybridSearchEngine(
        gateway=CatalogGateway(),
        semantic_retriever=DictSemanticRetriever({}),
    )
    tools = {t.name: t for t in build_tools(_ForbiddenGateway(), engine)}  # type: ignore[arg-type]

    state = {
        "messages": [],
        "shortlist": [
            {
                "id": "P-0001",
                "code": "FST-HB-M12X50",
                "name": "Hex Bolt M12 x 50mm",
                "price": 1.85,
                "currency": "MYR",
                "uom": "PCS",
                "quantity": 2,
            },
            {
                "id": "P-0053",
                "code": "SFT-BOT-S7",
                "name": "Safety Boots Size 7",
                "price": None,
                "currency": "MYR",
                "uom": "PRS",
                "quantity": 1,
            },
        ],
    }

    res = tools["get_shortlist"].func(state=state)
    assert res["status"] == "ok"
    assert res["item_count"] == 2
    assert res["total_units"] == 3
    assert res["running_total"] == pytest.approx(3.70)
    assert res["unpriced_item_count"] == 1
    assert "total_note" in res
    assert len(json.dumps(res, ensure_ascii=False)) <= 2000


def test_load_category_info_filters_accurately_flags_electrical_drift_and_fits_budget() -> (
    None
):
    tools = _tool_map()

    # Exact Electrical category (5 items) + flags sibling 'Electricals' drift
    elec = tools["load_category_info"].func(category="Electrical", tool_call_id="tc_14")
    assert isinstance(elec, Command)
    elec_content = elec.update["messages"][0].content
    assert len(elec_content) <= 2000
    elec_payload = json.loads(elec_content)
    assert elec_payload["status"] == "ok"
    assert elec_payload["count"] == 5
    assert "Electricals" in elec_payload.get("related_categories", [])
    assert len(elec.update["seen_product_ids"]) == 5

    # Largest category (13 items) must still fit <= 2,000 chars
    cables = tools["load_category_info"].func(
        category="Cables & Wiring", tool_call_id="tc_15"
    )
    assert isinstance(cables, Command)
    assert len(cables.update["messages"][0].content) <= 2000
    cables_payload = json.loads(cables.update["messages"][0].content)
    assert cables_payload["count"] == 13

    # Unknown category fails gracefully with valid list
    bad = tools["load_category_info"].func(category="Spaceships", tool_call_id="tc_16")
    assert isinstance(bad, dict)
    assert bad["status"] == "error"
    assert bad["error"] == "category_not_found"
    assert "Fasteners" in bad["available_categories"]
