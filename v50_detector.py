"""TextTrace V5.0 Multi-Channel Domain-Residualized Concordance Detector (Data-Only Safe JSON)."""
from collections import Counter
from functools import lru_cache
import json
import math
from pathlib import Path
import re
import warnings
import zlib

import numpy as np
from scipy.sparse import hstack
from scipy.special import expit, logit, softmax
from sklearn.exceptions import ConvergenceWarning
from sklearn.feature_extraction.text import CountVectorizer, TfidfTransformer, TfidfVectorizer
from sklearn.linear_model import LogisticRegression, RidgeClassifier
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.neural_network import MLPClassifier

from dataset import MIN_WORDS, tokens
from model_io import finite_number
from research_pool import file_hash
from v37_rhythm_features import FRAME_PATTERN, mask_topic_text, normalize_flat, split_sentences
from v38_detector import v38_style_vector

V50_MAX_MODEL_BYTES = 64 * 1024 * 1024  # 64 MiB safe ceiling for multi-domain JSON bundle
V50_SCHEMA = "texttrace-v50-concordance-v1"
V50_REGISTERS = (
    "academic",
    "literary",
    "news",
    "essays",
    "forum_qa",
    "reviews",
    "technical",
    "encyclopedic",
)
STYLE_CLIP = 6.0
_PUNCT_SET = (",", ".", ";", ":", "-", "—", "(", ")", "?", "!", '"', "'")


def v50_macro_register(genre: str) -> int:
    g = (genre or "").strip().lower()
    if any(k in g for k in ("abstract", "biomedical", "sci_gen", "scix", "medicine")):
        return 0  # academic
    if any(k in g for k in ("book", "literary", "poetry", "creative", "narrative", "wp", "roct")):
        return 1  # literary
    if any(k in g for k in ("news", "press", "government", "civic", "tldr", "journalism", "finance")):
        return 2  # news
    if any(k in g for k in ("essay", "student", "persuasive")):
        return 3  # essays
    if any(k in g for k in ("forum", "debate", "cmv", "eli5", "open_qa", "qa_expository", "reddit")):
        return 4  # forum_qa
    if "review" in g or "yelp" in g or "amazon" in g:
        return 5  # reviews
    if any(k in g for k in ("technical", "standard", "documentation", "se", "code")):
        return 6  # technical
    return 7  # encyclopedic / general


def _shannon_entropy(counts: Counter) -> float:
    total = sum(counts.values())
    if total <= 0:
        return 0.0
    return float(-sum((c / total) * math.log2(c / total) for c in counts.values() if c > 0))


@lru_cache(maxsize=131072)
def v50_style_vector(text: str) -> list[float]:
    """Structural, rhythm, burstiness, paragraph-cadence, and local-entropy feature vector."""
    base = v38_style_vector(text)
    raw = text or ""
    flat = normalize_flat(raw)
    words = tokens(flat)
    n_words = max(len(words), 1)

    # 1. Paragraph length coefficient of variation
    paras = [tokens(p) for p in re.split(r"\n\s*\n+", raw.strip()) if p.strip()]
    para_lens = [len(p) for p in paras if p]
    if len(para_lens) >= 2:
        para_len_cv = float(np.std(para_lens) / max(float(np.mean(para_lens)), 1.0))
    else:
        para_len_cv = 0.0

    # 2 & 8. Adjacent sentence length jump ratio & sentence length IQR/median
    sents = split_sentences(flat)
    sent_toks = [tokens(s) for s in sents if tokens(s)]
    sent_lens = [len(st) for st in sent_toks]
    if len(sent_lens) >= 2:
        diffs = [abs(sent_lens[i + 1] - sent_lens[i]) for i in range(len(sent_lens) - 1)]
        adj_sent_jump = float(np.mean(diffs) / max(float(np.mean(sent_lens)), 1.0))
        q25, q75 = np.percentile(sent_lens, [25, 75])
        sent_len_iqr_ratio = float((q75 - q25) / max(float(np.median(sent_lens)), 1.0))
    else:
        adj_sent_jump = 0.0
        sent_len_iqr_ratio = 0.0

    # 3. Sentence-opening token entropy (normalized by log2(S))
    if len(sent_toks) >= 2:
        openers = Counter(st[0].lower() for st in sent_toks)
        sent_open_entropy = _shannon_entropy(openers) / max(math.log2(len(sent_toks)), 1.0)
    else:
        sent_open_entropy = 0.0

    # 4. Hapax legomena ratio (words occurring exactly once)
    w_freq = Counter(w.lower() for w in words)
    hapax_ratio = sum(1 for c in w_freq.values() if c == 1) / n_words

    # 5 & 6. Punctuation diversity entropy & dash/semicolon density
    p_counts = Counter(ch for ch in raw if ch in _PUNCT_SET)
    punct_diversity = _shannon_entropy(p_counts) / math.log2(len(_PUNCT_SET))
    dash_semi_rate = (raw.count("—") + raw.count(" - ") + raw.count(";")) / (n_words / 100.0)

    # 7. First-half vs second-half zlib compression drift
    if len(flat) >= 240:
        mid = len(flat) // 2
        b1 = flat[:mid].encode("utf-8")
        b2 = flat[mid:].encode("utf-8")
        r1 = len(zlib.compress(b1, level=6)) / max(len(b1), 1)
        r2 = len(zlib.compress(b2, level=6)) / max(len(b2), 1)
        comp_half_drift = abs(r1 - r2)
    else:
        comp_half_drift = 0.0

    return base + [
        min(para_len_cv, 4.0),
        min(adj_sent_jump, 4.0),
        sent_open_entropy,
        hapax_ratio,
        punct_diversity,
        min(dash_semi_rate, 10.0) / 10.0,
        comp_half_drift,
        min(sent_len_iqr_ratio, 4.0),
    ]


