# TextTrace

**Local-first writing workspace, explainable paragraph stylometrics, and hybrid AI-prose analysis — running 100% on your machine.**

TextTrace combines a loopback-only web workspace, a scriptable CLI (`texttrace`), persistent local SQLite draft storage, guarded local copyediting (rules-based or loopback Ollama / MLX), and calibrated CPU + Neural-Hybrid detection engines with transparent benchmarks and explicit limitations.

---

## Key Features

- **Privacy-First Local Architecture**: Loopback-only HTTP server (`127.0.0.1` / `localhost` / `::1`), cross-origin POST/DELETE protection, zero telemetry, and strict loopback validation for optional local LLM endpoints.
- **Explainable Paragraph Analysis (`POST /api/paragraph-analysis` & `texttrace check --paragraphs`)**: Exact UTF-16 paragraph segmentation with transparent stylometric evidence (sentence length burstiness CV, lexical diversity TTR, 3-gram repetition, formulaic transition markers, punctuation variety) alongside per-paragraph assessments.
- **Guarded Local Copyediting**: Preserves protected terms, numbers, and citations via `[[KEEP_n]]` markers and post-edit verification. Supports deterministic rules copyediting out of the box plus pluggable loopback-only **Ollama / LM Studio / llama.cpp** (`TEXTTRACE_LOCAL_LLM_URL`) or Apple Silicon **MLX**.
- **Persistent Local Workspace (`/api/drafts`)**: Lightweight SQLite draft store (`~/.texttrace/workspace.sqlite`) so drafts survive browser reloads and port changes without leaving the device.
- **Document & Export Support**: Accepts pasted text, UTF-8 `.txt`/`.md`, `.docx`, and selectable-text `.pdf`, with PDF and JSON report exports.
- **Multi-Mode Local Humanizer (`POST /api/humanize`)**: Rewrites stiff AI prose in **English & Chinese (Traditional/Simplified)** with 3 depth modes (`Natural Polish`, `Deep Humanize`, `Casual Voice`), optional realistic human imperfections (`Off` / `Subtle` / `Natural Quirks`), seeded multi-variation regeneration, `[[KEEP_n]]` protected-term preservation, word-level diff, and instant Before → After AI score re-scanning. Works 100% offline on CPU or supercharged via loopback **Ollama / LM Studio / MLX**.
- **Dual-Tier Bilingual Detection Engines**:
  - **V7.1 Hybrid Super-Stack (`v7_multiview`, Default)**: 4.28 MB pure-CPU multi-view English ensemble with length-invariant short-passage calibration (`0.9956` AUROC).
  - **CJK v1.0 Detector (`models/cjk/cjk_detector.joblib`, Auto-routed)**: 0.76 MB calibrated Chinese/CJK detector trained on group-disjoint `HC3-Chinese` (`0.9984` test AUROC, `0.00%` strict FPR) with Traditional/Simplified canonicalization and Cantonese-aware calibration.
  - **Frozen V2 (`v2_cpu`)**: Verified SHA-256 baseline production model.
  - **V8 Neural + Classical Hybrid (`v8_neural_hybrid`)**: Optional fine-tuned `MiniLM-L6-H384` + V7.1 fusion.
- **Reproducible Dataset Builder (`scripts/build_dataset.py`)**: Fetch & merge `HC3-Chinese`, `HC3`, or local Kaggle CSVs (e.g. *Name That LLM*, DAIGT) with exact SHA-256 deduplication and group-disjoint splits.

---

## Quick Start

```sh
git clone https://github.com/stevenswtz/texttrace.git
cd texttrace

python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip install -e .
```

### 1. Launch the Local Web Workspace
```sh
texttrace serve --host 127.0.0.1 --port 8080
```
Open `http://127.0.0.1:8080` in your browser.

