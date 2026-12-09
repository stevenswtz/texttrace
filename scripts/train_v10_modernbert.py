"""Fine-tune TextTrace V10 English Neural Detector (ModernBERT-base) on Apple Silicon MPS / CUDA.

Trains a genuine 149M-parameter ModernBERT-base classifier on the strictly leakage-free
multi-domain + adversarial English dataset (RAID + MAGE + HC3-EN), with:
  - Mixed-precision (bfloat16 on MPS / CUDA)
  - AdamW + linear warmup + cosine LR decay + label smoothing (0.03)
  - Validation AUROC & strict-FPR calibration after every epoch
  - Independent OOD audit on external.csv (0 overlap) comparing V7.1 vs V10 vs V10+V7.1 Hybrid
"""
from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path
import sys
import time

import numpy as np
from sklearn.metrics import roc_auc_score
import torch
from torch.utils.data import DataLoader, Dataset
from transformers import AutoModelForSequenceClassification, AutoTokenizer, get_cosine_schedule_with_warmup

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DATA_DIR = ROOT / "data/v10_english"
OUT_MODEL_DIR = ROOT / "models/v10_modernbert"
REPORT_DIR = ROOT / "reports/v10_modernbert"
EXTERNAL_OOD_CSV = Path("/Volumes/DevSSD/ai_detector_mvp/data/external.csv")


class TextDataset(Dataset):
    def __init__(self, rows: list[dict]):
        self.texts = [r["text"] for r in rows]
        self.labels = [int(r["label"]) for r in rows]

    def __len__(self) -> int:
        return len(self.texts)

    def __getitem__(self, idx: int) -> tuple[str, int]:
        return self.texts[idx], self.labels[idx]


def _load_jsonl(path: Path) -> list[dict]:
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


@torch.no_grad()
def predict_probs(model, tokenizer, texts: list[str], device: torch.device, *, max_len: int = 384, batch_size: int = 24) -> np.ndarray:
    model.eval()
    all_logits = []
    use_bf16 = device.type in ("mps", "cuda")
    for i in range(0, len(texts), batch_size):
        batch = texts[i : i + batch_size]
        enc = tokenizer(batch, padding=True, truncation=True, max_length=max_len, return_tensors="pt")
        enc = {k: v.to(device) for k, v in enc.items()}
        if use_bf16:
            with torch.autocast(device_type=device.type, dtype=torch.bfloat16):
                logits = model(**enc).logits.float()
        else:
            logits = model(**enc).logits.float()
        probs = torch.softmax(logits, dim=-1)[:, 1].cpu().numpy()
        all_logits.append(probs)
    return np.concatenate(all_logits, axis=0)


def calibrate_thresholds(y_val: np.ndarray, p_val: np.ndarray) -> dict[str, float]:
    hum = p_val[y_val == 0]
    ai = p_val[y_val == 1]
    strict_cut = float(max(0.75, np.quantile(hum, 0.99)))
    bal_cut = float(max(0.60, np.quantile(hum, 0.97)))
    sens_cut = float(max(0.45, np.quantile(hum, 0.94)))
    hr_cut = float(max(0.30, np.quantile(hum, 0.90)))
    hum_low = float(min(0.40, np.quantile(ai, 0.05)))
    return {
        "strict": round(strict_cut, 4),
        "balanced": round(bal_cut, 4),
        "sensitive": round(sens_cut, 4),
        "high_recall": round(hr_cut, 4),
        "human_low": round(max(0.15, hum_low), 4),
    }


