"""Deep adapter around the read-only third-party CatalogService.

Centralizes workarounds for all verified CatalogService and ERP data quirks:
- Always returns defensive dict copies (never leaks internal mutable rows).
- Filters categories directly (CatalogService.search ignores `category`).
- Offloads catalog keyword lookup via asyncio.to_thread for true async safety.
- Normalizes messy SKU text (trailing spaces, Unicode en-dashes, 6.0mm vs 6mm).
- Deduplicates repeated description prose (e.g., P-0061) and enforces the
  2,000-character tool output budget while preserving key decision fields.
"""

from __future__ import annotations

import asyncio
import copy
import json
import re
from typing import Any

from catalog import CatalogService, ProductNotFound

_UNICODE_DASHES = re.compile(r"[\u2010\u2011\u2012\u2013\u2014\u2015\u2212]")
_WHITESPACE = re.compile(r"\s+")
_DECIMAL_ZERO_UNIT = re.compile(r"(\d+)\.0+(?=[a-zA-Z]|\b)")
_NON_ALNUM = re.compile(r"[^a-z0-9]+")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")

TRUNCATION_SUFFIX = "... [truncated]"


def normalize_text(text: str) -> str:
    """Lowercase, normalize Unicode dashes to ASCII '-', and collapse whitespace."""
    cleaned = _UNICODE_DASHES.sub("-", text or "")
    cleaned = _WHITESPACE.sub(" ", cleaned).strip().lower()
    return cleaned


def compact_alnum(text: str) -> str:
    """Compact alphanumeric form bridging punctuation and `.0` unit formatting.

    Examples:
        "WD-40/400ML"         -> "wd40400ml"
        "Armoured Cable 6.0mm" -> "armouredcable6mm"
        "CBL-PVC-25 "         -> "cblpvc25"
    """
    normalized = normalize_text(text)
    normalized = _DECIMAL_ZERO_UNIT.sub(r"\1", normalized)
    return _NON_ALNUM.sub("", normalized)


def dedupe_description(description: str) -> str:
    """Remove duplicate sentences (fixes pasted-twice specs like P-0061)."""
    text = _WHITESPACE.sub(" ", (description or "").strip())
    if not text:
        return ""

    sentences = _SENTENCE_SPLIT.split(text)
    seen: set[str] = set()
    unique: list[str] = []
    for sentence in sentences:
        key = sentence.strip().lower()
        if key and key not in seen:
            seen.add(key)
            unique.append(sentence.strip())
    return " ".join(unique)


def truncate_text(text: str, max_chars: int) -> str:
    """Trim free text cleanly at max_chars with an explicit truncation marker."""
    if max_chars <= 0:
        return ""
    if len(text) <= max_chars:
        return text
    if max_chars <= len(TRUNCATION_SUFFIX):
        return text[:max_chars]
    cutoff = max_chars - len(TRUNCATION_SUFFIX)
    trimmed = text[:cutoff].rstrip(" ,;:-")
    return f"{trimmed}{TRUNCATION_SUFFIX}"


def format_product_for_tool(
    product: dict[str, Any],
    *,
    max_desc_chars: int = 900,
) -> dict[str, Any]:
    """Return a clean, bounded product dict preserving all decision-critical fields."""
    price = product.get("price")
    stock = product.get("stock")
    raw_code = str(product.get("code", "")).strip()
    cleaned_desc = truncate_text(
        dedupe_description(str(product.get("description", ""))), max_desc_chars
    )

    if stock is None:
        stock_status = "unknown_or_discontinued"
    elif stock == 0:
        stock_status = "out_of_stock"
    else:
        stock_status = "in_stock"

    formatted: dict[str, Any] = {
        "id": str(product["id"]),
        "code": raw_code,
        "name": str(product["name"]).strip(),
        "category": str(product["category"]).strip(),
        "price": price,
        "currency": str(product.get("currency", "MYR")),
        "uom": str(product.get("uom", "PCS")),
        "stock": stock,
        "stock_status": stock_status,
        "description": cleaned_desc,
    }
    if price is None:
        formatted["price_note"] = "Price unavailable (under review with supplier)"
    return formatted


