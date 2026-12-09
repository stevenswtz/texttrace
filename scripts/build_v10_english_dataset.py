"""Build a leakage-free, multi-domain + adversarial English dataset for TextTrace V10.

Combines three complementary public benchmarks:
  1. MAGE (yaful/MAGE): 20+ LLMs across news, academic, reviews, Reddit, essays
  2. RAID (liamdugan/raid): streamed chunks including paraphrase/adversarial attacks & decoding variants
  3. HC3-EN (Hello-SimpleAI/HC3): domain-expert human answers vs ChatGPT (Finance, Medicine, Wiki, Reddit)

Strict hygiene:
  - Excludes any exact or prefix overlap with independent OOD external.csv
  - Exact normalized SHA-256 deduplication across all sources
  - Balanced 50/50 Human vs AI with group-disjoint train / val / test splits
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
from pathlib import Path
import random
import re
import sys
import urllib.request

csv.field_size_limit(min(sys.maxsize, 10_000_000))

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "data/.cache/v10"
OUT_DIR = ROOT / "data/v10_english"
EXTERNAL_OOD_CSV = Path("/Volumes/DevSSD/ai_detector_mvp/data/external.csv")

MAGE_TRAIN_URL = "https://huggingface.co/datasets/yaful/MAGE/resolve/main/train.csv"
HC3_EN_URL = "https://huggingface.co/datasets/Hello-SimpleAI/HC3/resolve/main/all.jsonl"
RAID_TRAIN_URL = "https://huggingface.co/datasets/liamdugan/raid/resolve/main/train.csv"


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip()).lower()


def _hash(text: str) -> str:
    return hashlib.sha256(_norm(text).encode("utf-8")).hexdigest()


def _load_ood_exclusions() -> tuple[set[str], set[str]]:
    """Hash every row in external.csv so zero OOD text can ever leak into V10 training."""
    exact: set[str] = set()
    prefixes: set[str] = set()
    if not EXTERNAL_OOD_CSV.is_file():
        return exact, prefixes
    with EXTERNAL_OOD_CSV.open("r", encoding="utf-8", errors="replace", newline="") as fh:
        for row in csv.DictReader(fh):
            txt = row.get("text") or row.get("content") or ""
            n = _norm(txt)
            if len(n) >= 40:
                exact.add(hashlib.sha256(n.encode("utf-8")).hexdigest())
                prefixes.add(n[:160])
    print(f"Loaded {len(exact)} OOD exclusion hashes from {EXTERNAL_OOD_CSV.name}")
    return exact, prefixes


def _download_file(url: str, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and dest.stat().st_size > 1_000_000:
        return dest
    print(f"Downloading {url} -> {dest} ...")
    req = urllib.request.Request(url, headers={"User-Agent": "TextTrace-V10/1.0"})
    with urllib.request.urlopen(req, timeout=300) as resp, dest.open("wb") as fh:
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            fh.write(chunk)
    print(f"  Saved {dest.name} ({dest.stat().st_size / 1e6:.1f} MB)")
    return dest


def _clean_en(text: str) -> str:
    t = (text or "").strip()
    if len(t) < 120 or len(t) > 12000:
        return ""
    words = t.split()
    if len(words) < 25:
        return ""
    return t


def load_mage(max_per_class: int, seen: set[str], ood_exact: set[str], ood_pref: set[str]) -> list[dict]:
    path = _download_file(MAGE_TRAIN_URL, CACHE_DIR / "mage_train.csv")
    human, ai = [], []
    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as fh:
        reader = csv.DictReader(fh)
        for i, row in enumerate(reader):
            txt = _clean_en(row.get("text") or "")
            if not txt:
                continue
            n = _norm(txt)
            h = hashlib.sha256(n.encode("utf-8")).hexdigest()
            if h in seen or h in ood_exact or n[:160] in ood_pref:
                continue
            raw_lbl = str(row.get("label") or "").strip()
            # In yaful/MAGE: label 1 = human, label 0 = machine! Verify via 'src' column!
            src = str(row.get("src") or "").lower()
            if "human" in src:
                lbl = 0
            elif any(k in src for k in ("gpt", "llama", "opt", "bloom", "t0", "flan", "glm", "cohere", "davinci", "turbo", "text-")):
                lbl = 1
            else:
                # Fallback: MAGE convention is 1=human, 0=machine
                lbl = 0 if raw_lbl == "1" else 1
            seen.add(h)
            rec = {"text": txt, "label": lbl, "source": f"mage:{src[:32]}", "group": f"mage:{src[:24]}:{i // 2}"}
            (ai if lbl == 1 else human).append(rec)
    rng = random.Random(101)
    rng.shuffle(human)
    rng.shuffle(ai)
    picked = human[:max_per_class] + ai[:max_per_class]
    print(f"MAGE picked: {len(human[:max_per_class])} Human + {len(ai[:max_per_class])} AI (pool {len(human)}H/{len(ai)}A)")
    return picked


def load_hc3_en(max_per_class: int, seen: set[str], ood_exact: set[str], ood_pref: set[str]) -> list[dict]:
    path = _download_file(HC3_EN_URL, CACHE_DIR / "hc3_en_all.jsonl")
    human, ai = [], []
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        for idx, line in enumerate(fh):
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            q = str(obj.get("question") or f"q{idx}")
            gid = f"hc3:{_hash(q)[:16]}"
            src = str(obj.get("source") or "hc3")
            for ans in obj.get("human_answers") or []:
                txt = _clean_en(str(ans or ""))
                if not txt:
                    continue
                n = _norm(txt)
                h = hashlib.sha256(n.encode("utf-8")).hexdigest()
                if h in seen or h in ood_exact or n[:160] in ood_pref:
                    continue
                seen.add(h)
                human.append({"text": txt, "label": 0, "source": f"hc3:{src}", "group": gid})
            for ans in obj.get("chatgpt_answers") or []:
                txt = _clean_en(str(ans or ""))
                if not txt:
                    continue
                n = _norm(txt)
                h = hashlib.sha256(n.encode("utf-8")).hexdigest()
                if h in seen or h in ood_exact or n[:160] in ood_pref:
                    continue
                seen.add(h)
                ai.append({"text": txt, "label": 1, "source": f"hc3:{src}", "group": gid})
    rng = random.Random(202)
    rng.shuffle(human)
    rng.shuffle(ai)
    picked = human[:max_per_class] + ai[:max_per_class]
    print(f"HC3-EN picked: {len(human[:max_per_class])} Human + {len(ai[:max_per_class])} AI")
    return picked


def load_raid_streamed(max_per_class: int, seen: set[str], ood_exact: set[str], ood_pref: set[str]) -> list[dict]:
    """Stream multiple byte ranges across RAID's 11.7GB train.csv to capture diverse LLMs + adversarial attacks."""
    cache_sample = CACHE_DIR / "raid_sampled.jsonl"
    raw_rows: list[dict] = []
    if cache_sample.is_file() and cache_sample.stat().st_size > 1_000_000:
        for ln in cache_sample.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                raw_rows.append(json.loads(ln))
    else:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        # First get header
        req_h = urllib.request.Request(RAID_TRAIN_URL, headers={"User-Agent": "TextTrace-V10/1.0", "Range": "bytes=0-4095"})
        with urllib.request.urlopen(req_h, timeout=30) as r:
            header_line = r.read().decode("utf-8", errors="ignore").splitlines()[0]
        header = next(csv.reader([header_line]))
        print("RAID header:", header)

        # Sample 12 distributed 6MB windows across the 11.7GB file (~72 MB total -> diverse models & attacks!)
        offsets = [int(i * 950_000_000) for i in range(12)]
        chunk_bytes = 6_000_000
        for idx, start in enumerate(offsets):
            end = start + chunk_bytes - 1
            print(f"  Streaming RAID slice {idx+1}/{len(offsets)} (offset {start/1e9:.2f} GB)...")
            req = urllib.request.Request(
                RAID_TRAIN_URL,
                headers={"User-Agent": "TextTrace-V10/1.0", "Range": f"bytes={start}-{end}"},
            )
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    blob = r.read().decode("utf-8", errors="ignore")
            except Exception as exc:
                print(f"  Slice {idx+1} skipped: {exc}")
                continue
            # Drop first & last partial lines (unless start == 0)
            lines = blob.splitlines()
            if start > 0 and len(lines) > 2:
                lines = lines[1:-1]
            elif len(lines) > 2:
                lines = lines[1:-1]
            reader = csv.DictReader(io.StringIO(header_line + "\n" + "\n".join(lines)))
            for row in reader:
                txt = row.get("generation") or ""
                model = (row.get("model") or "").strip().lower()
                attack = (row.get("attack") or "none").strip().lower()
                domain = (row.get("domain") or "raid").strip().lower()
                adv_id = row.get("adv_source_id") or row.get("id") or ""
                if not model or len(txt) < 120:
                    continue
                raw_rows.append({
                    "text": txt,
                    "model": model,
                    "attack": attack,
                    "domain": domain,
                    "group": f"raid:{adv_id or _hash(txt)[:14]}",
                })
        with cache_sample.open("w", encoding="utf-8") as fh:
            for r in raw_rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"  Cached {len(raw_rows)} raw RAID rows")

    human, ai = [], []
    for r in raw_rows:
        txt = _clean_en(r["text"])
        if not txt:
            continue
        n = _norm(txt)
        h = hashlib.sha256(n.encode("utf-8")).hexdigest()
        if h in seen or h in ood_exact or n[:160] in ood_pref:
            continue
        lbl = 0 if r["model"] == "human" else 1
        seen.add(h)
        rec = {
            "text": txt,
            "label": lbl,
            "source": f"raid:{r['model']}:{r['attack']}:{r['domain']}",
            "group": r["group"],
        }
        (ai if lbl == 1 else human).append(rec)

    rng = random.Random(303)
    rng.shuffle(human)
    rng.shuffle(ai)
    picked = human[:max_per_class] + ai[:max_per_class]
    print(f"RAID picked: {len(human[:max_per_class])} Human + {len(ai[:max_per_class])} AI (pool {len(human)}H/{len(ai)}A)")
    return picked


