"""Train a compact, calibrated Chinese/CJK AI-text detector on HC3-Chinese."""
from __future__ import annotations

import json
from pathlib import Path
import sys

import joblib
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from cjk_detector import CJK_MODEL_PATH, canonicalize_cjk, extract_cjk_style_features
from scripts.build_dataset import HC3_ZH_URL, group_split, load_hc3


def main() -> int:
    cache_path = ROOT / "data/.cache/hc3_chinese_all.jsonl"
    rows = load_hc3(HC3_ZH_URL, cache_path, lang="zh", max_per_class=6000, min_chars=40)
    splits = group_split(rows, val_frac=0.12, test_frac=0.12, seed=42)

    tr_txt = [r["text"] for r in splits["train"]]
    tr_y = np.asarray([r["label"] for r in splits["train"]], dtype=np.int32)
    va_txt = [r["text"] for r in splits["val"]]
    va_y = np.asarray([r["label"] for r in splits["val"]], dtype=np.int32)
    te_txt = [r["text"] for r in splits["test"]]
    te_y = np.asarray([r["label"] for r in splits["test"]], dtype=np.int32)

    print(f"Splits: train={len(tr_txt)}, val={len(va_txt)}, test={len(te_txt)}")

    char_vec = TfidfVectorizer(
        analyzer="char",
        ngram_range=(1, 3),
        min_df=4,
        max_features=35000,
        sublinear_tf=True,
    )
    x_tr_c = char_vec.fit_transform([canonicalize_cjk(t) for t in tr_txt])
    x_va_c = char_vec.transform([canonicalize_cjk(t) for t in va_txt])
    x_te_c = char_vec.transform([canonicalize_cjk(t) for t in te_txt])

    char_lr = LogisticRegression(C=2.5, max_iter=1000, solver="lbfgs")
    char_lr.fit(x_tr_c, tr_y)

    x_tr_s = extract_cjk_style_features(tr_txt)
    x_va_s = extract_cjk_style_features(va_txt)
    x_te_s = extract_cjk_style_features(te_txt)

    style_hgb = HistGradientBoostingClassifier(max_iter=160, max_depth=5, learning_rate=0.06, random_state=42)
    style_hgb.fit(x_tr_s, tr_y)

    w_char = 0.78
    va_p = w_char * char_lr.predict_proba(x_va_c)[:, 1] + (1.0 - w_char) * style_hgb.predict_proba(x_va_s)[:, 1]
    te_p = w_char * char_lr.predict_proba(x_te_c)[:, 1] + (1.0 - w_char) * style_hgb.predict_proba(x_te_s)[:, 1]

    va_auc = roc_auc_score(va_y, va_p)
    te_auc = roc_auc_score(te_y, te_p)

    # Calibrate operating thresholds on validation human distribution
    va_hum = va_p[va_y == 0]
    strict_cut = float(max(0.75, np.quantile(va_hum, 0.99)))
    bal_cut = float(max(0.65, np.quantile(va_hum, 0.97)))
    sens_cut = float(max(0.55, np.quantile(va_hum, 0.94)))
    hr_cut = float(max(0.45, np.quantile(va_hum, 0.90)))

    te_rec_strict = float(np.mean(te_p[te_y == 1] >= strict_cut))
    te_fpr_strict = float(np.mean(te_p[te_y == 0] >= strict_cut))

    print(f"Val AUROC:  {va_auc:.5f}")
    print(f"Test AUROC: {te_auc:.5f}")
    print(f"Test Strict (@{strict_cut:.3f}): recall={te_rec_strict*100:.2f}%, FPR={te_fpr_strict*100:.2f}%")

    bundle = {
        "model_version": "texttrace-cjk-v1.0-hc3",
        "char_vec": char_vec,
        "char_lr": char_lr,
        "style_hgb": style_hgb,
        "blend_weight_char": w_char,
        "thresholds": {
            "strict": round(strict_cut, 4),
            "balanced": round(bal_cut, 4),
            "sensitive": round(sens_cut, 4),
            "high_recall": round(hr_cut, 4),
            "human_low": 0.38,
        },
        "metrics": {
            "val_auroc": round(float(va_auc), 5),
            "test_auroc": round(float(te_auc), 5),
            "test_strict_recall": round(te_rec_strict, 4),
            "test_strict_fpr": round(te_fpr_strict, 4),
            "train_rows": len(tr_txt),
            "test_rows": len(te_txt),
        },
    }

    CJK_MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(bundle, CJK_MODEL_PATH, compress=3)
    size_mb = CJK_MODEL_PATH.stat().st_size / (1024 * 1024)
    print(f"Saved {CJK_MODEL_PATH} ({size_mb:.2f} MB)")

    report_path = ROOT / "reports/cjk_v1/results.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(bundle["metrics"], indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
