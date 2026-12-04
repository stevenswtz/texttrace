"""Hash-pinned local TextTrace V5.0 Concordance & Neural-Hybrid runtime inference + CLI."""
import argparse
from functools import lru_cache
import json
from pathlib import Path
import sys
from time import perf_counter

import numpy as np

from dataset import MIN_WORDS, tokens
from research_pool import file_hash
from v37_rhythm_features import normalize_flat, split_sentences
from v50_detector import load_v50_bundle, score_v50_bundle

ROOT = Path(__file__).resolve().parent
FAST_BUNDLE_NAME = "v50-concordance-75k.json"
CLEARED_BUNDLE_NAME = "v50-concordance-commercial-55k.json"
ARTIFACTS_DIR = ROOT / "data/v50-concordance/artifacts"
FAST_MODEL = ARTIFACTS_DIR / FAST_BUNDLE_NAME
CLEARED_MODEL = ARTIFACTS_DIR / CLEARED_BUNDLE_NAME
HYBRID_DIR = ARTIFACTS_DIR / "v50-hybrid"
ARTIFACTS_MANIFEST = ROOT / "reports/v50_benchmark/artifacts.json"
RESULTS_REPORT = ROOT / "reports/v50_benchmark/results.json"

ENGINE = "v50_fast"
HYBRID_ENGINE = "v50_hybrid"
NAME = "V5.0 Concordance-Guarded (75k) — Experimental"
HYBRID_NAME = "V5.0 Neural-Concordance Hybrid — Experimental"

MODES = {
    "conservative": (0.45, 0.85, "Conservative (0.85 score cutoff)"),
    "balanced": (0.45, 0.55, "Balanced (0.55 score cutoff)"),
    "commercial_cleared": (0.45, 0.55, "Rights-screened candidate (research only)"),
}

WARNING = (
    "Experimental V5.0 document classifier. Development validation includes separate training and validation partitions. "
    "Performance varies on unseen writing domains. V2 CPU remains the production default."
)


@lru_cache(maxsize=4)
def _load_fast_cached(model_path: Path, model_stamp: int, manifest_path: Path, manifest_stamp: int, key_name: str):
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    expected = manifest["files"].get(key_name)
    actual = file_hash(model_path)
    if not expected or actual != expected:
        raise ValueError(f"V5.0 bundle checksum mismatch for {key_name}")
    bundle = load_v50_bundle(model_path)
    return bundle, actual


def load(mode: str = "balanced", manifest_path: Path = ARTIFACTS_MANIFEST):
    use_cleared = mode == "commercial_cleared"
    m_path = CLEARED_MODEL if use_cleared else FAST_MODEL
    key_name = CLEARED_BUNDLE_NAME if use_cleared else FAST_BUNDLE_NAME
    mf_path = Path(manifest_path)
    for p in (m_path, mf_path):
        if p.is_symlink() or not p.is_file():
            raise ValueError(f"Unsafe or missing V5.0 artifact path: {p}")
    return _load_fast_cached(m_path, m_path.stat().st_mtime_ns, mf_path, mf_path.stat().st_mtime_ns, key_name)


@lru_cache(maxsize=1)
def _load_hybrid_cached(meta_stamp: int, manifest_stamp: int):
    from research_lab.adapters import build_adapter

    manifest = json.loads(ARTIFACTS_MANIFEST.read_text(encoding="utf-8"))
    for rel_key, expected_sha in manifest["files"].items():
        if rel_key.startswith("v50-hybrid/"):
            sub_p = ARTIFACTS_DIR / rel_key
            if sub_p.is_symlink() or not sub_p.is_file() or file_hash(sub_p) != expected_sha:
                raise ValueError(f"V5.0 hybrid checksum mismatch for {rel_key}")
    ad = build_adapter("v50_hybrid", {"batch_size": 32})
    ad.load(HYBRID_DIR)
    meta_sha = manifest["files"]["v50-hybrid/v50_hybrid_meta.json"]
    return ad, meta_sha


def available() -> bool:
    try:
        load("balanced")
    except Exception:
        return False
    return True


def hybrid_available() -> bool:
    try:
        meta_p = HYBRID_DIR / "v50_hybrid_meta.json"
        if meta_p.is_symlink() or not meta_p.is_file() or not ARTIFACTS_MANIFEST.is_file():
            return False
        _load_hybrid_cached(meta_p.stat().st_mtime_ns, ARTIFACTS_MANIFEST.stat().st_mtime_ns)
    except Exception:
        return False
    return True


