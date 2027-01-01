"""Seam tests for HybridSearchEngine using a deterministic DictSemanticRetriever."""

from __future__ import annotations

import pytest

from src.config import ScoringConfig
from src.services.catalog_gateway import CatalogGateway
from src.services.hybrid_search import HybridSearchEngine
from src.services.semantic_index import DictSemanticRetriever


def _make_engine(
    semantic_scores: dict[str, dict[str, float]] | None = None,
    config: ScoringConfig | None = None,
) -> HybridSearchEngine:
    return HybridSearchEngine(
        gateway=CatalogGateway(),
        semantic_retriever=DictSemanticRetriever(semantic_scores or {}),
        config=config or ScoringConfig(),
    )


async def test_exact_sku_with_trailing_space_auto_selects() -> None:
    """P-0011 has trailing space in code ('CBL-PVC-25 '); normalization fixes exact match."""
    engine = _make_engine({"cbl-pvc-25": {"P-0011": 0.75, "P-0012": 0.72}})
    decision = await engine.search("CBL-PVC-25")

    assert decision.status == "auto_selected"
    assert decision.selected is not None
    assert decision.selected.product["id"] == "P-0011"
    assert decision.selected.exact_bonus == pytest.approx(0.25)
    assert decision.selected.dual_hit_bonus == pytest.approx(0.10)


async def test_duplicate_case_sku_requires_clarification_instead_of_guessing() -> None:
    """P-0030 ('SW-2G-13A') vs P-0031 ('sw-2g-13a'): margin gate catches the collision."""
    engine = _make_engine({"sw-2g-13a": {"P-0030": 0.78, "P-0031": 0.76}})
    decision = await engine.search("SW-2G-13A")

    assert decision.status == "needs_clarification"
    assert decision.selected is None
    top_ids = [hit.product["id"] for hit in decision.candidates]
    assert "P-0030" in top_ids[:2]
    assert "P-0031" in top_ids[:2]


async def test_unicode_endash_sku_collision_triggers_clarification() -> None:
    """P-0023 ('MCB-63A-C') vs P-0024 ('MCB–63A–C'): dash normalization exposes ambiguity."""
    engine = _make_engine({"mcb-63a-c": {"P-0023": 0.75, "P-0024": 0.74}})
    decision = await engine.search("MCB-63A-C")

    assert decision.status == "needs_clarification"
    top_ids = [hit.product["id"] for hit in decision.candidates]
    assert "P-0023" in top_ids[:2]
    assert "P-0024" in top_ids[:2]


async def test_exact_sku_code_beats_legacy_brand_stub_for_torqmax() -> None:
    """Exact code bonus (0.25) beats exact name bonus (0.15) on P-0043 vs stub P-0042."""
    engine = _make_engine({"torqmax": {"P-0042": 0.75, "P-0043": 0.75}})
    decision = await engine.search("TORQMAX")

    assert decision.candidates[0].product["id"] == "P-0043"
    assert decision.candidates[0].exact_bonus == pytest.approx(0.25)
    assert decision.candidates[1].product["id"] == "P-0042"
    assert decision.candidates[1].exact_bonus == pytest.approx(0.15)
    assert decision.status == "auto_selected"


async def test_compact_normalization_matches_wd40_and_6mm_decimal() -> None:
    engine = _make_engine({})

    wd_decision = await engine.search("wd40")
    assert wd_decision.candidates[0].product["id"] == "P-0055"
    assert wd_decision.candidates[0].keyword_score > 0.8

    cable_decision = await engine.search("armoured cable 6mm")
    assert cable_decision.candidates[0].product["id"] == "P-0022"


async def test_field_weighting_ranks_mcb_above_distribution_board_cross_mention() -> (
    None
):
    """P-0028 mentions 'MCB 63A Curve C' in description, but P-0024 owns it in name/code."""
    engine = _make_engine({})
    decision = await engine.search("mcb 63 amp c curve")

    ids = [hit.product["id"] for hit in decision.candidates]
    assert ids[0] == "P-0024"
    if "P-0028" in ids:
        assert ids.index("P-0024") < ids.index("P-0028")


async def test_pure_semantic_hit_finds_zero_overlap_product_with_clarification() -> (
    None
):
    """Zero keyword overlap + strong semantic score surfaces the right product safely."""
    engine = _make_engine(
        {"disposable hand protection": {"P-0050": 0.78, "P-0048": 0.40}}
    )
    decision = await engine.search("disposable hand protection")

    assert decision.status == "needs_clarification"
    assert decision.candidates[0].product["id"] == "P-0050"
    assert decision.candidates[0].keyword_score == pytest.approx(0.0)
    assert decision.candidates[0].dual_hit_bonus == pytest.approx(0.0)
    assert decision.candidates[0].score == pytest.approx(0.60 * 0.78, abs=1e-4)


async def test_clarification_returns_at_most_five_candidates() -> None:
    engine = _make_engine({})
    decision = await engine.search("cable")

    assert decision.status == "needs_clarification"
    assert len(decision.candidates) == 5


async def test_no_results_returns_friendly_message_with_categories() -> None:
    engine = _make_engine({})
    decision = await engine.search("quantum teleportation toaster")

    assert decision.status == "no_results"
    assert decision.selected is None
    assert decision.candidates == []
    assert "no matching products" in decision.message.lower()
    assert "Fasteners" in decision.message


async def test_empty_query_and_regex_metacharacters_are_handled_safely() -> None:
    engine = _make_engine({})

    empty_decision = await engine.search("   ")
    assert empty_decision.status == "no_results"

    # Hostile regex characters must never crash or cause backtracking
    hostile_decision = await engine.search("bolt (m12)+ [test]*?^$")
    assert hostile_decision.status in {
        "auto_selected",
        "needs_clarification",
        "no_results",
    }