V50_STYLE_DIM = len(v50_style_vector("First sentence here. Second longer sentence follows right after."))


def _predict_router_probs(texts: list[str], router_tuple) -> tuple[np.ndarray, np.ndarray]:
    vec, tf, w, b = router_tuple
    masked = [mask_topic_text(t) for t in texts]
    mat = tf.transform(vec.transform(masked))
    logits = np.asarray(mat @ w.T, dtype=float) + b
    probs = softmax(logits, axis=1)
    # Normalized entropy in [0, 1] measures register uncertainty / OOD-ness
    eps = np.clip(probs, 1e-9, 1.0)
    ent = -np.sum(eps * np.log2(eps), axis=1) / math.log2(len(V50_REGISTERS))
    return probs, ent


def _residualize_style(raw_style: np.ndarray, reg_probs: np.ndarray, centers: np.ndarray, scales: np.ndarray) -> np.ndarray:
    exp_center = reg_probs @ centers
    exp_scale = np.maximum(reg_probs @ scales, 1e-4)
    return np.clip((raw_style - exp_center) / exp_scale, -STYLE_CLIP, STYLE_CLIP)


def _mlp_forward(x: np.ndarray, mlp_spec: dict) -> np.ndarray:
    """Pure NumPy forward pass for 2-layer ReLU MLP + linear skip stored as plain JSON arrays."""
    h = x
    for w, b in zip(mlp_spec["layer_weights"][:-1], mlp_spec["layer_biases"][:-1]):
        h = np.maximum(0.0, h @ np.asarray(w, dtype=float) + np.asarray(b, dtype=float))
    w_out = np.asarray(mlp_spec["layer_weights"][-1], dtype=float)
    b_out = np.asarray(mlp_spec["layer_biases"][-1], dtype=float)
    mlp_logit = (h @ w_out + b_out).reshape(-1)
    lin_w = np.asarray(mlp_spec["linear_weights"], dtype=float)
    lin_b = float(mlp_spec["linear_intercept"])
    return 0.55 * mlp_logit + 0.45 * (x @ lin_w + lin_b)


