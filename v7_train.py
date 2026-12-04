"""Train TextTrace V7.1 Champion Classical Stack AND fuse with already-trained V8 MiniLM."""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import time

import joblib
import numpy as np
from scipy.sparse import hstack
from scipy.special import expit
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from research_lab.autonomous.trial import evaluate, threshold
from v6_ensemble_experiment import group_bit
from v6_rhythm_experiment import load_inputs
import v50_runtime
from v7_detector import (
    V7_DIR,
    V7_MANIFEST_PATH,
    V7_MODEL_PATH,
    _domain_design,
    _safe_logit,
    extract_v50_channels,
    extract_v7_style_features,
    score_v7_bundle,
)
import v8_detector

REPORT_V7_DIR = Path("reports/v7_multiview")
REPORT_V8_DIR = Path("reports/v8_neural_hybrid")


def _lr_head(x, y, *, c=0.1, sample_weight=None):
    return make_pipeline(StandardScaler(), LogisticRegression(C=c, max_iter=1000)).fit(
        x, y, logisticregression__sample_weight=sample_weight
    )


def main() -> None:
    t0 = time.monotonic()
    parts, bodies = load_inputs()
    v50_bundle, _ = v50_runtime.load()

    fit_part, cal_part, tune_part = parts["fit"], parts["cal"], parts["tune"]
    fit_texts = [bodies[int(i)] for i in fit_part["row_index"]]
    cal_texts = [bodies[int(i)] for i in cal_part["row_index"]]
    tune_texts = [bodies[int(i)] for i in tune_part["row_index"]]
    tune_flat = [" ".join(t.split()) for t in tune_texts]
    y_fit, g_fit, y_cal, y_tune = fit_part["y"], fit_part["groups"], cal_part["y"], tune_part["y"]

    split = np.array([group_bit(g) for g in cal_part["groups"]])
    fusion_texts = [cal_texts[i] for i in np.where(split)[0]]
    fusion_flat = [" ".join(t.split()) for t in fusion_texts]
    cutoff_texts = [cal_texts[i] for i in np.where(~split)[0]]
    y_fusion, y_cutoff = y_cal[split], y_cal[~split]

    print("[V7.1+V8] Extracting V50 register-residualized channels...")
    v50_fit = extract_v50_channels(fit_texts, v50_bundle)
    v50_fus_clean = extract_v50_channels(fusion_texts, v50_bundle)
    v50_fus_flat = extract_v50_channels(fusion_flat, v50_bundle)
    v50_cut = extract_v50_channels(cutoff_texts, v50_bundle)
    v50_tune_clean = extract_v50_channels(tune_texts, v50_bundle)
    v50_tune_flat = extract_v50_channels(tune_flat, v50_bundle)

    _, ch_fit, st50_fit, _ = v50_fit
    v50_refit_lr = _lr_head(ch_fit, y_fit, c=0.1)
    oof_v50 = np.zeros(len(y_fit), dtype=np.float64)
    for tr, va in StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=56).split(ch_fit, y_fit, g_fit):
        oof_v50[va] = _lr_head(ch_fit[tr], y_fit[tr], c=0.1).predict_proba(ch_fit[va])[:, 1]
    hard_v50 = (y_fit == 0) & (oof_v50 >= np.quantile(oof_v50[y_fit == 0], 0.90))
    v50_hard_lr = _lr_head(ch_fit, y_fit, c=0.1, sample_weight=np.where(hard_v50, 3.0, 1.0))
    v50_style_lr = _lr_head(np.column_stack([ch_fit[:, [0, 3]], st50_fit]), y_fit, c=0.1)

    print("[V7.1+V8] Fitting Champion V7.1 word + char_wb + stylometrics...")
    word_vec = TfidfVectorizer(
        ngram_range=(1, 3), max_features=80_000, min_df=3, sublinear_tf=True,
        strip_accents="unicode", dtype=np.float32,
    ).fit(fit_texts)
    char_vec = TfidfVectorizer(
        analyzer="char_wb", ngram_range=(3, 5), max_features=80_000, min_df=4,
        sublinear_tf=True, dtype=np.float32,
    ).fit(fit_texts)

    x_fit_w = word_vec.transform(fit_texts)
    x_fit_c = char_vec.transform(fit_texts)
    x_fit_comb = hstack([x_fit_w, x_fit_c], format="csr")
    x_fit_s = extract_v7_style_features(fit_texts)

    word_lr = LogisticRegression(C=3.0, max_iter=1000).fit(x_fit_w, y_fit)
    char_lr = LogisticRegression(C=3.0, max_iter=1000).fit(x_fit_c, y_fit)
    hard_lr = LogisticRegression(C=2.0, max_iter=1000).fit(x_fit_comb, y_fit, sample_weight=np.where(hard_v50, 3.5, 1.0))
    style_hgb = HistGradientBoostingClassifier(
        max_iter=250, max_depth=6, learning_rate=0.06, min_samples_leaf=25, l2_regularization=1.0, random_state=42,
    ).fit(x_fit_s, y_fit)

    def _build_meta_inputs(texts_list, v50_tup):
        v50_raw, v50_ch, v50_st, routes = v50_tup
        xw, xc = word_vec.transform(texts_list), char_vec.transform(texts_list)
        xcomb = hstack([xw, xc], format="csr")
        xs = extract_v7_style_features(texts_list)
        base_p = np.column_stack([
            v50_raw,
            v50_refit_lr.predict_proba(v50_ch)[:, 1],
            v50_hard_lr.predict_proba(v50_ch)[:, 1],
            v50_style_lr.predict_proba(np.column_stack([v50_ch[:, [0, 3]], v50_st]))[:, 1],
            word_lr.predict_proba(xw)[:, 1],
            char_lr.predict_proba(xc)[:, 1],
            hard_lr.predict_proba(xcomb)[:, 1],
            style_hgb.predict_proba(xs)[:, 1],
        ])
        base_z = _safe_logit(base_p)
        return _domain_design(base_z, routes), np.column_stack([base_z, v50_ch, routes, xs])

    xdom_fc, xtree_fc = _build_meta_inputs(fusion_texts, v50_fus_clean)
    xdom_ff, xtree_ff = _build_meta_inputs(fusion_flat, v50_fus_flat)
    xdom_fus = np.vstack([xdom_fc, xdom_ff])
    xtree_fus = np.vstack([xtree_fc, xtree_ff])
    y_fus_aug = np.concatenate([y_fusion, y_fusion])

    meta_domain_lr = _lr_head(xdom_fus, y_fus_aug, c=0.025)
    meta_hgb = HistGradientBoostingClassifier(
        max_iter=160, max_depth=4, learning_rate=0.04, min_samples_leaf=30, l2_regularization=3.0, random_state=42,
    ).fit(xtree_fus, y_fus_aug)

    bundle = {
        "uses_v50": True,
        "word_vec": word_vec,
        "char_vec": char_vec,
        "word_lr": word_lr,
        "char_lr": char_lr,
        "hard_lr": hard_lr,
        "style_hgb": style_hgb,
        "v50_refit_lr": v50_refit_lr,
        "v50_hard_lr": v50_hard_lr,
        "v50_style_lr": v50_style_lr,
        "meta_domain_lr": meta_domain_lr,
        "meta_hgb": meta_hgb,
        "blend_weight_lr": 0.70,
        "model_version": "texttrace-v7.1-hybrid-stack",
    }

    p_v7_fus_c, _ = score_v7_bundle(bundle, fusion_texts, v50_precomputed=v50_fus_clean)
    p_v7_fus_f, _ = score_v7_bundle(bundle, fusion_flat, v50_precomputed=v50_fus_flat)
    p_v7_cut, _ = score_v7_bundle(bundle, cutoff_texts, v50_precomputed=v50_cut)
    p_v7_tune_c, _ = score_v7_bundle(bundle, tune_texts, v50_precomputed=v50_tune_clean)
    p_v7_tune_f, _ = score_v7_bundle(bundle, tune_flat, v50_precomputed=v50_tune_flat)

    v7_cuts = {
        name: float(threshold(p_v7_cut, y_cutoff, fpr))
        for fpr, name in ((0.005, "strict"), (0.01, "balanced"), (0.02, "sensitive"), (0.05, "high_recall"))
    }
    v7_cuts["human_low"] = float(np.quantile(p_v7_cut[y_cutoff == 1], 0.05))
    bundle["thresholds"] = v7_cuts

    V7_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump(bundle, V7_MODEL_PATH, compress=3)
    v7_sha = sha256(V7_MODEL_PATH.read_bytes()).hexdigest()
    V7_MANIFEST_PATH.write_text(json.dumps({
        "model_version": bundle["model_version"],
        "artifact": V7_MODEL_PATH.name,
        "sha256": v7_sha,
        "size_mb": round(V7_MODEL_PATH.stat().st_size / (1024 * 1024), 2),
        "thresholds": v7_cuts,
        "tune_clean_auroc": round(float(roc_auc_score(y_tune, p_v7_tune_c)), 5),
        "tune_flat_auroc": round(float(roc_auc_score(y_tune, p_v7_tune_f)), 5),
    }, indent=2), encoding="utf-8")
    print(f"[V7.1] Saved Champion V7.1 ({V7_MODEL_PATH.stat().st_size/(1024*1024):.2f} MB) | tune_clean AUROC={roc_auc_score(y_tune, p_v7_tune_c):.5f} | tune_flat AUROC={roc_auc_score(y_tune, p_v7_tune_f):.5f}")

    # Now fuse already-trained MiniLM-L6-H384 with Champion V7.1!
    if (v8_detector.V8_NEURAL_DIR / "config.json").is_file():
        print("[V8] Scoring already-trained MiniLM-L6-H384 on fusion/cutoff/tune and fusing with Champion V7.1...")
        p_nn_fus_c = v8_detector.score_neural(fusion_texts)
        p_nn_fus_f = v8_detector.score_neural(fusion_flat)
        p_nn_cut = v8_detector.score_neural(cutoff_texts)
        p_nn_tune_c = v8_detector.score_neural(tune_texts)
        p_nn_tune_f = v8_detector.score_neural(tune_flat)

        z_nn_fus = _safe_logit(np.concatenate([p_nn_fus_c, p_nn_fus_f]))
        z_v7_fus = _safe_logit(np.concatenate([p_v7_fus_c, p_v7_fus_f]))
        best_w, best_auc = 0.15, -1.0
        for w in np.linspace(0.0, 0.5, 21):
            auc = float(roc_auc_score(y_fus_aug, expit(w * z_nn_fus + (1.0 - w) * z_v7_fus)))
            if auc > best_auc:
                best_auc, best_w = auc, float(round(w, 3))
        print(f"[V8] Selected fusion blend weight_neural={best_w:.3f} (fusion clean+flat AUROC={best_auc:.5f})")

        p_hyb_cut = expit(best_w * _safe_logit(p_nn_cut) + (1.0 - best_w) * _safe_logit(p_v7_cut))
        v8_cuts = {
            name: float(threshold(p_hyb_cut, y_cutoff, fpr))
            for fpr, name in ((0.005, "strict"), (0.01, "balanced"), (0.02, "sensitive"), (0.05, "high_recall"))
        }
        v8_cuts["human_low"] = float(np.quantile(p_hyb_cut[y_cutoff == 1], 0.05))

        p_hyb_tune_c = expit(best_w * _safe_logit(p_nn_tune_c) + (1.0 - best_w) * _safe_logit(p_v7_tune_c))
        p_hyb_tune_f = expit(best_w * _safe_logit(p_nn_tune_f) + (1.0 - best_w) * _safe_logit(p_v7_tune_f))

        results = {
            "model_version": "texttrace-v8-neural-hybrid",
            "backbone": "MiniLM-L6-H384 + V7.1 Hybrid Super-Stack",
            "blend_weight_neural": best_w,
            "thresholds": v8_cuts,
            "tune_clean": {},
            "tune_flat": {},
        }
        print("\n=== CHAMPION V8 NEURAL + V7.1 HYBRID EVALUATION (HELD-OUT TUNE) ===")
        for view_name, scores_arr in (("tune_clean", p_hyb_tune_c), ("tune_flat", p_hyb_tune_f)):
            auroc = float(roc_auc_score(y_tune, scores_arr))
            auprc = float(average_precision_score(y_tune, scores_arr))
            print(f"\n[V8 Champion · {view_name}] AUROC={auroc:.5f}  AUPRC={auprc:.5f}")
            for fpr, mode_name in ((0.005, "strict"), (0.01, "balanced"), (0.02, "sensitive"), (0.05, "high_recall")):
                cut = v8_cuts[mode_name]
                m = evaluate(tune_part, scores_arr, cut, scores_arr)
                results[view_name][str(fpr)] = {
                    "mode": mode_name,
                    "threshold": cut,
                    "ai_recall": m["ai_recall"]["rate"],
                    "human_fpr": m["human_fpr"]["rate"],
                    "auroc": auroc,
                    "auprc": auprc,
                    "ai_count": m["ai_recall"]["count"],
                    "ai_n": m["ai_recall"]["n"],
                    "human_fp_count": m["human_fpr"]["count"],
                    "human_n": m["human_fpr"]["n"],
                }
                print(
                    f"  target_fpr={fpr:<5} ({mode_name:11s}): "
                    f"AI_recall={m['ai_recall']['rate']*100:6.2f}% ({m['ai_recall']['count']}/{m['ai_recall']['n']})  "
                    f"Human_FPR={m['human_fpr']['rate']*100:5.2f}% ({m['human_fpr']['count']}/{m['human_fpr']['n']})"
                )

        meta = {
            "model_version": "texttrace-v8-neural-hybrid",
            "backbone": "MiniLM-L6-H384",
            "max_length": 256,
            "blend_weight_neural": best_w,
            "thresholds": v8_cuts,
        }
        joblib.dump(meta, v8_detector.V8_META_PATH, compress=3)
        v8_detector.V8_MANIFEST_PATH.write_text(json.dumps({
            **meta,
            "tune_clean_auroc": round(float(roc_auc_score(y_tune, p_hyb_tune_c)), 5),
            "tune_flat_auroc": round(float(roc_auc_score(y_tune, p_hyb_tune_f)), 5),
        }, indent=2), encoding="utf-8")
        REPORT_V8_DIR.mkdir(parents=True, exist_ok=True)
        (REPORT_V8_DIR / "RESULTS.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
        print(f"\n[V8] Updated V8 Champion Hybrid meta & report in {time.monotonic()-t0:.1f}s")


if __name__ == "__main__":
    main()
