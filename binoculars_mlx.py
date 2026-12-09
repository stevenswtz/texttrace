"""Apple Silicon MLX Binoculars Dual-Model Zero-Shot AI Text Detector.

Implements the exact Binoculars score (Hans et al., ICML 2024):
    B(x) = log_PPL_observer(x) / log_X-PPL(observer, performer)(x)

Uses a matched Base (observer) + Instruct (performer) 4-bit MLX pair
(mlx-community/Qwen2.5-3B-4bit + mlx-community/Qwen2.5-3B-Instruct-4bit).

Why this beats single-model perplexity:
  - Technical / biomedical / legal human jargon raises BOTH Base and Instruct PPL,
    so taking their ratio cancels out topic/domain shift!
  - Plain-style, anti-cliché frontier AI still has a markedly lower Base/Instruct
    cross-perplexity ratio than real human writing, across English AND Chinese.
"""
from __future__ import annotations

from importlib.util import find_spec
import math
import os
import re
import threading
from time import perf_counter
from typing import Any

OBSERVER_REPO = os.environ.get("TEXTTRACE_BINOCULARS_BASE", "mlx-community/Qwen2.5-3B-4bit")
PERFORMER_REPO = os.environ.get("TEXTTRACE_BINOCULARS_INSTRUCT", "mlx-community/Qwen2.5-3B-Instruct-4bit")

_LOCK = threading.Lock()
_MODELS: tuple[Any, Any, Any] | None = None
_REF_HEADING_RE = re.compile(r"(?im)^\s*(?:references|bibliography|works cited)\s*:?\s*$")


def _strip_references(text: str) -> str:
    m = _REF_HEADING_RE.search(text)
    if m and m.start() >= 200:
        return text[: m.start()].strip()
    return text.strip()


def _is_cached(repo_id: str) -> bool:
    from pathlib import Path
    hub_dir = Path.home() / ".cache" / "huggingface" / "hub" / f"models--{repo_id.replace('/', '--')}"
    return hub_dir.is_dir() and any(hub_dir.rglob("*.safetensors"))


def binoculars_available() -> bool:
    if find_spec("mlx") is None or find_spec("mlx_lm") is None:
        return False
    return _is_cached(OBSERVER_REPO) and _is_cached(PERFORMER_REPO)


def ensure_models_loaded():
    global _MODELS
    with _LOCK:
        if _MODELS is not None:
            return _MODELS
        from mlx_lm import load as mlx_load
        obs_model, tokenizer = mlx_load(OBSERVER_REPO)
        perf_model, _ = mlx_load(PERFORMER_REPO)
        _MODELS = (obs_model, perf_model, tokenizer)
        return _MODELS


def compute_binoculars(text: str, *, max_tokens: int = 384) -> dict[str, Any]:
    """Compute exact Binoculars score: mean_NLL(observer) / mean_cross_entropy(performer -> observer)."""
    import mlx.core as mx

    t0 = perf_counter()
    clean = _strip_references(text or "")
    obs_model, perf_model, tokenizer = ensure_models_loaded()
    ids = tokenizer.encode(clean)
    if len(ids) > max_tokens:
        ids = ids[:max_tokens]
    if len(ids) < 10:
        raise ValueError("Text too short for Binoculars dual-model analysis (need >= 10 tokens).")

    with _LOCK:
        inp = mx.array([ids[:-1]])
        tgt = mx.array(ids[1:])

        obs_logits = obs_model(inp)[0].astype(mx.float32)
        obs_log_probs = obs_logits - mx.logsumexp(obs_logits, axis=-1, keepdims=True)
        # Perplexity of observer (mean NLL of actual tokens)
        obs_nll = -mx.mean(obs_log_probs[mx.arange(len(ids) - 1), tgt])

        perf_logits = perf_model(inp)[0].astype(mx.float32)
        perf_log_probs = perf_logits - mx.logsumexp(perf_logits, axis=-1, keepdims=True)
        perf_probs = mx.exp(perf_log_probs)

        # Cross-perplexity: H(p_performer, p_observer) = -sum_v p_perf(v) * log p_obs(v)
        x_ce = -mx.mean(mx.sum(perf_probs * obs_log_probs, axis=-1))

        mx.eval(obs_nll, x_ce)
        ppl_val = float(obs_nll.item())
        xppl_val = float(x_ce.item())
        bino_score = ppl_val / max(xppl_val, 1e-6)

        del inp, tgt, obs_logits, obs_log_probs, perf_logits, perf_log_probs, perf_probs, obs_nll, x_ce
        if hasattr(mx, "clear_cache"):
            mx.clear_cache()

    # Lower Binoculars score => MORE AI-like!
    # Empirically calibrated for Qwen2.5-3B Base/Instruct 4-bit:
    #   AI prose (including plain-style anti-cliché AI): bino 1.00 – 1.23
    #   Human prose (casual, tech, HK ESL):              bino 1.27 – 1.40+
    ai_prob = 1.0 / (1.0 + math.exp(18.0 * (bino_score - 1.250)))
    return {
        "binoculars_score": round(bino_score, 4),
        "observer_nll": round(ppl_val, 4),
        "cross_entropy": round(xppl_val, 4),
        "perplexity": round(math.exp(min(ppl_val, 20.0)), 2),
        "ai_prob": round(max(0.01, min(0.99, ai_prob)), 4),
        "tokens": len(ids),
        "mlx_ms": round((perf_counter() - t0) * 1000.0, 1),
    }


def classify_binoculars_hybrid(text: str, *, mode: str = "strict") -> dict[str, Any]:
    """Fuse Binoculars Dual-Model Cross-Perplexity with V7.1 / CJK v1.0."""
    import v7_detector

    clean = _strip_references(text or "")
    base_res = v7_detector.classify_v7(v7_detector.load_v7(), clean, mode=mode)
    base_score = base_res.get("score")

    sig = compute_binoculars(clean)
    bino_p = sig["ai_prob"]

    if isinstance(base_score, (int, float)):
        # Equal-footing fusion of dual-model Binoculars (zero-shot) + V7.1/CJK (lexical/stylometric)
        # When Binoculars is strongly confident either way (>0.82 AI or <0.18 Human), give it 65% weight.
        if bino_p >= 0.82 or bino_p <= 0.18:
            score = 0.35 * float(base_score) + 0.65 * bino_p
        else:
            score = 0.50 * float(base_score) + 0.50 * bino_p
    else:
        score = bino_p

    high_cut = {"strict": 0.72, "balanced": 0.62, "sensitive": 0.50, "high_recall": 0.38}.get(mode, 0.72)
    low_cut = 0.38

    if score >= high_cut:
        label = "AI-like"
    elif score <= low_cut:
        label = "Human-like"
    else:
        label = "Uncertain"

    channels = dict(base_res.get("channels") or {})
    channels["binoculars_dual_mlx"] = round(bino_p, 4)

    return {
        "result": label,
        "score": round(score, 6),
        "threshold_high": high_cut,
        "threshold_low": low_cut,
        "mode": mode,
        "model_version": "texttrace-binoculars-qwen2.5-3b-hybrid",
        "binoculars_score": sig["binoculars_score"],
        "perplexity": sig["perplexity"],
        "mlx_ms": sig["mlx_ms"],
        "channels": channels,
    }
