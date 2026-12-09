"""TextTrace V9 Deep Scan: Zero-Shot Apple Silicon MLX Perplexity & Fast-DetectGPT Curvature.

Computes exact next-token log-probabilities, Perplexity (PPL), and Fast-DetectGPT
conditional probability curvature (Bao et al., ICLR 2024) using a local bilingual
MLX LLM (e.g. Qwen3-4B), then fuses that zero-shot neural signal with V7.1 (English)
or CJK v1.0 (Chinese/Cantonese).

Gracefully reports unavailable on non-Apple-Silicon / CI environments.
"""
from __future__ import annotations

from importlib.util import find_spec
import math
import os
from pathlib import Path
import re
import threading
from time import perf_counter
from typing import Any

ROOT = Path(__file__).resolve().parent
_CANDIDATE_MODEL_DIRS = (
    ROOT / "data/v32/parallel/model",
    Path("/Volumes/DevSSD/ai_detector_mvp/data/v32/parallel/model"),
)

_LOCK = threading.Lock()
_CACHED_MLX: tuple[Any, Any, str] | None = None
_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")


def resolve_mlx_model_path() -> str | None:
    env_path = os.environ.get("TEXTTRACE_MLX_MODEL", "").strip()
    if env_path:
        p = Path(env_path).expanduser()
        if p.is_dir() and (p / "config.json").is_file():
            return str(p)
        # Allow HuggingFace repo ID if explicitly configured
        if "/" in env_path and not env_path.startswith("/"):
            return env_path
    for cand in _CANDIDATE_MODEL_DIRS:
        if cand.is_dir() and (cand / "model.safetensors").is_file():
            return str(cand)
    return None


def v9_available() -> bool:
    if find_spec("mlx") is None or find_spec("mlx_lm") is None:
        return False
    return resolve_mlx_model_path() is not None


def _get_mlx_model() -> tuple[Any, Any, str]:
    global _CACHED_MLX
    with _LOCK:
        if _CACHED_MLX is not None:
            return _CACHED_MLX
        model_path = resolve_mlx_model_path()
        if not model_path:
            raise RuntimeError("No local MLX model found. Set TEXTTRACE_MLX_MODEL or place model in data/v32/parallel/model.")
        from mlx_lm import load as mlx_load
        model, tokenizer = mlx_load(model_path)
        _CACHED_MLX = (model, tokenizer, model_path)
        return _CACHED_MLX


def compute_mlx_signals(text: str, *, max_tokens: int = 512) -> dict[str, Any]:
    """Compute exact Perplexity and Fast-DetectGPT conditional curvature z-score on Apple Silicon."""
    import mlx.core as mx

    t0 = perf_counter()
    model, tokenizer, model_path = _get_mlx_model()
    ids = tokenizer.encode(text.strip())
    if len(ids) > max_tokens:
        ids = ids[:max_tokens]
    if len(ids) < 8:
        raise ValueError("Text is too short for neural perplexity analysis (need at least 8 tokens).")

    with _LOCK:
        inp = mx.array([ids[:-1]])
        tgt = mx.array(ids[1:])
        logits = model(inp)[0]  # keep native fp16/bf16 to avoid 600MB+ fp32 vocab expansion
        log_z = mx.logsumexp(logits.astype(mx.float32), axis=-1, keepdims=True)
        log_probs = logits.astype(mx.float32) - log_z
        probs = mx.exp(log_probs)

        actual_lp = log_probs[mx.arange(len(ids) - 1), tgt]
        mean_lp = mx.sum(probs * log_probs, axis=-1)
        var_lp = mx.maximum(mx.sum(probs * ((log_probs - mean_lp[:, None]) ** 2), axis=-1), 1e-6)

        mean_nll_arr = -mx.mean(actual_lp)
        diff_sum_arr = mx.sum(actual_lp - mean_lp)
        var_sum_arr = mx.sum(var_lp)
        nll_std_arr = mx.sqrt(mx.mean(((-actual_lp) - mean_nll_arr) ** 2))
        mx.eval(mean_nll_arr, diff_sum_arr, var_sum_arr, nll_std_arr)

        mean_nll = float(mean_nll_arr.item())
        ppl = float(math.exp(min(mean_nll, 20.0)))
        z_curv = float(diff_sum_arr.item()) / math.sqrt(max(float(var_sum_arr.item()), 1e-6))
        nll_std = float(nll_std_arr.item())

        # Release temporary Metal buffers immediately so repeated scans never accumulate RAM
        del inp, tgt, logits, log_z, log_probs, probs, actual_lp, mean_lp, var_lp
        if hasattr(mx, "clear_cache"):
            mx.clear_cache()

    # Map log-Perplexity + conditional curvature z-score into a calibrated 0..1 neural AI score.
    # For Qwen3-4B Instruct: AI prose sits tightly around PPL 15–52 (log_ppl ~2.7–3.95, z > -6.8),
    # whereas authentic Human prose (including HK ESL & Cantonese) sits at PPL 75–450+ (log_ppl > 4.3, z < -7.2).
    log_ppl = math.log(max(ppl, 1.0))
    ppl_prob = 1.0 / (1.0 + math.exp(3.2 * (log_ppl - 4.10)))  # midpoint ~ PPL 60.3
    z_prob = 1.0 / (1.0 + math.exp(-1.15 * (z_curv - (-6.95))))
    neural_ai_prob = max(0.01, min(0.99, 0.65 * ppl_prob + 0.35 * z_prob))

    return {
        "tokens": len(ids),
        "perplexity": round(ppl, 2),
        "curvature_z": round(z_curv, 3),
        "nll_std": round(nll_std, 3),
        "neural_ai_prob": round(neural_ai_prob, 4),
        "model_path": Path(model_path).name,
        "mlx_ms": round((perf_counter() - t0) * 1000.0, 1),
    }


