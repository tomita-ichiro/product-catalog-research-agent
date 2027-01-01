# Demo 1: Ambiguous Search -> Tool-Owned Clarification -> Product Details

Demonstrates identical-name catalog disambiguation (`Cable Gland PG16`, Nylon vs Brass), middleware `[CLARIFICATION LOCK]`, and follow-up `get_product_details` selection.

---

## Turn 1

**User:** I need a Cable Gland PG16

> **Tool Call:** `search_products({'query': 'Cable Gland PG16'})`
> **Tool Result (`search_products`, 1686 chars <= 2000):**
```json
{"status": "needs_clarification", "query": "Cable Gland PG16", "top_score": 1.133, "margin": 0.0004, "clarification_prompt": "Multiple products match 'Cable Gland PG16'. Which one did you mean?\n1. [P-0018] Cable Gland PG16 (SKU: CBL-GLD-PG16-BR) — MYR 1.55/PCS\n2. [P-0017] Cable Gland PG16 (SKU: CBL-GLD-PG16) — MYR 1.30/PCS\n3. [P-0020] Cable Trunking 25 x 16mm (SKU: CBL-TRK-25X16) — MYR 4.50/MTR\n4. [P-0013] Armoured Cable 4.0mm (SKU: CBL-ARM-40) — MYR 6.80/MTR\n5. [P-0022] Armoured Cable 6.0mm (SKU: CBL-ARM-60) — MYR 9.40/MTR\nReply with the number or product ID (e.g., P-0018) to view full details.", "candidates": [{"id": "P-0018", "code": "CBL-GLD-PG16-BR", "name": "Cable Gland PG16", "price": 1.55, "uom": "PCS", "stock": 350, "score": 1.133, "description": "Brass cable gland, PG16 thread, nickel plated, IP68."}, {"id": "P-0017", "code": "CBL-GLD-PG16", "name": "Cable Gland PG16", "price": 1.3, "uom": "PCS", "stock": 700, "score": 1.1326, "description": "Nylon cable gland, PG16 thread, IP68 when correctly torqued."}, {"id": "P-0020", "code": "CBL-TRK-25X16", "name": "Cable Trunking 25 x 16mm", "price": 4.5, "uom": "MTR", "stock": 340, "score": 0.6005, "description": "Self-adhesive PVC cable trunking with clip-on lid, 2 metre length."}, {"id": "P-0013", "code": "CBL-ARM-40", "name": "Armoured Cable 4.0mm", "price": 6.8, "uom": "MTR", "stock": 500, "score": 0.5985, "description": "Steel wire armoured XLPE cable, 4.0 sq mm, direct burial rated."}, {"id": "P-0022", "code": "CBL-ARM-60", "name": "Armoured Cable 6.0mm", "price": 9.4, "uom": "MTR", "stock": 210, "score": 0.5963, "description": "Steel wire armoured XLPE cable, 6.0 sq mm, direct burial rated."}]}
```


**Agent:**
Multiple products match "Cable Gland PG16". Which one did you mean?

1. **[P-0018] Cable Gland PG16** (SKU: CBL-GLD-PG16-BR) — Brass cable gland, PG16 thread, nickel plated, IP68. — MYR 1.55/PCS
2. **[P-0017] Cable Gland PG16** (SKU: CBL-GLD-PG16) — Nylon cable gland, PG16 thread, IP68 when correctly torqued. — MYR 1.30/PCS
3. **[P-0020] Cable Trunking 25 x 16mm** (SKU: CBL-TRK-25X16) — Self-adhesive PVC cable trunking with clip-on lid, 2 metre length. — MYR 4.50/MTR
4. **[P-0013] Armoured Cable 4.0mm** (SKU: CBL-ARM-40) — Steel wire armoured XLPE cable, 4.0 sq mm, direct burial rated. — MYR 6.80/MTR
5. **[P-0022] Armoured Cable 6.0mm** (SKU: CBL-ARM-60) — Steel wire armoured XLPE cable, 6.0 sq mm, direct burial rated. — MYR 9.40/MTR

Reply with the number or product ID (e.g., P-0018) to view full details.

_Middleware telemetry: step 1 (async, 3183.36ms, clarification_locked=False), step 2 (async, 2144.7ms, clarification_locked=True)_

## Turn 2

**User:** Let's go with P-0018 (the brass one)

> **Tool Call:** `get_product_details({'product_id': 'P-0018'})`
> **Tool Result (`get_product_details`, 292 chars <= 2000):**
```json
{"status": "ok", "product": {"id": "P-0018", "code": "CBL-GLD-PG16-BR", "name": "Cable Gland PG16", "category": "Cables & Wiring", "price": 1.55, "currency": "MYR", "uom": "PCS", "stock": 350, "stock_status": "in_stock", "description": "Brass cable gland, PG16 thread, nickel plated, IP68."}}
```


**Agent:**
Here are the details for the selected product:

* **Product ID:** P-0018
* **Name:** Cable Gland PG16
* **SKU:** CBL-GLD-PG16-BR
* **Category:** Cables & Wiring
* **Description:** Brass cable gland, PG16 thread, nickel plated, IP68.
* **Price:** MYR 1.55 / PCS
* **Stock:** 350 PCS (In Stock)

Would you like me to add this to your shortlist? If so, please let me know the quantity.

_Middleware telemetry: step 3 (async, 1093.81ms, clarification_locked=False), step 4 (async, 1354.9ms, clarification_locked=False)_

---

## Final Agent State Snapshot

- **selected_product:** `P-0018 — Cable Gland PG16`
- **seen_product_ids:** `['P-0018', 'P-0017', 'P-0020', 'P-0013', 'P-0022']`
- **shortlist:** `[]`
