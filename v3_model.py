"""Production-oriented V3 local inference engine with hybrid caching, calibration, and CPU fallback."""

from functools import lru_cache
import hashlib
import json
from pathlib import Path
import time

import numpy as np
from scipy.special import expit

from dataset import MIN_WORDS, tokens
from pilot_model import load_pilot, predict_labels, score_texts


def digest(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

ROOT = Path(__file__).resolve().parent
V3_SPEC_PATH = ROOT / "models/v30/v30_hybrid_spec.json"
V2_MODEL_PATH = ROOT / "models/detector-v2.json"

LABELS_V3 = {"ai": "AI-like", "human": "Human-like", "insufficient": "Uncertain"}


def transformer_runtime_available():
    try:
        import safetensors.torch  # noqa: F401
        import torch  # noqa: F401
        import transformers  # noqa: F401
        return True
    except ImportError:
        return False


def _resolve_artifact(base_dir, rel_or_abs):
    p = Path(rel_or_abs)
    if p.is_absolute():
        return p
    cand = base_dir / p
    return cand if cand.exists() else (ROOT / p)


@lru_cache(maxsize=2)
def _load_v3_spec(spec_path_str, mtime_ns):
    path = Path(spec_path_str)
    spec = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(spec, dict) or spec.get("version") != 3:
        raise ValueError("Invalid V3 hybrid model specification")
    base_dir = path.resolve().parents[2] if len(path.resolve().parents) >= 3 else ROOT
    tfidf_path = _resolve_artifact(base_dir, spec["artifacts"]["tfidf_json"])
    if not tfidf_path.is_file() or digest(tfidf_path) != spec["artifacts"]["tfidf_sha256"]:
        raise ValueError("V3 TF-IDF artifact missing or checksum mismatch")
    tfidf_model = load_pilot(tfidf_path)
    return spec, tfidf_model


def load_v3_spec(spec_path=V3_SPEC_PATH):
    stat = spec_path.stat()
    return _load_v3_spec(str(spec_path), stat.st_mtime_ns)


@lru_cache(maxsize=1)
def _load_roberta_cached(ckpt_str, tok_str, expected_sha256):
    import torch
    from safetensors.torch import load_file
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    ckpt_path = Path(ckpt_str)
    if not ckpt_path.is_file() or digest(ckpt_path) != expected_sha256:
        raise ValueError("DistilRoBERTa safetensors missing or checksum mismatch")
    torch.set_num_threads(4)
    tokenizer = AutoTokenizer.from_pretrained(tok_str, local_files_only=True)
    model = AutoModelForSequenceClassification.from_pretrained(
        tok_str, num_labels=2, local_files_only=True, use_safetensors=True
    )
    model.load_state_dict(load_file(ckpt_str), strict=True)
    model.eval()
    return tokenizer, model


def available_engines(spec_path=V3_SPEC_PATH, v2_path=V2_MODEL_PATH):
    options = []
    default_key = None
    spec_path = Path(spec_path)
    v2_path = Path(v2_path)
    if spec_path.is_file():
        try:
            spec, _ = load_v3_spec(spec_path)
            base_dir = spec_path.resolve().parents[2] if len(spec_path.resolve().parents) >= 3 else ROOT
            ckpt = _resolve_artifact(base_dir, spec["artifacts"]["distilroberta_safetensors"])
            tok_dir = _resolve_artifact(base_dir, spec["artifacts"]["distilroberta_tokenizer_dir"])
            if transformer_runtime_available() and ckpt.is_file() and tok_dir.is_dir():
                promoted = bool(spec.get("promoted_default", False))
                tag = "V3.0 Hybrid Beta (Default)" if promoted else "V3.0 Hybrid (Experimental)"
                options.append(("v3_hybrid", tag))
                if promoted:
                    default_key = "v3_hybrid"
            options.append(("v3_cpu", "V3.0 Lightweight CPU (TF-IDF)"))
        except (OSError, ValueError, KeyError):
            pass
    if v2_path.is_file():
        label = "V2.0 Classical CPU (Default)" if default_key is None else "V2.0 Classical CPU (Rollback)"
        options.append(("v2_cpu", label))
        if default_key is None:
            default_key = "v2_cpu"
    return options, default_key


def analyze_document(text, mode="balanced", engine="auto", spec_path=V3_SPEC_PATH,
                     v2_path=V2_MODEL_PATH, force_cpu_fallback=False):
    started = time.perf_counter()
    mode = (mode or "balanced").lower()
    if mode not in ("balanced", "sensitive"):
        raise ValueError(f"Unsupported operating mode: {mode}")

    word_count = len(tokens(text))
    fallback_note = None
    base_dir = Path(spec_path).resolve().parents[2] if Path(spec_path).exists() else ROOT

    if engine == "auto":
        _, resolved = available_engines(spec_path, v2_path)
        engine = resolved or "v2_cpu"

    if engine == "v3_hybrid" and (force_cpu_fallback or not transformer_runtime_available()):
        engine = "v3_cpu"
        fallback_note = "Transformer dependencies unavailable; used lightweight V3 CPU fallback."

    if engine == "v3_hybrid":
        try:
            spec, tf_model = load_v3_spec(spec_path)
            ckpt = _resolve_artifact(base_dir, spec["artifacts"]["distilroberta_safetensors"])
            tok_dir = _resolve_artifact(base_dir, spec["artifacts"]["distilroberta_tokenizer_dir"])
            tokenizer, rob_model = _load_roberta_cached(
                str(ckpt), str(tok_dir), spec["artifacts"]["distilroberta_sha256"]
            )
            if word_count < MIN_WORDS:
                return _format_output("insufficient", spec["model_version"], "v3_hybrid", mode, word_count,
                                      None, fallback_note, started)
            c_sc, c_kn = score_texts(tf_model, [text])
            import torch
            with torch.inference_mode():
                enc = tokenizer([text], truncation=True, padding=True, max_length=256, return_tensors="pt")
                logits = rob_model(**enc).logits
                r_sc = float((logits[0, 1] - logits[0, 0]).detach().cpu())
            st = spec["normalization_stats"]
            w_c, w_r = spec["weights"]["tfidf"], spec["weights"]["distilroberta"]
            margin = float(w_c * ((c_sc[0] - st["c_mu"]) / st["c_sd"]) + w_r * ((r_sc - st["r_mu"]) / st["r_sd"]))
            known = bool(c_kn[0]) or (w_r > 0)
            cfg = spec["modes"][mode]
            raw_cls = str(predict_labels([margin], cfg["human_max"], cfg["ai_min"], np.array([known]))[0])
            cal = spec.get("calibration", {})
            risk = None
            if cal.get("enabled") and known:
                risk = float(expit(cal["platt_intercept"] + cal["platt_slope"] * margin))
            return _format_output(raw_cls, spec["model_version"], "v3_hybrid", mode, word_count,
                                  risk, fallback_note, started)
        except (ImportError, OSError, ValueError, KeyError, RuntimeError) as exc:
            engine = "v3_cpu" if Path(spec_path).is_file() else "v2_cpu"
            fallback_note = f"Hybrid model unavailable ({exc}); using a CPU linear detector."

    if engine == "v3_cpu":
        try:
            spec, tf_model = load_v3_spec(spec_path)
        except (OSError, ValueError, KeyError):
            if not Path(v2_path).is_file():
                raise ValueError("V3 CPU artifact unavailable and no V2 model exists") from None
            fallback_note = "V3 CPU model unavailable; used V2 with its original operating point."
            engine = "v2_cpu"

    if engine == "v3_cpu":
        ver = tf_model[0]["metadata"]["model_version"]
        if word_count < MIN_WORDS:
            return _format_output("insufficient", ver, "v3_cpu", mode, word_count, None, fallback_note, started)
        c_sc, c_kn = score_texts(tf_model, [text])
        cfg = spec["cpu_fallback_modes"][mode]
        raw_cls = str(predict_labels(c_sc, cfg["human_max"], cfg["ai_min"], c_kn)[0])
        return _format_output(raw_cls, ver, "v3_cpu", mode, word_count, None, fallback_note, started)

    v2_model = load_pilot(v2_path)
    ver = v2_model[0]["metadata"]["model_version"]
    if word_count < MIN_WORDS:
        return _format_output("insufficient", ver, "v2_cpu", "original", word_count, None, fallback_note, started)
    sc, kn = score_texts(v2_model, [text])
    cfg = v2_model[0]
    raw_cls = str(predict_labels(sc, cfg["human_max"], cfg["ai_min"], kn)[0])
    return _format_output(raw_cls, ver, "v2_cpu", "original", word_count, None, fallback_note, started)


def _format_output(raw_class, model_version, engine, mode, words, risk, fallback_note, started):
    return {
        "raw_class": raw_class,
        "classification": LABELS_V3[raw_class],
        "v2_compatible_label": {"ai": "AI-like", "human": "Human-like", "insufficient": "Insufficient evidence"}[raw_class],
        "model_version": model_version,
        "engine": engine,
        "operating_mode": mode,
        "words": words,
        "calibrated_ai_risk": round(risk, 4) if risk is not None else None,
        "fallback_note": fallback_note,
        "latency_ms": round((time.perf_counter() - started) * 1000.0, 2),
    }

