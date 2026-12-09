"""TextTrace V7.1 Champion Multi-View + Register-Residualized Hybrid Stack Detector.

Fuses two complementary pure-CPU model families on grouped multi-generator splits:
  A. Fresh V7.1 formatting-invariant views trained on the full 13,155-doc corpus:
     - Word n-gram (1-3) TF-IDF + L2 Logistic Regression
     - Char-wb n-gram (3-5) TF-IDF + L2 Logistic Regression
     - Hard-negative-upweighted Word+Char Linear model (sharpened for <=1% Human FPR)
     - Nonlinear Stylometric HistGradientBoosting model
  B. V50 Register-Residualized channels:
     - z_lex_res, z_frame_res, z_rhythm_res, register_entropy, register_probs, v50_raw

Meta-learner blends domain-routed Logistic Regression + nonlinear HistGradientBoosting
in logit space, with strict low-FPR operating thresholds locked on a disjoint cutoff split.
"""
from __future__ import annotations

import math
from pathlib import Path
import re
from typing import Any

import joblib
import numpy as np
from scipy.sparse import hstack
from scipy.special import expit, logit

from tt_next.explain import compute_stylometrics

ROOT = Path(__file__).resolve().parent
V7_DIR = ROOT / "models" / "v7"
V7_MODEL_PATH = V7_DIR / "v7_multiview_stack.joblib"
V7_MANIFEST_PATH = V7_DIR / "v7_manifest.json"

_UPPER_RE = re.compile(r"[A-Z]")
_DIGIT_RE = re.compile(r"\d")
_QUOTE_RE = re.compile(r'["“”\'‘’]')
_DASH_RE = re.compile(r"[—–-]")


def extract_v7_style_features(texts: list[str]) -> np.ndarray:
    """Deterministic, formatting-resilient stylometric feature matrix (N x 14)."""
    rows = []
    for text in texts:
        t = text or ""
        n_chars = max(1, len(t))
        m = compute_stylometrics(t)
        words = max(1, m["word_count"])
        sent_cv = m["sentence_length_cv"] if m["sentence_length_cv"] is not None else -0.1
        avg_word_len = sum(len(w) for w in t.split()) / max(1, len(t.split()))
        upper_ratio = len(_UPPER_RE.findall(t)) / n_chars
        digit_ratio = len(_DIGIT_RE.findall(t)) / n_chars
        quote_ratio = len(_QUOTE_RE.findall(t)) / n_chars
        dash_ratio = len(_DASH_RE.findall(t)) / n_chars
        log_words = math.log1p(words)
        formulaic_per_100w = (len(m["formulaic_hits"]) * 100.0) / words
        rows.append([
            log_words,
            float(m["sentence_count"]),
            float(m["avg_sentence_words"]),
            float(sent_cv),
            float(m["lexical_diversity"]),
            float(m["trigram_repetition_rate"]),
            float(len(m["formulaic_hits"])),
            float(formulaic_per_100w),
            float(m["punctuation_variety"]),
            float(avg_word_len),
            float(upper_ratio),
            float(digit_ratio),
            float(quote_ratio),
            float(dash_ratio),
        ])
    return np.asarray(rows, dtype=np.float32)


def _safe_logit(p: np.ndarray) -> np.ndarray:
    return logit(np.clip(np.asarray(p, dtype=np.float64), 1e-6, 1.0 - 1e-6))


def extract_v50_channels(texts: list[str], v50_bundle=None) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    from v50_detector import score_v50_bundle, v50_style_vector
    import v50_runtime

    if v50_bundle is None:
        v50_bundle, _ = v50_runtime.load()
    raw, known, detail = score_v50_bundle(v50_bundle, texts, return_channels=True)
    channels = np.column_stack([
        detail[k] for k in ("z_lex_res", "z_frame_res", "z_rhythm_res", "register_entropy")
    ])
    v50_style = np.asarray([v50_style_vector(t) for t in texts], dtype=np.float32)
    routes = np.asarray(detail["register_probs"], dtype=np.float64)
    return np.asarray(raw, dtype=np.float64), channels, v50_style, routes


def _domain_design(z_scores: np.ndarray, routes: np.ndarray) -> np.ndarray:
    return np.column_stack([
        z_scores,
        (z_scores[:, :, None] * routes[:, None, :]).reshape(len(z_scores), -1),
    ])


def score_v7_bundle(
    bundle: dict[str, Any],
    texts: list[str],
    *,
    v50_precomputed: tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray] | None = None,
) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    """Return calibrated V7.1 ensemble scores and individual channel probabilities."""
    x_word = bundle["word_vec"].transform(texts)
    x_char = bundle["char_vec"].transform(texts)
    x_comb = hstack([x_word, x_char], format="csr")
    x_style = extract_v7_style_features(texts)

    p_word = bundle["word_lr"].predict_proba(x_word)[:, 1]
    p_char = bundle["char_lr"].predict_proba(x_char)[:, 1]
    p_hard = bundle["hard_lr"].predict_proba(x_comb)[:, 1]
    p_style = bundle["style_hgb"].predict_proba(x_style)[:, 1]

    if v50_precomputed is not None:
        v50_raw, v50_ch, v50_style, routes = v50_precomputed
    else:
        v50_raw, v50_ch, v50_style, routes = extract_v50_channels(texts)
    p_v50_refit = bundle["v50_refit_lr"].predict_proba(v50_ch)[:, 1]
    p_v50_hard = bundle["v50_hard_lr"].predict_proba(v50_ch)[:, 1]
    p_v50_style = bundle["v50_style_lr"].predict_proba(
        np.column_stack([v50_ch[:, [0, 3]], v50_style])
    )[:, 1]

    base_p = np.column_stack([
        v50_raw, p_v50_refit, p_v50_hard, p_v50_style, p_word, p_char, p_hard, p_style
    ])
    base_z = _safe_logit(base_p)
    x_dom = _domain_design(base_z, routes)
    x_tree = np.column_stack([base_z, v50_ch, routes, x_style])

    meta_lr_p = bundle["meta_domain_lr"].predict_proba(x_dom)[:, 1]
    meta_hgb_p = bundle["meta_hgb"].predict_proba(x_tree)[:, 1]
    w_lr = float(bundle.get("blend_weight_lr", 0.7))
    final_p = expit(w_lr * _safe_logit(meta_lr_p) + (1.0 - w_lr) * _safe_logit(meta_hgb_p))

    channels = {
        "v50_raw": v50_raw,
        "v50_refit": p_v50_refit,
        "v50_hard": p_v50_hard,
        "word_lr": p_word,
        "char_lr": p_char,
        "hard_lr": p_hard,
        "style_hgb": p_style,
        "meta_domain_lr": meta_lr_p,
        "meta_hgb": meta_hgb_p,
    }
    return final_p, channels


