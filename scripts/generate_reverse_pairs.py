"""Generate 100% Apache-2.0 compliant Reverse Pairs (AI-style input -> Real Human target).

Takes authentic human paragraphs from data/v10_english/train.jsonl (label=0)
and uses local Apache-2.0 Qwen3-4B MLX to rewrite each into a stiff, formal AI-style
version. Training a LoRA on (stiff_ai -> authentic_human) teaches the model genuine
human burstiness, perplexity, and natural phrasing with zero commercial API distillation.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import random
import re
import sys
import time

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mlx_rewriter import DirectMLXProvider

SOURCE_JSONL = ROOT / "data/v10_english/train.jsonl"
OUT_PAIRS = ROOT / "data/humanizer_pairs.jsonl"

_AI_STYLE_SYSTEM = (
    "Rewrite the following human-written paragraph into a formal, polished, textbook-style "
    "AI essay paragraph. Use smooth academic transitions (such as 'Furthermore,', 'Moreover,', "
    "'Additionally,', 'In conclusion,'), uniform sentence lengths, formal vocabulary, and no "
    "contractions. Preserve the exact core facts and approximate length. Output ONLY the rewritten paragraph."
)


def _pick_clean_human_paragraphs(path: Path, count: int) -> list[str]:
    candidates: list[str] = []
    for ln in path.read_text(encoding="utf-8").splitlines():
        if not ln.strip():
            continue
        obj = json.loads(ln)
        if obj.get("label") != 0:
            continue
        txt = re.sub(r"\s+", " ", (obj.get("text") or "").strip())
        words = txt.split()
        if not (55 <= len(words) <= 135):
            continue
        if "http://" in txt or "https://" in txt or "```" in txt:
            continue
        if txt.count('"') > 4:
            continue
        candidates.append(txt)
    rng = random.Random(2026)
    rng.shuffle(candidates)
    return candidates[:count]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=160, help="Number of reverse pairs to generate")
    args = ap.parse_args()

    humans = _pick_clean_human_paragraphs(SOURCE_JSONL, args.count)
    print(f"Selected {len(humans)} authentic human English paragraphs for reverse-pair generation.", flush=True)

    prov = DirectMLXProvider()
    OUT_PAIRS.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    written = 0

    with OUT_PAIRS.open("w", encoding="utf-8") as fh:
        for i, human_txt in enumerate(humans, start=1):
            try:
                est_tokens = max(96, min(260, int(len(human_txt.split()) * 1.6)))
                ai_txt = prov.generate(_AI_STYLE_SYSTEM, human_txt, temperature=0.45, max_tokens=est_tokens)
                ai_txt = re.sub(r"\s+", " ", ai_txt).strip()
                if len(ai_txt.split()) < 35:
                    continue
                fh.write(json.dumps({"ai": ai_txt, "human": human_txt}, ensure_ascii=False) + "\n")
                fh.flush()
                written += 1
            except Exception as exc:
                print(f"  Skipped #{i}: {exc}", flush=True)
                continue
            if i % 20 == 0 or i == 1:
                elapsed = time.perf_counter() - t0
                rate = i / max(elapsed, 0.1)
                eta = (len(humans) - i) / max(rate, 0.01)
                print(f"  Generated {written}/{i} pairs ({elapsed:.0f}s elapsed, ETA ~{eta:.0f}s)", flush=True)

    print(f"Done! Wrote {written} Apache-2.0 reverse pairs to {OUT_PAIRS} in {time.perf_counter()-t0:.1f}s.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