def _shrink_descriptions(obj: Any, desc_limit: int) -> None:
    """Recursively shrink only `description` fields inside a tool payload copy."""
    if isinstance(obj, dict):
        if isinstance(obj.get("description"), str):
            obj["description"] = truncate_text(obj["description"], desc_limit)
        for value in obj.values():
            _shrink_descriptions(value, desc_limit)
    elif isinstance(obj, list):
        for item in obj:
            _shrink_descriptions(item, desc_limit)


def enforce_tool_char_budget(payload: dict[str, Any], *, max_chars: int = 2000) -> str:
    """Serialize a tool payload to JSON guaranteed to fit within `max_chars`.

    Drops verbose description text progressively before ever touching structured
    identifiers (id, code, name, price, stock, status).
    """
    working = copy.deepcopy(payload)
    serialized = json.dumps(working, ensure_ascii=False)
    if len(serialized) <= max_chars:
        return serialized

    for desc_limit in (600, 300, 140, 60, 0):
        candidate = copy.deepcopy(working)
        _shrink_descriptions(candidate, desc_limit)
        serialized = json.dumps(candidate, ensure_ascii=False)
        if len(serialized) <= max_chars:
            return serialized

    # Final fallback if a large list still exceeds budget: trim list items from the tail.
    candidate = copy.deepcopy(working)
    _shrink_descriptions(candidate, 0)
    for list_key in ("results", "candidates", "products", "items"):
        if isinstance(candidate.get(list_key), list):
            items = candidate[list_key]
            while items and len(json.dumps(candidate, ensure_ascii=False)) > max_chars:
                items.pop()
                candidate["truncated_items"] = True
    serialized = json.dumps(candidate, ensure_ascii=False)
    if len(serialized) <= max_chars:
        return serialized

    # Absolute safety net: valid JSON within budget.
    return json.dumps(
        {
            "status": candidate.get("status", "truncated"),
            "message": truncate_text(
                str(candidate.get("message", "Output truncated to fit limit.")),
                max_chars - 80,
            ),
        },
        ensure_ascii=False,
    )[:max_chars]


class CatalogGateway:
    """Safe, read-only gateway wrapping CatalogService."""

    def __init__(self, service: CatalogService | None = None) -> None:
        self._service = (
            service if service is not None else CatalogService(page_mode="strict")
        )

    def all_products(self) -> list[dict[str, Any]]:
        return [dict(row) for row in self._service.all_products()]

    def get_product(self, product_id: str) -> dict[str, Any]:
        cleaned_id = str(product_id).strip()
        if not cleaned_id:
            raise ProductNotFound(product_id)
        return dict(self._service.get_product(cleaned_id))

    def list_categories(self) -> list[str]:
        return list(self._service.list_categories())

    def category_summary(self) -> list[dict[str, Any]]:
        counts: dict[str, int] = {}
        for row in self._service.all_products():
            cat = row["category"]
            counts[cat] = counts.get(cat, 0) + 1
        return [{"category": cat, "count": counts[cat]} for cat in sorted(counts)]

    def products_by_category(self, category: str) -> list[dict[str, Any]]:
        target = normalize_text(category)
        if not target:
            return []
        return [
            dict(row)
            for row in self._service.all_products()
            if normalize_text(row["category"]) == target
        ]

    def related_categories(self, category: str) -> list[str]:
        """Flag singular/plural sibling categories (e.g., Electrical <-> Electricals)."""
        target = normalize_text(category)
        if not target:
            return []
        base = target.removesuffix("s")
        related: list[str] = []
        for cat in self._service.list_categories():
            norm_cat = normalize_text(cat)
            if norm_cat == target:
                continue
            cat_base = norm_cat.removesuffix("s")
            if cat_base == base:
                related.append(cat)
        return related

    async def keyword_lookup_async(
        self,
        query: str,
        *,
        category: str | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """Non-blocking wrapper around CatalogService.search with real category filtering."""
        total = len(self._service.all_products())
        raw_hits = await asyncio.to_thread(
            self._service.search, query, limit=total, offset=0
        )
        if category:
            target = normalize_text(category)
            raw_hits = [
                row for row in raw_hits if normalize_text(row["category"]) == target
            ]
        return [dict(row) for row in raw_hits[:limit]]
