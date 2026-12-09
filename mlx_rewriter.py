"""In-process Apple Silicon MLX local rewriter sharing the cached Qwen3-4B model.

Zero external daemon needed on Apple Silicon Macs: reuses the cached MLX model
from v9_perplexity, disables chain-of-thought (<think>) output, and generates
natural bilingual (English + Chinese/Cantonese) human rewrites cleanly.
"""
from __future__ import annotations

import re

from v9_perplexity import _LOCK, _get_mlx_model, v9_available


class DirectMLXProvider:
    name = "Qwen3-4B (Apple Silicon MLX)"

    def availability(self) -> str | None:
        if not v9_available():
            return "MLX or local Qwen3-4B model files not available on this machine."
        return None

    def generate(self, instruction: str, passage: str, *, temperature: float = 0.90, max_tokens: int = 512) -> str:
        from mlx_lm import generate as mlx_generate
        from mlx_lm.sample_utils import make_logits_processors, make_sampler

        model, tokenizer, _ = _get_mlx_model()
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
        # Strip any accidental <think>...</think> blocks or surrounding quotes
        cleaned = re.sub(r"<think>[\s\S]*?</think>", "", out or "").strip()
        cleaned = cleaned.strip('"').strip("“”").strip()
        return cleaned
