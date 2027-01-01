"""Agent tools built via dependency injection (`build_tools`).

Includes the 4 required tools plus Bonus A (Progressive Disclosure):
1. `search_products` (genuinely async) — hybrid search with auto-select vs
   tool-owned clarification flow.
2. `get_product_details` — full detail lookup for one product ID.
3. `add_to_shortlist` — validates quantity, catalog existence, and session
   grounding, then updates state through the custom `add_shortlist_items` reducer.
4. `get_shortlist` — reads `InjectedState` only (never touches the catalog)
   and computes a Decimal-accurate running total with null-price safety.
5. `load_category_info` (Bonus A) — on-demand category browser that bypasses
   CatalogService's broken category filter and flags singular/plural drift.

Every tool output is strictly capped at `max_chars` (default 2,000 characters).
"""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Annotated, Any

from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool, InjectedToolCallId, tool
from langgraph.prebuilt import InjectedState
from langgraph.types import Command

from catalog import ProductNotFound
from src.services.catalog_gateway import (
    CatalogGateway,
    enforce_tool_char_budget,
    format_product_for_tool,
)
from src.services.hybrid_search import HybridSearchEngine
from src.state import AgentState, replace_shortlist

MAX_ORDER_QUANTITY = 100_000


def _bounded_dict(payload: dict[str, Any], *, max_chars: int) -> dict[str, Any]:
    return json.loads(enforce_tool_char_budget(payload, max_chars=max_chars))


def _format_price_label(product: dict[str, Any]) -> str:
    price = product.get("price")
    currency = product.get("currency", "MYR")
    uom = product.get("uom", "PCS")
    if price is None:
        return f"Price TBD/{uom}"
    return f"{currency} {price:.2f}/{uom}"


def _build_clarification_prompt(query: str, candidates: list[dict[str, Any]]) -> str:
    lines = [f"Multiple products match '{query}'. Which one did you mean?"]
    for idx, item in enumerate(candidates, start=1):
        price_label = _format_price_label(item)
        lines.append(
            f"{idx}. [{item['id']}] {item['name']} (SKU: {item['code']}) — {price_label}"
        )
    lines.append(
        "Reply with the number or product ID (e.g., P-0018) to view full details."
    )
    return "\n".join(lines)


def _grounded_ids_from_state(state: AgentState) -> set[str]:
    grounded: set[str] = {
        str(pid).strip() for pid in (state.get("seen_product_ids") or [])
    }
    selected = state.get("selected_product")
    if isinstance(selected, dict) and selected.get("id"):
        grounded.add(str(selected["id"]).strip())
    for item in state.get("shortlist") or []:
        if isinstance(item, dict) and item.get("id"):
            grounded.add(str(item["id"]).strip())
    return grounded