def main() -> int:
    ood_exact, ood_pref = _load_ood_exclusions()
    seen: set[str] = set()

    rows = []
    rows.extend(load_mage(8000, seen, ood_exact, ood_pref))
    rows.extend(load_hc3_en(3000, seen, ood_exact, ood_pref))
    rows.extend(load_raid_streamed(5000, seen, ood_exact, ood_pref))

    # Balance final pool to exact 50/50 Human vs AI
    hum_all = [r for r in rows if r["label"] == 0]
    ai_all = [r for r in rows if r["label"] == 1]
    n_bal = min(len(hum_all), len(ai_all))
    rng_bal = random.Random(77)
    rng_bal.shuffle(hum_all)
    rng_bal.shuffle(ai_all)
    rows = hum_all[:n_bal] + ai_all[:n_bal]
    print(f"Balanced combined pool: {n_bal} Human + {n_bal} AI = {len(rows)} total")

    # Strict group-disjoint split (85% train / 7.5% val / 7.5% test)
    groups = sorted({r["group"] for r in rows})
    rng = random.Random(42)
    rng.shuffle(groups)
    n_test = int(len(groups) * 0.075)
    n_val = int(len(groups) * 0.075)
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

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, items in splits.items():
        rng.shuffle(items)
        p = OUT_DIR / f"{name}.jsonl"
        with p.open("w", encoding="utf-8") as fh:
            for item in items:
                fh.write(json.dumps(item, ensure_ascii=False) + "\n")
        n_ai = sum(1 for x in items if x["label"] == 1)
        print(f"Wrote {p}: {len(items)} rows ({n_ai} AI, {len(items) - n_ai} Human)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
