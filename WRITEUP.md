# Technical Write-Up: Product Catalog Research Agent

## 1. Hybrid Scoring Formula and Auto-Select Trade-Offs

Each search runs two retrieval paths concurrently via `asyncio.gather`: local ONNX embeddings (`fastembed` `BAAI/bge-small-en-v1.5`, using `passage_embed` and `query_embed` offloaded via `asyncio.to_thread`) and a normalized, field-weighted keyword scorer over `code`, `name`, and `description`.

Text is normalized in memory without touching `data/products.json`: Unicode dashes (`–`, `—`) map to ASCII `-`, whitespace is stripped, `.0` decimals collapse (`6.0mm` -> `6mm`), and a compact alphanumeric form bridges punctuation (`WD-40/400ML` -> `wd40400ml`). Keyword overlap weights `code` and `name` at 0.65 and full text at 0.35, plus a 0.15 direct-substring boost in `code`/`name`, keeping cross-product description mentions (like `P-0028` mentioning "MCB 63A Curve C") below the product that owns the term (`P-0024`).

`score = 0.60 * s_sem + 0.40 * s_kw + b_exact + b_both`

- **Weights (`0.60` semantic, `0.40` keyword):** Users mix exact SKUs with plain-language needs ("rust loosener can", "hard hat with vents"). Leaning slightly toward semantic kept exact SKUs dominant while letting zero-overlap queries pass the noise floor.
- **Exact-match bonus (`b_exact`):** `+0.25` for exact normalized SKU `code`, `+0.15` for exact normalized `name`. Weighting code above name lets `P-0043` (`code="TORQMAX"`, real torque wrench) beat legacy stub `P-0042` (`name="TORQMAX"`, no spec) without hardcoding IDs.
- **Dual-hit bonus (`b_both`):** `+0.10` when `s_sem >= 0.45` and `s_kw >= 0.25` both fire.
- **Unclamped score and two-gate auto-select:** Scores stay unclamped (max 1.35) so clamping at 1.0 never collapses the gap between strong hits. Auto-select requires `top1.score >= 0.72` **and** (`len(hits) == 1` or `top1.score - top2.score >= 0.08`). Candidates enter the pool when `score >= 0.35` or `s_kw >= 0.25`; the `0.35` floor came from measuring BGE's noise floor on unrelated queries ("quantum teleportation toaster" scored raw cosine `0.535`, giving `0.60 * 0.535 = 0.321`).

**Trade-off and failure cases:** The 0.08 margin sends close pairs like `"hex bolt m12 50"` (`P-0001` vs `P-0002`, margin `0.003`) and `"brass cable gland pg16"` (margin `0.053`) to clarification. I accepted extra clarification turns for 11/11 auto-select precision and safe disambiguation on duplicate SKUs (`SW-2G-13A`/`sw-2g-13a`, `MCB-63A-C`/`MCB–63A–C`). Auto-select still goes wrong when a user requests an out-of-catalog variant whose tokens overlap one existing item (e.g., "stainless hex bolt m12 50" when only zinc and galvanised exist) or mistypes a SKU into another valid legacy code.

## 2. Verifying `CatalogService`, Dirty Data, and the 2,000-Character Cap

I read `catalog/service.py` line by line, inspected all 63 rows in `data/products.json`, and captured every finding as executable tests in `tests/test_catalog_verification.py` (with SHA-256 guards proving starter-kit files are untouched).

**Verified `CatalogService` bugs and hazards:**

1. **`category` filter ignored in `search()` (L118-127):** Filters `rows` and logs `len(rows)`, then discards `rows` and searches all rows (`svc.search("hex bolt", category="Plumbing")` returns Fasteners). `CatalogGateway` filters `all_products()` directly.
2. **`search_async()` blocks the loop (L130-140):** Runs `await asyncio.sleep(0)` then synchronous `self.search()`. Our search offloads both paths via `asyncio.to_thread` inside `asyncio.gather`.
3. **Infinite-loop trap in `page_mode="legacy"` (L163-174):** Clamps out-of-range offsets to the last page instead of returning `[]`. `CatalogGateway` pins `page_mode="strict"`.
4. **Mutable internal dicts (L150, L158):** `get_product()` and `all_products()` leak live references; mutating a returned row corrupts future lookups. `CatalogGateway` returns defensive copies.
5. **Naive tokenization:** `_TOKEN = re.compile(r"[a-z0-9.]+")` misses `wd40` vs `WD-40/400ML` and `6mm` vs `6.0mm`, and its `startswith` bonus ranks stub `P-0042` above `P-0043`.

