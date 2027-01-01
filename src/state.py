"""LangGraph agent state schema and custom reducers.

Implements the required AgentState shape:
- messages: standard LangGraph add_messages reducer
- selected_product: most recently auto-selected or inspected product
- shortlist: custom add_shortlist_items reducer (append, sum by id, replace/clear)
- seen_product_ids: session-grounded product IDs returned by catalog tools
"""

from __future__ import annotations

from typing import Annotated, Any, NotRequired

from langgraph.graph.message import add_messages
from typing_extensions import TypedDict

REPLACE_MARKER_KEY = "__replace__"


def replace_shortlist(
    items: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Build a list-typed replace signal for add_shortlist_items.

    Pass no arguments (or empty list) to clear the shortlist; pass new items
    to clear and reset the shortlist in one atomic state update.
    """
    return [{REPLACE_MARKER_KEY: True}, *(items or [])]


def _validate_shortlist_item(raw: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("Shortlist item must be a dict.")

    product_id = str(raw.get("id", "")).strip()
    if not product_id:
        raise ValueError("Shortlist item must include a non-empty 'id'.")

    qty = raw.get("quantity")
    if isinstance(qty, bool) or not isinstance(qty, int) or qty <= 0:
        raise ValueError(f"Shortlist quantity must be a positive integer, got {qty!r}.")

    cleaned = dict(raw)
    cleaned["id"] = product_id
    cleaned["quantity"] = qty
    return cleaned


def add_shortlist_items(
    existing: list[dict[str, Any]] | None,
    incoming: list[dict[str, Any]] | dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Custom LangGraph reducer for the agent's shortlist.

    Behaviour:
    - Appends new products in insertion order.
    - Merges by `id` and sums `quantity` when the product is already present.
    - Supports an explicit replace signal (via `replace_shortlist(...)` or
      `{"__replace__": True, "items": [...]}`) that clears and resets the list.
    - Returns fresh dicts so prior state snapshots are never mutated in place.
    """
    base_items: list[dict[str, Any]] = [dict(item) for item in (existing or [])]

    if incoming is None:
        return base_items

    is_replace = False
    updates: list[dict[str, Any]]

    if isinstance(incoming, dict):
        if incoming.get(REPLACE_MARKER_KEY) is True:
            is_replace = True
            updates = list(incoming.get("items") or [])
        else:
            updates = [incoming]
    elif isinstance(incoming, list):
        if (
            incoming
            and isinstance(incoming[0], dict)
            and incoming[0].get(REPLACE_MARKER_KEY) is True
        ):
            is_replace = True
            updates = list(incoming[1:])
        else:
            updates = list(incoming)
    else:
        raise ValueError(
            f"Unsupported shortlist update payload: {type(incoming).__name__}"
        )

    merged: list[dict[str, Any]] = [] if is_replace else base_items
    index_by_id: dict[str, int] = {
        str(item["id"]): idx for idx, item in enumerate(merged)
    }

    for raw_item in updates:
        item = _validate_shortlist_item(raw_item)
        pid = item["id"]
        if pid in index_by_id:
            idx = index_by_id[pid]
            current = dict(merged[idx])
            new_qty = current["quantity"] + item["quantity"]
            current.update(item)
            current["quantity"] = new_qty
            merged[idx] = current
        else:
            index_by_id[pid] = len(merged)
            merged.append(item)

    return merged


def merge_seen_product_ids(
    existing: list[str] | None,
    incoming: list[str] | None,
) -> list[str]:
    """Order-preserving union of catalog product IDs observed in this session."""
    result: list[str] = list(existing or [])
    seen = set(result)
    for raw_id in incoming or []:
        pid = str(raw_id).strip()
        if pid and pid not in seen:
            seen.add(pid)
            result.append(pid)
    return result


class AgentState(TypedDict):
    """State schema passed to langchain.agents.create_agent."""

    messages: Annotated[list, add_messages]
    selected_product: NotRequired[dict[str, Any] | None]
    shortlist: NotRequired[Annotated[list[dict[str, Any]] | None, add_shortlist_items]]
    seen_product_ids: NotRequired[Annotated[list[str] | None, merge_seen_product_ids]]