def v50_concordance_design(
    z_lex_res: np.ndarray,
    z_frame_res: np.ndarray,
    z_rhythm_res: np.ndarray,
    router_entropy: np.ndarray,
    z_neural_res: np.ndarray | None = None,
) -> np.ndarray:
    """Monotonic concordance-guarded meta-features preventing single-channel domain false positives."""
    zl = np.asarray(z_lex_res, dtype=float)
    zf = np.asarray(z_frame_res, dtype=float)
    zr = np.asarray(z_rhythm_res, dtype=float)
    ent = np.asarray(router_entropy, dtype=float)

    # Structural support gate: how strongly topic-free syntax + rhythm support AI
    struct_gate = expit(0.75 * zr + 0.65 * zf - 0.85)
    # Dampen isolated positive lexical spikes when structural/rhythm channels look human
    lex_guarded_pos = (0.35 + 0.65 * struct_gate) * (3.0 * np.tanh(np.maximum(zl, 0.0) / 3.0))
    # Preserve strong human lexical evidence when structure is not overwhelmingly AI
    lex_human_pull = (1.0 - 0.5 * struct_gate) * (2.5 * np.tanh(np.minimum(zl, 0.0) / 2.5))
    # Cross-channel concordance: requires BOTH lexical and structural/rhythm channels > 0
    concordance_min = np.minimum(np.maximum(zl, 0.0), np.maximum(0.6 * zr + 0.4 * zf, 0.0))
    # Three-way human safety anchor: if >=2 channels are clearly negative, pull down
    human_consensus = np.minimum(0.0, np.median(np.column_stack([zl, zf, zr]), axis=1))
    # Router OOD damper (non-positive feature; positive weight lowers AI logit on unfamiliar registers)
    ood_damper = -ent * np.maximum(0.0, 1.0 - struct_gate)

    cols = [
        lex_guarded_pos,
        lex_human_pull,
        zf,
        zr,
        concordance_min,
        human_consensus,
        ood_damper,
    ]
    if z_neural_res is not None:
        zn = np.asarray(z_neural_res, dtype=float)
        neural_concord = np.minimum(np.maximum(zn, 0.0), np.maximum(0.5 * zl + 0.5 * zr, 0.0))
        cols.extend([zn, neural_concord])
    return np.column_stack(cols)


def _fit_router(masked_texts: list[str], genres: list[str], seed: int = 42) -> dict:
    reg_y = np.asarray([v50_macro_register(g) for g in genres], dtype=int)
    present = sorted(set(reg_y.tolist()))
    eff_min_df = 1 if len(masked_texts) < 40 else 3
    vec = CountVectorizer(ngram_range=(1, 2), token_pattern=FRAME_PATTERN, lowercase=False, min_df=eff_min_df, max_features=8000)
    tf = TfidfTransformer(sublinear_tf=True)
    x_mat = tf.fit_transform(vec.fit_transform(masked_texts))
    vocab_inv = [t for t, _ in sorted(vec.vocabulary_.items(), key=lambda kv: kv[1])]
    n_reg = len(V50_REGISTERS)
    w_full = np.zeros((n_reg, len(vocab_inv)), dtype=float)
    b_full = np.full(n_reg, -6.0, dtype=float)
    if len(present) >= 2:
        clf = LogisticRegression(C=1.5, max_iter=500, random_state=seed)
        clf.fit(x_mat, reg_y)
        if len(present) == 2:
            w_full[present[1]] = clf.coef_[0]
            w_full[present[0]] = -clf.coef_[0]
            b_full[present[1]] = float(clf.intercept_[0])
            b_full[present[0]] = -float(clf.intercept_[0])
        else:
            for idx, cls_id in enumerate(clf.classes_):
                w_full[int(cls_id)] = clf.coef_[idx]
                b_full[int(cls_id)] = float(clf.intercept_[idx])
    else:
        only = present[0] if present else 0
        b_full[only] = 6.0
    return {
        "terms": vocab_inv,
        "idf": np.round(tf.idf_, 6).tolist(),
        "weights": np.round(w_full, 6).tolist(),
        "intercept": np.round(b_full, 6).tolist(),
        "_compiled": (vec, tf, w_full, b_full),
    }