**Data quirks in `data/products.json`:** trailing space in `P-0011` (`"CBL-PVC-25 "`), en-dashes in `P-0024` (`"MCB–63A–C"`) colliding with `P-0023`, case-only duplicate SKUs (`P-0030`/`P-0031`), identical names on `P-0017`/`P-0018` (`Cable Gland PG16`, Nylon vs Brass only in `description`), swapped `name`/`code` on `P-0055`, split categories (`Electrical`/`Electricals`), leading-zero IDs (`0090012`, `0090013`), `null` prices (`P-0053`, `0090012`), `null`/`0` stock (`P-0008`, `P-0028`), and a ~3,500-char duplicated description on `P-0061`.

**2,000-character budget policy:** `enforce_tool_char_budget()` deduplicates repeated sentences first (halving `P-0061` with zero information loss), then progressively truncates only `description` (`... [truncated]`) while preserving `id`, `code`, `name`, `price`, `currency`, `uom`, `stock`, and `status`. During TDD, `test_tools.py` caught our first clarification payload overflowing 2,000 chars because descriptions appeared in both `clarification_prompt` and `candidates`, wiping Nylon vs Brass; keeping `clarification_prompt` concise and capping candidate descriptions at 90 chars cut it to 1,686 chars with both intact.

## 3. Evaluation Results (`eval/queries.json`)

Reproducible offline with `python eval/run_eval.py`:

- **Baseline `CatalogService.search()`:** **10/20** (50%). Failed: `'armoured cable 6mm'`, `'TORQMAX'`, `'wd40'`, `'elcb'`, `'hard hat with vents'`, `'rust loosener can'`, `'disposable hand protection'`, `'fluorescent worker jacket'`, `'spike arrestor for switchboard'`, `'dynabolt'`.
- **Hybrid Run 1 (`0.35` sem / `0.65` kw):** **14/20** (70%, auto-select 11/11). Failed (6): `'elcb'` (None), `'hard hat with vents'` (None), `'disposable hand protection'` (`P-0029`), `'fluorescent worker jacket'` (None), `'spike arrestor for switchboard'` (None), `'dynabolt'` (None).
- **Hybrid Run 2 (`0.60` sem / `0.40` kw — one change):** **17/20** (85%, auto-select 11/11).
  - **Improved (3):** `'elcb'` -> `P-0026`, `'hard hat with vents'` -> `P-0049`, `'spike arrestor for switchboard'` -> `P-0029`. **Regressed (0).**
  - **Still failing (3):** `'disposable hand protection'` (got `P-0029`: generic token `"protection"`, `kw=0.33`, plus BGE near-noise cosine `0.56` triggered `dual_hit_bonus`, beating `P-0050`'s `0.661` semantic match); `'fluorescent worker jacket'` (`P-0050` beat `P-0052` by `0.001`; `P-0052` is #2 in clarification); `'dynabolt'` (got `P-0009`: regional brand-generic outside compact BGE, safely routed to clarification).

## 4. Guarding `add_to_shortlist` Against Invented `product_id`s

`add_to_shortlist` enforces two runtime checks: catalog existence (`P-9999` -> `product_not_found`) and session grounding via `AgentState.seen_product_ids` + `selected_product` + existing `shortlist` (real ID `"P-0001"` is rejected with `ungrounded_product_id` if never returned by a catalog tool in the session).

**Remaining hole:** `get_product_details` intentionally accepts an explicit `product_id` and records found IDs in `seen_product_ids`. A confused model could still guess `"P-0001"`, call `get_product_details("P-0001")` to launder it into state, and then shortlist it. Closing that fully requires distinguishing user-typed IDs from model-generated IDs or adding a LangGraph `interrupt()` confirmation before shortlist writes.

## 5. One Improvement With More Time

Calibrating semantic cosine against the embedding model's empirical noise floor (rescaling BGE above ~0.53 onto `[0, 1]`) combined with IDF-weighted keyword overlap. That directly fixes `'disposable hand protection'` by stopping generic tokens like `"protection"` plus background cosine noise from firing `dual_hit_bonus`, and makes thresholds portable across embedding models.