def build_tools(
    gateway: CatalogGateway,
    search_engine: HybridSearchEngine,
    *,
    max_chars: int = 2000,
) -> list[BaseTool]:
    """Construct all agent tools wired to injected gateway and hybrid search services."""

    @tool
    async def search_products(
        query: str,
        tool_call_id: Annotated[str, InjectedToolCallId],
    ) -> Command | dict[str, Any]:
        """Search the product catalog by name, SKU code, or description.

        Automatically selects a single high-confidence unambiguous match and updates
        agent state, or returns up to 5 choices with a clarification prompt when
        matches are ambiguous.
        """
        decision = await search_engine.search(query, limit=5)

        if decision.status == "auto_selected" and decision.selected is not None:
            formatted = format_product_for_tool(
                decision.selected.product, max_desc_chars=500
            )
            payload: dict[str, Any] = {
                "status": "auto_selected",
                "confidence": decision.top_score,
                "margin": decision.margin,
                "product": formatted,
                "message": decision.message,
            }
            content = enforce_tool_char_budget(payload, max_chars=max_chars)
            return Command(
                update={
                    "selected_product": formatted,
                    "seen_product_ids": [formatted["id"]],
                    "messages": [
                        ToolMessage(content=content, tool_call_id=tool_call_id)
                    ],
                }
            )

        if decision.status == "needs_clarification":
            formatted_candidates: list[dict[str, Any]] = []
            seen_ids: list[str] = []
            for hit in decision.candidates[:5]:
                full = format_product_for_tool(hit.product, max_desc_chars=90)
                formatted_candidates.append(
                    {
                        "id": full["id"],
                        "code": full["code"],
                        "name": full["name"],
                        "price": full["price"],
                        "uom": full["uom"],
                        "stock": full["stock"],
                        "score": hit.score,
                        "description": full["description"],
                    }
                )
                seen_ids.append(full["id"])

            clarification_prompt = _build_clarification_prompt(
                decision.query, formatted_candidates
            )
            payload = {
                "status": "needs_clarification",
                "query": decision.query,
                "top_score": decision.top_score,
                "margin": decision.margin,
                "clarification_prompt": clarification_prompt,
                "candidates": formatted_candidates,
            }
            content = enforce_tool_char_budget(payload, max_chars=max_chars)
            return Command(
                update={
                    "selected_product": None,
                    "seen_product_ids": seen_ids,
                    "messages": [
                        ToolMessage(content=content, tool_call_id=tool_call_id)
                    ],
                }
            )

        return _bounded_dict(
            {
                "status": "no_results",
                "query": decision.query,
                "message": decision.message,
                "available_categories": gateway.list_categories(),
            },
            max_chars=max_chars,
        )

    @tool
    def get_product_details(
        product_id: str,
        tool_call_id: Annotated[str, InjectedToolCallId],
    ) -> Command | dict[str, Any]:
        """Fetch full price, stock, SKU, and description for one product by exact product_id."""
        cleaned_id = str(product_id).strip()
        try:
            raw_product = gateway.get_product(cleaned_id)
        except ProductNotFound:
            return _bounded_dict(
                {
                    "status": "error",
                    "error": "product_not_found",
                    "product_id": cleaned_id,
                    "message": (
                        f"No product found with ID '{cleaned_id}'. "
                        "Use search_products to find a valid product ID."
                    ),
                },
                max_chars=max_chars,
            )

        formatted = format_product_for_tool(raw_product, max_desc_chars=900)
        payload = {"status": "ok", "product": formatted}
        content = enforce_tool_char_budget(payload, max_chars=max_chars)
        return Command(
            update={
                "selected_product": formatted,
                "seen_product_ids": [formatted["id"]],
                "messages": [ToolMessage(content=content, tool_call_id=tool_call_id)],
            }
        )

    @tool
    def add_to_shortlist(
        product_id: str,
        quantity: int,
        state: Annotated[AgentState, InjectedState],
        tool_call_id: Annotated[str, InjectedToolCallId],
        replace: bool = False,
    ) -> Command | dict[str, Any]:
        """Add a verified product and positive integer quantity to the user's shortlist.

        Merges quantities automatically by product_id via the custom state reducer.
        Set `replace=True` only when the user explicitly asks to clear/replace the shortlist.
        """
        if (
            isinstance(quantity, bool)
            or not isinstance(quantity, int)
            or quantity <= 0
            or quantity > MAX_ORDER_QUANTITY
        ):
            return _bounded_dict(
                {
                    "status": "error",
                    "error": "invalid_quantity",
                    "quantity": quantity,
                    "message": (
                        f"Invalid quantity '{quantity}'. Quantity must be a positive integer "
                        f"between 1 and {MAX_ORDER_QUANTITY}."
                    ),
                },
                max_chars=max_chars,
            )

        cleaned_id = str(product_id).strip()
        try:
            raw_product = gateway.get_product(cleaned_id)
        except ProductNotFound:
            return _bounded_dict(
                {
                    "status": "error",
                    "error": "product_not_found",
                    "product_id": cleaned_id,
                    "message": (
                        f"Cannot shortlist '{cleaned_id}': product ID does not exist in catalog. "
                        "Search for the product first."
                    ),
                },
                max_chars=max_chars,
            )

        grounded_ids = _grounded_ids_from_state(state)
        if cleaned_id not in grounded_ids:
            return _bounded_dict(
                {
                    "status": "error",
                    "error": "ungrounded_product_id",
                    "product_id": cleaned_id,
                    "message": (
                        f"Product '{cleaned_id}' has not been returned by search_products, "
                        "get_product_details, or load_category_info in this conversation. "
                        "Search or inspect the product before adding it to the shortlist."
                    ),
                },
                max_chars=max_chars,
            )

        formatted = format_product_for_tool(raw_product, max_desc_chars=160)
        warnings: list[str] = []
        stock = formatted["stock"]
        if stock is None:
            warnings.append("Stock is unknown (discontinued line).")
        elif stock == 0:
            warnings.append("Item is currently out of stock (stock=0).")
        elif quantity > stock:
            warnings.append(
                f"Requested quantity ({quantity}) exceeds available stock ({stock})."
            )

        if formatted["price"] is None:
            warnings.append(
                "Price is under review with supplier and excluded from numeric totals."
            )

        entry = {
            "id": formatted["id"],
            "code": formatted["code"],
            "name": formatted["name"],
            "price": formatted["price"],
            "currency": formatted["currency"],
            "uom": formatted["uom"],
            "quantity": quantity,
        }
        shortlist_update = replace_shortlist([entry]) if replace else [entry]

        payload: dict[str, Any] = {
            "status": "ok",
            "action": "replaced_shortlist" if replace else "added_to_shortlist",
            "item": entry,
            "message": f"Added {quantity} x {entry['name']} ({entry['id']}) to shortlist.",
        }
        if warnings:
            payload["warnings"] = warnings

        content = enforce_tool_char_budget(payload, max_chars=max_chars)
        return Command(
            update={
                "shortlist": shortlist_update,
                "messages": [ToolMessage(content=content, tool_call_id=tool_call_id)],
            }
        )

    @tool
    def get_shortlist(
        state: Annotated[AgentState, InjectedState],
    ) -> dict[str, Any]:
        """Return the current shortlist and running total from agent state (does not query catalog)."""
        items = list(state.get("shortlist") or [])
        if not items:
            return _bounded_dict(
                {
                    "status": "ok",
                    "items": [],
                    "item_count": 0,
                    "total_units": 0,
                    "currency": "MYR",
                    "running_total": 0.0,
                    "unpriced_item_count": 0,
                    "message": "Your shortlist is currently empty.",
                },
                max_chars=max_chars,
            )

        running_total = Decimal("0.00")
        total_units = 0
        unpriced_count = 0
        currencies: set[str] = set()
        formatted_lines: list[dict[str, Any]] = []

        for item in items:
            qty = int(item["quantity"])
            total_units += qty
            currency = str(item.get("currency", "MYR"))
            currencies.add(currency)
            price = item.get("price")

            if price is None:
                unpriced_count += 1
                line_total: float | None = None
            else:
                subtotal = Decimal(str(price)) * qty
                running_total += subtotal
                line_total = float(subtotal.quantize(Decimal("0.01")))

            formatted_lines.append(
                {
                    "id": item["id"],
                    "code": item.get("code", ""),
                    "name": item.get("name", ""),
                    "quantity": qty,
                    "uom": item.get("uom", "PCS"),
                    "unit_price": price,
                    "line_total": line_total,
                    "currency": currency,
                }
            )

        currency_label = next(iter(currencies)) if len(currencies) == 1 else "MIXED"
        payload: dict[str, Any] = {
            "status": "ok",
            "items": formatted_lines,
            "item_count": len(formatted_lines),
            "total_units": total_units,
            "currency": currency_label,
            "running_total": float(running_total.quantize(Decimal("0.01"))),
            "unpriced_item_count": unpriced_count,
        }
        if unpriced_count > 0:
            payload["total_note"] = (
                f"Running total excludes {unpriced_count} item(s) with price under review."
            )

        return _bounded_dict(payload, max_chars=max_chars)

    @tool
    def load_category_info(
        category: str,
        tool_call_id: Annotated[str, InjectedToolCallId],
    ) -> Command | dict[str, Any]:
        """Load the products inside a single catalog category on demand (progressive disclosure)."""
        products = gateway.products_by_category(category)
        if not products:
            return _bounded_dict(
                {
                    "status": "error",
                    "error": "category_not_found",
                    "category": category,
                    "available_categories": gateway.list_categories(),
                    "message": (
                        f"Category '{category}' not found. "
                        f"Choose one of: {', '.join(gateway.list_categories())}."
                    ),
                },
                max_chars=max_chars,
            )

        canonical_category = str(products[0]["category"])
        compact_rows: list[dict[str, Any]] = []
        seen_ids: list[str] = []
        for row in products:
            pid = str(row["id"])
            seen_ids.append(pid)
            compact_rows.append(
                {
                    "id": pid,
                    "code": str(row.get("code", "")).strip(),
                    "name": str(row.get("name", "")).strip(),
                    "price": row.get("price"),
                    "uom": row.get("uom", "PCS"),
                    "stock": row.get("stock"),
                }
            )

        related = gateway.related_categories(canonical_category)
        payload: dict[str, Any] = {
            "status": "ok",
            "category": canonical_category,
            "count": len(compact_rows),
            "products": compact_rows,
        }
        if related:
            payload["related_categories"] = related
            payload["note"] = (
                f"Note: the catalog also has a separate category {', '.join(related)} "
                "due to inconsistent naming; call load_category_info on it if needed."
            )

        content = enforce_tool_char_budget(payload, max_chars=max_chars)
        return Command(
            update={
                "seen_product_ids": seen_ids,
                "messages": [ToolMessage(content=content, tool_call_id=tool_call_id)],
            }
        )

    return [
        search_products,
        get_product_details,
        add_to_shortlist,
        get_shortlist,
        load_category_info,
    ]
