"""Application and scoring configuration loaded strictly from environment."""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class ScoringConfig:
    """Tunable parameters for HybridSearchEngine.

    Keep all scoring knobs in one immutable config so eval/run_eval.py can
    compare Run 1 vs Run 2 cleanly by changing a single parameter.
    """

    semantic_weight: float = 0.60
    keyword_weight: float = 0.40
    exact_code_bonus: float = 0.25
    exact_name_bonus: float = 0.15
    dual_hit_bonus: float = 0.10
    semantic_hit_floor: float = 0.45
    keyword_hit_floor: float = 0.25
    min_result_score: float = 0.35
    auto_select_threshold: float = 0.72
    min_confidence_margin: float = 0.08


@dataclass(frozen=True)
class Settings:
    """Runtime settings read from environment variables (never hardcoded secrets)."""

    llm_provider: str
    openai_model: str
    gemini_model: str
    ollama_model: str
    embedding_model: str
    max_tool_output_chars: int = 2000
    max_model_calls_per_turn: int = 12


def load_settings() -> Settings:
    return Settings(
        llm_provider=os.getenv("LLM_PROVIDER", "openai").strip().lower(),
        openai_model=os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip(),
        ollama_model=os.getenv("OLLAMA_MODEL", "llama3.2").strip(),
        embedding_model=os.getenv("EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5").strip(),
    )