def _human_register_stats(values: np.ndarray, is_human: np.ndarray, reg_ids: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Compute per-register human centers and scales with shrinkage toward global human distribution."""
    n_reg = len(V50_REGISTERS)
    h_vals = values[is_human]
    if len(h_vals) == 0:
        h_vals = values
    g_mean = np.median(h_vals, axis=0) if h_vals.ndim == 2 else float(np.median(h_vals))
    if h_vals.ndim == 2:
        q25, q75 = np.percentile(h_vals, [25, 75], axis=0)
        g_scale = np.maximum((q75 - q25) / 1.349, np.maximum(np.std(h_vals, axis=0), 1e-3))
        centers = np.zeros((n_reg, values.shape[1]), dtype=float)
        scales = np.zeros((n_reg, values.shape[1]), dtype=float)
    else:
        q25, q75 = np.percentile(h_vals, [25, 75])
        g_scale = max(float((q75 - q25) / 1.349), float(np.std(h_vals)), 0.25)
        centers = np.zeros(n_reg, dtype=float)
        scales = np.zeros(n_reg, dtype=float)

    for r_id in range(n_reg):
        mask = is_human & (reg_ids == r_id)
        cnt = int(mask.sum())
        alpha = cnt / (cnt + 25.0)
        if cnt >= 5:
            sub = values[mask]
            if values.ndim == 2:
                loc_m = np.median(sub, axis=0)
                sq25, sq75 = np.percentile(sub, [25, 75], axis=0)
                loc_s = np.maximum((sq75 - sq25) / 1.349, np.maximum(np.std(sub, axis=0), 1e-3))
            else:
                loc_m = float(np.median(sub))
                sq25, sq75 = np.percentile(sub, [25, 75])
                loc_s = max(float((sq75 - sq25) / 1.349), float(np.std(sub)), 0.25)
            centers[r_id] = alpha * loc_m + (1.0 - alpha) * g_mean
            scales[r_id] = alpha * loc_s + (1.0 - alpha) * g_scale
        else:
            centers[r_id] = g_mean
            scales[r_id] = g_scale
    return centers, scales


def _fit_base_channels(
    texts: list[str],
    masked: list[str],
    style_mat: np.ndarray,
    y: np.ndarray,
    genres: list[str],
    *,
    max_lex_features: int = 35000,
    max_frame_features: int = 16000,
    seed: int = 42,
) -> dict:
    is_human = y == 0
    reg_ids = np.asarray([v50_macro_register(g) for g in genres], dtype=int)
    router = _fit_router(masked, genres, seed=seed)
    reg_probs, _ = _predict_router_probs(texts, router["_compiled"])

    # Channel 1: Sublinear Word (1-2) + Char-wb (3-5) Lexical/Subword Logistic
    eff_min_df = 1 if len(texts) < 30 else 3
    w_vec = TfidfVectorizer(analyzer="word", ngram_range=(1, 2), sublinear_tf=True, min_df=eff_min_df, max_features=max_lex_features)
    c_vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True, min_df=eff_min_df, max_features=max_lex_features)
    xw = w_vec.fit_transform(texts)
    xc = c_vec.fit_transform(texts)
    x_lex = hstack([xw, xc])
    lex_clf = LogisticRegression(C=1.2, class_weight="balanced", solver="lbfgs", max_iter=400, random_state=seed)
    lex_clf.fit(x_lex, y)
    lex_raw = np.asarray(x_lex @ lex_clf.coef_[0] + float(lex_clf.intercept_[0]), dtype=float)
    lex_centers, lex_scales = _human_register_stats(lex_raw, is_human, reg_ids)

    # Channel 2: Topic-Masked Syntactic Frame (1-3) Logistic
    f_vec = CountVectorizer(ngram_range=(1, 3), token_pattern=FRAME_PATTERN, lowercase=False, min_df=eff_min_df, max_features=max_frame_features)
    f_tf = TfidfTransformer(sublinear_tf=True)
    x_fr = f_tf.fit_transform(f_vec.fit_transform(masked))
    fr_clf = LogisticRegression(C=1.0, class_weight="balanced", solver="lbfgs", max_iter=400, random_state=seed)
    fr_clf.fit(x_fr, y)
    fr_raw = np.asarray(x_fr @ fr_clf.coef_[0] + float(fr_clf.intercept_[0]), dtype=float)
    fr_centers, fr_scales = _human_register_stats(fr_raw, is_human, reg_ids)

    # Channel 3: 64-Dim Register-Residualized Rhythm + Entropy 2-Layer ReLU MLP + Linear Skip
    st_centers, st_scales = _human_register_stats(style_mat, is_human, reg_ids)
    res_style = _residualize_style(style_mat, reg_probs, st_centers, st_scales)
    lin_clf = LogisticRegression(C=0.8, class_weight="balanced", max_iter=400, random_state=seed)
    lin_clf.fit(res_style, y)
    use_es = len(texts) >= 200
    mlp = MLPClassifier(
        hidden_layer_sizes=(48, 24),
        activation="relu",
        alpha=0.02,
        batch_size=min(256, max(16, len(texts) // 4)),
        learning_rate_init=1.5e-3,
        max_iter=45,
        early_stopping=use_es,
        n_iter_no_change=6,
        random_state=seed,
    )
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", ConvergenceWarning)
        mlp.fit(res_style, y)
    mlp_spec = {
        "register_centers": np.round(st_centers, 6).tolist(),
        "register_scales": np.round(st_scales, 6).tolist(),
        "layer_weights": [np.round(w, 6).tolist() for w in mlp.coefs_],
        "layer_biases": [np.round(b, 6).tolist() for b in mlp.intercepts_],
        "linear_weights": np.round(lin_clf.coef_[0], 6).tolist(),
        "linear_intercept": round(float(lin_clf.intercept_[0]), 6),
    }
    rhy_raw = _mlp_forward(res_style, mlp_spec)
    rhy_centers, rhy_scales = _human_register_stats(rhy_raw, is_human, reg_ids)
    mlp_spec["score_register_centers"] = np.round(rhy_centers, 6).tolist()
    mlp_spec["score_register_scales"] = np.round(rhy_scales, 6).tolist()

    return {
        "router": router,
        "lex": (w_vec, c_vec, lex_clf.coef_[0].astype(float), float(lex_clf.intercept_[0]), lex_centers, lex_scales),
        "frame": (f_vec, f_tf, fr_clf.coef_[0].astype(float), float(fr_clf.intercept_[0]), fr_centers, fr_scales),
        "rhythm": (st_centers, st_scales, rhy_centers, rhy_scales, mlp_spec),
    }


def _score_compiled_channels(
    compiled: dict,
    texts: list[str],
    masked: list[str] | None = None,
    style_mat: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    if masked is None:
        masked = [mask_topic_text(t) for t in texts]
    if style_mat is None:
        style_mat = np.asarray([v50_style_vector(t) for t in texts], dtype=float)

    vec_r, tf_r, w_r, b_r = compiled["router"]["_compiled"] if isinstance(compiled["router"], dict) else compiled["router"]
    mat_r = tf_r.transform(vec_r.transform(masked))
    reg_probs = softmax(np.asarray(mat_r @ w_r.T, dtype=float) + b_r, axis=1)
    eps = np.clip(reg_probs, 1e-9, 1.0)
    reg_ent = -np.sum(eps * np.log2(eps), axis=1) / math.log2(len(V50_REGISTERS))

    w_vec, c_vec, l_coef, l_int, l_cen, l_scl = compiled["lex"]
    xw = w_vec.transform(texts)
    xc = c_vec.transform(texts)
    x_lex = hstack([xw, xc])
    lex_raw = np.asarray(x_lex @ l_coef + l_int, dtype=float)
    z_lex_res = (lex_raw - (reg_probs @ l_cen)) / np.maximum(reg_probs @ l_scl, 0.25)
    lex_ok = np.asarray(x_lex.getnnz(axis=1) > 0)

    f_vec, f_tf, f_coef, f_int, f_cen, f_scl = compiled["frame"]
    x_fr = f_tf.transform(f_vec.transform(masked))
    fr_raw = np.asarray(x_fr @ f_coef + f_int, dtype=float)
    z_frame_res = (fr_raw - (reg_probs @ f_cen)) / np.maximum(reg_probs @ f_scl, 0.25)
    frame_ok = np.asarray(x_fr.getnnz(axis=1) > 0)

    st_cen, st_scl, r_cen, r_scl, mlp_spec = compiled["rhythm"]
    res_style = _residualize_style(style_mat, reg_probs, st_cen, st_scl)
    rhy_raw = _mlp_forward(res_style, mlp_spec)
    z_rhythm_res = (rhy_raw - (reg_probs @ r_cen)) / np.maximum(reg_probs @ r_scl, 0.25)

    return z_lex_res, z_frame_res, z_rhythm_res, reg_probs, reg_ent, (lex_ok & frame_ok)


def fit_v50_bundle(
    train_rows: list[dict],
    *,
    max_lex_features: int = 35000,
    max_frame_features: int = 16000,
    oof_splits: int = 3,
    target_human_fpr: float = 0.008,
    model_version: str = "texttrace-v50-concordance",
    seed: int = 42,
) -> dict:
    """Fit full V5.0 multi-channel concordance detector with grouped OOF human-tail calibration."""
    texts = [r["text"] for r in train_rows]
    masked = [mask_topic_text(t) for t in texts]
    style_mat = np.asarray([v50_style_vector(t) for t in texts], dtype=float)
    y = np.asarray([1 if r["label"] == "ai" else 0 for r in train_rows], dtype=int)
    genres = [str(r.get("genre") or "general") for r in train_rows]
    groups = np.asarray([str(r.get("cluster_id") or r.get("fold_group") or i) for i, r in enumerate(train_rows)])

    n_groups = len(set(groups.tolist()))
    eff_splits = min(oof_splits, n_groups) if n_groups >= 2 else 1
    oof_zl = np.zeros(len(train_rows), dtype=float)
    oof_zf = np.zeros(len(train_rows), dtype=float)
    oof_zr = np.zeros(len(train_rows), dtype=float)
    oof_ent = np.zeros(len(train_rows), dtype=float)

    if eff_splits >= 2 and len(set(y.tolist())) == 2:
        sgkf = StratifiedGroupKFold(n_splits=eff_splits)
        for tr_i, va_i in sgkf.split(texts, y, groups):
            if len(set(y[tr_i].tolist())) < 2:
                continue
            fold_comp = _fit_base_channels(
                [texts[k] for k in tr_i], [masked[k] for k in tr_i], style_mat[tr_i],
                y[tr_i], [genres[k] for k in tr_i],
                max_lex_features=max_lex_features, max_frame_features=max_frame_features, seed=seed,
            )
            zl, zf, zr, _, ent, _ = _score_compiled_channels(
                fold_comp, [texts[k] for k in va_i], [masked[k] for k in va_i], style_mat[va_i],
            )
            oof_zl[va_i], oof_zf[va_i], oof_zr[va_i], oof_ent[va_i] = zl, zf, zr, ent
    else:
        full_tmp = _fit_base_channels(
            texts, masked, style_mat, y, genres,
            max_lex_features=max_lex_features, max_frame_features=max_frame_features, seed=seed,
        )
        oof_zl, oof_zf, oof_zr, _, oof_ent, _ = _score_compiled_channels(full_tmp, texts, masked, style_mat)

    design_oof = v50_concordance_design(oof_zl, oof_zf, oof_zr, oof_ent)
    sample_w = np.where(y == 0, 2.5, 1.0)
    meta_clf = LogisticRegression(C=0.6, max_iter=500, random_state=seed)
    meta_clf.fit(design_oof, y, sample_weight=sample_w)
    meta_w = np.maximum(0.0, meta_clf.coef_[0]).astype(float)
    if np.sum(meta_w) < 1e-6:
        meta_w = np.array([0.25, 0.20, 0.20, 0.25, 0.10, 0.0, 0.0], dtype=float)
    raw_eta_oof = design_oof @ meta_w + float(meta_clf.intercept_[0])

    human_etas = raw_eta_oof[y == 0]
    reg_ids = np.asarray([v50_macro_register(g) for g in genres], dtype=int)
    if len(human_etas) >= 20:
        global_q = float(np.quantile(human_etas, 1.0 - target_human_fpr))
        reg_qs = [
            float(np.quantile(raw_eta_oof[(y == 0) & (reg_ids == r_id)], min(0.992, 1.0 - target_human_fpr * 1.25)))
            for r_id in range(len(V50_REGISTERS))
            if int(((y == 0) & (reg_ids == r_id)).sum()) >= 30
        ]
        anchor_eta = max(global_q, float(np.percentile(reg_qs, 75))) if reg_qs else global_q
    else:
        anchor_eta = 0.0

    cal_shift = float(logit(0.55) - anchor_eta)
    oof_probs = expit(raw_eta_oof + cal_shift)
    human_q995 = float(np.quantile(oof_probs[y == 0], 0.995)) if len(human_etas) >= 20 else 0.85

    final_comp = _fit_base_channels(
        texts, masked, style_mat, y, genres,
        max_lex_features=max_lex_features, max_frame_features=max_frame_features, seed=seed,
    )
    return _assemble_and_compile_v50(
        final_comp, meta_w, float(meta_clf.intercept_[0]) + cal_shift,
        len(train_rows), eff_splits, target_human_fpr, human_q995, model_version,
    )


def _assemble_and_compile_v50(
    final_comp: dict,
    meta_w: np.ndarray,
    meta_b: float,
    n_train: int,
    eff_splits: int,
    target_fpr: float,
    human_q995: float,
    model_version: str,
) -> dict:
    w_vec, c_vec, l_coef, l_int, l_cen, l_scl = final_comp["lex"]
    f_vec, f_tf, f_coef, f_int, f_cen, f_scl = final_comp["frame"]
    _, _, _, _, mlp_spec = final_comp["rhythm"]
    router_dict = {k: v for k, v in final_comp["router"].items() if k != "_compiled"}
    w_terms = [t for t, _ in sorted(w_vec.vocabulary_.items(), key=lambda kv: kv[1])]
    c_terms = [t for t, _ in sorted(c_vec.vocabulary_.items(), key=lambda kv: kv[1])]
    f_terms = [t for t, _ in sorted(f_vec.vocabulary_.items(), key=lambda kv: kv[1])]

    spec = {
        "schema": V50_SCHEMA,
        "metadata": {
            "model_version": model_version,
            "n_train_docs": n_train,
            "n_registers": len(V50_REGISTERS),
            "registers": list(V50_REGISTERS),
            "oof_splits": eff_splits,
            "target_human_fpr": target_fpr,
            "oof_human_q995_prob": round(human_q995, 6),
            "recommended_cutoffs": {
                "balanced": {"lower": 0.45, "upper": 0.55},
                "conservative": {"lower": 0.45, "upper": 0.85},
            },
        },
        "register_router": router_dict,
        "lexical_channel": {
            "word_terms": w_terms,
            "word_idf": np.round(w_vec.idf_, 6).tolist(),
            "char_terms": c_terms,
            "char_idf": np.round(c_vec.idf_, 6).tolist(),
            "weights": np.round(l_coef, 6).tolist(),
            "intercept": round(l_int, 6),
            "human_register_centers": np.round(l_cen, 6).tolist(),
            "human_register_scales": np.round(l_scl, 6).tolist(),
        },
        "frame_channel": {
            "terms": f_terms,
            "idf": np.round(f_tf.idf_, 6).tolist(),
            "weights": np.round(f_coef, 6).tolist(),
            "intercept": round(f_int, 6),
            "human_register_centers": np.round(f_cen, 6).tolist(),
            "human_register_scales": np.round(f_scl, 6).tolist(),
        },
        "rhythm_channel": mlp_spec,
        "meta_calibrator": {
            "weights": np.round(meta_w, 6).tolist(),
            "intercept": round(meta_b, 6),
        },
    }
    return _compile_v50_spec(spec)


def _compile_v50_spec(spec: dict) -> dict:
    if not isinstance(spec, dict) or spec.get("schema") != V50_SCHEMA:
        raise ValueError("Invalid V5.0 bundle schema")
    n_reg = len(V50_REGISTERS)

    rt = spec["register_router"]
    r_terms = rt["terms"]
    r_idf = np.asarray(rt["idf"], dtype=float)
    r_w = np.asarray(rt["weights"], dtype=float)
    r_b = np.asarray(rt["intercept"], dtype=float)
    if r_w.shape != (n_reg, len(r_terms)) or r_b.shape != (n_reg,) or len(r_idf) != len(r_terms) or not np.all(np.isfinite(r_w)):
        raise ValueError("Invalid V5.0 register router")
    r_vec = CountVectorizer(vocabulary={t: i for i, t in enumerate(r_terms)}, ngram_range=(1, 2), token_pattern=FRAME_PATTERN, lowercase=False)
    r_tf = TfidfTransformer(sublinear_tf=True)
    r_tf.idf_ = r_idf

    lx = spec["lexical_channel"]
    w_terms, c_terms = lx["word_terms"], lx["char_terms"]
    l_coef = np.asarray(lx["weights"], dtype=float)
    l_int = float(lx["intercept"])
    l_cen = np.asarray(lx["human_register_centers"], dtype=float)
    l_scl = np.asarray(lx["human_register_scales"], dtype=float)
    if len(l_coef) != len(w_terms) + len(c_terms) or l_cen.shape != (n_reg,) or np.any(l_scl <= 0) or not np.all(np.isfinite(l_coef)) or not finite_number(l_int):
        raise ValueError("Invalid V5.0 lexical channel")
    w_vec = TfidfVectorizer(analyzer="word", ngram_range=(1, 2), sublinear_tf=True, vocabulary={t: i for i, t in enumerate(w_terms)})
    w_vec.idf_ = np.asarray(lx["word_idf"], dtype=float)
    c_vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True, vocabulary={t: i for i, t in enumerate(c_terms)})
    c_vec.idf_ = np.asarray(lx["char_idf"], dtype=float)

    fr = spec["frame_channel"]
    f_terms = fr["terms"]
    f_coef = np.asarray(fr["weights"], dtype=float)
    f_int = float(fr["intercept"])
    f_cen = np.asarray(fr["human_register_centers"], dtype=float)
    f_scl = np.asarray(fr["human_register_scales"], dtype=float)
    if len(f_coef) != len(f_terms) or f_cen.shape != (n_reg,) or np.any(f_scl <= 0) or not np.all(np.isfinite(f_coef)):
        raise ValueError("Invalid V5.0 frame channel")
    f_vec = CountVectorizer(vocabulary={t: i for i, t in enumerate(f_terms)}, ngram_range=(1, 3), token_pattern=FRAME_PATTERN, lowercase=False)
    f_tf = TfidfTransformer(sublinear_tf=True)
    f_tf.idf_ = np.asarray(fr["idf"], dtype=float)

    rh = spec["rhythm_channel"]
    st_cen = np.asarray(rh["register_centers"], dtype=float)
    st_scl = np.asarray(rh["register_scales"], dtype=float)
    r_cen = np.asarray(rh["score_register_centers"], dtype=float)
    r_scl = np.asarray(rh["score_register_scales"], dtype=float)
    if st_cen.shape != (n_reg, V50_STYLE_DIM) or st_scl.shape != (n_reg, V50_STYLE_DIM) or np.any(st_scl <= 0):
        raise ValueError("Invalid V5.0 rhythm channel")

    mc = spec["meta_calibrator"]
    m_w = np.asarray(mc["weights"], dtype=float)
    m_b = float(mc["intercept"])
    if m_w.shape != (7,) or np.any(m_w < -1e-9) or not np.all(np.isfinite(m_w)) or not finite_number(m_b):
        raise ValueError("Invalid V5.0 meta calibrator")

    return {
        "spec": spec,
        "router": (r_vec, r_tf, r_w, r_b),
        "lex": (w_vec, c_vec, l_coef, l_int, l_cen, l_scl),
        "frame": (f_vec, f_tf, f_coef, f_int, f_cen, f_scl),
        "rhythm": (st_cen, st_scl, r_cen, r_scl, rh),
        "meta": (m_w, m_b),
    }


def save_v50_bundle(bundle: dict, path: Path) -> str:
    from research_lab.contracts.paths import atomic_write_json

    atomic_write_json(path, bundle["spec"])
    return file_hash(path)


def load_v50_bundle(path: Path) -> dict:
    raw = Path(path).read_bytes()
    if len(raw) > V50_MAX_MODEL_BYTES:
        raise ValueError("V5.0 bundle exceeds safe size ceiling")
    return _compile_v50_spec(json.loads(raw))


def score_v50_bundle(bundle: dict, texts: list[str], *, return_channels: bool = False):
    zl, zf, zr, reg_probs, reg_ent, chan_ok = _score_compiled_channels(bundle, texts)
    m_w, m_b = bundle["meta"]
    eta = v50_concordance_design(zl, zf, zr, reg_ent) @ m_w + m_b
    probs = expit(eta)
    long_ok = np.asarray([len(tokens(t)) >= MIN_WORDS for t in texts], dtype=bool)
    known = chan_ok & long_ok
    if return_channels:
        return probs, known, {
            "z_lex_res": zl,
            "z_frame_res": zf,
            "z_rhythm_res": zr,
            "register_probs": reg_probs,
            "register_entropy": reg_ent,
            "registers": list(V50_REGISTERS),
        }
    return probs, known






