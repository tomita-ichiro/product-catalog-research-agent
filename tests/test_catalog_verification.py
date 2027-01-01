"""Executable verification of the untouched starter kit (CatalogService + data).

These tests serve two purposes:
1. Integrity guard: prove data/products.json, catalog/service.py, and
   eval/queries.json remain unmodified from the upstream starter kit.
2. Evidence for WRITEUP.md section 6.b: demonstrate each CatalogService quirk
   and messy ERP record we discovered before building our agent on top of it.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from catalog import CatalogService, ProductNotFound

REPO_ROOT = Path(__file__).resolve().parent.parent

EXPECTED_SHA256 = {
    "catalog/service.py": "1142959800d7f015db721505770db2dbb8e59cd422cea52d8b5edba15459e734",
    "data/products.json": "9ca80e1e5c48bff839866b343a9400f66f459ae2481be95f865cb787fa2cbde1",
    "eval/queries.json": "cb54994c9569b52b6e97a3aa3df9f58d5873fde0a37477b156586158effe3ea0",
}


def _normalized_sha256(path: Path) -> str:
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_starter_kit_files_are_unmodified() -> None:
    for rel_path, expected in EXPECTED_SHA256.items():
        actual = _normalized_sha256(REPO_ROOT / rel_path)
        assert actual == expected, f"Starter kit file was modified: {rel_path}"


def test_catalog_service_search_ignores_category_parameter() -> None:
    """Bug #1: CatalogService.search filters `rows` then ignores it and searches all rows."""
    svc = CatalogService()
    results = svc.search("hex bolt", category="Plumbing")
    assert len(results) > 0
    assert all(r["category"] != "Plumbing" for r in results)


def test_catalog_service_legacy_page_mode_clamps_out_of_range_offset() -> None:
    """Bug #3: page_mode='legacy' clamps huge offsets to the last page (infinite-loop trap)."""
    strict_svc = CatalogService(page_mode="strict")
    legacy_svc = CatalogService(page_mode="legacy")

    assert strict_svc.search("cable", limit=3, offset=999) == []
    legacy_hits = legacy_svc.search("cable", limit=3, offset=999)
    assert len(legacy_hits) > 0


def test_catalog_service_returns_mutable_internal_dicts() -> None:
    """Bug #4: get_product returns internal dict references; mutation corrupts cache."""
    svc = CatalogService()
    row = svc.get_product("P-0001")
    original_name = row["name"]
    row["name"] = "CORRUPTED"

    assert svc.get_product("P-0001")["name"] == "CORRUPTED"
    assert original_name != "CORRUPTED"


def test_catalog_service_missing_id_raises_product_not_found() -> None:
    svc = CatalogService()
    with pytest.raises(ProductNotFound):
        svc.get_product("P-9999")


def test_data_contains_expected_messy_erp_records() -> None:
    """Documents real-world dirty catalog records our adapter & search must handle."""
    svc = CatalogService()

    # Trailing space in SKU code
    assert svc.get_product("P-0011")["code"] == "CBL-PVC-25 "

    # ASCII hyphen vs Unicode en-dash (U+2013) collision
    assert svc.get_product("P-0023")["code"] == "MCB-63A-C"
    assert svc.get_product("P-0024")["code"] == "MCB\u201363A\u2013C"

    # Case-only duplicate SKU code
    assert svc.get_product("P-0030")["code"] == "SW-2G-13A"
    assert svc.get_product("P-0031")["code"] == "sw-2g-13a"

    # Identical display name across distinct products (Nylon vs Brass in description)
    assert (
        svc.get_product("P-0017")["name"]
        == svc.get_product("P-0018")["name"]
        == "Cable Gland PG16"
    )

    # Swapped code and name
    p55 = svc.get_product("P-0055")
    assert p55["name"] == "WD-40/400ML"
    assert p55["code"] == "Multi Purpose Lubricant Spray"

    # Non-standard legacy numeric IDs with leading zeros
    assert svc.get_product("0090012")["name"] == "Copper Busbar 100A"
    assert svc.get_product("0090013")["name"] == "Weatherproof Enclosure IP65"

    # Null price, null stock (discontinued), and zero stock
    assert svc.get_product("P-0053")["price"] is None
    assert svc.get_product("0090012")["price"] is None
    assert svc.get_product("P-0008")["stock"] is None
    assert svc.get_product("P-0028")["stock"] == 0

    # Singular vs plural category drift
    categories = svc.list_categories()
    assert "Electrical" in categories
    assert "Electricals" in categories

    # Single catalog row exceeds 2,000-character tool output limit
    gate_valve = svc.get_product("P-0061")
    assert len(json.dumps(gate_valve)) > 2000
