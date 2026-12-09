"""Paragraph-level stylometric & explainable evidence analysis.

Provides transparent, deterministic paragraph signals alongside optional
per-paragraph document-model assessment without claiming calibrated
authorship probabilities. Supports both English and CJK (Chinese/Japanese/Korean)
prose segmentation and formulaic-cue detection.
"""
from __future__ import annotations

from collections import Counter
import math
import re
from typing import Callable

from .spans import END, PARA, WORD, digest, validate

FORMULAIC_PHRASES = (
    "in conclusion",
    "it is important to note",
    "it is worth noting",
    "plays a crucial role",
    "plays a pivotal role",
    "in today's world",
    "in summary",
    "on the other hand",
    "furthermore",
    "moreover",
    "additionally",
    "consequently",
    "notably",
    "delve",
    "underscore",
    "underscores",
    "multifaceted",
    "tapestry",
    "pivotal",
    "comprehensive",
    "testament",
    "ever-evolving",
    "realm of",
    "foster",
    "streamline",
    "leverage",
)

CJK_FORMULAIC_PHRASES = (
    "總而言之",
    "綜上所述",
    "值得注意的是",
    "不可否認",
    "至關重要",
    "扮演著至關重要的角色",
    "與此同時",
    "換句話說",
    "總的來說",
    "在當今社會",
    "顯而易見",
    "深入探討",
    "雙刃劍",
    "不言而喻",
    "由此可見",
    "综上所述",
    "总而言之",
    "不可否认",
    "至关重要",
    "与此同时",
    "换句话说",
    "总的来说",
    "在当今社会",
    "显而易见",
    "深入探讨",
    "双刃剑",
)

_PHRASE_PATTERNS = [
    (phrase, re.compile(r"\b" + re.escape(phrase) + r"\b", re.IGNORECASE))
    for phrase in FORMULAIC_PHRASES
]
_CJK_CHAR_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3040-\u30ff\uac00-\ud7af]")
_CJK_SENT_END = re.compile(r"[.!?。！？]+(?:[”’\"'」』）)\]]*)(?=\s|$|[\u3400-\u9fff])")
_LATIN_WORD_RE = re.compile(r"[A-Za-z]+(?:[’'-][A-Za-z]+)*")
_PUNCT_MARKS = (",", ";", ":", "—", "-", "(", "?", "!", "，", "；", "：", "、", "？", "！", "（")


def _utf16_table(text: str) -> list[int]:
    table = [0]
    for ch in text:
        table.append(table[-1] + (2 if ord(ch) > 0xFFFF else 1))
    return table


def _split_sentences(paragraph: str) -> list[str]:
    boundaries = [m.end() for m in END.finditer(paragraph)]
    if _CJK_CHAR_RE.search(paragraph):
        boundaries.extend(m.end() for m in _CJK_SENT_END.finditer(paragraph))
    parts: list[str] = []
    last = 0
    for pos in sorted(set(boundaries + [len(paragraph)])):
        chunk = paragraph[last:pos].strip()
        last = pos
        if chunk:
            parts.append(chunk)
    return parts or ([paragraph.strip()] if paragraph.strip() else [])


