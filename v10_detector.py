"""TextTrace V10 Flagship Neural Detector (Fine-tuned ModernBERT-base + V7.1 + MLX Hybrid).

Loads the locally fine-tuned ModernBERT-base checkpoint (trained on leakage-free
MAGE + RAID adversarial + HC3-EN) on Apple Silicon MPS / CUDA / CPU, and optionally
fuses with V7.1 Classical Super-Stack and Qwen3-4B MLX Perplexity/Curvature.
Automatically routes CJK/Chinese prose to CJK v1.0 + MLX.
"""
from __future__ import annotations

from importlib.util import find_spec
import json
from pathlib import Path
import re
import threading
from time import perf_counter
from typing import Any

ROOT = Path(__file__).resolve().parent
V10_MODEL_DIR = ROOT / "models" / "v10_modernbert"
V10_META_PATH = V10_MODEL_DIR / "v10_meta.json"

_LOCK = threading.Lock()
_CACHED: tuple[Any, Any, Any, dict[str, Any]] | None = None
_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_LATIN_WORD_RE = re.compile(r"[A-Za-z]+(?:['’-][A-Za-z]+)*")


def v10_available() -> bool:
    if find_spec("torch") is None or find_spec("transformers") is None:
        return False
    return (V10_MODEL_DIR / "config.json").is_file() and V10_META_PATH.is_file()


def _load_v10():
    global _CACHED
    with _LOCK:
        if _CACHED is not None:
            return _CACHED
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        meta = json.loads(V10_META_PATH.read_text(encoding="utf-8"))
        device = torch.device(
            "cuda" if torch.cuda.is_available() else ("mps" if torch.backends.mps.is_available() else "cpu")
        )
        tokenizer = AutoTokenizer.from_pretrained(V10_MODEL_DIR)
        model = AutoModelForSequenceClassification.from_pretrained(V10_MODEL_DIR)
        model.to(device)
        model.eval()
        _CACHED = (model, tokenizer, device, meta)
        return _CACHED


def score_v10_modernbert(text: str, *, max_len: int = 512) -> tuple[float, float]:
    """Return (ai_probability, latency_ms) from fine-tuned ModernBERT-base."""
    import torch

    t0 = perf_counter()
    model, tokenizer, device, _ = _load_v10()
    use_bf16 = device.type in ("mps", "cuda")
    with _LOCK, torch.no_grad():
        enc = tokenizer([text], padding=True, truncation=True, max_length=max_len, return_tensors="pt")
        enc = {k: v.to(device) for k, v in enc.items()}
        if use_bf16:
            with torch.autocast(device_type=device.type, dtype=torch.bfloat16):
                logits = model(**enc).logits.float()
        else:
            logits = model(**enc).logits.float()
        prob = float(torch.softmax(logits, dim=-1)[0, 1].item())
    return prob, round((perf_counter() - t0) * 1000.0, 1)


def classify_v10(text: str, *, mode: str = "strict", use_mlx: bool = True) -> dict[str, Any]:
    """V10 Flagship Fusion: ModernBERT-base + V7.1 + optional Qwen3-4B MLX Perplexity."""
    import v7_detector

    t = (text or "").strip()
    cjk_count = len(_CJK_RE.findall(t))
    latin_words = _LATIN_WORD_RE.findall(t)
    non_space = max(1, len(re.sub(r"\s+", "", t)))

    # Route CJK prose to calibrated CJK + MLX pipeline
    if (cjk_count / non_space) >= 0.25 and cjk_count >= len(latin_words):
        import v9_perplexity
        if use_mlx and v9_perplexity.v9_available():
            return v9_perplexity.classify_v9(t, mode=mode)
        return v7_detector.classify_v7(v7_detector.load_v7(), t, mode=mode)

    _, _, _, meta = _load_v10()
    p_mb, mb_ms = score_v10_modernbert(t)

    v7_res = v7_detector.classify_v7(v7_detector.load_v7(), t, mode=mode)
    p_v7 = v7_res.get("score")

    channels = dict(v7_res.get("channels") or {})
    channels["v10_modernbert"] = round(p_mb, 4)

    extra: dict[str, Any] = {"modernbert_ms": mb_ms}
    p_mlx = None
    if use_mlx:
        try:
            import v9_perplexity
            if v9_perplexity.v9_available():
                sig = v9_perplexity.compute_mlx_signals(t)
                p_mlx = sig["neural_ai_prob"]
                channels["mlx_curvature"] = round(p_mlx, 4)
                extra["perplexity"] = sig["perplexity"]
                extra["curvature_z"] = sig["curvature_z"]
                extra["mlx_ms"] = sig["mlx_ms"]
        except Exception:
            p_mlx = None

    # Calibrated multi-family fusion: ModernBERT (semantic neural) + V7.1 (lexical/style) + MLX (perplexity)
    if isinstance(p_v7, (int, float)) and p_mlx is not None:
        score = 0.50 * p_mb + 0.25 * float(p_v7) + 0.25 * p_mlx
    elif isinstance(p_v7, (int, float)):
        score = 0.65 * p_mb + 0.35 * float(p_v7)
    else:
        score = p_mb

    cuts = meta.get("thresholds") or {}
    high_cut = {"strict": 0.72, "balanced": 0.62, "sensitive": 0.50, "high_recall": 0.38}.get(mode, 0.72)
    low_cut = float(cuts.get("human_low", 0.35))

    if score >= high_cut:
        label = "AI-like"
    elif score <= low_cut:
        label = "Human-like"
    else:
        label = "Uncertain"

    return {
        "result": label,
        "score": round(score, 6),
        "threshold_high": high_cut,
        "threshold_low": low_cut,
        "mode": mode,
        "model_version": "texttrace-v10-modernbert-hybrid",
        "channels": channels,
        **extra,
    }
