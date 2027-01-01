"""Reproducible Section 5 evaluation harness for eval/queries.json.

Compares:
1. Untouched CatalogService keyword baseline (10/20 reference).
2. HybridSearchEngine Run 1 (before: keyword-leaning 0.35 semantic / 0.65 keyword).
3. HybridSearchEngine Run 2 (after ONE tuning change: 0.60 semantic / 0.40 keyword).
4. Per-query diff showing exact failing query names and flips between runs.
5. Four diagnostic edge-case probes (duplicate SKUs, identical name, junk query).
"""

from __future__ import annotations

import asyncio
import json
import sys
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from catalog import CatalogService
from src.config import ScoringConfig
from src.services.catalog_gateway import CatalogGateway
from src.services.hybrid_search import HybridSearchEngine
from src.services.semantic_index import FastEmbedRetriever, SemanticRetriever

QUERIES_PATH = REPO_ROOT / "eval" / "queries.json"

# Single-parameter tuning experiment: only semantic_weight / keyword_weight changes.
RUN1_BEFORE_CONFIG = ScoringConfig(semantic_weight=0.35, keyword_weight=0.65)
RUN2_AFTER_CONFIG = ScoringConfig(semantic_weight=0.60, keyword_weight=0.40)


@dataclass(frozen=True)
class QueryEvalRow:
    query: str
    expected_id: str
    top1_id: str | None
    passed: bool
    status: str
    top_score: float
    margin: float
    s_sem: float
    s_kw: float
    exact_bonus: float
    dual_bonus: float
    runner_up_id: str | None


def load_eval_queries(path: Path = QUERIES_PATH) -> list[dict[str, str]]:
    return json.loads(path.read_text(encoding="utf-8"))


def evaluate_catalog_baseline(queries: list[dict[str, str]]) -> tuple[int, list[str]]:
    """Run the untouched starter kit CatalogService.search() across all queries."""
    svc = CatalogService(page_mode="strict")
    passed = 0
    failed_queries: list[str] = []
    for item in queries:
        hits = svc.search(item["query"], limit=5)
        top1_id = hits[0]["id"] if hits else None
        if top1_id == item["expected_id"]:
            passed += 1
        else:
            failed_queries.append(
                f"{item['query']!r} (expected {item['expected_id']}, got {top1_id})"
            )
    return passed, failed_queries


async def evaluate_hybrid(
    queries: list[dict[str, str]],
    *,
    gateway: CatalogGateway,
    retriever: SemanticRetriever,
    config: ScoringConfig,
) -> list[QueryEvalRow]:
    """Run HybridSearchEngine across all eval queries and capture full diagnostics."""
    engine = HybridSearchEngine(
        gateway=gateway, semantic_retriever=retriever, config=config
    )
    rows: list[QueryEvalRow] = []
    for item in queries:
        decision = await engine.search(item["query"], limit=5)
        top1 = decision.candidates[0] if decision.candidates else None
        top2 = decision.candidates[1] if len(decision.candidates) > 1 else None
        top1_id = str(top1.product["id"]) if top1 else None
        rows.append(
            QueryEvalRow(
                query=item["query"],
                expected_id=item["expected_id"],
                top1_id=top1_id,
                passed=(top1_id == item["expected_id"]),
                status=decision.status,
                top_score=decision.top_score,
                margin=decision.margin,
                s_sem=top1.semantic_score if top1 else 0.0,
                s_kw=top1.keyword_score if top1 else 0.0,
                exact_bonus=top1.exact_bonus if top1 else 0.0,
                dual_bonus=top1.dual_hit_bonus if top1 else 0.0,
                runner_up_id=str(top2.product["id"]) if top2 else None,
            )
        )
    return rows


def diff_runs(
    before: list[QueryEvalRow],
    after: list[QueryEvalRow],
) -> dict[str, list[str]]:
    """Compute exact per-query outcome transitions between Run 1 and Run 2."""
    improved: list[str] = []
    regressed: list[str] = []
    still_failing: list[str] = []
    for b, a in zip(before, after):
        if not b.passed and a.passed:
            improved.append(f"{a.query!r} ({b.top1_id} -> {a.top1_id})")
        elif b.passed and not a.passed:
            regressed.append(f"{a.query!r} ({b.top1_id} -> {a.top1_id})")
        elif not b.passed and not a.passed:
            still_failing.append(
                f"{a.query!r} (expected {a.expected_id}, got {b.top1_id} -> {a.top1_id})"
            )
    return {
        "improved": improved,
        "regressed": regressed,
        "still_failing": still_failing,
    }


