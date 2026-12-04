"""Fine-tune DeBERTa-v3-small on Apple Silicon MPS GPU and fuse with V7 Classical Stack.

Strict zero-leakage protocol:
  - fit (13,155 docs): End-to-end DeBERTa-v3-small fine-tuning (2 epochs, bfloat16 autocast,
    35% random whitespace-flattening augmentation for formatting invariance).
  - fusion (1,630 docs): Checkpoint selection + neural/classical logit blend optimization.
  - cutoff (1,682 docs): Strict low-FPR threshold locking (0.5%, 1%, 2%, 5%).
  - tune (1,187 docs): Completely held-out final evaluation on tune_clean AND tune_flat.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import random
import time

import joblib
import numpy as np
from scipy.special import expit
from sklearn.metrics import average_precision_score, roc_auc_score
import torch
from torch.utils.data import DataLoader, Dataset
from transformers import (
    AutoModelForSequenceClassification,
    AutoTokenizer,
    get_cosine_schedule_with_warmup,
)

from research_lab.autonomous.trial import evaluate, threshold
from v6_ensemble_experiment import group_bit
from v6_rhythm_experiment import load_inputs
import v7_detector
from v8_detector import (
    V8_DIR,
    V8_MANIFEST_PATH,
    V8_META_PATH,
    V8_NEURAL_DIR,
    _safe_logit,
)

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
os.environ["TOKENIZERS_PARALLELISM"] = "false"

BASE_MODEL_DIR = Path("/Volumes/DevSSD/texttrace_lab/models/paws-paraphrase-minilm")
REPORT_DIR = Path("reports/v8_neural_hybrid")


class TextDataset(Dataset):
    def __init__(self, texts: list[str], labels: np.ndarray, *, flatten_prob: float = 0.0):
        self.texts = texts
        self.labels = labels.astype(np.int64)
        self.flatten_prob = flatten_prob

    def __len__(self) -> int:
        return len(self.texts)

    def __getitem__(self, idx: int):
        t = self.texts[idx]
        if self.flatten_prob > 0.0 and random.random() < self.flatten_prob:
            t = " ".join(t.split())
        return t, int(self.labels[idx])


def _predict_probs(model, tokenizer, texts: list[str], device, *, batch_size: int = 32, max_length: int = 256) -> np.ndarray:
    model.eval()
    probs = np.empty(len(texts), dtype=np.float64)
    use_bf16 = device.type in ("mps", "cuda")
    with torch.no_grad():
        for i in range(0, len(texts), batch_size):
            batch = texts[i : i + batch_size]
            enc = tokenizer(
                batch, padding=True, truncation=True, max_length=max_length, return_tensors="pt"
            ).to(device)
            if use_bf16:
                with torch.autocast(device_type=device.type, dtype=torch.bfloat16):
                    logits = model(**enc).logits.float()
            else:
                logits = model(**enc).logits.float()
            probs[i : i + len(batch)] = torch.softmax(logits, dim=-1)[:, 1].cpu().numpy()
    return probs


def main() -> None:
    t0 = time.monotonic()
    random.seed(42)
    np.random.seed(42)
    torch.manual_seed(42)

    device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    max_length = 256
    batch_size = 32
    grad_accum = 1
    epochs = 2
    lr = 4e-5

    print(f"[V8] Device={device}, base={BASE_MODEL_DIR.name}, max_length={max_length}, epochs={epochs}")
    parts, bodies = load_inputs()

    fit_part = parts["fit"]
    cal_part = parts["cal"]
    tune_part = parts["tune"]

    fit_texts = [bodies[int(i)] for i in fit_part["row_index"]]
    cal_texts = [bodies[int(i)] for i in cal_part["row_index"]]
    tune_texts = [bodies[int(i)] for i in tune_part["row_index"]]
    tune_flat = [" ".join(t.split()) for t in tune_texts]

    y_fit = fit_part["y"]
    y_cal = cal_part["y"]
    y_tune = tune_part["y"]

    split = np.array([group_bit(g) for g in cal_part["groups"]])
    if set(cal_part["groups"][split]) & set(cal_part["groups"][~split]):
        raise ValueError("Group crosses fusion and cutoff partitions")

    fusion_texts = [cal_texts[i] for i in np.where(split)[0]]
    fusion_flat = [" ".join(t.split()) for t in fusion_texts]
    cutoff_texts = [cal_texts[i] for i in np.where(~split)[0]]
    y_fusion = y_cal[split]
    y_cutoff = y_cal[~split]

    tokenizer = AutoTokenizer.from_pretrained(str(BASE_MODEL_DIR), local_files_only=True)
    model = AutoModelForSequenceClassification.from_pretrained(
        str(BASE_MODEL_DIR),
        num_labels=2,
        ignore_mismatched_sizes=True,
        local_files_only=True,
    ).to(device)

    def _collate(batch):
        txts = [b[0] for b in batch]
        lbls = torch.tensor([b[1] for b in batch], dtype=torch.long)
        enc = tokenizer(txts, padding=True, truncation=True, max_length=max_length, return_tensors="pt")
        return enc, lbls

    train_ds = TextDataset(fit_texts, y_fit, flatten_prob=0.35)
    train_loader = DataLoader(train_ds, batch_size=batch_size, shuffle=True, collate_fn=_collate)

    optimizer = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=0.01)
    total_steps = math.ceil(len(train_loader) / grad_accum) * epochs
    scheduler = get_cosine_schedule_with_warmup(
        optimizer, num_warmup_steps=max(10, int(0.1 * total_steps)), num_training_steps=total_steps
    )
    criterion = torch.nn.CrossEntropyLoss(label_smoothing=0.02)

    V8_NEURAL_DIR.mkdir(parents=True, exist_ok=True)
    best_fusion_auc = -1.0
    eval_every = max(1, len(train_loader) // 2)

    for epoch in range(1, epochs + 1):
        model.train()
        running_loss = 0.0
        optimizer.zero_grad(set_to_none=True)
        for step, (enc, lbls) in enumerate(train_loader, start=1):
            enc = {k: v.to(device) for k, v in enc.items()}
            lbls = lbls.to(device)
            with torch.autocast(device_type=device.type, dtype=torch.bfloat16):
                out = model(**enc)
                loss = criterion(out.logits.float(), lbls) / grad_accum
            loss.backward()
            running_loss += float(loss.item()) * grad_accum

            if step % grad_accum == 0 or step == len(train_loader):
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                optimizer.step()
                scheduler.step()
                optimizer.zero_grad(set_to_none=True)

            if step % 100 == 0:
                print(f"[V8] Epoch {epoch} step {step}/{len(train_loader)} | loss={running_loss/step:.4f} | {time.monotonic()-t0:.1f}s", flush=True)

            if step % eval_every == 0 or step == len(train_loader):
                p_fus = _predict_probs(model, tokenizer, fusion_texts, device, max_length=max_length)
                auc_fus = float(roc_auc_score(y_fusion, p_fus))
                avg_loss = running_loss / step
                elapsed = time.monotonic() - t0
                print(f"[V8] EVAL Epoch {epoch} step {step}/{len(train_loader)} | loss={avg_loss:.4f} | fusion_AUROC={auc_fus:.5f} | {elapsed:.1f}s", flush=True)
                if auc_fus > best_fusion_auc:
                    best_fusion_auc = auc_fus
                    model.save_pretrained(str(V8_NEURAL_DIR))
                    tokenizer.save_pretrained(str(V8_NEURAL_DIR))
                model.train()

    # Reload best checkpoint by fusion AUROC
    print(f"[V8] Best MiniLM fusion AUROC={best_fusion_auc:.5f}. Reloading best checkpoint for hybrid fusion...", flush=True)
    best_model = AutoModelForSequenceClassification.from_pretrained(str(V8_NEURAL_DIR), local_files_only=True).to(device)

    p_deb_fus_c = _predict_probs(best_model, tokenizer, fusion_texts, device, max_length=max_length)
    p_deb_fus_f = _predict_probs(best_model, tokenizer, fusion_flat, device, max_length=max_length)
    p_deb_cut = _predict_probs(best_model, tokenizer, cutoff_texts, device, max_length=max_length)
    p_deb_tune_c = _predict_probs(best_model, tokenizer, tune_texts, device, max_length=max_length)
    p_deb_tune_f = _predict_probs(best_model, tokenizer, tune_flat, device, max_length=max_length)

    # Load V7 classical stack predictions on the exact same splits
    v7_bundle = v7_detector.load_v7()
    p_v7_fus_c, _ = v7_detector.score_v7_bundle(v7_bundle, fusion_texts)
    p_v7_fus_f, _ = v7_detector.score_v7_bundle(v7_bundle, fusion_flat)
    p_v7_cut, _ = v7_detector.score_v7_bundle(v7_bundle, cutoff_texts)
    p_v7_tune_c, _ = v7_detector.score_v7_bundle(v7_bundle, tune_texts)
    p_v7_tune_f, _ = v7_detector.score_v7_bundle(v7_bundle, tune_flat)

    # Optimize neural/classical logit blend weight strictly on fusion (clean + flat)
    y_fus_aug = np.concatenate([y_fusion, y_fusion])
    z_deb_fus = _safe_logit(np.concatenate([p_deb_fus_c, p_deb_fus_f]))
    z_v7_fus = _safe_logit(np.concatenate([p_v7_fus_c, p_v7_fus_f]))

    best_w, best_blend_auc = 0.5, -1.0
    for w in np.linspace(0.0, 1.0, 21):
        auc = float(roc_auc_score(y_fus_aug, expit(w * z_deb_fus + (1.0 - w) * z_v7_fus)))
        if auc > best_blend_auc:
            best_blend_auc, best_w = auc, float(round(w, 2))
    print(f"[V8] Selected fusion blend weight_neural={best_w:.2f} (fusion clean+flat AUROC={best_blend_auc:.5f})")

    # Lock thresholds strictly on cutoff
    p_hyb_cut = expit(best_w * _safe_logit(p_deb_cut) + (1.0 - best_w) * _safe_logit(p_v7_cut))
    locked_cuts = {}
    for target_fpr, name in ((0.005, "strict"), (0.01, "balanced"), (0.02, "sensitive"), (0.05, "high_recall")):
        locked_cuts[name] = float(threshold(p_hyb_cut, y_cutoff, target_fpr))
    locked_cuts["human_low"] = float(np.quantile(p_hyb_cut[y_cutoff == 1], 0.05))

    # Evaluate standalone DeBERTa AND V8 Hybrid on held-out tune_clean & tune_flat
    p_hyb_tune_c = expit(best_w * _safe_logit(p_deb_tune_c) + (1.0 - best_w) * _safe_logit(p_v7_tune_c))
    p_hyb_tune_f = expit(best_w * _safe_logit(p_deb_tune_f) + (1.0 - best_w) * _safe_logit(p_v7_tune_f))

    print("\n=== HELD-OUT TUNE EVALUATION (V8 Neural + Classical Hybrid) ===")
    print(f"Standalone MiniLM-L6-H384:   tune_clean AUROC={roc_auc_score(y_tune, p_deb_tune_c):.5f} | tune_flat AUROC={roc_auc_score(y_tune, p_deb_tune_f):.5f}")
    print(f"Standalone V7 Classical:     tune_clean AUROC={roc_auc_score(y_tune, p_v7_tune_c):.5f} | tune_flat AUROC={roc_auc_score(y_tune, p_v7_tune_f):.5f}")

    results = {
        "model_version": "texttrace-v8-neural-hybrid",
        "backbone": "MiniLM-L6-H384",
        "max_length": max_length,
        "blend_weight_neural": best_w,
        "standalone_auroc": {
            "deberta_tune_clean": round(float(roc_auc_score(y_tune, p_deb_tune_c)), 5),
            "deberta_tune_flat": round(float(roc_auc_score(y_tune, p_deb_tune_f)), 5),
            "v7_classical_tune_clean": round(float(roc_auc_score(y_tune, p_v7_tune_c)), 5),
            "v7_classical_tune_flat": round(float(roc_auc_score(y_tune, p_v7_tune_f)), 5),
        },
        "thresholds": locked_cuts,
        "tune_clean": {},
        "tune_flat": {},
    }

    for view_name, scores_arr in (("tune_clean", p_hyb_tune_c), ("tune_flat", p_hyb_tune_f)):
        auroc = float(roc_auc_score(y_tune, scores_arr))
        auprc = float(average_precision_score(y_tune, scores_arr))
        print(f"\n[V8 Hybrid · {view_name}] AUROC={auroc:.5f}  AUPRC={auprc:.5f}")
        for target_fpr, mode_name in ((0.005, "strict"), (0.01, "balanced"), (0.02, "sensitive"), (0.05, "high_recall")):
            cut = locked_cuts[mode_name]
            metrics = evaluate(tune_part, scores_arr, cut, scores_arr)
            ai_rec = metrics["ai_recall"]["rate"]
            h_fpr = metrics["human_fpr"]["rate"]
            results[view_name][str(target_fpr)] = {
                "mode": mode_name,
                "threshold": cut,
                "ai_recall": ai_rec,
                "human_fpr": h_fpr,
                "auroc": auroc,
                "auprc": auprc,
                "ai_count": metrics["ai_recall"]["count"],
                "ai_n": metrics["ai_recall"]["n"],
                "human_fp_count": metrics["human_fpr"]["count"],
                "human_n": metrics["human_fpr"]["n"],
            }
            print(
                f"  target_fpr={target_fpr:<5} ({mode_name:11s}): "
                f"AI_recall={ai_rec*100:6.2f}% ({metrics['ai_recall']['count']}/{metrics['ai_recall']['n']})  "
                f"Human_FPR={h_fpr*100:5.2f}% ({metrics['human_fpr']['count']}/{metrics['human_fpr']['n']})"
            )

    meta = {
        "model_version": "texttrace-v8-neural-hybrid",
        "backbone": "MiniLM-L6-H384",
        "max_length": max_length,
        "blend_weight_neural": best_w,
        "thresholds": locked_cuts,
    }
    V8_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump(meta, V8_META_PATH, compress=3)
    V8_MANIFEST_PATH.write_text(
        json.dumps(
            {
                **meta,
                "tune_clean_auroc": round(float(roc_auc_score(y_tune, p_hyb_tune_c)), 5),
                "tune_flat_auroc": round(float(roc_auc_score(y_tune, p_hyb_tune_f)), 5),
                "training_seconds": round(time.monotonic() - t0, 2),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    (REPORT_DIR / "RESULTS.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\n[V8] Saved DeBERTa + Hybrid meta to {V8_DIR} in {time.monotonic()-t0:.1f}s")


if __name__ == "__main__":
    main()
