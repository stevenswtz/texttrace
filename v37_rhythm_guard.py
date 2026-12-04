"""V3.7 register-invariant rhythm, topic-masked frame, and FPR-guarded evaluation."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import re
from time import perf_counter

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit, logit
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold

from controlled_universal import (
    GPT,
    QWEN,
    REPORT as CU_REPORT,
    block,
    cases,
    data as load_cu_data,
    differences,
    fit_models as fit_baseline_models,
    freeze as cu_freeze,
    predict as predict_baseline,
    report as evaluate_report,
    select,
    summarize,
)
from corpus_verify import digest, json_lines
from dataset import MIN_WORDS, tokens
from gpt6_diagnostics import INTAKE as GPT6_INTAKE, weighted_training_rows
from model_io import write_json
from pilot_model import export_blocks
from release_diagnostics import policy
from research_pool import file_hash
from v32_manual_chatgpt import load_all_admitted_humans
from v33_experiment import fit as fit_lexical, margins as lexical_margins
from v34_research import hard_negatives
from v37_rhythm_features import (
    FRAME_PATTERN,
    load_v37_bundle,
    mask_topic_text,
    meta_design,
    rhythm_features,
    score_v37_bundle,
)

REPORT = Path("reports/v37_rhythm_guard")
DEFAULT_ARTIFACTS = Path("data/v37-rhythm-guard/artifacts")
RHYTHM_CLIP = 5.0


def _source_moderated_rows(units):
    source_counts = Counter(u["source_group"] for u in units)
    rows, base_weights = weighted_training_rows(units)
    mod = np.asarray([
        w / math.sqrt(source_counts[r["source_group"]])
        for r, w in zip(rows, base_weights)
    ], dtype=float)
    return rows, mod / mod.mean()


def fit_v37_channels(units):
    rows, weights = _source_moderated_rows(units)
    texts = [r["text"] for r in rows]
    y = np.asarray([int(r["label"] == "ai") for r in rows], dtype=int)

    lexical = fit_lexical(rows, sample_weights=weights)

    masked_texts = [mask_topic_text(t) for t in texts]
    min_df = 3 if len(rows) >= 60 else 2
    f_vec = TfidfVectorizer(
        ngram_range=(1, 3),
        token_pattern=FRAME_PATTERN,
        lowercase=False,
        min_df=min_df,
        max_features=25000,
        sublinear_tf=True,
    )
    f_mat = f_vec.fit_transform(masked_texts)
    f_clf = LogisticRegression(C=0.5, max_iter=1000, random_state=42)
    f_clf.fit(f_mat, y, sample_weight=weights)

    r_mat = np.asarray([rhythm_features(t) for t in texts], dtype=float)
    center = np.median(r_mat, axis=0)
    q25, q75 = np.percentile(r_mat, [25, 75], axis=0)
    iqr_scale = (q75 - q25) / 1.349
    std_scale = np.std(r_mat, axis=0)
    scale = np.maximum(np.where(iqr_scale > 1e-4, iqr_scale, std_scale), 1e-4)
    r_norm = np.clip((r_mat - center) / scale, -RHYTHM_CLIP, RHYTHM_CLIP)
    r_clf = LogisticRegression(C=0.25, max_iter=1000, random_state=42)
    r_clf.fit(r_norm, y, sample_weight=weights)

    return lexical, (f_vec, f_clf), (center, scale, r_clf)


def channel_margins(channels, texts):
    lexical, (f_vec, f_clf), (center, scale, r_clf) = channels
    z_lex, lex_known = lexical_margins(lexical, texts)
    f_mat = f_vec.transform([mask_topic_text(t) for t in texts])
    z_frame = f_clf.decision_function(f_mat)
    frame_known = np.asarray(f_mat.getnnz(axis=1) > 0)
    r_mat = np.asarray([rhythm_features(t) for t in texts], dtype=float)
    r_norm = np.clip((r_mat - center) / scale, -RHYTHM_CLIP, RHYTHM_CLIP)
    z_rhythm = r_clf.decision_function(r_norm)
    return z_lex, z_frame, z_rhythm, lex_known, frame_known


def _fit_monotone_1d(z_oof, y_oof):
    z = np.asarray(z_oof, dtype=float)
    y = np.asarray(y_oof, dtype=float)

    def loss(params):
        slope, intercept = params
        eta = np.clip(slope * z + intercept, -30.0, 30.0)
        p = expit(eta)
        ce = -np.mean(y * np.log(p + 1e-12) + (1.0 - y) * np.log(1.0 - p + 1e-12))
        return ce + 0.01 * (slope - 1.0) ** 2

    res = minimize(loss, x0=[1.0, 0.0], method="L-BFGS-B", bounds=[(0.05, 5.0), (-10.0, 10.0)])
    return float(res.x[0]), float(res.x[1])


def _fit_nonneg_meta(design, y, human_penalty=1.5, quantile_guard=0.985):
    X = np.asarray(design, dtype=float)
    y = np.asarray(y, dtype=float)
    pos = max(float(y.sum()), 1.0)
    neg = max(float((1.0 - y).sum()), 1.0)
    sample_w = np.where(y > 0.5, 0.5 / pos, (0.5 * human_penalty) / neg)

    def objective(params):
        w, b = params[:4], params[4]
        eta = np.clip(X @ w + b, -30.0, 30.0)
        p = expit(eta)
        ce = -np.sum(sample_w * (y * np.log(p + 1e-12) + (1.0 - y) * np.log(1.0 - p + 1e-12)))
        reg = 0.02 * float(np.sum(w ** 2))
        return float(ce + reg)

    res = minimize(
        objective,
        x0=[0.35, 0.45, 0.65, 0.65, 0.0],
        method="L-BFGS-B",
        bounds=[(0.0, 4.0)] * 4 + [(-12.0, 12.0)],
    )
    w = np.maximum(res.x[:4], 0.0)
    b = float(res.x[4])
    human_eta = (X[y < 0.5] @ w) + b
    target_upper = float(logit(0.55))
    q_human = float(np.quantile(human_eta, quantile_guard)) if human_eta.size else target_upper
    shift = max(0.0, q_human - target_upper)
    return w, float(b - shift), {"raw_intercept": b, "human_tail_quantile": q_human, "guard_shift": shift}


def filter_disjoint_hard_humans(hard_rows, eval_rows, humans_meta):
    eval_sources = {r["source_group"] for r in eval_rows}
    eval_ids = {r["human_group"] for r in eval_rows} | {r["id"] for r in eval_rows}
    eval_authors = {a for r in eval_rows for a in r.get("author_keys", ())}
    out = []
    for row in hard_rows:
        norm_authors = {" ".join(tokens(a)) for a in humans_meta[row["id"]]["author_groups"]}
        if (row["source_group"] not in eval_sources and row["id"] not in eval_ids
                and not eval_authors.intersection(norm_authors)):
            out.append(row | {"norm_authors": norm_authors})
    return out


def fit_v37_system(units, disjoint_hard_humans=()):
    sources = sorted({u["source_group"] for u in units})
    n_splits = min(5, len(sources)) if len(sources) >= 2 else 2
    group_key = [u["source_group"] for u in units] if len(sources) >= 2 else [u["prompt_family_id"] for u in units]

    oof_lex, oof_frame, oof_rhythm, oof_y = [], [], [], []
    seen_hard_ids = set()
    for tr_idx, va_idx in GroupKFold(n_splits=n_splits).split(units, groups=group_key):
        tr_units = [units[i] for i in tr_idx]
        va_units = [units[i] for i in va_idx]
        fold_channels = fit_v37_channels(tr_units)
        va_rows, _ = weighted_training_rows(va_units)

        tr_sources = {u["source_group"] for u in tr_units}
        tr_authors = {a for u in tr_units for a in u["author_keys"]}
        va_hard = [
            r for r in disjoint_hard_humans
            if r["id"] not in seen_hard_ids and r["source_group"] not in tr_sources
            and not tr_authors.intersection(r["norm_authors"])
        ]
        seen_hard_ids.update(r["id"] for r in va_hard)
        combined = va_rows + va_hard
        zl, zf, zr, _, _ = channel_margins(fold_channels, [r["text"] for r in combined])
        oof_lex.extend(zl.tolist())
        oof_frame.extend(zf.tolist())
        oof_rhythm.extend(zr.tolist())
        oof_y.extend(int(r["label"] == "ai") for r in combined)

    oof_y_arr = np.asarray(oof_y, dtype=float)
    f_slope, f_bias = _fit_monotone_1d(oof_frame, oof_y_arr)
    r_slope, r_bias = _fit_monotone_1d(oof_rhythm, oof_y_arr)
    meta_w, meta_b, guard_meta = _fit_nonneg_meta(meta_design(oof_lex, oof_frame, oof_rhythm), oof_y_arr)
    full_channels = fit_v37_channels(units)
    return {
        "channels": full_channels,
        "frame_cal": (f_slope, f_bias),
        "rhythm_cal": (r_slope, r_bias),
        "meta": (meta_w, meta_b),
        "guard_meta": guard_meta,
        "inner_oof_rows": len(oof_y),
    }


def predict_v37(system, texts):
    zl, zf, zr, lex_ok, frame_ok = channel_margins(system["channels"], texts)
    long_ok = np.asarray([len(tokens(t)) >= MIN_WORDS for t in texts])
    f_slope, f_bias = system["frame_cal"]
    r_slope, r_bias = system["rhythm_cal"]
    m_w, m_b = system["meta"]
    p_frame = expit(f_slope * zf + f_bias)
    p_rhythm = expit(r_slope * zr + r_bias)
    p_guard = expit(meta_design(zl, zf, zr) @ m_w + m_b)
    return {
        "rhythm_stylometry": (p_rhythm, long_ok),
        "topic_masked_frame": (p_frame, frame_ok & long_ok),
        "v37_fpr_guarded": (p_guard, lex_ok & frame_ok & long_ok),
    }


def export_v37_fit(system, directory, name, protocol_sha, units):
    directory.mkdir(parents=True, exist_ok=True)
    lexical, (f_vec, f_clf), (center, scale, r_clf) = system["channels"]
    lex_file = f"{name}-v37-lexical.json"
    lex_path = directory / lex_file
    meta = {
        "model_version": f"texttrace-v37-{name}",
        "protocol_sha256": protocol_sha,
        "training_group_count": len(units),
    }
    write_json(lex_path, export_blocks(*lexical, float(logit(0.45)), float(logit(0.55)), meta))
    bundle_path = directory / f"{name}-v37-fpr-guarded.json"
    m_w, m_b = system["meta"]
    payload = {
        "schema": "texttrace-v37-fpr-guarded-v1",
        "lexical_file": lex_file,
        "lexical_sha256": file_hash(lex_path),
        "frame": {
            "terms": f_vec.get_feature_names_out().tolist(),
            "idf": f_vec.idf_.tolist(),
            "weights": f_clf.coef_[0].tolist(),
            "intercept": float(f_clf.intercept_[0]),
            "calibration": {"slope": system["frame_cal"][0], "intercept": system["frame_cal"][1]},
        },
        "rhythm": {
            "center": center.tolist(),
            "scale": scale.tolist(),
            "clip": RHYTHM_CLIP,
            "weights": r_clf.coef_[0].tolist(),
            "intercept": float(r_clf.intercept_[0]),
            "calibration": {"slope": system["rhythm_cal"][0], "intercept": system["rhythm_cal"][1]},
        },
        "meta": {
            "weights": m_w.tolist(),
            "intercept": m_b,
            "guard": system["guard_meta"],
            "human_cutoff": 0.45,
            "ai_cutoffs": [0.55, 0.85],
        },
        "metadata": meta,
    }
    write_json(bundle_path, payload)
    sample = [units[0]["human"]["text"], units[0]["ai_variants"][0]["text"]]
    loaded = load_v37_bundle(bundle_path)
    actual_p, actual_ok = score_v37_bundle(loaded, sample)
    exp_p, exp_ok = predict_v37(system, sample)["v37_fpr_guarded"]
    np.testing.assert_allclose(actual_p, exp_p, atol=1e-9)
    assert np.array_equal(actual_ok, exp_ok)
    return {lex_path.name: file_hash(lex_path), bundle_path.name: file_hash(bundle_path)}


def formatting_diagnostics(bundle_path, eval_rows):
    bundle = load_v37_bundle(bundle_path)
    texts = [r["text"] for r in eval_rows]
    base_p, base_ok = score_v37_bundle(bundle, texts)
    base_cls = np.where(base_ok & (base_p >= 0.55), 1, np.where(base_ok & (base_p <= 0.45), -1, 0))
    transforms = {
        "newlines_to_spaces": lambda s: " ".join(s.split()),
        "hard_line_wrap": lambda s: re.sub(r"(.{45,70}) ", r"\1\n", s),
        "paragraph_spacing": lambda s: s.replace("\n\n", "\n\n\n"),
        "typographic_quotes_dashes": lambda s: s.replace("’", "'").replace("“", '"').replace("”", '"'),
    }
    out = {}
    for name, fn in transforms.items():
        alt = [fn(t) for t in texts]
        p, ok = score_v37_bundle(bundle, alt)
        cls = np.where(ok & (p >= 0.55), 1, np.where(ok & (p <= 0.45), -1, 0))
        out[name] = {
            "changed_inputs": int(sum(a != b for a, b in zip(texts, alt))),
            "classification_flips": int((cls != base_cls).sum()),
            "max_abs_score_delta": float(np.max(np.abs(p - base_p))),
        }
    return out


def gpt6_standalone_diagnostics(bundle_path, baseline_models):
    standalone_path = GPT6_INTAKE / "ai-only.jsonl"
    receipt = json.loads(Path("reports/gpt6_batch_72/intake.json").read_text())
    if file_hash(standalone_path) != receipt["standalone"]["artifact_sha256"]:
        raise ValueError("GPT-6 standalone intake hash mismatch")
    rows = list(json_lines(standalone_path))
    texts = [r["text"] for r in rows]
    y = np.asarray(["ai"] * len(rows))
    bundle = load_v37_bundle(bundle_path)
    v37_p, v37_ok = score_v37_bundle(bundle, texts)
    base_preds = predict_baseline(baseline_models, texts)
    combined = {
        "baseline_c_lexical": base_preds["lexical"],
        "baseline_c_stylometry": base_preds["stylometry"],
        "baseline_c_blend": base_preds["blend"],
        "v37_fpr_guarded": (v37_p, v37_ok),
    }
    out = {}
    for name, (p, ok) in combined.items():
        out[name] = {str(cut): policy(y, p, ok, upper=cut) for cut in (0.55, 0.85)}
    return {"n_ai_only": len(rows), "models": out}


def execute(artifact_dir=DEFAULT_ARTIFACTS):
    started = perf_counter()
    saved_frozen = json.loads((CU_REPORT / "frozen-inputs.json").read_text())
    if cu_freeze() != saved_frozen:
        raise ValueError("Frozen controlled_universal development inputs drifted")
    protocol_sha = file_hash(REPORT / "PROTOCOL.md")
    overlay, train, val, session = load_cu_data()
    humans_meta, _ = load_all_admitted_humans()
    hard_extra, hard_audit = hard_negatives(train, val)

    arm_units = select(overlay, "C_expanded_gpt6", session)
    sealed_units = block(arm_units, val)
    sealed_hard = filter_disjoint_hard_humans(hard_extra, val, humans_meta)

    base_models = fit_baseline_models(sealed_units)
    base_val_raw = predict_baseline(base_models, [r["text"] for r in val])
    base_val = {f"baseline_c_{k}": v for k, v in base_val_raw.items()}

    v37_sealed = fit_v37_system(sealed_units, sealed_hard)
    artifact_hashes = export_v37_fit(v37_sealed, artifact_dir, "C_expanded_gpt6", protocol_sha, sealed_units)
    v37_val = predict_v37(v37_sealed, [r["text"] for r in val])
    merged_val = {**base_val, **v37_val}

    oof_merged = {k: (np.zeros(len(train)), np.zeros(len(train), dtype=bool)) for k in merged_val}
    oof_folds = {}
    for source in sorted({r["source_group"] for r in train}):
        idx = [i for i, r in enumerate(train) if r["source_group"] == source]
        eval_rows = [train[i] for i in idx]
        fold_units = block(arm_units, eval_rows)
        fold_hard = filter_disjoint_hard_humans(hard_extra, eval_rows, humans_meta)
        fold_base = {
            f"baseline_c_{k}": v
            for k, v in predict_baseline(fit_baseline_models(fold_units), [r["text"] for r in eval_rows]).items()
        }
        fold_sys = fit_v37_system(fold_units, fold_hard)
        fold_v37 = predict_v37(fold_sys, [r["text"] for r in eval_rows])
        oof_folds[source] = {
            "fit": cases(fold_units),
            "disjoint_hard_humans": len(fold_hard),
            "eval_rows": len(eval_rows),
            "meta_weights": [round(float(x), 5) for x in fold_sys["meta"][0]],
            "guard": fold_sys["guard_meta"],
        }
        for k, (p, ok) in {**fold_base, **fold_v37}.items():
            oof_merged[k][0][idx] = p
            oof_merged[k][1][idx] = ok

    omissions = {}
    for gen in (GPT, QWEN):
        eval_rows = [r for r in val if r["generator"] == gen]
        om_units = block(select(overlay, "C_expanded_gpt6", session, omit=gen), eval_rows)
        om_hard = filter_disjoint_hard_humans(hard_extra, eval_rows, humans_meta)
        assert all(a["generator"] != gen for u in om_units for a in u["ai_variants"])
        om_base = {
            f"baseline_c_{k}": v
            for k, v in predict_baseline(fit_baseline_models(om_units), [r["text"] for r in eval_rows]).items()
        }
        om_sys = fit_v37_system(om_units, om_hard)
        om_v37 = predict_v37(om_sys, [r["text"] for r in eval_rows])
        omissions[gen] = {
            "fit": cases(om_units),
            "disjoint_hard_humans": len(om_hard),
            "metrics": evaluate_report(eval_rows, {**om_base, **om_v37}),
        }

    bundle_path = artifact_dir / "C_expanded_gpt6-v37-fpr-guarded.json"
    paired_vs_blend = {
        "sealed_validation": differences(
            val, {"v37": base_val["baseline_c_blend"]}, {"v37": v37_val["v37_fpr_guarded"]}
        )["v37"],
        "source_oof": differences(
            train, {"v37": oof_merged["baseline_c_blend"]}, {"v37": oof_merged["v37_fpr_guarded"]}
        )["v37"],
    }
    paired_vs_style = {
        "source_oof": differences(
            train, {"v37": oof_merged["baseline_c_stylometry"]}, {"v37": oof_merged["rhythm_stylometry"]}
        )["v37"],
    }

    saved_cu = json.loads((CU_REPORT / "results.json").read_text())["C_expanded_gpt6"]
    assert evaluate_report(val, {"blend": base_val["baseline_c_blend"]})["blend"]["thresholds"]["0.55"]["overall"]["ai_detected"] == (
        saved_cu["sealed_validation"]["blend"]["thresholds"]["0.55"]["overall"]["ai_detected"]
    )

    out = {
        "schema_version": 1,
        "protocol_sha256": protocol_sha,
        "frozen_inputs_sha256": file_hash(CU_REPORT / "frozen-inputs.json"),
        "hard_negative_pool": hard_audit["selection"],
        "sealed_fit_summary": {
            "fit": cases(sealed_units),
            "disjoint_hard_humans": len(sealed_hard),
            "meta_weights": [round(float(x), 5) for x in v37_sealed["meta"][0]],
            "meta_intercept": float(v37_sealed["meta"][1]),
            "guard": v37_sealed["guard_meta"],
        },
        "sealed_validation": evaluate_report(val, merged_val),
        "source_oof_folds": oof_folds,
        "source_oof": evaluate_report(train, oof_merged),
        "generator_omissions": omissions,
        "paired_differences_vs_baseline_blend": paired_vs_blend,
        "paired_differences_rhythm_vs_baseline_style": paired_vs_style,
        "gpt6_standalone": gpt6_standalone_diagnostics(bundle_path, base_models),
        "formatting_invariance": formatting_diagnostics(bundle_path, val),
        "runtime_seconds": round(perf_counter() - started, 3),
        "reserved_assignment_files_read_or_written": 0,
        "automated_pilot_files_read_or_scored": 0,
        "production_default_changed": False,
    }
    REPORT.mkdir(parents=True, exist_ok=True)
    write_json(REPORT / "results.json", out)
    write_json(REPORT / "artifacts.json", {
        "files": artifact_hashes,
        "output_directory": str(artifact_dir),
        "protocol_sha256": protocol_sha,
        "frozen_inputs_sha256": out["frozen_inputs_sha256"],
        "deployment_eligible": False,
    })
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts", type=Path, default=DEFAULT_ARTIFACTS)
    res = execute(parser.parse_args().artifacts)
    print("Done in", res["runtime_seconds"], "s")




