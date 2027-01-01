# Demo 2: Multi-Turn Shortlist State & Quantity Merging

Demonstrates state persistence across turns via MemorySaver, merging quantities by ID through the custom `add_shortlist_items` reducer, and reading the running total from state via `get_shortlist`.

---

## Turn 1

**User:** Find CBL-PVC-25 and add 2 to my shortlist

> **Tool Call:** `search_products({'query': 'CBL-PVC-25'})`
> **Tool Result (`search_products`, 399 chars <= 2000):**
```json
{"status": "auto_selected", "confidence": 1.2358, "margin": 0.261, "product": {"id": "P-0011", "code": "CBL-PVC-25", "name": "PVC Cable 2.5mm", "category": "Cables & Wiring", "price": 1.75, "currency": "MYR", "uom": "MTR", "stock": 2600, "stock_status": "in_stock", "description": "Single core PVC insulated copper cable, 2.5 sq mm, 450/750V."}, "message": "Auto-selected PVC Cable 2.5mm (P-0011)."}
```

> **Tool Call:** `add_to_shortlist({'quantity': 2, 'product_id': 'P-0011'})`
> **Tool Result (`add_to_shortlist`, 249 chars <= 2000):**
```json
{"status": "ok", "action": "added_to_shortlist", "item": {"id": "P-0011", "code": "CBL-PVC-25", "name": "PVC Cable 2.5mm", "price": 1.75, "currency": "MYR", "uom": "MTR", "quantity": 2}, "message": "Added 2 x PVC Cable 2.5mm (P-0011) to shortlist."}
```


**Agent:**
I have found **PVC Cable 2.5mm** (SKU: `CBL-PVC-25`, ID: `P-0011`) and added 2 meters to your shortlist.

_Middleware telemetry: step 5 (async, 311.96ms, clarification_locked=False), step 6 (async, 1114.55ms, clarification_locked=False), step 7 (async, 715.11ms, clarification_locked=False)_

## Turn 2

**User:** Also find FST-HB-M12X50 and add 10 of those

> **Tool Call:** `search_products({'query': 'FST-HB-M12X50'})`
> **Tool Result (`search_products`, 410 chars <= 2000):**
```json
{"status": "auto_selected", "confidence": 1.2177, "margin": 0.242, "product": {"id": "P-0001", "code": "FST-HB-M12X50", "name": "Hex Bolt M12 x 50mm", "category": "Fasteners", "price": 1.85, "currency": "MYR", "uom": "PCS", "stock": 420, "stock_status": "in_stock", "description": "Grade 8.8 zinc-plated hexagon head bolt, coarse thread, 50mm shank."}, "message": "Auto-selected Hex Bolt M12 x 50mm (P-0001)."}
```

> **Tool Call:** `add_to_shortlist({'quantity': 10, 'product_id': 'P-0001'})`
> **Tool Result (`add_to_shortlist`, 262 chars <= 2000):**
```json
{"status": "ok", "action": "added_to_shortlist", "item": {"id": "P-0001", "code": "FST-HB-M12X50", "name": "Hex Bolt M12 x 50mm", "price": 1.85, "currency": "MYR", "uom": "PCS", "quantity": 10}, "message": "Added 10 x Hex Bolt M12 x 50mm (P-0001) to shortlist."}
```


**Agent:**
I have located **Hex Bolt M12 x 50mm** (SKU: `FST-HB-M12X50`, ID: `P-0001`) and added 10 pieces to your shortlist.

_Middleware telemetry: step 8 (async, 1322.79ms, clarification_locked=False), step 9 (async, 720.58ms, clarification_locked=False), step 10 (async, 1466.04ms, clarification_locked=False)_

## Turn 3

**User:** Actually add 3 more of P-0011 to my shortlist

> **Tool Call:** `add_to_shortlist({'quantity': 3, 'product_id': 'P-0011'})`
> **Tool Result (`add_to_shortlist`, 249 chars <= 2000):**
```json
{"status": "ok", "action": "added_to_shortlist", "item": {"id": "P-0011", "code": "CBL-PVC-25", "name": "PVC Cable 2.5mm", "price": 1.75, "currency": "MYR", "uom": "MTR", "quantity": 3}, "message": "Added 3 x PVC Cable 2.5mm (P-0011) to shortlist."}
```


**Agent:**
I have added 3 more units of **PVC Cable 2.5mm** (P-0011) to your shortlist.

_Middleware telemetry: step 11 (async, 1716.17ms, clarification_locked=False), step 12 (async, 2960.49ms, clarification_locked=False)_

## Turn 4

**User:** Show my shortlist and running total

> **Tool Call:** `get_shortlist({})`
> **Tool Result (`get_shortlist`, 450 chars <= 2000):**
```json
{"status": "ok", "items": [{"id": "P-0011", "code": "CBL-PVC-25", "name": "PVC Cable 2.5mm", "quantity": 5, "uom": "MTR", "unit_price": 1.75, "line_total": 8.75, "currency": "MYR"}, {"id": "P-0001", "code": "FST-HB-M12X50", "name": "Hex Bolt M12 x 50mm", "quantity": 10, "uom": "PCS", "unit_price": 1.85, "line_total": 18.5, "currency": "MYR"}], "item_count": 2, "total_units": 15, "currency": "MYR", "running_total": 27.25, "unpriced_item_count": 0}
```


**Agent:**
Here is your current shortlist:

1. **PVC Cable 2.5mm** (`CBL-PVC-25`) — 5 MTR @ 1.75 MYR = **8.75 MYR**
2. **Hex Bolt M12 x 50mm** (`FST-HB-M12X50`) — 10 PCS @ 1.85 MYR = **18.50 MYR**

* **Total Units:** 15
* **Running Total:** **27.25 MYR**

_Middleware telemetry: step 13 (async, 3332.81ms, clarification_locked=False), step 14 (async, 1386.8ms, clarification_locked=False)_

---

## Final Agent State Snapshot

- **selected_product:** `P-0001 — Hex Bolt M12 x 50mm`
- **seen_product_ids:** `['P-0011', 'P-0001']`
- **shortlist:** `[{'id': 'P-0011', 'code': 'CBL-PVC-25', 'name': 'PVC Cable 2.5mm', 'price': 1.75, 'currency': 'MYR', 'uom': 'MTR', 'quantity': 5}, {'id': 'P-0001', 'code': 'FST-HB-M12X50', 'name': 'Hex Bolt M12 x 50mm', 'price': 1.85, 'currency': 'MYR', 'uom': 'PCS', 'quantity': 10}]`
