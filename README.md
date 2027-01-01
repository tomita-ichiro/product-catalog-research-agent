# Product Catalog Research Agent

An async LangChain (`1.0.4`) + LangGraph (`1.0.3`) research agent for querying a messy 63-product industrial hardware catalog, handling ambiguous searches through tool-owned clarification, and managing a multi-turn purchase shortlist with custom state reducers.

## What It Does

- **Hybrid Search (`src/services/hybrid_search.py`, `src/services/semantic_index.py`):** Concurrently combines local ONNX dense embeddings (`fastembed` `BAAI/bge-small-en-v1.5`) and normalized, field-weighted keyword/SKU matching. Auto-selects only when both confidence and top-1 vs top-2 margin clear their gates; otherwise returns top 5 choices with `status: "needs_clarification"`.
- **Defensive Catalog Adapter (`src/services/catalog_gateway.py`):** Wraps the untouched `CatalogService` to work around its broken `category` filter, mutable shared row dicts, legacy pagination clamp, dirty ERP records, and the 2,000-character tool output ceiling.
- **Custom State & Reducer (`src/state.py`):** Implements `AgentState` with `add_shortlist_items` (appends items, merges matching IDs by summing quantities, supports a replace/clear signal) plus session-grounded `seen_product_ids`.
- **4 Required Tools + Progressive Disclosure Bonus (`src/tools.py`):**
  - `search_products` (genuinely async)
  - `get_product_details`
  - `add_to_shortlist`
  - `get_shortlist` (reads `InjectedState` only, never calls `CatalogService`)
  - `load_category_info` (Bonus A: progressive disclosure from a compact category summary in the system prompt, also flagging `Electrical` vs `Electricals` naming drift)
- **Model-Wrapping Middleware (`src/middleware.py`, `src/agent.py`):** Built with `langchain.agents.create_agent` and `CatalogAgentMiddleware` (`wrap_model_call` + `awrap_model_call`) for runtime state injection, `[CLARIFICATION LOCK]` enforcement, latency telemetry, and a per-turn loop guard.

## Project Structure

```text
├── catalog/                     # Untouched starter kit (do not edit)
├── data/                        # Untouched starter kit (do not edit)
├── eval/
│   ├── queries.json             # Untouched starter kit 20 eval queries
│   └── run_eval.py              # Reproducible baseline vs Run 1 vs Run 2 evaluator
├── src/
│   ├── config.py                # Env-only settings & ScoringConfig
│   ├── state.py                 # AgentState & add_shortlist_items custom reducer
│   ├── tools.py                 # 4 required tools + load_category_info (Bonus A)
│   ├── middleware.py            # CatalogAgentMiddleware (sync + async model wrapper)
│   ├── agent.py                 # create_agent wiring, system prompt, async CLI
│   └── services/
│       ├── catalog_gateway.py   # Defensive adapter, text cleaning, 2,000-char cap
│       ├── semantic_index.py    # SemanticRetriever seam (FastEmbed + offline stub)
│       └── hybrid_search.py     # Hybrid scoring formula & two-gate decision engine
├── tests/                       # 66 offline automated tests (zero API keys needed)
├── demo/
│   ├── run_demos.py             # Live demo transcript recorder
│   ├── transcript_1_ambiguous.md
│   ├── transcript_2_shortlist.md
│   └── transcript_3_error_cases.md
├── WRITEUP.md                   # 1-2 page engineering write-up (no diagrams)
├── requirements.txt             # Pinned langchain==1.0.4, langgraph==1.0.3
└── .env.example                 # Environment variable template (zero secrets)
```

## Setup (Fresh Clone)

Requires **Python 3.12** (Python 3.10–3.12 supported).

```bash
git clone https://github.com/tomita-ichiro/product-catalog-research-agent.git
cd product-catalog-research-agent

# Using standard python venv + pip
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# macOS / Linux:      source .venv/bin/activate
pip install -r requirements.txt
```

_(Alternative with `uv`: `uv venv --python 3.12 && uv pip install -r requirements.txt`.)_

## How to Run

### 1. Run the Offline Test Suite (No API Key Required)

```bash
pytest -v
```

Verifies untouched starter-kit checksums, `CatalogService` bug proofs, `CatalogGateway`, `add_shortlist_items` reducer, hybrid scoring, all 5 tools (including 2,000-char truncation on `P-0061` and session grounding), and end-to-end `create_agent` + middleware execution (**66 tests**).

### 2. Run the 20-Query Evaluation Harness (No API Key Required)

```bash
python eval/run_eval.py
```

Downloads `BAAI/bge-small-en-v1.5` (~67 MB ONNX) once on first run, then prints the `CatalogService` baseline (`10/20`), Hybrid Run 1 (`14/20`), Hybrid Run 2 (`17/20`), per-query diff, exact failing query names, and edge-case probes.

### 3. Run the Live Interactive Agent CLI

Copy `.env.example` to `.env` and add an API key for your chosen provider:

```bash
cp .env.example .env
```

- **OpenAI (default):** set `LLM_PROVIDER=openai`, `OPENAI_API_KEY=...`, `OPENAI_MODEL=gpt-4o-mini`
- **Google Gemini:** set `LLM_PROVIDER=gemini`, `GOOGLE_API_KEY=...`, `GEMINI_MODEL=gemini-3.5-flash-lite`
- **Ollama (local):** install `langchain-ollama`, set `LLM_PROVIDER=ollama`, `OLLAMA_MODEL=llama3.2`

Start the interactive CLI:

```bash
python -m src.agent
```

### 4. View or Re-record the 3 Demo Transcripts

Saved live transcripts (recorded with `gemini-3.5-flash-lite` and `fastembed`) are in `demo/`:

- [`demo/transcript_1_ambiguous.md`](demo/transcript_1_ambiguous.md) — ambiguous search (`Cable Gland PG16`) -> clarification -> `get_product_details`
- [`demo/transcript_2_shortlist.md`](demo/transcript_2_shortlist.md) — multi-turn shortlist with merged quantities and running total (`MYR 27.25`)
- [`demo/transcript_3_error_cases.md`](demo/transcript_3_error_cases.md) — error handling (`P-9999`, `-3` qty, `price: null`) + Bonus A (`load_category_info`)

To regenerate them live with your configured `.env`:

```bash
python demo/run_demos.py
```

## Write-Up

See [`WRITEUP.md`](WRITEUP.md) for the scoring formula design, `CatalogService` verification findings, before/after evaluation analysis, `product_id` grounding analysis, and next-step improvements.
