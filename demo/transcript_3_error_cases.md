# Demo 3: Graceful Error Handling & Progressive Disclosure Bonus

Demonstrates handling non-existent product IDs (`P-9999`), invalid quantities (`-3`), unpriced catalog items (`P-0053`, `price: null`), and Bonus A (`load_category_info` flagging `Electrical` vs `Electricals` naming drift).

---

## Turn 1

**User:** Can you get details for product P-9999?

> **Tool Call:** `get_product_details({'product_id': 'P-9999'})`
> **Tool Result (`get_product_details`, 170 chars <= 2000):**
```json
{"status": "error", "error": "product_not_found", "product_id": "P-9999", "message": "No product found with ID 'P-9999'. Use search_products to find a valid product ID."}
```


**Agent:**
I couldn't find a product with the ID **P-9999** in the catalog. 

If you are looking for a specific item, you can use `search_products` with a name, SKU code, or description, or let me know what you need and I can help you search for it!

_Middleware telemetry: step 15 (async, 684.78ms, clarification_locked=False), step 16 (async, 2696.09ms, clarification_locked=False)_

## Turn 2

**User:** Search for steel toe boots size 7

> **Tool Call:** `search_products({'query': 'steel toe boots size 7'})`
> **Tool Result (`search_products`, 480 chars <= 2000):**
```json
{"status": "auto_selected", "confidence": 0.8596, "margin": 0.4615, "product": {"id": "P-0053", "code": "SFT-BOT-S7", "name": "Safety Boots Size 7", "category": "Safety Equipment", "price": null, "currency": "MYR", "uom": "PRS", "stock": 75, "stock_status": "in_stock", "description": "Steel toe cap safety boots, size 7. Price under review with supplier.", "price_note": "Price unavailable (under review with supplier)"}, "message": "Auto-selected Safety Boots Size 7 (P-0053)."}
```

> **Tool Call:** `get_product_details({'product_id': 'P-0053'})`
> **Tool Result (`get_product_details`, 371 chars <= 2000):**
```json
{"status": "ok", "product": {"id": "P-0053", "code": "SFT-BOT-S7", "name": "Safety Boots Size 7", "category": "Safety Equipment", "price": null, "currency": "MYR", "uom": "PRS", "stock": 75, "stock_status": "in_stock", "description": "Steel toe cap safety boots, size 7. Price under review with supplier.", "price_note": "Price unavailable (under review with supplier)"}}
```


**Agent:**
I found the following matching item:

* **Product ID:** P-0053
* **Name:** Safety Boots Size 7
* **SKU:** SFT-BOT-S7
* **Category:** Safety Equipment
* **Description:** Steel toe cap safety boots, size 7. Price under review with supplier.
* **Stock Status:** In Stock (75 PRS available)
* **Price:** Price currently unavailable (under review with supplier)

Would you like to add these safety boots to your shortlist?

_Middleware telemetry: step 17 (async, 1034.42ms, clarification_locked=False), step 18 (async, 808.36ms, clarification_locked=False), step 19 (async, 9170.61ms, clarification_locked=False)_

## Turn 3

**User:** Add -3 of P-0053 to my shortlist

> **Tool Call:** `add_to_shortlist({'quantity': -3, 'product_id': 'P-0053'})`
> **Tool Result (`add_to_shortlist`, 159 chars <= 2000):**
```json
{"status": "error", "error": "invalid_quantity", "quantity": -3, "message": "Invalid quantity '-3'. Quantity must be a positive integer between 1 and 100000."}
```


**Agent:**
Quantity must be a positive integer. Please let me know how many pairs of safety boots (P-0053) you would like to add to your shortlist (for example, 1 or more).

_Middleware telemetry: step 20 (async, 908.87ms, clarification_locked=False), step 21 (async, 1766.99ms, clarification_locked=False)_

## Turn 4

**User:** Okay add 2 of P-0053 instead and show my shortlist

> **Tool Call:** `add_to_shortlist({'quantity': 2, 'product_id': 'P-0053'})`
> **Tool Result (`add_to_shortlist`, 344 chars <= 2000):**
```json
{"status": "ok", "action": "added_to_shortlist", "item": {"id": "P-0053", "code": "SFT-BOT-S7", "name": "Safety Boots Size 7", "price": null, "currency": "MYR", "uom": "PRS", "quantity": 2}, "message": "Added 2 x Safety Boots Size 7 (P-0053) to shortlist.", "warnings": ["Price is under review with supplier and excluded from numeric totals."]}
```

