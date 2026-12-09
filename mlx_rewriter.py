"""In-process Apple Silicon MLX local rewriter with automatic Humanizer LoRA loading.

Zero external daemon needed on Apple Silicon Macs:
  - Automatically loads models/humanizer_lora/ (TextTrace Open Humanizer LoRA, Apache-2.0)
    when present, otherwise falls back to the base Qwen3-4B MLX model.
  - Disables chain-of-thought (<think>) output and applies high-diversity sampling.
"""
from __future__ import annotations

from pathlib import Path
import re
import threading
from typing import Any

from v9_perplexity import _LOCK, _get_mlx_model, resolve_mlx_model_path, v9_available

ROOT = Path(__file__).resolve().parent
LORA_DIR = ROOT / "models" / "humanizer_lora"

_LORA_LOCK = threading.Lock()
_CACHED_LORA: tuple[Any, Any] | None = None


def lora_available() -> bool:
    return v9_available() and (LORA_DIR / "adapters.safetensors").is_file()


def _get_rewriter_model() -> tuple[Any, Any, bool]:
    """Return (model, tokenizer, using_lora)."""
    global _CACHED_LORA
    if lora_available():
        with _LORA_LOCK:
            if _CACHED_LORA is None:
                from mlx_lm import load as mlx_load
                model_path = resolve_mlx_model_path()
                _CACHED_LORA = mlx_load(model_path, adapter_path=str(LORA_DIR))
            return _CACHED_LORA[0], _CACHED_LORA[1], True
    model, tokenizer, _ = _get_mlx_model()
    return model, tokenizer, False


class DirectMLXProvider:
    @property
    def name(self) -> str:
        return (
            "TextTrace Open Humanizer LoRA (Qwen3-4B MLX)"
            if lora_available()
            else "Qwen3-4B (Apple Silicon MLX)"
        )

    def availability(self) -> str | None:
        if not v9_available():
            return "MLX or local Qwen3-4B model files not available on this machine."
        return None

    def generate(self, instruction: str, passage: str, *, temperature: float = 0.88, max_tokens: int = 512) -> str:
        from mlx_lm import generate as mlx_generate
        from mlx_lm.sample_utils import make_logits_processors, make_sampler

        model, tokenizer, _ = _get_rewriter_model()
        messages = [
            {"role": "system", "content": instruction},
            {"role": "user", "content": f"{passage}\n/no_think"},
        ]
        if hasattr(tokenizer, "apply_chat_template"):
            try:
                prompt = tokenizer.apply_chat_template(
                    messages, tokenize=False, add_generation_prompt=True, enable_thinking=False
                )
            except TypeError:
                prompt = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        else:
            prompt = f"System: {instruction}\nUser: {passage}\nAssistant:"

        sampler = make_sampler(temp=temperature, top_p=0.95, min_p=0.04)
        logits_processors = make_logits_processors(repetition_penalty=1.12, repetition_context_size=48)
        with _LOCK:
            out = mlx_generate(
                model,
                tokenizer,
                prompt=prompt,
                max_tokens=max_tokens,
                sampler=sampler,
                logits_processors=logits_processors,
                verbose=False,
            )
        cleaned = re.sub(r"<think>[\s\S]*?</think>", "", out or "").strip()
        cleaned = cleaned.strip('"').strip("“”").strip()
        return cleaned
