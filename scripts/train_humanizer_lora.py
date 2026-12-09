"""Train a personal Humanizer LoRA adapter on Apple Silicon MLX (mlx_lm.lora).

Input format (JSONL, e.g. data/humanizer_pairs.jsonl):
  {"ai": "Furthermore, it is important to note...", "human": "Here's the real story..."}

Once trained, adapters are saved to models/humanizer_lora/ and automatically loaded
by TextTrace's local MLX Rewrite Studio!
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import random
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
OUT_DATA = ROOT / "data/lora_humanizer"
ADAPTER_DIR = ROOT / "models/humanizer_lora"
DEFAULT_BASE = "/Volumes/DevSSD/ai_detector_mvp/data/v32/parallel/model"


def prepare_mlx_chat_data(pairs_path: Path, out_dir: Path) -> tuple[int, int]:
    rows = [json.loads(ln) for ln in pairs_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    rng = random.Random(42)
    rng.shuffle(rows)
    n_val = max(1, int(len(rows) * 0.1))
    splits = {"valid": rows[:n_val], "train": rows[n_val:]}
    out_dir.mkdir(parents=True, exist_ok=True)
    system = (
        "Rewrite the AI-like passage into authentic, natural human prose with varied sentence rhythm, "
        "everyday wording, and no robotic transitions. Preserve all core facts verbatim."
    )
    for split_name, items in splits.items():
        with (out_dir / f"{split_name}.jsonl").open("w", encoding="utf-8") as fh:
            for item in items:
                chat = {
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": item["ai"].strip()},
                        {"role": "assistant", "content": item["human"].strip()},
                    ]
                }
                fh.write(json.dumps(chat, ensure_ascii=False) + "\n")
    return len(splits["train"]), len(splits["valid"])


def main() -> int:
    ap = argparse.ArgumentParser(description="Fine-tune a personal TextTrace Humanizer LoRA on Apple Silicon MLX.")
    ap.add_argument("--pairs", type=Path, required=True, help="Path to JSONL with {'ai': ..., 'human': ...} pairs")
    ap.add_argument("--model", default=DEFAULT_BASE, help="Base MLX model path or HF repo")
    ap.add_argument("--iters", type=int, default=400, help="LoRA training iterations (default 400)")
    ap.add_argument("--batch-size", type=int, default=2)
    ap.add_argument("--lr", type=float, default=1e-5)
    args = ap.parse_args()

    n_tr, n_va = prepare_mlx_chat_data(args.pairs, OUT_DATA)
    print(f"Prepared MLX LoRA chat dataset: train={n_tr}, valid={n_va} -> {OUT_DATA}")
    ADAPTER_DIR.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable, "-m", "mlx_lm", "lora",
        "--model", args.model,
        "--train",
        "--data", str(OUT_DATA),
        "--adapter-path", str(ADAPTER_DIR),
        "--iters", str(args.iters),
        "--batch-size", str(args.batch_size),
        "--learning-rate", str(args.lr),
    ]
    print("Running:", " ".join(cmd))
    return subprocess.call(cmd)


if __name__ == "__main__":
    raise SystemExit(main())