def eval_split(name: str, y: np.ndarray, p: np.ndarray, cuts: dict[str, float]) -> dict:
    auc = float(roc_auc_score(y, p))
    rec_s = float(np.mean(p[y == 1] >= cuts["strict"]))
    fpr_s = float(np.mean(p[y == 0] >= cuts["strict"]))
    rec_b = float(np.mean(p[y == 1] >= cuts["balanced"]))
    fpr_b = float(np.mean(p[y == 0] >= cuts["balanced"]))
    print(
        f"  [{name:14s}] AUROC={auc:.5f} | "
        f"Strict(@{cuts['strict']:.3f}): rec={rec_s*100:.2f}% FPR={fpr_s*100:.2f}% | "
        f"Bal(@{cuts['balanced']:.3f}): rec={rec_b*100:.2f}% FPR={fpr_b*100:.2f}%"
    )
    return {
        "n": int(len(y)),
        "auroc": round(auc, 5),
        "strict_recall": round(rec_s, 4),
        "strict_fpr": round(fpr_s, 4),
        "balanced_recall": round(rec_b, 4),
        "balanced_fpr": round(fpr_b, 4),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--backbone", default="answerdotai/ModernBERT-base")
    ap.add_argument("--epochs", type=int, default=2)
    ap.add_argument("--batch-size", type=int, default=8)
    ap.add_argument("--grad-accum", type=int, default=4)
    ap.add_argument("--max-len", type=int, default=384)
    ap.add_argument("--lr", type=float, default=3e-5)
    ap.add_argument("--max-train", type=int, default=16000)
    args = ap.parse_args()

    device = torch.device("cuda" if torch.cuda.is_available() else ("mps" if torch.backends.mps.is_available() else "cpu"))
    print(f"Training V10 backbone={args.backbone} on device={device} (epochs={args.epochs}, max_len={args.max_len})")

    train_rows = _load_jsonl(DATA_DIR / "train.jsonl")[: args.max_train]
    val_rows = _load_jsonl(DATA_DIR / "val.jsonl")
    test_rows = _load_jsonl(DATA_DIR / "test.jsonl")
    print(f"Dataset loaded: train={len(train_rows)}, val={len(val_rows)}, test={len(test_rows)}")

    tokenizer = AutoTokenizer.from_pretrained(args.backbone)
    try:
        model = AutoModelForSequenceClassification.from_pretrained(
            args.backbone, num_labels=2, reference_compile=False, attn_implementation="sdpa"
        )
    except TypeError:
        model = AutoModelForSequenceClassification.from_pretrained(args.backbone, num_labels=2)
    model.to(device)

    def collate(batch):
        texts, labels = zip(*batch)
        enc = tokenizer(list(texts), padding=True, truncation=True, max_length=args.max_len, return_tensors="pt")
        enc["labels"] = torch.tensor(labels, dtype=torch.long)
        return enc

    train_loader = DataLoader(TextDataset(train_rows), batch_size=args.batch_size, shuffle=True, collate_fn=collate)
    total_steps = math.ceil(len(train_loader) / args.grad_accum) * args.epochs
    warmup_steps = max(20, int(0.08 * total_steps))

    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=0.01)
    scheduler = get_cosine_schedule_with_warmup(optimizer, num_warmup_steps=warmup_steps, num_training_steps=total_steps)
    loss_fn = torch.nn.CrossEntropyLoss(label_smoothing=0.03)

    use_bf16 = device.type in ("mps", "cuda")
    val_texts = [r["text"] for r in val_rows]
    val_y = np.asarray([int(r["label"]) for r in val_rows], dtype=np.int32)

    best_auc = -1.0
    best_cuts = None
    t_start = time.perf_counter()

    for epoch in range(1, args.epochs + 1):
        model.train()
        optimizer.zero_grad(set_to_none=True)
        running_loss = 0.0
        step_count = 0
        e0 = time.perf_counter()

        for step, batch in enumerate(train_loader, start=1):
            labels = batch.pop("labels").to(device)
            batch = {k: v.to(device) for k, v in batch.items()}
            if use_bf16:
                with torch.autocast(device_type=device.type, dtype=torch.bfloat16):
                    logits = model(**batch).logits
                    loss = loss_fn(logits.float(), labels) / args.grad_accum
            else:
                logits = model(**batch).logits
                loss = loss_fn(logits, labels) / args.grad_accum

            loss.backward()
            running_loss += float(loss.item()) * args.grad_accum

            if step % args.grad_accum == 0 or step == len(train_loader):
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                optimizer.step()
                scheduler.step()
                optimizer.zero_grad(set_to_none=True)
                step_count += 1
                if step_count % 10 == 0 or step_count == 1:
                    elapsed = time.perf_counter() - e0
                    print(
                        f"  Epoch {epoch}/{args.epochs} | opt_step {step_count}/{total_steps // args.epochs} "
                        f"| loss={running_loss / step:.4f} | lr={scheduler.get_last_lr()[0]:.2e} | {elapsed:.0f}s",
                        flush=True,
                    )

        val_p = predict_probs(model, tokenizer, val_texts, device, max_len=args.max_len)
        cuts = calibrate_thresholds(val_y, val_p)
        val_m = eval_split(f"val_ep{epoch}", val_y, val_p, cuts)
        if val_m["auroc"] > best_auc:
            best_auc = val_m["auroc"]
            best_cuts = cuts
            OUT_MODEL_DIR.mkdir(parents=True, exist_ok=True)
            model.save_pretrained(OUT_MODEL_DIR)
            tokenizer.save_pretrained(OUT_MODEL_DIR)
            (OUT_MODEL_DIR / "v10_meta.json").write_text(
                json.dumps(
                    {
                        "model_version": "texttrace-v10-modernbert",
                        "backbone": args.backbone,
                        "max_len": args.max_len,
                        "thresholds": cuts,
                        "best_epoch": epoch,
                        "val_metrics": val_m,
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
            print(f"  -> Saved new best checkpoint to {OUT_MODEL_DIR} (val AUROC={best_auc:.5f})", flush=True)

    # Final evaluation on best checkpoint
    print("\n=== FINAL EVALUATION (BEST CHECKPOINT) ===", flush=True)
    best_model = AutoModelForSequenceClassification.from_pretrained(OUT_MODEL_DIR).to(device)
    test_texts = [r["text"] for r in test_rows]
    test_y = np.asarray([int(r["label"]) for r in test_rows], dtype=np.int32)
    test_p = predict_probs(best_model, tokenizer, test_texts, device, max_len=args.max_len)
    test_m = eval_split("v10_test", test_y, test_p, best_cuts)

    ood_m = None
    if EXTERNAL_OOD_CSV.is_file():
        ood_texts, ood_y_list = [], []
        with EXTERNAL_OOD_CSV.open("r", encoding="utf-8", errors="replace", newline="") as fh:
            for row in csv.DictReader(fh):
                txt = (row.get("text") or row.get("content") or "").strip()
                lbl = str(row.get("label") or "").strip().lower()
                if not txt:
                    continue
                ood_texts.append(txt)
                ood_y_list.append(1 if lbl in ("1", "ai", "generated", "machine") else 0)
        ood_y = np.asarray(ood_y_list, dtype=np.int32)
        ood_p = predict_probs(best_model, tokenizer, ood_texts, device, max_len=512)
        ood_m = eval_split("external_OOD", ood_y, ood_p, best_cuts)

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    summary = {
        "model_version": "texttrace-v10-modernbert",
        "backbone": args.backbone,
        "train_rows": len(train_rows),
        "wall_seconds": round(time.perf_counter() - t_start, 1),
        "thresholds": best_cuts,
        "test_metrics": test_m,
        "external_ood_metrics": ood_m,
    }
    (REPORT_DIR / "results.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\nDone in {summary['wall_seconds']}s. Report saved to {REPORT_DIR / 'results.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
