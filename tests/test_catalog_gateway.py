"""Seam tests for CatalogGateway (defensive adapter over CatalogService)."""

from __future__ import annotations

import json

import pytest

from catalog import CatalogService, ProductNotFound
from src.services.catalog_gateway import (
    CatalogGateway,
    compact_alnum,
    dedupe_description,
    enforce_tool_char_budget,
    format_product_for_tool,
    normalize_text,
)


def test_gateway_returns_defensive_copies() -> None:
    svc = CatalogService()
    gw = CatalogGateway(svc)

    product = gw.get_product("P-0001")
    product["name"] = "MUTATED"

    assert gw.get_product("P-0001")["name"] == "Hex Bolt M12 x 50mm"
    assert svc.get_product("P-0001")["name"] == "Hex Bolt M12 x 50mm"


def test_gateway_preserves_legacy_leading_zero_ids_and_strips_input_whitespace() -> (
    None
):
    gw = CatalogGateway()
    assert gw.get_product(" 0090012 ")["id"] == "0090012"
    with pytest.raises(ProductNotFound):
        gw.get_product("P-9999")


def test_gateway_products_by_category_actually_filters() -> None:
    gw = CatalogGateway()
    plumbing = gw.products_by_category("Plumbing")
    assert len(plumbing) == 4
    assert all(p["category"] == "Plumbing" for p in plumbing)
    assert gw.products_by_category("Nonexistent Category") == []


def test_gateway_detects_related_singular_plural_categories() -> None:
    gw = CatalogGateway()
    assert gw.related_categories("Electrical") == ["Electricals"]
    assert gw.related_categories("Electricals") == ["Electrical"]
    assert gw.related_categories("Plumbing") == []


async def test_gateway_keyword_lookup_async_respects_category_filter() -> None:
    gw = CatalogGateway()
    assert await gw.keyword_lookup_async("hex bolt", category="Plumbing") == []
    fastener_hits = await gw.keyword_lookup_async("hex bolt", category="Fasteners")
    assert len(fastener_hits) > 0
    assert all(p["category"] == "Fasteners" for p in fastener_hits)


def test_text_normalization_handles_dashes_spaces_decimals_and_compact_codes() -> None:
    assert normalize_text("  MCB\u201363A\u2013C  ") == "mcb-63a-c"
    assert normalize_text("CBL-PVC-25 ") == "cbl-pvc-25"
    assert compact_alnum("WD-40/400ML") == "wd40400ml"
    assert compact_alnum("Armoured Cable 6.0mm") == "armouredcable6mm"
    assert compact_alnum("armoured cable 6mm") == "armouredcable6mm"


def test_dedupe_description_removes_repeated_spec_block_on_p0061() -> None:
    gw = CatalogGateway()
    raw = gw.get_product("P-0061")["description"]
    cleaned = dedupe_description(raw)
    assert len(cleaned) < len(raw) * 0.65
    assert "Cast iron bodied non-rising stem gate valve" in cleaned
    assert cleaned.count("Weight 14.8 kg.") == 1


def test_format_product_flags_null_price_null_stock_and_zero_stock() -> None:
    gw = CatalogGateway()

    unpriced = format_product_for_tool(gw.get_product("P-0053"))
    assert unpriced["price"] is None
    assert "under review" in unpriced["price_note"].lower()

    discontinued = format_product_for_tool(gw.get_product("P-0008"))
    assert discontinued["stock"] is None
    assert discontinued["stock_status"] == "unknown_or_discontinued"

    out_of_stock = format_product_for_tool(gw.get_product("P-0028"))
    assert out_of_stock["stock"] == 0
    assert out_of_stock["stock_status"] == "out_of_stock"


def test_enforce_tool_char_budget_fits_p0061_under_2000_chars() -> None:
    gw = CatalogGateway()
    raw_valve = gw.get_product("P-0061")
    payload = {"status": "ok", "product": format_product_for_tool(raw_valve)}

    serialized = enforce_tool_char_budget(payload, max_chars=2000)
    assert len(serialized) <= 2000

    parsed = json.loads(serialized)
    assert parsed["product"]["id"] == "P-0061"
    assert parsed["product"]["code"] == "PLB-VLV-GAT-50"
    assert parsed["product"]["price"] == 88.0
    assert parsed["product"]["stock"] == 95