_REF_HEADING_RE = re.compile(r"(?im)^\s*(?:references|bibliography|works cited)\s*:?\s*$")


def _strip_references(text: str) -> str:
    """Exclude trailing References/Bibliography section (like Turnitin) so URLs/citations don't skew scoring."""
    m = _REF_HEADING_RE.search(text)
    if m and m.start() >= 200:
        return text[: m.start()].strip()
    return text.strip()


def classify_v9(text: str, *, mode: str = "strict") -> dict[str, Any]:
    """V9 Deep Scan: fuse V7.1 / CJK v1.0 with zero-shot MLX Perplexity & Fast-DetectGPT curvature."""
    import v7_detector

    t = _strip_references(text or "")
    base_bundle = v7_detector.load_v7()
    base_res = v7_detector.classify_v7(base_bundle, t, mode=mode)
    base_score = base_res.get("score")

    sig = compute_mlx_signals(t)
    neural_p = sig["neural_ai_prob"]
    ppl = sig["perplexity"]

    # Smooth continuous perplexity boost for plain-style / anti-cliché AI (PPL 10–38 vs Human 80–450+)
    if ppl <= 42.0 and sig["tokens"] >= 45:
        ppl_boost = 1.0 / (1.0 + math.exp(0.14 * (ppl - 36.0)))  # PPL=15->0.95, PPL=25->0.82, PPL=35->0.53
        neural_p = max(neural_p, round(ppl_boost, 4))

    if isinstance(base_score, (int, float)):
        if ppl >= 95.0 and sig["curvature_z"] <= -7.5:
            # Strong human perplexity veto (prevents ESL / casual human false positives)
            score = 0.25 * float(base_score) + 0.75 * neural_p
        elif ppl <= 36.0 and sig["tokens"] >= 45:
            # Smooth continuous weight toward MLX as PPL gets lower (no cliff at 22.0)
            w_mlx = min(0.82, max(0.45, 0.82 - 0.018 * max(0.0, ppl - 16.0)))
            score = (1.0 - w_mlx) * float(base_score) + w_mlx * neural_p
        else:
            score = 0.70 * float(base_score) + 0.30 * neural_p
    else:
        score = neural_p

    high_cut = {"strict": 0.72, "balanced": 0.64, "sensitive": 0.54, "high_recall": 0.44}.get(mode, 0.72)
    low_cut = 0.42

    if score >= high_cut:
        label = "AI-like"
    elif score <= low_cut:
        label = "Human-like"
    else:
        label = "Uncertain"

    channels = dict(base_res.get("channels") or {})
    channels["mlx_curvature"] = round(neural_p, 4)

    return {
        "result": label,
        "score": round(score, 6),
        "threshold_high": high_cut,
        "threshold_low": low_cut,
        "mode": mode,
        "model_version": "texttrace-v9-deep-mlx",
        "perplexity": sig["perplexity"],
        "curvature_z": sig["curvature_z"],
        "mlx_ms": sig["mlx_ms"],
        "channels": channels,
    }
