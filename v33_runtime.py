"""Hash-pinned local V3.3 experimental inference."""
from functools import lru_cache
import json
import math
from pathlib import Path
from time import perf_counter

from scipy.special import expit, logit

from dataset import MIN_WORDS, tokens
from pilot_model import load_pilot, predict_labels, score_texts
from research_pool import file_hash

ROOT = Path(__file__).resolve().parent
MODEL = ROOT / "data/v33/candidates/mixed_gpt6_qwen.json"
EXPERIMENT = ROOT / "reports/v33/experiment.json"
ENGINE = "v33_multigen"
NAME = "V3.3 Multi-Generator — Experimental"
WARNING = ("Experimental. Calibration was measured on paired development abstracts and news. "
           "Independent performance and reliability on other genres are unverified.")


@lru_cache(maxsize=2)
def _load(path, model_stamp, experiment, experiment_stamp):
    report = json.loads(experiment.read_text())
    model_digest = file_hash(path)
    if model_digest != report["artifacts"]["mixed_gpt6_qwen"]:
        raise ValueError("V3.3 checksum mismatch")
    source = report["calibration"]
    slope, offset = float(source["slope"]), float(source["intercept"])
    if not math.isfinite(slope) or not math.isfinite(offset) or slope <= 0 or source["fit"] != "train-only source-group OOF":
        raise ValueError("Invalid V3.3 calibration")
    model = load_pilot(path)
    if (model[0]["metadata"]["model_version"] != "texttrace-v33-mixed_gpt6_qwen"
            or model[0]["metadata"]["pool_sha256"] != report["pool"]["artifacts"]["train.jsonl"]):
        raise ValueError("V3.3 training provenance mismatch")
    return model, slope, offset, model_digest


def load(path=MODEL, experiment=EXPERIMENT):
    return _load(path, path.stat().st_mtime_ns, experiment, experiment.stat().st_mtime_ns)


def available():
    try:
        load()
    except (OSError, ValueError, TypeError, KeyError):
        return False
    return True


def analyze(text, path=MODEL, experiment=EXPERIMENT):
    start = perf_counter()
    model, slope, offset, fingerprint = load(path, experiment)
    words = len(tokens(text))
    classification, probability = "insufficient", None
    if words >= MIN_WORDS:
        scores, known = score_texts(model, [text])
        low, high = ((logit(p) - offset) / slope for p in (0.45, 0.55))
        classification = str(predict_labels(scores, low, high, known)[0])
        if known[0]:
            probability = float(expit(scores[0] * slope + offset))
    return {
        "engine": ENGINE, "model_version": model[0]["metadata"]["model_version"],
        "model_sha256": fingerprint, "operating_mode": "grouped development calibration",
        "classification": {"ai": "AI-like", "human": "Human-like", "insufficient": "Uncertain"}[classification],
        "raw_class": classification, "words": words,
        "development_class_probability": probability, "model_warning": WARNING,
        "fallback_note": None, "latency_ms": round((perf_counter() - start) * 1000, 2),
    }
