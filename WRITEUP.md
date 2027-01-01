# Technical Write-Up: Product Catalog Research Agent

## 1. Hybrid Scoring Formula and Auto-Select Trade-Offs

Each search query runs two retrieval paths concurrently (`asyncio.gather`): local dense embeddings via `fastembed` (`BAAI/bge-small-en-v1.5`, using BGE's `passage_embed` and `query_embed` offloaded via `asyncio.to_thread`) and a normalized, field-weighted keyword scorer over `code`, `name`, and `description`.

Before keyword matching, text is normalized in memory without editing `data/products.json`: Unicode dashes (`–`, `—`) map to ASCII `-`, leading and trailing spaces are stripped, `.0` unit decimals collapse (`6.0mm` -> `6mm`), and a compact alphanumeric form bridges punctuation differences (`WD-40/400ML` -> `wd40400ml`). Keyword overlap weights `code` and `name` at 0.65 and full text (including `description`) at 0.35, plus a 0.15 boost for a direct substring hit in `code` or `name`. That keeps cross-product description mentions (such as `P-0028` mentioning "MCB 63A Curve C") below the product that actually owns the term (`P-0024`).

The combined score is:

`score = 0.60 * s_sem + 0.40 * s_kw + b_exact + b_both`

- **Weights (`0.60` semantic, `0.40` keyword):** Catalog users mix exact SKU lookups with plain-language descriptions ("rust loosener can", "hard hat with vents"). Tilting slightly toward semantic retrieval kept exact SKUs dominant while letting zero-overlap queries survive the noise floor.
- **Exact-match bonus (`b_exact`):** `+0.25` for an exact normalized SKU `code` match, `+0.15` for an exact normalized `name` match. Putting code ahead of name lets `P-0043` (`code="TORQMAX"`, real torque wrench) outrank legacy stub `P-0042` (`name="TORQMAX"`, no specification) without hardcoding product IDs.
- **Dual-hit bonus (`b_both`):** `+0.10` when both `s_sem >= 0.45` and `s_kw >= 0.25` fire on the same product, rewarding agreement between independent signals.
- **Unclamped score and two-gate auto-select:** The score is intentionally left unclamped (theoretical max 1.35) so clamping at 1.0 cannot erase the margin between two strong matches. A product auto-selects only when `top1.score >= 0.72` **and** either it is the sole hit or `top1.score - top2.score >= 0.08`. A hit enters the candidate pool if `score >= 0.35` or `s_kw >= 0.25`. That `0.35` floor came directly from measuring `bge-small-en-v1.5` on unrelated queries ("quantum teleportation toaster" scored raw cosine `0.535`, giving `0.60 * 0.535 = 0.321`).

**Trade-off accepted and when auto-select goes wrong:** Requiring both a high score and a 0.08 margin means queries like `"hex bolt m12 50"` (standard `P-0001` vs heavy-duty `P-0002`, margin `0.003`) and `"brass cable gland pg16"` (margin `0.053`) fall back to clarification rather than auto-selecting. I accepted extra clarification turns in exchange for 11/11 auto-select precision on the eval set and safe disambiguation on duplicate SKUs (`SW-2G-13A` vs `sw-2g-13a`, `MCB-63A-C` vs `MCB–63A–C`). Auto-select can still go wrong when a user asks for a variant that does not exist in the catalog and one existing item shares almost every token (for example, asking for a "stainless hex bolt m12 50" when only zinc-plated `P-0001` and galvanised `P-0002` exist, or typing a wrong SKU that happens to match a real legacy code).

## 2. Verifying `CatalogService`, Messy Data, and the 2,000-Character Cap

Before writing any tools, I inspected `catalog/service.py` line by line, scanned all 63 rows in `data/products.json`, and encoded every finding as an automated test in `tests/test_catalog_verification.py` (alongside SHA-256 checks confirming `catalog/service.py`, `data/products.json`, and `eval/queries.json` remain unmodified).

**Bugs and hazards found in `CatalogService`:**

1. **`category` filter is ignored in `search()`:** Lines 118-127 filter `rows` by `category` and log `len(rows)`, then ignore `rows` and call `self._index.lookup(query)` against the entire unfiltered catalog. Calling `svc.search("hex bolt", category="Plumbing")` returns Fasteners. `CatalogGateway` filters `all_products()` directly instead.
2. **`search_async()` is not genuinely non-blocking:** It runs `await asyncio.sleep(0)` and then calls synchronous `self.search()` on the event loop. Our search engine offloads both embedding and keyword work with `asyncio.to_thread` inside `asyncio.gather`.
3. **Infinite-loop hazard in `page_mode="legacy"`:** `_paginate` computes `page = min(offset // limit, pages - 1)`, clamping out-of-range offsets to the last page instead of returning `[]`. Any offset loop stops terminating. `CatalogGateway` pins `page_mode="strict"`.
4. **Mutable internal dict references:** `get_product()` and `all_products()` return direct references to internal row dicts. Mutating a returned dict corrupts subsequent lookups in the same process. `CatalogGateway` returns defensive copies on every call.
5. **Naive tokenization:** `_TOKEN = re.compile(r"[a-z0-9.]+")` misses `wd40` against `WD-40/400ML` and `6mm` against `6.0mm`, and its `startswith` bonus ranks stub `P-0042` above `P-0043`.

**Data quirks found in `data/products.json`:** trailing whitespace in `P-0011` (`"CBL-PVC-25 "`), Unicode en-dashes in `P-0024` (`"MCB–63A–C"`) colliding with ASCII `P-0023` (`"MCB-63A-C"`), case-only duplicate SKUs (`P-0030` `"SW-2G-13A"` vs `P-0031` `"sw-2g-13a"`), identical display names on `P-0017` and `P-0018` (`"Cable Gland PG16"`, Nylon vs Brass only in `description`), swapped `name`/`code` on `P-0055` (`WD-40/400ML`), split categories (`"Electrical"` vs `"Electricals"`), legacy leading-zero IDs (`"0090012"`, `"0090013"`), `null` prices (`P-0053`, `0090012`), `null` stock on discontinued `P-0008`, zero stock on `P-0028`, and a ~3,500-character duplicated description on `P-0061` (`Gate Valve 50mm`).

**What I dropped to stay under 2,000 characters:** `P-0061` exceeds 2,000 characters by itself, and 5-candidate clarification responses can also overflow. `CatalogGateway.enforce_tool_char_budget()` deduplicates repeated sentences first (cutting `P-0061` nearly in half with zero information loss), then progressively truncates only free-text `description` fields with an explicit `... [truncated]` marker while always preserving structured fields (`id`, `code`, `name`, `price`, `currency`, `uom`, `stock`, `status`). During TDD, `test_tools.py` caught a real budget bug: repeating descriptions in both `clarification_prompt` and `candidates` pushed a 5-item response over 2,000 chars and stripped descriptions to empty strings, hiding Nylon vs Brass on `Cable Gland PG16`. Keeping `clarification_prompt` compact and capping candidate descriptions at 90 chars brought the payload to 1,686 chars with both material notes intact.

## 3. Evaluation Results (`eval/queries.json`)

Reproducible with `python eval/run_eval.py` (offline, zero API keys required).

- **Untouched `CatalogService.search()` baseline:** **10/20** (50.0%). Failed: `'armoured cable 6mm'`, `'TORQMAX'`, `'wd40'`, `'elcb'`, `'hard hat with vents'`, `'rust loosener can'`, `'disposable hand protection'`, `'fluorescent worker jacket'`, `'spike arrestor for switchboard'`, `'dynabolt'`.
- **Hybrid Run 1 (before tuning — `0.35` semantic / `0.65` keyword):** **14/20** (70.0%), auto-select 11/11. Failed (6): `'elcb'` (None), `'hard hat with vents'` (None), `'disposable hand protection'` (`P-0029`), `'fluorescent worker jacket'` (None), `'spike arrestor for switchboard'` (None), `'dynabolt'` (None).
- **Hybrid Run 2 (after one change — `0.60` semantic / `0.40` keyword):** **17/20** (85.0%), auto-select 11/11.
  - **Improved (3):** `'elcb'` (`None` -> `P-0026`), `'hard hat with vents'` (`None` -> `P-0049`), `'spike arrestor for switchboard'` (`None` -> `P-0029`).
  - **Regressed (0):** none.
  - **Still failing (3):**
    1. `'disposable hand protection'` (expected `P-0050`, got `P-0029` Surge Protection Device): matching the single generic word `"protection"` (`kw=0.33`) combined with BGE's near-noise cosine (`0.56 >= 0.45`) triggered `dual_hit_bonus (+0.10)`, beating `P-0050`'s stronger `0.661` semantic score.
    2. `'fluorescent worker jacket'` (expected `P-0052` High Visibility Vest, got `P-0050` Nitrile Gloves): BGE scored `0.614` vs `0.613` (margin `0.001`); `P-0052` is ranked #2 in the clarification list.
    3. `'dynabolt'` (expected `P-0007` Anchor Bolt, got `P-0009` Hex Bolt M16): regional brand-generic outside `bge-small-en-v1.5`'s compact vocabulary; returns `needs_clarification` rather than falsely auto-selecting.

## 4. Guarding `add_to_shortlist` Against Invented `product_id`s

Two runtime checks sit inside `add_to_shortlist`:

1. **Catalog existence:** `CatalogGateway.get_product(product_id)` rejects non-existent IDs (`P-9999` -> `product_not_found`).
2. **Session grounding:** `AgentState` tracks `seen_product_ids` (populated whenever `search_products`, `get_product_details`, or `load_category_info` returns products), `selected_product`, and existing `shortlist` entries. Calling `add_to_shortlist("P-0001", 2)` on a real catalog ID that was never retrieved in the current session fails with `ungrounded_product_id`.

**The remaining hole:** Because `get_product_details` accepts an explicit `product_id` (so a user who already knows an ID can inspect it directly) and appends found IDs to `seen_product_ids`, a confused model could still guess `"P-0001"`, call `get_product_details("P-0001")` first to bring it into `seen_product_ids`, and then call `add_to_shortlist("P-0001")`. Fully closing that requires either distinguishing user-typed IDs from model-generated IDs before grounding, or inserting a LangGraph `interrupt()` confirmation step before shortlist writes.

## 5. One Improvement With More Time

I would calibrate semantic similarity against the embedding model's empirical noise floor (rescaling BGE cosine above ~0.53 onto `[0, 1]`) and weight keyword overlap by inverse document frequency (IDF). Together those fix the exact failure mechanism on `'disposable hand protection'` — stopping generic catalog tokens like `"protection"` plus background cosine noise from firing `dual_hit_bonus` — while making `semantic_hit_floor` and `min_result_score` portable across embedding models without manual re-tuning.