> **Tool Call:** `get_shortlist({})`
> **Tool Result (`get_shortlist`, 363 chars <= 2000):**
```json
{"status": "ok", "items": [{"id": "P-0053", "code": "SFT-BOT-S7", "name": "Safety Boots Size 7", "quantity": 2, "uom": "PRS", "unit_price": null, "line_total": null, "currency": "MYR"}], "item_count": 1, "total_units": 2, "currency": "MYR", "running_total": 0.0, "unpriced_item_count": 1, "total_note": "Running total excludes 1 item(s) with price under review."}
```


**Agent:**
I have added **2 pairs** of Safety Boots Size 7 (P-0053) to your shortlist. 

Here is your current shortlist:
* **Safety Boots Size 7** (`P-0053` / SKU: `SFT-BOT-S7`) – **Quantity:** 2 PRS *(Price under review with supplier)*

**Total Units:** 2  
*(Note: The running total excludes items with pricing currently under review).*

_Middleware telemetry: step 22 (async, 405.05ms, clarification_locked=False), step 23 (async, 1119.58ms, clarification_locked=False), step 24 (async, 711.95ms, clarification_locked=False)_

## Turn 5

**User:** What products are in the Electrical category?

> **Tool Call:** `load_category_info({'category': 'Electrical'})`
> **Tool Result (`load_category_info`, 844 chars <= 2000):**
```json
{"status": "ok", "category": "Electrical", "count": 5, "products": [{"id": "P-0030", "code": "SW-2G-13A", "name": "Switched Socket 2 Gang 13A", "price": 14.5, "uom": "PCS", "stock": 420}, {"id": "P-0031", "code": "sw-2g-13a", "name": "Switched Socket 2 Gang 13A Metal Clad", "price": 19.8, "uom": "PCS", "stock": 130}, {"id": "P-0032", "code": "LMP-LED-18W", "name": "LED Panel Light 18W", "price": 32.0, "uom": "PCS", "stock": 260}, {"id": "P-0033", "code": "LMP-LED-36W", "name": "LED Panel Light 36W", "price": 48.0, "uom": "PCS", "stock": 190}, {"id": "0090012", "code": "LGC-BUSBAR-100", "name": "Copper Busbar 100A", "price": null, "uom": "MTR", "stock": 40}], "related_categories": ["Electricals"], "note": "Note: the catalog also has a separate category Electricals due to inconsistent naming; call load_category_info on it if needed."}
```


**Agent:**
Here are the 5 products in the **Electrical** category:

1. **Switched Socket 2 Gang 13A** (ID: `P-0030`, SKU: `SW-2G-13A`)
   * **Price:** 14.50 MYR / PCS
   * **Stock:** 420 PCS available
2. **Switched Socket 2 Gang 13A Metal Clad** (ID: `P-0031`, SKU: `sw-2g-13a`)
   * **Price:** 19.80 MYR / PCS
   * **Stock:** 130 PCS available
3. **LED Panel Light 18W** (ID: `P-0032`, SKU: `LMP-LED-18W`)
   * **Price:** 32.00 MYR / PCS
   * **Stock:** 260 PCS available
4. **LED Panel Light 36W** (ID: `P-0033`, SKU: `LMP-LED-36W`)
   * **Price:** 48.00 MYR / PCS
   * **Stock:** 190 PCS available
5. **Copper Busbar 100A** (ID: `0090012`, SKU: `LGC-BUSBAR-100`)
   * **Price:** *Price unavailable / under review*
   * **Stock:** 40 MTR available

*(Note: There is also a separate "Electricals" category available if you would like to explore that as well.)*

_Middleware telemetry: step 25 (async, 3810.43ms, clarification_locked=False), step 26 (async, 1184.94ms, clarification_locked=False)_

---

## Final Agent State Snapshot

- **selected_product:** `P-0053 — Safety Boots Size 7`
- **seen_product_ids:** `['P-0053', 'P-0030', 'P-0031', 'P-0032', 'P-0033', '0090012']`
- **shortlist:** `[{'id': 'P-0053', 'code': 'SFT-BOT-S7', 'name': 'Safety Boots Size 7', 'price': None, 'currency': 'MYR', 'uom': 'PRS', 'quantity': 2}]`
