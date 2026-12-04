"""V3.8 Register-Residualized, Family-Invariant Detector & Selective Runtime."""
from collections import Counter
from functools import lru_cache
import json
import math
import re
import zlib

import numpy as np
from scipy.special import expit, softmax
from sklearn.feature_extraction.text import CountVectorizer, TfidfTransformer

from dataset import MIN_WORDS, tokens
from model_io import MAX_MODEL_BYTES, finite_number
from pilot_model import load_pilot, score_texts
from research_pool import file_hash
from v37_rhythm_features import FRAME_PATTERN, mask_topic_text, normalize_flat, rhythm_features, split_sentences

REGISTERS = ("abstract", "technical", "civic_news")
CONSISTENT_FUNC_WORDS = ("the", "of", "in", "and", "for", "with", "a", "is", "are", "on")


def macro_register(genre):
    g = (genre or "").lower()
    if "abstract" in g or "biomedical" in g:
        return 0
    if "technical" in g or "standards" in g or "documentation" in g:
        return 1
    return 2


def _compression_and_entropy(flat_text):
    if not flat_text:
        return 0.5, 0.0, 2.5
    win, step = 400, 200
    ratios = []
    if len(flat_text) >= win:
        for i in range(0, len(flat_text) - win + 1, step):
            chunk = flat_text[i:i + win].encode("utf-8")
            ratios.append(len(zlib.compress(chunk, level=6)) / max(len(chunk), 1))
    else:
        raw = flat_text.encode("utf-8")
        ratios.append(len(zlib.compress(raw, level=6)) / max(len(raw), 1))
    comp_mean = float(np.mean(ratios))
    comp_std = float(np.std(ratios)) if len(ratios) >= 2 else 0.0

    low = flat_text.lower()
    if len(low) < 2:
        return comp_mean, comp_std, 0.0
    uni = Counter(low[:-1])
    bi = Counter(zip(low[:-1], low[1:]))
    total = len(low) - 1
    cond_h = -sum((cnt / total) * math.log2(cnt / uni[a]) for (a, _), cnt in bi.items())
    return comp_mean, comp_std, float(cond_h)


@lru_cache(maxsize=8192)
def v38_style_vector(text):
    base40 = rhythm_features(text)
    flat = normalize_flat(text)
    words = tokens(flat)
    n = max(len(words), 1)
    comp_mean, comp_std, cond_h = _compression_and_entropy(flat)

    freq = Counter(words)
    consistent_rates = [freq[w] / n for w in CONSISTENT_FUNC_WORDS[:6]]
    nom_rate = sum(len(w) > 5 and w.endswith(("tion", "sion", "ment", "ness", "ity")) for w in words) / n
    adv_rate = sum(len(w) > 4 and w.endswith("ly") for w in words) / n

    is_func = [w in CONSISTENT_FUNC_WORDS or len(w) <= 3 for w in words]
    if len(is_func) >= 2:
        ff_trans = sum(a and b for a, b in zip(is_func[:-1], is_func[1:])) / (len(is_func) - 1)
        cc_trans = sum((not a) and (not b) for a, b in zip(is_func[:-1], is_func[1:])) / (len(is_func) - 1)
    else:
        ff_trans = cc_trans = 0.0

    sents = split_sentences(flat)
    sent_toks = [tokens(s) for s in sents if tokens(s)]
    if sent_toks:
        end_wlens = float(np.mean([len(st[-1]) for st in sent_toks]))
        long_rates = np.asarray([sum(len(w) >= 8 for w in st) / len(st) for st in sent_toks], dtype=float)
        long_sent_cv = float(np.std(long_rates)) / max(float(np.mean(long_rates)), 1e-3) if np.mean(long_rates) > 1e-3 else 0.0
        uniq_sent_ratio = float(np.mean([len(set(st)) / len(st) for st in sent_toks]))
    else:
        end_wlens = long_sent_cv = uniq_sent_ratio = 0.0

    char_per_word_iqr = 0.0
    if words:
        wl = np.asarray([len(w) for w in words], dtype=float)
        q25, q75 = np.percentile(wl, [25, 75])
        char_per_word_iqr = float(q75 - q25) / max(float(np.median(wl)), 1.0)

    return base40 + [
        comp_mean,
        comp_std,
        cond_h,
        *consistent_rates,
        nom_rate,
        adv_rate,
        ff_trans,
        cc_trans,
        end_wlens / 10.0,
        long_sent_cv,
        uniq_sent_ratio,
        char_per_word_iqr,
    ]


