"""Semantic retrieval seam and adapters.

Defines a small `SemanticRetriever` protocol with two concrete adapters:
1. `FastEmbedRetriever`: local ONNX dense embeddings (`BAAI/bge-small-en-v1.5`)
   using BGE's asymmetric passage/query embedding methods, offloaded off the
   asyncio event loop via `asyncio.to_thread`.
2. `DictSemanticRetriever`: deterministic in-memory adapter for offline tests.
"""

from __future__ import annotations

import asyncio
import math
from typing import Any, Protocol

from src.services.catalog_gateway import dedupe_description, normalize_text


class SemanticRetriever(Protocol):
    """Port for scoring catalog products semantically against a query."""

    async def score_async(self, query: str) -> dict[str, float]:
        """Return a mapping of `product_id -> cosine similarity` clamped to [0.0, 1.0]."""
        ...


def build_product_document(product: dict[str, Any]) -> str:
    """Assemble clean searchable text for embedding a single catalog product."""
    name = str(product.get("name", "")).strip()
    code = str(product.get("code", "")).strip()
    category = str(product.get("category", "")).strip()
    desc = dedupe_description(str(product.get("description", "")))
    return f"{name}. Code: {code}. Category: {category}. {desc}"


def _cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    sim = dot / (norm_a * norm_b)
    return max(0.0, min(1.0, float(sim)))


class FastEmbedRetriever:
    """Local ONNX semantic retriever powered by fastembed (zero API key needed)."""

    def __init__(
        self,
        products: list[dict[str, Any]],
        model_name: str = "BAAI/bge-small-en-v1.5",
    ) -> None:
        self._products = [dict(p) for p in products]
        self._model_name = model_name
        self._model: Any = None
        self._doc_vectors: list[tuple[str, list[float]]] | None = None

    def _ensure_index_loaded(self) -> None:
        if self._doc_vectors is not None:
            return
        from fastembed import TextEmbedding

        self._model = TextEmbedding(model_name=self._model_name)
        docs = [build_product_document(p) for p in self._products]
        raw_vectors = list(self._model.passage_embed(docs))
        self._doc_vectors = [
            (str(product["id"]), [float(x) for x in vec])
            for product, vec in zip(self._products, raw_vectors)
        ]

    def _score_sync(self, query: str) -> dict[str, float]:
        cleaned = query.strip()
        if not cleaned:
            return {}
        self._ensure_index_loaded()
        assert self._model is not None and self._doc_vectors is not None
        query_vec = [float(x) for x in next(iter(self._model.query_embed([cleaned])))]
        return {
            product_id: _cosine_similarity(query_vec, doc_vec)
            for product_id, doc_vec in self._doc_vectors
        }

    async def score_async(self, query: str) -> dict[str, float]:
        return await asyncio.to_thread(self._score_sync, query)


class DictSemanticRetriever:
    """Deterministic test adapter returning pre-configured semantic similarities."""

    def __init__(self, scores_by_query: dict[str, dict[str, float]]) -> None:
        self._scores = {
            normalize_text(q): {
                pid: max(0.0, min(1.0, float(s))) for pid, s in mapping.items()
            }
            for q, mapping in scores_by_query.items()
        }

    async def score_async(self, query: str) -> dict[str, float]:
        await asyncio.sleep(0)
        return dict(self._scores.get(normalize_text(query), {}))
