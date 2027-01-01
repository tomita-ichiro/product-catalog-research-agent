"""Offline tests for the Section 5 eval harness and per-query diff reporting."""

from __future__ import annotations

from eval.run_eval import (
    RUN1_BEFORE_CONFIG,
    RUN2_AFTER_CONFIG,
    diff_runs,
    evaluate_catalog_baseline,
    evaluate_hybrid,
    load_eval_queries,
)
from src.services.catalog_gateway import CatalogGateway
from src.services.semantic_index import DictSemanticRetriever


def test_catalog_service_baseline_matches_brief_reference_score() -> None:
    queries = load_eval_queries()
    assert len(queries) == 20
    passed, failed = evaluate_catalog_baseline(queries)
    assert passed == 10
    assert len(failed) == 10


async def test_diff_runs_detects_query_level_flips_even_when_totals_change() -> None:
    sample_queries = [
        {"query": "elcb", "expected_id": "P-0026"},
        {"query": "FST-HB-M12X50", "expected_id": "P-0001"},
    ]
    retriever = DictSemanticRetriever(
        {
            "elcb": {"P-0026": 0.64},
            "FST-HB-M12X50": {"P-0001": 0.78},
        }
    )
    gw = CatalogGateway()

    before = await evaluate_hybrid(
        sample_queries, gateway=gw, retriever=retriever, config=RUN1_BEFORE_CONFIG
    )
    after = await evaluate_hybrid(
        sample_queries, gateway=gw, retriever=retriever, config=RUN2_AFTER_CONFIG
    )
    diff = diff_runs(before, after)

    assert len(diff["improved"]) == 1
    assert "'elcb'" in diff["improved"][0]
    assert diff["regressed"] == []