def print_hybrid_report(
    title: str, config: ScoringConfig, rows: list[QueryEvalRow]
) -> None:
    passed = sum(1 for r in rows if r.passed)
    auto_rows = [r for r in rows if r.status == "auto_selected"]
    auto_correct = sum(1 for r in auto_rows if r.passed)

    print(f"\n=== {title} ===")
    print(
        f"Weights: sem={config.semantic_weight:.2f}, kw={config.keyword_weight:.2f} | "
        f"min_score={config.min_result_score:.2f} | auto_thresh={config.auto_select_threshold:.2f} | "
        f"margin={config.min_confidence_margin:.2f}"
    )
    print(
        f"Top-1 Accuracy: {passed}/{len(rows)} ({passed / len(rows) * 100:.1f}%) | "
        f"Auto-selected: {len(auto_rows)}/{len(rows)} (precision: {auto_correct}/{len(auto_rows) or 1})"
    )
    print(
        f"{'OK':<4} {'Query':<35} {'Exp':<8} {'Top1':<8} {'Status':<20} "
        f"{'Score':>6} {'Marg':>6} {'Sem':>5} {'Kw':>5} {'Ex':>4} {'Du':>4}"
    )
    print("-" * 116)
    for r in rows:
        mark = "PASS" if r.passed else "FAIL"
        print(
            f"{mark:<4} {r.query:<35} {r.expected_id:<8} {r.top1_id!s:<8} {r.status:<20} "
            f"{r.top_score:>6.3f} {r.margin:>6.3f} {r.s_sem:>5.2f} {r.s_kw:>5.2f} "
            f"{r.exact_bonus:>4.2f} {r.dual_bonus:>4.2f}"
        )

    failures = [r for r in rows if not r.passed]
    print(f"\nFailing queries ({len(failures)}):")
    for r in failures:
        print(
            f"  - {r.query!r}: expected {r.expected_id}, got {r.top1_id} "
            f"(status={r.status}, score={r.top_score:.3f}, sem={r.s_sem:.2f}, kw={r.s_kw:.2f})"
        )


async def run_edge_probes(
    gateway: CatalogGateway,
    retriever: SemanticRetriever,
    config: ScoringConfig,
) -> None:
    engine = HybridSearchEngine(
        gateway=gateway, semantic_retriever=retriever, config=config
    )
    probes = [
        "SW-2G-13A",
        "MCB-63A-C",
        "Cable Gland PG16",
        "quantum teleportation toaster",
    ]
    print("\n=== Diagnostic Edge-Case Probes (Run 2 Config) ===")
    for q in probes:
        d = await engine.search(q, limit=5)
        top_ids = [(c.product["id"], c.score) for c in d.candidates[:3]]
        print(
            f"  {q!r:<32} -> {d.status:<20} top={d.top_score:.3f} margin={d.margin:.3f} hits={top_ids}"
        )


async def main() -> None:
    queries = load_eval_queries()
    base_passed, base_failed = evaluate_catalog_baseline(queries)
    print("=== Baseline: Untouched CatalogService.search() ===")
    print(f"Top-1 Accuracy: {base_passed}/{len(queries)}")
    print("Failing queries:")
    for f in base_failed:
        print(f"  - {f}")

    gateway = CatalogGateway()
    retriever = FastEmbedRetriever(gateway.all_products())

    run1_rows = await evaluate_hybrid(
        queries, gateway=gateway, retriever=retriever, config=RUN1_BEFORE_CONFIG
    )
    run2_rows = await evaluate_hybrid(
        queries, gateway=gateway, retriever=retriever, config=RUN2_AFTER_CONFIG
    )

    print_hybrid_report(
        "Run 1 (Before Tuning: 0.35 sem / 0.65 kw)", RUN1_BEFORE_CONFIG, run1_rows
    )
    print_hybrid_report(
        "Run 2 (After Tuning: 0.60 sem / 0.40 kw)", RUN2_AFTER_CONFIG, run2_rows
    )

    diff = diff_runs(run1_rows, run2_rows)
    print("\n=== Per-Query Diff (Run 1 -> Run 2) ===")
    print(f"Improved (FAIL -> PASS) ({len(diff['improved'])}):")
    for item in diff["improved"]:
        print(f"  + {item}")
    print(f"Regressed (PASS -> FAIL) ({len(diff['regressed'])}):")
    for item in diff["regressed"]:
        print(f"  - {item}")
    print(f"Still Failing ({len(diff['still_failing'])}):")
    for item in diff["still_failing"]:
        print(f"  ! {item}")

    await run_edge_probes(gateway, retriever, RUN2_AFTER_CONFIG)


if __name__ == "__main__":
    asyncio.run(main())