_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3040-\u30ff\uac00-\ud7af]")
_LATIN_WORD_RE = re.compile(r"[A-Za-z]+(?:['’-][A-Za-z]+)*")


def classify_v7(bundle: dict[str, Any], text: str, *, mode: str = "strict") -> dict[str, Any]:
    t = text or ""
    cjk_count = len(_CJK_RE.findall(t))
    latin_words = _LATIN_WORD_RE.findall(t)
    non_space = max(1, len(re.sub(r"\s+", "", t)))
    cjk_ratio = cjk_count / non_space
    thresholds = bundle["thresholds"]
    high_cut = float(thresholds.get(mode, thresholds["strict"]))
    low_cut = float(thresholds.get("human_low", 0.15))

    # Guard 1: Route CJK/Chinese prose to calibrated CJK detector when available
    if cjk_ratio >= 0.25 and cjk_count >= len(latin_words):
        try:
            import cjk_detector
            if cjk_detector.cjk_available():
                cjk_res = cjk_detector.classify_cjk(cjk_detector.load_cjk(), t, mode=mode)
                return cjk_res
        except (ImportError, OSError, ValueError):
            pass
        return {
            "result": "Uncertain",
            "score": None,
            "threshold_high": round(high_cut, 6),
            "threshold_low": round(low_cut, 6),
            "mode": mode,
            "model_version": bundle.get("model_version", "texttrace-v7.1-hybrid-stack"),
            "language_warning": (
                "V7.1 is calibrated on English prose. CJK model artifact is not installed; "
                "use the paragraph stylometrics cues instead."
            ),
            "channels": {},
        }

    # Guard 2: Very short English snippets (< 20 words) lack enough signal
    if len(latin_words) < 20:
        return {
            "result": "Uncertain",
            "score": None,
            "threshold_high": round(high_cut, 6),
            "threshold_low": round(low_cut, 6),
            "mode": mode,
            "model_version": bundle.get("model_version", "texttrace-v7.1-hybrid-stack"),
            "short_text_warning": f"Too short for reliable classification ({len(latin_words)} English words; recommend 60+ words).",
            "channels": {},
        }

    scores, channels = score_v7_bundle(bundle, [t])
    meta_score = float(scores[0])
    ch_vals = {k: round(float(v[0]), 4) for k, v in channels.items()}

    # Guard 3: On short passages (20–79 words), style_hgb and meta_domain_lr are biased by
    # log_words (trained on longer documents). Use the length-invariant lexical/subword
    # ensemble (word_lr + char_lr + hard_lr) so short human paragraphs aren't inflated to 80-90%.
    short_note = None
    if len(latin_words) < 80:
        short_note = f"Short passage ({len(latin_words)} words): length-invariant lexical/subword ensemble applied."
        score = (
            0.35 * ch_vals["word_lr"]
            + 0.30 * ch_vals["char_lr"]
            + 0.35 * ch_vals["hard_lr"]
        )
        short_high = {"strict": 0.72, "balanced": 0.65, "sensitive": 0.58, "high_recall": 0.52}.get(mode, 0.72)
        short_low = 0.48
        if score >= short_high and ch_vals["hard_lr"] >= 0.60:
            label = "AI-like"
        elif score <= short_low:
            label = "Human-like"
        else:
            label = "Uncertain"
        eff_high, eff_low = short_high, short_low
    else:
        score = meta_score
        eff_high, eff_low = high_cut, low_cut
        if score >= eff_high:
            label = "AI-like"
        elif score <= eff_low:
            label = "Human-like"
        else:
            label = "Uncertain"

    out = {
        "result": label,
        "score": round(score, 6),
        "threshold_high": round(eff_high, 6),
        "threshold_low": round(eff_low, 6),
        "mode": mode,
        "model_version": bundle.get("model_version", "texttrace-v7.1-hybrid-stack"),
        "channels": ch_vals,
    }
    if short_note:
        out["short_text_warning"] = short_note
    return out


_CACHED_BUNDLE: dict[str, Any] | None = None


def load_v7(path: Path = V7_MODEL_PATH) -> dict[str, Any]:
    global _CACHED_BUNDLE
    if _CACHED_BUNDLE is None or Path(path) != V7_MODEL_PATH:
        if not Path(path).is_file():
            raise FileNotFoundError(f"V7 model artifact not found at {path}")
        bundle = joblib.load(path)
        if Path(path) == V7_MODEL_PATH:
            _CACHED_BUNDLE = bundle
        return bundle
    return _CACHED_BUNDLE


def v7_available() -> bool:
    return V7_MODEL_PATH.is_file()
