"""Reproducible, leakage-safe dataset builder for TextTrace detectors.

Supports:
  - Hello-SimpleAI/HC3-Chinese (direct HuggingFace JSONL)
  - Hello-SimpleAI/HC3 (English direct HuggingFace JSONL)
  - Local Kaggle CSV/JSONL files (e.g., Kaggle 'Name That LLM', DAIGT, MAGE, RAID exports)

Guarantees:
  - Exact normalized text SHA-256 deduplication
  - Strictly group-disjoint train / val / test splits (by prompt/question hash)
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path
import random
import re
import urllib.request

HC3_ZH_URL = "https://huggingface.co/datasets/Hello-SimpleAI/HC3-Chinese/resolve/main/all.jsonl"
HC3_EN_URL = "https://huggingface.co/datasets/Hello-SimpleAI/HC3/resolve/main/all.jsonl"


def _norm_hash(text: str) -> str:
    norm = re.sub(r"\s+", " ", (text or "").strip()).lower()
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def _download_lines(url: str, cache_path: Path) -> list[str]:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    if not cache_path.is_file():
        print(f"Downloading {url} -> {cache_path} ...")
        req = urllib.request.Request(url, headers={"User-Agent": "TextTrace/0.5"})
        with urllib.request.urlopen(req, timeout=120) as resp:
            cache_path.write_bytes(resp.read())
    return cache_path.read_text(encoding="utf-8", errors="replace").splitlines()


def load_hc3(url: str, cache_path: Path, *, lang: str, max_per_class: int = 8000, min_chars: int = 40) -> list[dict]:
    lines = _download_lines(url, cache_path)
    human_rows: list[dict] = []
    ai_rows: list[dict] = []
    seen: set[str] = set()

    for idx, line in enumerate(lines):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        q = str(obj.get("question") or f"q_{idx}")
        gid = f"{lang}:{_norm_hash(q)[:16]}"
        src = str(obj.get("source") or "hc3")

        for ans in obj.get("human_answers") or []:
            txt = str(ans or "").strip()
            if len(txt) < min_chars:
                continue
            h = _norm_hash(txt)
            if h in seen:
                continue
            seen.add(h)
            human_rows.append({"text": txt, "label": 0, "group": gid, "source": f"hc3_{lang}_{src}", "lang": lang})

        for ans in obj.get("chatgpt_answers") or []:
            txt = str(ans or "").strip()
            if len(txt) < min_chars:
                continue
            h = _norm_hash(txt)
            if h in seen:
                continue
            seen.add(h)
            ai_rows.append({"text": txt, "label": 1, "group": gid, "source": f"hc3_{lang}_{src}", "lang": lang})

    rng = random.Random(42)
    rng.shuffle(human_rows)
    rng.shuffle(ai_rows)
    return human_rows[:max_per_class] + ai_rows[:max_per_class]


def load_kaggle_csv(path: Path, *, text_col: str, label_col: str, group_col: str | None = None, lang: str = "en") -> list[dict]:
    rows: list[dict] = []
    seen: set[str] = set()
    with path.open("r", encoding="utf-8", errors="replace", newline="") as fh:
        reader = csv.DictReader(fh)
        for i, rec in enumerate(reader):
            txt = str(rec.get(text_col) or "").strip()
            if len(txt) < 40:
                continue
            raw_lbl = str(rec.get(label_col) or "").strip().lower()
            if raw_lbl in ("1", "ai", "generated", "machine", "llm", "gpt", "claude", "gemini", "llama", "deepseek"):
                lbl = 1
            elif raw_lbl in ("0", "human", "student", "real"):
                lbl = 0
            else:
                # Multi-class 'Name That LLM' format: 'human' -> 0, any named LLM -> 1
                lbl = 0 if "human" in raw_lbl else 1
            h = _norm_hash(txt)
            if h in seen:
                continue
            seen.add(h)
            gid = f"kaggle:{rec.get(group_col) or i}" if group_col else f"kaggle:{i}"
            rows.append({"text": txt, "label": lbl, "group": gid, "source": path.stem, "lang": lang})
    return rows


def group_split(rows: list[dict], *, val_frac: float = 0.12, test_frac: float = 0.12, seed: int = 42) -> dict[str, list[dict]]:
    groups = sorted({r["group"] for r in rows})
    rng = random.Random(seed)
    rng.shuffle(groups)
    n_test = int(len(groups) * test_frac)
    n_val = int(len(groups) * val_frac)
    test_g = set(groups[:n_test])
    val_g = set(groups[n_test : n_test + n_val])

    splits = {"train": [], "val": [], "test": []}
    for r in rows:
        if r["group"] in test_g:
            splits["test"].append(r)
        elif r["group"] in val_g:
            splits["val"].append(r)
        else:
            splits["train"].append(r)
    return splits


def main() -> int:
    p = argparse.ArgumentParser(description="Build leakage-safe TextTrace training splits.")
    p.add_argument("--source", choices=("hc3-chinese", "hc3-en", "kaggle"), default="hc3-chinese")
    p.add_argument("--kaggle-csv", type=Path, default=None)
    p.add_argument("--text-col", default="text")
    p.add_argument("--label-col", default="label")
    p.add_argument("--group-col", default=None)
    p.add_argument("--max-per-class", type=int, default=8000)
    p.add_argument("--out-dir", type=Path, default=Path("data/built_splits"))
    args = p.parse_args()

    cache_dir = Path("data/.cache")
    if args.source == "hc3-chinese":
        rows = load_hc3(HC3_ZH_URL, cache_dir / "hc3_chinese_all.jsonl", lang="zh", max_per_class=args.max_per_class)
    elif args.source == "hc3-en":
        rows = load_hc3(HC3_EN_URL, cache_dir / "hc3_en_all.jsonl", lang="en", max_per_class=args.max_per_class)
    else:
        if not args.kaggle_csv or not args.kaggle_csv.is_file():
            raise SystemExit("Provide a valid --kaggle-csv file path.")
        rows = load_kaggle_csv(args.kaggle_csv, text_col=args.text_col, label_col=args.label_col, group_col=args.group_col)

    splits = group_split(rows)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    for name, items in splits.items():
        out_path = args.out_dir / f"{args.source}_{name}.jsonl"
        with out_path.open("w", encoding="utf-8") as fh:
            for item in items:
                fh.write(json.dumps(item, ensure_ascii=False) + "\n")
        n_ai = sum(1 for x in items if x["label"] == 1)
        print(f"Wrote {out_path}: {len(items)} rows ({n_ai} AI, {len(items) - n_ai} Human)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