V38_STYLE_DIM = len(v38_style_vector("Sample sentence one. Sample sentence two."))
STYLE_CLIP = 5.0


def predict_register_probs(texts, router_spec):
    vec, tfidf, w, b = router_spec
    masked = [mask_topic_text(t) for t in texts]
    mat = tfidf.transform(vec.transform(masked))
    logits = np.asarray(mat @ w.T, dtype=float) + b
    return softmax(logits, axis=1)


def residualize_style_matrix(raw_style, reg_probs, centers, scales):
    exp_center = reg_probs @ centers
    exp_scale = np.maximum(reg_probs @ scales, 1e-4)
    return np.clip((raw_style - exp_center) / exp_scale, -STYLE_CLIP, STYLE_CLIP)


def v38_meta_design(z_lex, z_frame_res, z_invar):
    z_lex = np.asarray(z_lex, dtype=float)
    z_frame_res = np.asarray(z_frame_res, dtype=float)
    z_invar = np.asarray(z_invar, dtype=float)
    lex_pos = 2.5 * np.tanh(np.maximum(z_lex, 0.0) / 2.5)
    struct_gate = expit(z_invar + z_frame_res - 1.5)
    # Negate so all 5 meta-features have monotonically non-negative AI association:
    # higher human_lex_deficit => LESS AI => we pass `lex_neg_guarded` <= 0 with w >= 0!
    lex_neg_guarded = (1.0 - struct_gate) * (1.2 * np.tanh(np.minimum(z_lex, 0.0) / 1.2))
    synergy = np.minimum(np.maximum(z_frame_res, 0.0), np.maximum(z_invar, 0.0))
    return np.column_stack([
        lex_neg_guarded,
        lex_pos,
        z_frame_res,
        z_invar,
        synergy,
    ])