### 2. Use the CLI
```sh
# Check local environment, artifact SHA-256 integrity, and LLM provider status
texttrace doctor

# Analyze a document (TXT, MD, DOCX, PDF, or stdin '-') with paragraph stylometrics
texttrace check draft.pdf --paragraphs
cat essay.txt | texttrace check - --engine v7_multiview --mode strict --format json

# Run local deterministic writing coach with protected terms
texttrace coach draft.txt --lock "F1-score" --lock "DeBERTa-v3"
```

### 3. Optional: Connect Local Ollama / LM Studio for Offline Rewriting
```sh
export TEXTTRACE_LOCAL_LLM_URL="http://127.0.0.1:11434/v1"
export TEXTTRACE_LOCAL_LLM_MODEL="llama3.2"
texttrace serve
```
*(Non-loopback URLs are refused by design to maintain the local privacy boundary.)*

### 4. Docker
```sh
docker build -t texttrace .
docker run --rm -p 127.0.0.1:8080:8080 texttrace
```

---

## Benchmarks & Honest Evaluation

All V7.1 and V8 models were trained and calibrated on strictly disjoint grouped partitions (**0 group overlap, 0 exact text-hash overlap** across `fit=13,155`, `fusion=1,630`, `cutoff=1,682`, `tune=1,187`).

### 1. Held-Out Multi-Generator Benchmark (`tune`, 578 AI / 609 Human across 16+ model families)

| Model | `tune_clean` AUROC | `tune_flat` AUROC *(whitespace-flattened)* | Strict (0.5% target FPR · clean) | Strict (0.5% target FPR · flat) |
|---|---:|---:|---:|---:|
| **V6 Best (`domain_stack`)** | `0.99290` | `0.98745` | 91.00% recall @ 1.15% FPR | 87.37% recall @ 1.15% FPR |
| **V7.1 Champion (Pure CPU · 4.28 MB)** | `0.99557` | `0.99464` | 93.60% recall @ 1.15% FPR | 91.70% recall @ 0.99% FPR |
| **V8 Champion (`MiniLM-L6` + V7.1)** | **`0.99594`** | **`0.99516`** | **94.81% recall (548/578) @ 1.48% FPR** | **93.60% recall (541/578) @ 1.31% FPR** |

Per-generator strict recall on `tune_clean` (V8): GPT-4 **100%**, OpenAI-Frontier **100%**, Qwen **100%**, Gemma **100%**, Mistral **100%**, Claude **96.2%**, OpenAI-Legacy **94.1%**, DeepSeek **93.8%**, Gemini **92.0%**, Llama **86.7%**.

### 2. Independent Out-of-Distribution (OOD) External Audit (`external.csv`, 29 AI / 183 Human, 0 overlap)

| Model | Independent OOD AUROC | Strict Operating Point | Sensitive Operating Point |
|---|---:|---:|---:|
| `MiniLM-L6` standalone | `0.90362` | — | — |
| V7.1 Classical Stack | `0.89599` | — | — |
| **V8 Neural + V7.1 Hybrid** | **`0.90541`** | 37.9% recall (11/29) @ 4.4% FPR | 58.6% recall (17/29) @ 8.7% FPR |

> **Why we publish both tables:** In-distribution multi-generator accuracy (`0.9959` AUROC) does not automatically translate to identical operating thresholds on unseen external publishers (`0.9054` AUROC). Domain shift is a real limitation of all AI text detectors.

---

## Limitations & Responsible Use

- **Not proof of authorship**: TextTrace outputs are assistive signals and must **never** be used as sole evidence for academic, employment, or disciplinary decisions.
- **No fabricated authorship percentages**: Sentence-level scores remain `null` until independently calibrated; paragraph analysis reports transparent stylometric features alongside bounded assessments.
- **Rewrite review required**: Protected-term checks catch dropped terms and numbers, not every subtle shift in meaning.

---

## Development & Tests

```sh
.venv/bin/python -m pytest -v
```

## License

Licensed under the [Apache License 2.0](LICENSE). See [SECURITY.md](SECURITY.md) for private vulnerability reporting and [CONTRIBUTING.md](CONTRIBUTING.md) for contributor guidelines.
