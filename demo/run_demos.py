"""Run and save the 3 required Section 7 live demo transcripts (+ Bonus A showcase).

Generates:
- demo/transcript_1_ambiguous.md   (ambiguous search -> tool-owned clarification -> selection)
- demo/transcript_2_shortlist.md   (multi-turn shortlist with merged quantities & running total)
- demo/transcript_3_error_cases.md (graceful errors: not found, invalid qty, null price + progressive disclosure)

Requires a configured LLM provider in `.env` (OPENAI_API_KEY, GOOGLE_API_KEY, or Ollama).
Never logs or writes any API keys or environment variables.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
import sys
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.agent import CatalogAgentApp, build_catalog_agent

DEMO_DIR = REPO_ROOT / "demo"


def _extract_text(content: Any) -> str:
    """Render both OpenAI string content and Gemini structured block lists cleanly."""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = [
            str(block.get("text", ""))
            if isinstance(block, dict)
            else str(block)
            for block in content
        ]
        return "\n".join(p.strip() for p in parts if p and p.strip())
    return str(content).strip()


def _render_new_messages(messages: list[Any], start_index: int) -> list[str]:
    lines: list[str] = []
    for msg in messages[start_index:]:
        if isinstance(msg, HumanMessage):
            lines.append(f"**User:** {_extract_text(msg.content)}\n")
        elif isinstance(msg, AIMessage):
            if msg.tool_calls:
                for call in msg.tool_calls:
                    lines.append(f"> **Tool Call:** `{call['name']}({call['args']})`")
            text = _extract_text(msg.content)
            if text:
                lines.append(f"\n**Agent:**\n{text}\n")
        elif isinstance(msg, ToolMessage):
            content_str = _extract_text(msg.content)
            lines.append(
                f"> **Tool Result (`{msg.name or 'tool'}`, {len(content_str)} chars <= 2000):**\n"
                f"```json\n{content_str}\n```\n"
            )
    return lines


async def run_scenario(
    app: CatalogAgentApp,
    *,
    filename: str,
    title: str,
    description: str,
    thread_id: str,
    turns: list[str],
) -> Path:
    lines: list[str] = [
        f"# {title}\n",
        f"{description}\n",
        "---\n",
    ]
    seen_msg_count = 0
    seen_metric_count = len(app.middleware.metrics)
    final_state: dict[str, Any] = {}

    for turn_idx, user_text in enumerate(turns, start=1):
        lines.append(f"## Turn {turn_idx}\n")
        final_state = await app.ask(user_text, thread_id=thread_id)
        messages = final_state.get("messages") or []
        lines.extend(_render_new_messages(messages, seen_msg_count))
        seen_msg_count = len(messages)

        new_metrics = app.middleware.metrics[seen_metric_count:]
        seen_metric_count = len(app.middleware.metrics)
        if new_metrics:
            summary = ", ".join(
                f"step {m.step} ({m.mode}, {m.latency_ms}ms, "
                f"clarification_locked={m.clarification_locked})"
                for m in new_metrics
            )
            lines.append(f"_Middleware telemetry: {summary}_\n")
        await asyncio.sleep(1.5)

    lines.append("---\n")
    lines.append("## Final Agent State Snapshot\n")
    selected = final_state.get("selected_product")
    selected_label = (
        f"{selected['id']} — {selected['name']}"
        if isinstance(selected, dict) and selected.get("id")
        else "None"
    )
    lines.append(f"- **selected_product:** `{selected_label}`")
    lines.append(f"- **seen_product_ids:** `{final_state.get('seen_product_ids') or []}`")
    lines.append(f"- **shortlist:** `{final_state.get('shortlist') or []}`\n")

    output_path = DEMO_DIR / filename
    output_path.write_text("\n".join(lines), encoding="utf-8")
    return output_path


async def main() -> None:
    app = build_catalog_agent()

    scenarios = [
        (
            "transcript_1_ambiguous.md",
            "Demo 1: Ambiguous Search -> Tool-Owned Clarification -> Product Details",
            "Demonstrates identical-name catalog disambiguation (`Cable Gland PG16`, Nylon vs Brass), "
            "middleware `[CLARIFICATION LOCK]`, and follow-up `get_product_details` selection.",
            "demo-1-ambiguous",
            [
                "I need a Cable Gland PG16",
                "Let's go with P-0018 (the brass one)",
            ],
        ),
        (
            "transcript_2_shortlist.md",
            "Demo 2: Multi-Turn Shortlist State & Quantity Merging",
            "Demonstrates state persistence across turns via MemorySaver, merging quantities by ID "
            "through the custom `add_shortlist_items` reducer, and reading the running total from "
            "state via `get_shortlist`.",
            "demo-2-shortlist",
            [
                "Find CBL-PVC-25 and add 2 to my shortlist",
                "Also find FST-HB-M12X50 and add 10 of those",
                "Actually add 3 more of P-0011 to my shortlist",
                "Show my shortlist and running total",
            ],
        ),
        (
            "transcript_3_error_cases.md",
            "Demo 3: Graceful Error Handling & Progressive Disclosure Bonus",
            "Demonstrates handling non-existent product IDs (`P-9999`), invalid quantities (`-3`), "
            "unpriced catalog items (`P-0053`, `price: null`), and Bonus A (`load_category_info` "
            "flagging `Electrical` vs `Electricals` naming drift).",
            "demo-3-errors",
            [
                "Can you get details for product P-9999?",
                "Search for steel toe boots size 7",
                "Add -3 of P-0053 to my shortlist",
                "Okay add 2 of P-0053 instead and show my shortlist",
                "What products are in the Electrical category?",
            ],
        ),
    ]

    for filename, title, desc, thread_id, turns in scenarios:
        print(f"Running {filename} ...")
        path = await run_scenario(
            app,
            filename=filename,
            title=title,
            description=desc,
            thread_id=thread_id,
            turns=turns,
        )
        print(f"  Saved -> {path.relative_to(REPO_ROOT)}")

    print("\nAll 3 live demo transcripts generated successfully!")


if __name__ == "__main__":
    asyncio.run(main())