def load_v38_bundle(path):
    raw = path.read_bytes()
    if len(raw) > MAX_MODEL_BYTES:
        raise ValueError("V3.8 bundle exceeds size limit")
    spec = json.loads(raw)
    if not isinstance(spec, dict) or spec.get("schema") != "texttrace-v38-register-invariant-v1":
        raise ValueError("Invalid V3.8 bundle schema")

    lex_path = path.parent / spec["lexical_file"]
    if file_hash(lex_path) != spec["lexical_sha256"]:
        raise ValueError("V3.8 lexical sub-artifact hash mismatch")
    lexical = load_pilot(lex_path)

    rt = spec["register_router"]
    r_terms, r_idf, r_w, r_b = rt["terms"], rt["idf"], np.asarray(rt["weights"], dtype=float), np.asarray(rt["intercept"], dtype=float)
    if (r_w.shape != (len(REGISTERS), len(r_terms)) or r_b.shape != (len(REGISTERS),)
            or len(r_idf) != len(r_terms) or not np.all(np.isfinite(r_w)) or not np.all(np.isfinite(r_b))):
        raise ValueError("Invalid V3.8 register router")
    r_vec = CountVectorizer(vocabulary={t: i for i, t in enumerate(r_terms)}, ngram_range=(1, 2), token_pattern=FRAME_PATTERN, lowercase=False)
    r_tf = TfidfTransformer(sublinear_tf=True)
    r_tf.idf_ = np.asarray(r_idf, dtype=float)

    fr = spec["frame"]
    f_terms, f_idf, f_w = fr["terms"], fr["idf"], np.asarray(fr["weights"], dtype=float)
    f_b = float(fr["intercept"])
    f_reg_means = np.asarray(fr["human_register_means"], dtype=float)
    if (len(f_terms) != len(f_idf) or len(f_terms) != len(f_w) or f_reg_means.shape != (len(REGISTERS),)
            or not np.all(np.isfinite(f_w)) or not finite_number(f_b)):
        raise ValueError("Invalid V3.8 frame channel")
    f_vec = CountVectorizer(vocabulary={t: i for i, t in enumerate(f_terms)}, ngram_range=(1, 3), token_pattern=FRAME_PATTERN, lowercase=False)
    f_tf = TfidfTransformer(sublinear_tf=True)
    f_tf.idf_ = np.asarray(f_idf, dtype=float)

    st_spec = spec["invariant_style"]
    centers = np.asarray(st_spec["register_centers"], dtype=float)
    scales = np.asarray(st_spec["register_scales"], dtype=float)
    inv_mult = np.asarray(st_spec["invariance_multipliers"], dtype=float)
    s_w = np.asarray(st_spec["weights"], dtype=float)
    s_b = float(st_spec["intercept"])
    if (centers.shape != (len(REGISTERS), V38_STYLE_DIM) or scales.shape != (len(REGISTERS), V38_STYLE_DIM)
            or inv_mult.shape != (V38_STYLE_DIM,) or s_w.shape != (V38_STYLE_DIM,)
            or np.any(scales <= 0) or not np.all(np.isfinite(s_w)) or not finite_number(s_b)):
        raise ValueError("Invalid V3.8 invariant style channel")

    m_spec = spec["meta"]
    m_w = np.asarray(m_spec["weights"], dtype=float)
    m_b = float(m_spec["intercept"])
    if m_w.shape != (5,) or np.any(m_w < -1e-9) or not np.all(np.isfinite(m_w)) or not finite_number(m_b):
        raise ValueError("Invalid V3.8 non-negative meta-combiner")

    return {
        "spec": spec,
        "lexical": lexical,
        "router": (r_vec, r_tf, r_w, r_b),
        "frame": (f_vec, f_tf, f_w, f_b, f_reg_means),
        "style": (centers, scales, inv_mult, s_w, s_b),
        "meta": (m_w, m_b),
    }


def score_v38_bundle(bundle, texts, return_channels=False):
    z_lex, lex_ok = score_texts(bundle["lexical"], texts)
    reg_probs = predict_register_probs(texts, bundle["router"])

    masked = [mask_topic_text(t) for t in texts]
    f_vec, f_tf, f_w, f_b, f_reg_means = bundle["frame"]
    f_mat = f_tf.transform(f_vec.transform(masked))
    z_frame_raw = np.asarray(f_mat @ f_w, dtype=float) + f_b
    z_frame_res = z_frame_raw - (reg_probs @ f_reg_means)
    frame_ok = np.asarray(f_mat.getnnz(axis=1) > 0)

    centers, scales, inv_mult, s_w, s_b = bundle["style"]
    raw_style = np.asarray([v38_style_vector(t) for t in texts], dtype=float)
    res_style = residualize_style_matrix(raw_style, reg_probs, centers, scales) * inv_mult
    z_invar = res_style @ s_w + s_b

    m_w, m_b = bundle["meta"]
    eta = v38_meta_design(z_lex, z_frame_res, z_invar) @ m_w + m_b
    long_ok = np.asarray([len(tokens(t)) >= MIN_WORDS for t in texts])
    known = lex_ok & frame_ok & long_ok
    probs = expit(eta)
    if return_channels:
        return probs, known, {"z_lex": z_lex, "z_frame_res": z_frame_res, "z_invar": z_invar, "reg_probs": reg_probs}
    return probs, known