def _count_units(text: str, *, is_cjk: bool) -> list[str]:
    """Tokenize into words (English) or CJK characters + Latin words (CJK prose)."""
    if not is_cjk:
        return [w.lower() for w in WORD.findall(text)]
    units: list[str] = []
    # Preserve order for n-gram repetition checks
    for m in re.finditer(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3040-\u30ff\uac00-\ud7af]|[A-Za-z]+(?:[’'-][A-Za-z]+)*", text):
        units.append(m.group(0).lower())
    return units


def compute_stylometrics(paragraph: str) -> dict:
    """Compute transparent, deterministic stylometric features for a paragraph."""
    cjk_chars = _CJK_CHAR_RE.findall(paragraph)
    latin_words = _LATIN_WORD_RE.findall(paragraph)
    non_space_len = max(1, len(re.sub(r"\s+", "", paragraph)))
    cjk_ratio = len(cjk_chars) / non_space_len
    is_cjk = cjk_ratio >= 0.25 and len(cjk_chars) >= len(latin_words)

    words = _count_units(paragraph, is_cjk=is_cjk)
    word_count = len(words)
    sentences = _split_sentences(paragraph)
    sent_lengths = [len(_count_units(s, is_cjk=is_cjk)) for s in sentences if _count_units(s, is_cjk=is_cjk)]
    sentence_count = len(sent_lengths)

    if sentence_count > 0:
        avg_sent_words = sum(sent_lengths) / sentence_count
    else:
        avg_sent_words = 0.0

    if sentence_count >= 2 and avg_sent_words > 0:
        variance = sum((x - avg_sent_words) ** 2 for x in sent_lengths) / sentence_count
        sent_cv = math.sqrt(variance) / avg_sent_words
    else:
        sent_cv = None

    lexical_diversity = (len(set(words)) / word_count) if word_count > 0 else 0.0

    if word_count >= 6:
        trigrams = [tuple(words[i : i + 3]) for i in range(word_count - 2)]
        counts = Counter(trigrams)
        repeated = sum(c - 1 for c in counts.values() if c > 1)
        trigram_rep_rate = repeated / len(trigrams)
    else:
        trigram_rep_rate = 0.0

    formulaic_hits: list[str] = []
    for phrase, pat in _PHRASE_PATTERNS:
        if pat.search(paragraph):
            formulaic_hits.append(phrase)
    if is_cjk or cjk_chars:
        for phrase in CJK_FORMULAIC_PHRASES:
            if phrase in paragraph:
                formulaic_hits.append(phrase)

    punct_variety = sum(1 for mark in _PUNCT_MARKS if mark in paragraph)

    notes: list[str] = []
    if sent_cv is not None and sentence_count >= 3:
        if sent_cv < 0.22:
            notes.append(
                f"Uniform sentence cadence (CV {sent_cv:.2f} across {sentence_count} sentences)."
            )
        elif sent_cv > 0.55:
            notes.append(
                f"Varied sentence rhythm (CV {sent_cv:.2f} across {sentence_count} sentences)."
            )
    if formulaic_hits:
        shown = ", ".join(formulaic_hits[:4])
        notes.append(f"Formulaic transitions/terms observed ({len(formulaic_hits)}): {shown}.")
    if word_count >= 40 and lexical_diversity < 0.52:
        notes.append(f"Lower lexical variety (type-token ratio {lexical_diversity:.2f}).")
    elif word_count >= 40 and lexical_diversity > 0.74:
        notes.append(f"High lexical variety (type-token ratio {lexical_diversity:.2f}).")
    if trigram_rep_rate >= 0.06:
        notes.append(f"Repeated 3-gram phrasing ({trigram_rep_rate * 100:.1f}%).")
    if is_cjk:
        notes.append(
            "CJK prose detected: stylometric cues are active; neural/classical detectors are primarily calibrated on English."
        )

    return {
        "word_count": word_count,
        "sentence_count": sentence_count,
        "avg_sentence_words": round(avg_sent_words, 2),
        "sentence_length_cv": round(sent_cv, 3) if sent_cv is not None else None,
        "lexical_diversity": round(lexical_diversity, 3),
        "trigram_repetition_rate": round(trigram_rep_rate, 3),
        "formulaic_hits": formulaic_hits,
        "punctuation_variety": punct_variety,
        "language_script": "cjk" if is_cjk else "latin",
        "evidence_notes": notes,
    }


def analyze_paragraphs(
    text: str,
    *,
    classifier: Callable[[str], dict] | None = None,
    min_words: int = 25,
) -> dict:
    """Split text into paragraphs, attach stylometrics and optional per-paragraph classification."""
    validate(text)
    u16 = _utf16_table(text)
    starts = [0] + [m.end() for m in PARA.finditer(text)]
    ends = [m.start() for m in PARA.finditer(text)] + [len(text)]

    paragraphs: list[dict] = []
    ai_count = 0
    human_count = 0
    insufficient_count = 0

    for a, b in zip(starts, ends):
        raw = text[a:b]
        s = a + len(raw) - len(raw.lstrip())
        e = a + len(raw.rstrip())
        if s >= e:
            continue
        para = text[s:e]
        metrics = compute_stylometrics(para)
        words = metrics["word_count"]

        status = "insufficient_text"
        classification = None
        model_version = None
        score = None
        confidence_band = "insufficient"

        if classifier is not None and words >= min_words:
            try:
                rep = classifier(para)
                classification = rep.get("result")
                model_version = rep.get("model_version")
                raw_score = rep.get("model_risk_score")
                if raw_score is None:
                    raw_score = rep.get("score")
                if isinstance(raw_score, (int, float)) and math.isfinite(raw_score):
                    score = round(float(raw_score), 4)
                status = "assessed"
                confidence_band = "standard" if words >= 80 else "short_passage"
                if confidence_band == "short_passage":
                    metrics["evidence_notes"].append(
                        f"Short paragraph ({words} units): treat classification as directional rather than definitive."
                    )
            except (ValueError, OSError, RuntimeError):
                status = "model_unavailable"

        if classification == "AI-like":
            ai_count += 1
        elif classification == "Human-like":
            human_count += 1
        else:
            insufficient_count += 1

        preview_text = para[:160] + ("…" if len(para) > 160 else "")
        paragraphs.append(
            {
                "index": len(paragraphs) + 1,
                "start": s,
                "end": e,
                "start_utf16": u16[s],
                "end_utf16": u16[e],
                "preview": preview_text,
                "status": status,
                "classification": classification,
                "score": score,
                "confidence_band": confidence_band,
                "model_version": model_version,
                "min_words": min_words,
                "stylometrics": metrics,
            }
        )

    assessed = sum(1 for p in paragraphs if p["status"] == "assessed")
    mixed_signal = ai_count > 0 and human_count > 0

    return {
        "schema_version": 1,
        "source_sha256": digest(text),
        "paragraph_count": len(paragraphs),
        "assessed_count": assessed,
        "summary": {
            "ai_like_paragraphs": ai_count,
            "human_like_paragraphs": human_count,
            "other_or_short_paragraphs": insufficient_count,
            "mixed_signal": mixed_signal,
        },
        "paragraphs": paragraphs,
        "notice": (
            "Paragraph stylometrics and per-paragraph model assessments are "
            "assistive evidence, not calibrated authorship probabilities or proof."
        ),
    }
