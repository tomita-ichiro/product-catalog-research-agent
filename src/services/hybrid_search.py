"""Deep module for hybrid product search (semantic + normalized keyword fusion).

Combines:
1. Semantic similarity from an injected `SemanticRetriever` (async).
2. Field-weighted, normalized keyword/code matching (handles trailing spaces,
   Unicode en-dashes, `.0` unit suffixes like 6.0mm vs 6mm, and compact SKU
   forms like WD-40 vs wd40), offloaded via `asyncio.to_thread`.

Scoring formula:
    score = w_sem * s_sem + w_kw * s_kw + b_exact + b_both

Auto-select decision (two-gate rule):
    Auto-select only when top1.score >= auto_select_threshold AND
    (only 1 hit OR (top1.score - top2.score) >= min_confidence_margin).
    Otherwise return top 5 candidates with status="needs_clarification".
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import Any, Literal

from src.config import ScoringConfig
from src.services.catalog_gateway import (
    CatalogGateway,
    compact_alnum,
    dedupe_description,
    normalize_text,
)
from src.services.semantic_index import SemanticRetriever

_DECIMAL_ZERO_UNIT = re.compile(r"(\d+)\.0+(?=[a-zA-Z]|\b)")
_TOKEN_RE = re.compile(r"[a-z0-9]+")
_UNIT_SUFFIXES = r"(?:mm|cm|m|w|watt|watts|a|amp|amps|v|volt|volts|ka|ma|ml|in|inch|nm)"


def _tokenize_normalized(text: str) -> list[str]:
    norm = normalize_text(text)
    norm = _DECIMAL_ZERO_UNIT.sub(r"\1", norm)
    return _TOKEN_RE.findall(norm)


def _token_match_weight(
    token: str,
    field_tokens: set[str],
    field_text: str,
    field_compact: str,
) -> float:
    if token in field_tokens:
        return 1.0
    escaped = re.escape(token)
    if token.isdigit() and re.search(rf"\b{escaped}{_UNIT_SUFFIXES}\b", field_text):
        return 0.85
    if len(token) >= 3 and token in field_compact:
        return 0.85
    return 0.0


@dataclass(frozen=True)
class SearchHit:
    product: dict[str, Any]
    score: float
    semantic_score: float
    keyword_score: float
    exact_bonus: float
    dual_hit_bonus: float


@dataclass(frozen=True)
class SearchDecision:
    status: Literal["auto_selected", "needs_clarification", "no_results"]
    query: str
    selected: SearchHit | None
    candidates: list[SearchHit]
    top_score: float
    margin: float
    message: str


class HybridSearchEngine:
    """Combines semantic and normalized keyword ranking behind one async seam."""

    def __init__(
        self,
        gateway: CatalogGateway,
        semantic_retriever: SemanticRetriever,
        config: ScoringConfig | None = None,
    ) -> None:
        self._gateway = gateway
        self._semantic = semantic_retriever
        self._config = config or ScoringConfig()

    @property
    def config(self) -> ScoringConfig:
        return self._config

    def _score_keyword_single(
        self,
        q_norm: str,
        q_compact: str,
        q_tokens: list[str],
        product: dict[str, Any],
    ) -> tuple[float, float]:
        """Return (keyword_score in [0, 1], exact_match_bonus)."""
        code_norm = normalize_text(str(product.get("code", "")))
        name_norm = normalize_text(str(product.get("name", "")))
        desc_norm = normalize_text(
            dedupe_description(str(product.get("description", "")))
        )

        code_compact = compact_alnum(code_norm)
        name_compact = compact_alnum(name_norm)

        # Exact-match bonus: exact SKU code weighted above exact display name
        # so genuine SKU codes beat legacy brand-name stub rows (e.g., TORQMAX).
        exact_bonus = 0.0
        if q_norm == code_norm or (len(q_compact) >= 3 and q_compact == code_compact):
            exact_bonus = self._config.exact_code_bonus
        elif q_norm == name_norm or (len(q_compact) >= 3 and q_compact == name_compact):
            exact_bonus = self._config.exact_name_bonus

        if not q_tokens:
            return 0.0, exact_bonus

        primary_text = _DECIMAL_ZERO_UNIT.sub(r"\1", f"{code_norm} {name_norm}")
        full_text = _DECIMAL_ZERO_UNIT.sub(r"\1", f"{primary_text} {desc_norm}")
        primary_tokens = set(_TOKEN_RE.findall(primary_text))
        full_tokens = set(_TOKEN_RE.findall(full_text))
        primary_compact = f"{code_compact}{name_compact}"
        full_compact = compact_alnum(full_text)

        primary_hits = sum(
            _token_match_weight(tok, primary_tokens, primary_text, primary_compact)
            for tok in q_tokens
        )
        full_hits = sum(
            _token_match_weight(tok, full_tokens, full_text, full_compact)
            for tok in q_tokens
        )

        primary_cov = primary_hits / len(q_tokens)
        full_cov = full_hits / len(q_tokens)

        substring_boost = 0.0
        if len(q_norm) >= 3 and (
            q_norm in primary_text
            or (len(q_compact) >= 3 and q_compact in primary_compact)
        ):
            substring_boost = 0.15

        keyword_score = min(1.0, 0.65 * primary_cov + 0.35 * full_cov + substring_boost)
        return round(keyword_score, 4), exact_bonus

    def _score_all_keywords_sync(
        self,
        query: str,
        products: list[dict[str, Any]],
    ) -> dict[str, tuple[float, float]]:
        q_norm = normalize_text(query)
        q_compact = compact_alnum(query)
        q_tokens = _tokenize_normalized(query)
        return {
            str(product["id"]): self._score_keyword_single(
                q_norm, q_compact, q_tokens, product
            )
            for product in products
        }

    async def search(self, query: str, *, limit: int = 5) -> SearchDecision:
        """Run semantic and keyword scoring concurrently and return a SearchDecision."""
        cleaned_query = (query or "").strip()
        categories_str = ", ".join(self._gateway.list_categories())
        if not cleaned_query:
            return SearchDecision(
                status="no_results",
                query=cleaned_query,
                selected=None,
                candidates=[],
                top_score=0.0,
                margin=0.0,
                message=(
                    "Please enter a product name, SKU code, or description. "
                    f"Available categories: {categories_str}."
                ),
            )

        products = self._gateway.all_products()

        # Run semantic retrieval and normalized keyword scoring concurrently off the event loop.
        semantic_scores, keyword_scores = await asyncio.gather(
            self._semantic.score_async(cleaned_query),
            asyncio.to_thread(self._score_all_keywords_sync, cleaned_query, products),
        )

        hits: list[SearchHit] = []
        cfg = self._config
        for product in products:
            pid = str(product["id"])
            s_sem = max(0.0, min(1.0, float(semantic_scores.get(pid, 0.0))))
            s_kw, exact_bonus = keyword_scores.get(pid, (0.0, 0.0))

            dual_bonus = (
                cfg.dual_hit_bonus
                if (s_sem >= cfg.semantic_hit_floor and s_kw >= cfg.keyword_hit_floor)
                else 0.0
            )
            combined = round(
                cfg.semantic_weight * s_sem
                + cfg.keyword_weight * s_kw
                + exact_bonus
                + dual_bonus,
                4,
            )

            if combined >= cfg.min_result_score or s_kw >= cfg.keyword_hit_floor:
                hits.append(
                    SearchHit(
                        product=product,
                        score=combined,
                        semantic_score=round(s_sem, 4),
                        keyword_score=round(s_kw, 4),
                        exact_bonus=exact_bonus,
                        dual_hit_bonus=dual_bonus,
                    )
                )

        # Deterministic tie-break by product id
        hits.sort(key=lambda h: (-h.score, str(h.product["id"])))

        if not hits:
            return SearchDecision(
                status="no_results",
                query=cleaned_query,
                selected=None,
                candidates=[],
                top_score=0.0,
                margin=0.0,
                message=(
                    f"No matching products found for '{cleaned_query}'. "
                    f"Try searching by SKU code or browsing categories: {categories_str}."
                ),
            )

        top_hits = hits[: max(1, limit)]
        top1 = top_hits[0]
        margin = (
            round(top1.score - top_hits[1].score, 4)
            if len(top_hits) > 1
            else top1.score
        )

        is_confident = top1.score >= cfg.auto_select_threshold
        is_unambiguous = len(top_hits) == 1 or margin >= cfg.min_confidence_margin

        if is_confident and is_unambiguous:
            return SearchDecision(
                status="auto_selected",
                query=cleaned_query,
                selected=top1,
                candidates=top_hits,
                top_score=top1.score,
                margin=margin,
                message=f"Auto-selected {top1.product['name']} ({top1.product['id']}).",
            )

        return SearchDecision(
            status="needs_clarification",
            query=cleaned_query,
            selected=None,
            candidates=top_hits,
            top_score=top1.score,
            margin=margin,
            message=(
                f"I found {len(top_hits)} possible matches for '{cleaned_query}'. "
                "Please reply with the product ID or number you would like me to inspect."
            ),
        )
