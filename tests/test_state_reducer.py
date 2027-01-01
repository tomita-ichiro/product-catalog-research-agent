"""Seam tests for AgentState reducers (add_shortlist_items, merge_seen_product_ids)."""

from __future__ import annotations

import pytest

from src.state import (
    REPLACE_MARKER_KEY,
    add_shortlist_items,
    merge_seen_product_ids,
    replace_shortlist,
)


def _item(product_id: str, qty: int, price: float | None = 10.0) -> dict:
    return {
        "id": product_id,
        "code": f"CODE-{product_id}",
        "name": f"Product {product_id}",
        "price": price,
        "currency": "MYR",
        "uom": "PCS",
        "quantity": qty,
    }


def test_append_to_none_initializes_shortlist() -> None:
    result = add_shortlist_items(None, [_item("P-0001", 2, 1.85)])
    assert len(result) == 1
    assert result[0]["id"] == "P-0001"
    assert result[0]["quantity"] == 2


def test_append_distinct_products_preserves_order() -> None:
    existing = [_item("P-0001", 2, 1.85)]
    result = add_shortlist_items(existing, [_item("P-0010", 5, 1.10)])
    assert [r["id"] for r in result] == ["P-0001", "P-0010"]
    assert [r["quantity"] for r in result] == [2, 5]


def test_same_product_id_merges_and_sums_quantities() -> None:
    existing = [_item("P-0001", 2, 1.85), _item("P-0010", 5, 1.10)]
    result = add_shortlist_items(existing, [_item("P-0001", 3, 1.85)])
    assert [r["id"] for r in result] == ["P-0001", "P-0010"]
    assert result[0]["quantity"] == 5
    assert result[1]["quantity"] == 5


def test_duplicate_ids_within_single_incoming_batch_merge() -> None:
    result = add_shortlist_items([], [_item("P-0001", 2), _item("P-0001", 4)])
    assert len(result) == 1
    assert result[0]["quantity"] == 6


def test_replace_signal_clears_shortlist_to_empty() -> None:
    existing = [_item("P-0001", 2), _item("P-0010", 5)]
    result = add_shortlist_items(existing, replace_shortlist())
    assert result == []


def test_replace_signal_resets_shortlist_and_merges_new_items() -> None:
    existing = [_item("P-0001", 10)]
    incoming = replace_shortlist([_item("P-0002", 3), _item("P-0002", 2)])
    result = add_shortlist_items(existing, incoming)
    assert len(result) == 1
    assert result[0]["id"] == "P-0002"
    assert result[0]["quantity"] == 5


def test_dict_replace_signal_is_also_supported() -> None:
    existing = [_item("P-0001", 10)]
    result = add_shortlist_items(
        existing,
        {REPLACE_MARKER_KEY: True, "items": [_item("0090012", 1, None)]},
    )
    assert len(result) == 1
    assert result[0]["id"] == "0090012"
    assert result[0]["price"] is None


def test_none_incoming_preserves_existing_shortlist() -> None:
    existing = [_item("P-0001", 2)]
    result = add_shortlist_items(existing, None)
    assert result == existing
    assert result is not existing


def test_reducer_does_not_mutate_existing_state_dicts() -> None:
    original = _item("P-0001", 2)
    existing = [original]
    updated = add_shortlist_items(existing, [_item("P-0001", 3)])
    assert original["quantity"] == 2
    assert updated[0]["quantity"] == 5


@pytest.mark.parametrize("bad_qty", [0, -1, True, False, "2", 1.5, None])
def test_invalid_quantity_raises_value_error(bad_qty: object) -> None:
    with pytest.raises(ValueError, match="positive integer"):
        add_shortlist_items([], [{"id": "P-0001", "quantity": bad_qty}])


def test_merge_seen_product_ids_deduplicates_preserving_order() -> None:
    assert merge_seen_product_ids(None, ["P-0001", "P-0002"]) == ["P-0001", "P-0002"]
    assert merge_seen_product_ids(["P-0001", "P-0002"], ["P-0002", "0090012"]) == [
        "P-0001",
        "P-0002",
        "0090012",
    ]
    assert merge_seen_product_ids(["P-0001"], None) == ["P-0001"]
