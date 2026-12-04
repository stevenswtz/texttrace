"""TextTrace V8 Neural + Classical Hybrid Super-Stack Detector.

Combines:
  1. End-to-end fine-tuned DeBERTa-v3-small (trained on clean grouped fit split
     with formatting-invariance augmentation; runs on MPS / CUDA / CPU).
  2. TextTrace V7 Classical Multi-View + V50 Register-Residualized Stack.

Logits from both orthogonal families are fused via a calibrated meta-learner
with strict low-FPR thresholds locked on a disjoint cutoff partition.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import joblib
import numpy as np
from scipy.special import expit, logit

ROOT = Path(__file__).resolve().parent
V8_DIR = ROOT / "models" / "v8"
V8_NEURAL_DIR = V8_DIR / "minilm_l6_v8"
V8_META_PATH = V8_DIR / "v8_hybrid_meta.joblib"
V8_MANIFEST_PATH = V8_DIR / "v8_manifest.json"


def _safe_logit(p: np.ndarray) -> np.ndarray:
    return logit(np.clip(np.asarray(p, dtype=np.float64), 1e-6, 1.0 - 1e-6))


def _pick_device():
    import torch
    if torch.backends.mps.is_available():
        return torch.device("mps")
    if torch.cuda.is_available():
        return torch.device("cuda")
    return torch.device("cpu")


_CACHED_NEURAL: tuple[Any, Any, Any] | None = None
_CACHED_META: dict[str, Any] | None = None


def load_v8_neural(model_dir: Path = V8_NEURAL_DIR):
    global _CACHED_NEURAL
    if _CACHED_NEURAL is not None and Path(model_dir) == V8_NEURAL_DIR:
        return _CACHED_NEURAL
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    device = _pick_device()
    tokenizer = AutoTokenizer.from_pretrained(str(model_dir), local_files_only=True)
    model = AutoModelForSequenceClassification.from_pretrained(str(model_dir), local_files_only=True)
    model.to(device).eval()
    if Path(model_dir) == V8_NEURAL_DIR:
        _CACHED_NEURAL = (tokenizer, model, device)
    return tokenizer, model, device


def score_neural(
    texts: list[str],
    *,
    model_dir: Path = V8_NEURAL_DIR,
    batch_size: int = 32,
    max_length: int = 256,
) -> np.ndarray:
    import torch

    tokenizer, model, device = load_v8_neural(model_dir)
    probs = np.empty(len(texts), dtype=np.float64)
    use_bf16 = device.type in ("mps", "cuda")
    with torch.no_grad():
        for i in range(0, len(texts), batch_size):
            batch = texts[i : i + batch_size]
            enc = tokenizer(
                batch,
                padding=True,
                truncation=True,
                max_length=max_length,
                return_tensors="pt",
            ).to(device)
            if use_bf16:
                with torch.autocast(device_type=device.type, dtype=torch.bfloat16):
                    logits = model(**enc).logits.float()
            else:
                logits = model(**enc).logits.float()
            p = torch.softmax(logits, dim=-1)[:, 1].cpu().numpy()
            probs[i : i + len(batch)] = p
    return probs


def load_v8_meta(path: Path = V8_META_PATH) -> dict[str, Any]:
    global _CACHED_META
    if _CACHED_META is None or Path(path) != V8_META_PATH:
        meta = joblib.load(path)
        if Path(path) == V8_META_PATH:
            _CACHED_META = meta
        return meta
    return _CACHED_META


def v8_available() -> bool:
    return V8_META_PATH.is_file() and (V8_NEURAL_DIR / "config.json").is_file()


def score_v8_hybrid(texts: list[str]) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    import v7_detector

    meta = load_v8_meta()
    v7_bundle = v7_detector.load_v7()
    p_classical, v7_ch = v7_detector.score_v7_bundle(v7_bundle, texts)
    p_neural = score_neural(texts, max_length=int(meta.get("max_length", 256)))

    w_neural = float(meta["blend_weight_neural"])
    z_fused = w_neural * _safe_logit(p_neural) + (1.0 - w_neural) * _safe_logit(p_classical)
    p_final = expit(z_fused)
    return p_final, {
        "minilm_l6_neural": p_neural,
        "v7_classical_stack": p_classical,
        **{f"v7_{k}": v for k, v in v7_ch.items() if k in ("v50_raw", "comb_svc", "skel_lr", "style_hgb")},
    }


def classify_v8(text: str, *, mode: str = "strict") -> dict[str, Any]:
    meta = load_v8_meta()
    scores, channels = score_v8_hybrid([text])
    score = float(scores[0])
    thresholds = meta["thresholds"]
    high_cut = float(thresholds.get(mode, thresholds["strict"]))
    low_cut = float(thresholds.get("human_low", 0.15))

    if score >= high_cut:
        label = "AI-like"
    elif score <= low_cut:
        label = "Human-like"
    else:
        label = "Uncertain"

    return {
        "result": label,
        "score": round(score, 6),
        "threshold_high": round(high_cut, 6),
        "threshold_low": round(low_cut, 6),
        "mode": mode,
        "model_version": meta.get("model_version", "texttrace-v8-neural-hybrid"),
        "channels": {k: round(float(v[0]), 4) for k, v in channels.items()},
    }
