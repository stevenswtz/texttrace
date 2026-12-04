"""Hash-pinned local V3.7 FPR-guarded experimental inference."""
from functools import lru_cache
import json
from pathlib import Path
from time import perf_counter

from dataset import MIN_WORDS, tokens
from research_pool import file_hash
from v37_rhythm_features import load_v37_bundle, score_v37_bundle

ROOT = Path(__file__).resolve().parent
BUNDLE_NAME = "C_expanded_gpt6-v37-fpr-guarded.json"
MODEL = ROOT / "data/v37-rhythm-guard/artifacts" / BUNDLE_NAME
ARTIFACTS_MANIFEST = ROOT / "reports/v37_rhythm_guard/artifacts.json"
RESULTS_REPORT = ROOT / "reports/v37_rhythm_guard/results.json"
ENGINE = "v37_guarded"
NAME = "V3.7 FPR-Guarded — Experimental"
MODES = {
    "conservative": (0.45, 0.85, "Conservative (0.85 cutoff · 0.24% dev OOF FPR)"),
    "standard": (0.45, 0.55, "Standard (0.55 cutoff · 1.22% dev OOF FPR)"),
}
WARNING = (
    "Experimental. Publisher-grouped OOF calibration and human-tail guard were fitted on "
    "development corpora (Qwen3-4B and single-session GPT-6). Independent blind performance is unverified."
)


@lru_cache(maxsize=2)
def _load(model_path, model_stamp, manifest_path, manifest_stamp, report_path, report_stamp):
    manifest = json.loads(manifest_path.read_text())
    report = json.loads(report_path.read_text())
    expected_sha = manifest["files"][BUNDLE_NAME]
    actual_sha = file_hash(model_path)
    if actual_sha != expected_sha:
        raise ValueError("V3.7 bundle checksum mismatch")
    if (manifest["protocol_sha256"] != report["protocol_sha256"]
            or manifest["frozen_inputs_sha256"] != report["frozen_inputs_sha256"]):
        raise ValueError("V3.7 report provenance mismatch")
    bundle = load_v37_bundle(model_path)
    meta = bundle["spec"]["metadata"]
    if (meta.get("model_version") != "texttrace-v37-C_expanded_gpt6"
            or meta.get("protocol_sha256") != report["protocol_sha256"]):
        raise ValueError("V3.7 bundle metadata mismatch")
    return bundle, actual_sha


def load(model_path=MODEL, manifest_path=ARTIFACTS_MANIFEST, report_path=RESULTS_REPORT):
    paths = tuple(Path(p) for p in (model_path, manifest_path, report_path))
    if any(p.is_symlink() or not p.is_file() for p in paths):
        raise ValueError("Unsafe or missing V3.7 artifact path")
    m_path, mf_path, r_path = paths
    return _load(
        m_path, m_path.stat().st_mtime_ns,
        mf_path, mf_path.stat().st_mtime_ns,
        r_path, r_path.stat().st_mtime_ns,
    )


def available():
    try:
        load()
    except (OSError, ValueError, TypeError, KeyError):
        return False
    return True


def analyze(text, mode="conservative", model_path=MODEL, manifest_path=ARTIFACTS_MANIFEST, report_path=RESULTS_REPORT):
    if mode not in MODES:
        raise ValueError(f"Unsupported V3.7 mode: {mode}")
    lower, upper, _ = MODES[mode]
    start = perf_counter()
    bundle, fingerprint = load(model_path, manifest_path, report_path)
    words = len(tokens(text))
    raw_class, probability = "insufficient", None
    if words >= MIN_WORDS:
        probs, known = score_v37_bundle(bundle, [text])
        if known[0]:
            probability = float(probs[0])
            if probability >= upper:
                raw_class = "ai"
            elif probability <= lower:
                raw_class = "human"
    return {
        "engine": ENGINE,
        "model_version": bundle["spec"]["metadata"]["model_version"],
        "model_sha256": fingerprint,
        "operating_mode": f"v37 {mode} (AI >= {upper}, human <= {lower})",
        "classification": {"ai": "AI-like", "human": "Human-like", "insufficient": "Uncertain"}[raw_class],
        "raw_class": raw_class,
        "words": words,
        "development_class_probability": probability,
        "model_warning": WARNING,
        "fallback_note": None,
        "latency_ms": round((perf_counter() - start) * 1000, 2),
    }