def _sentence_cadence_summary(text: str) -> dict:
    flat = normalize_flat(text or "")
    sents = split_sentences(flat)
    lengths = [len(tokens(s)) for s in sents if tokens(s)]
    if not lengths:
        return {"sentence_count": 0, "lengths": [], "mean_words": 0.0, "std_words": 0.0, "burstiness_cv": 0.0}
    mean_w = float(np.mean(lengths))
    std_w = float(np.std(lengths))
    return {
        "sentence_count": len(lengths),
        "lengths": lengths[:40],
        "mean_words": round(mean_w, 2),
        "std_words": round(std_w, 2),
        "burstiness_cv": round(std_w / max(mean_w, 1.0), 3),
    }


def analyze(text: str, mode: str = "balanced", *, use_hybrid: bool = False, include_diagnostics: bool = False) -> dict:
    if mode not in MODES:
        raise ValueError(f"Unsupported V5.0 mode: {mode}")
    lower, upper, _ = MODES[mode]
    start = perf_counter()
    words = len(tokens(text or ""))
    raw_class, probability = "insufficient", None
    diagnostics = None

    bundle, fingerprint = load(mode)
    model_ver = bundle["spec"]["metadata"]["model_version"]
    engine_key = HYBRID_ENGINE if use_hybrid else ENGINE

    if words >= MIN_WORDS:
        probs, known, ch = score_v50_bundle(bundle, [text], return_channels=True)
        if use_hybrid:
            meta_p = HYBRID_DIR / "v50_hybrid_meta.json"
            hyb_ad, fingerprint = _load_hybrid_cached(meta_p.stat().st_mtime_ns, ARTIFACTS_MANIFEST.stat().st_mtime_ns)
            probs, known = hyb_ad.score_raw([text])
            model_ver = "texttrace-v50-neural-hybrid"

        if bool(known[0]):
            probability = float(probs[0])
            if probability >= upper:
                raw_class = "ai"
            elif probability <= lower:
                raw_class = "human"
            if include_diagnostics:
                reg_probs = ch["register_probs"][0]
                regs = ch["registers"]
                top_idx = int(np.argmax(reg_probs))
                diagnostics = {
                    "lexical_subword_z": round(float(ch["z_lex_res"][0]), 3),
                    "syntactic_frame_z": round(float(ch["z_frame_res"][0]), 3),
                    "structural_rhythm_z": round(float(ch["z_rhythm_res"][0]), 3),
                    "detected_register": regs[top_idx],
                    "register_confidence": round(float(reg_probs[top_idx]), 3),
                    "register_entropy": round(float(ch["register_entropy"][0]), 3),
                    "register_distribution": {r: round(float(p), 4) for r, p in zip(regs, reg_probs)},
                    "sentence_cadence": _sentence_cadence_summary(text),
                }

    out = {
        "engine": engine_key,
        "model_version": model_ver,
        "model_sha256": fingerprint,
        "operating_mode": f"v50 {mode} (AI >= {upper}, human <= {lower})",
        "classification": {"ai": "AI-like", "human": "Human-like", "insufficient": "Uncertain"}[raw_class],
        "raw_class": raw_class,
        "words": words,
        "development_class_probability": probability,
        "model_warning": WARNING,
        "fallback_note": None,
        "latency_ms": round((perf_counter() - start) * 1000.0, 2),
    }
    if include_diagnostics:
        out["diagnostics"] = diagnostics
    return out


def _cli() -> int:
    p = argparse.ArgumentParser(description="TextTrace V5.0 local CLI detector")
    p.add_argument("--text", default=None, help="Inline English text to classify")
    p.add_argument("--file", type=Path, default=None, help="Path to UTF-8 text file")
    p.add_argument("--mode", default="balanced", choices=tuple(MODES.keys()))
    p.add_argument("--hybrid", action="store_true", help="Use Neural-Concordance Hybrid engine")
    args = p.parse_args()
    if args.file is not None:
        txt = args.file.read_text(encoding="utf-8")
    elif args.text is not None:
        txt = args.text
    else:
        txt = sys.stdin.read()
    res = analyze(txt, mode=args.mode, use_hybrid=args.hybrid, include_diagnostics=True)
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())

