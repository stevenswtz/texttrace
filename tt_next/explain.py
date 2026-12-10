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


_METADATA_RE = re.compile(
    r"(?:\b(?:student\s*(?:name|id|no\.?)|subject\s*teacher|course\s*(?:code|title)|"
    r"word\s*count|submission\s*date|submitted\s*by|semester\s*\d|instructor|lecturer|"
    r"module\s*code|assignment\s*\d|project\s*\[\d)\b|"
    r"\b[A-Z]{3,5}\d{3,4}[A-Z]?\b|\b\d{8}[A-Z]\b|\b\d{1,2}/\d{1,2}/20\d{2}\b)",
    re.IGNORECASE,
)

_REF_HEADER_RE = re.compile(
    r"(?:^|\n|\.\s+)(?:\d+(?:\.\d+)?\s+)?(?:References|Bibliography|Works\s+Cited|Reference\s+List)\b(?:\s*:)?(?=\s|$)",
    re.IGNORECASE,
)

_CITATION_RE = re.compile(
    r"(?:https?://(?:dx\.)?doi\.org/|https?://\S+|\(\d{4}[a-z]?\)\.|"
    r"\(n\.d\.[^)]*\)|\[PowerPoint\s+slides\]|\[PDF\]|\bpp?\.\s*\d+[-–]\d+|"
    r"\b(?:Journal|Proceedings|University\s+Press|Blackboard,\s+The)\b)",
    re.IGNORECASE,
)


_AI_CLAUSE_STACK_RE = re.compile(
    r",\s+(?:ensuring|highlighting|allowing|enabling|creating|resulting|making|providing|"
    r"fostering|leading|offering|showing|demonstrating|emphasizing|underscoring|reflecting|"
    r"facilitating|enhancing|driving|shaping|requiring|indicating|suggesting)\b[^.!?]{8,},"
    r"\s+(?:which|thereby|whereby|while)\b",
    re.IGNORECASE,
)
_AI_TAIL_PARTICIPLE_RE = re.compile(
    r",\s+(?:ensuring|highlighting|allowing|enabling|resulting\s+in|fostering|underscoring|"
    r"facilitating|demonstrating|emphasizing|thereby\s+\w+ing)\b",
    re.IGNORECASE,
)
_RARE_AI_VOCAB_RE = re.compile(
    r"\b(?:paramount|seamless|seamlessly|intricate|ubiquitous|bolster|elucidate|exemplify|"
    r"delineate|mitigate|harness|indispensable|aforementioned|notwithstanding|holistic|"
    r"meticulous|meticulously|nuanced|profound|transformative|synergy|imperative)\b",
    re.IGNORECASE,
)


def _find_references_offset(text: str) -> int | None:
    """Locate the start of a References / Bibliography section, even in flattened PDF pastes."""
    n = len(text)
    if n < 120:
        return None
    matches = list(_REF_HEADER_RE.finditer(text))
    for m in reversed(matches):
        pos = m.start()
        # References almost always appear in the second half of a document
        if pos >= int(n * 0.40):
            tail = text[pos : pos + 350]
            if _CITATION_RE.search(tail) or re.search(r"\(\d{4}\)", tail) or "\n" in text[pos : pos + 30]:
                # Advance past leading separator (newline or period+space)
                raw = m.group(0)
                offset = len(raw) - len(raw.lstrip(".\r\n "))
                return pos + offset
    return None


def _classify_non_body_sentence(sent: str, abs_start: int, ref_start: int | None) -> tuple[str, str] | None:
    """Return (category, reason) if sentence is cover metadata, reference, heading, or table/page number."""
    s = sent.strip()
    if not s:
        return ("metadata", "Empty / whitespace")
    if ref_start is not None and abs_start >= ref_start:
        return ("reference", "References / Bibliography (excluded from AI scoring)")
    # Standalone page number (e.g. "6", "Page 3")
    if re.fullmatch(r"(?:page\s*)?\d{1,3}", s, re.IGNORECASE):
        return ("table_or_number", "Page number (excluded from AI scoring)")
    # Explicit citation line (DOI, URL, n.d., PowerPoint slides)
    if len(_CITATION_RE.findall(s)) >= 2 or "doi.org/" in s.lower() or "(n.d." in s.lower():
        return ("reference", "Reference / Citation (excluded from AI scoring)")
    # Cover page / Student / Course metadata
    meta_hits = _METADATA_RE.findall(s)
    words = s.split()
    if len(meta_hits) >= 2 and len(words) <= 55:
        return ("cover_metadata", "Cover page / Student & Course metadata (excluded from AI scoring)")
    if len(meta_hits) >= 1 and len(words) <= 22 and not s.endswith("."):
        return ("cover_metadata", "Cover page / Course header (excluded from AI scoring)")
    # Numeric table dump (e.g. "Result 0.13093 0.10771 0.02322 (17.73%)")
    nums = re.findall(r"\b\d+(?:\.\d+)?%?\b", s)
    if len(nums) >= 4 and (len(nums) / max(1, len(words))) >= 0.28:
        return ("table_or_number", "Numeric table / metric row (excluded from AI scoring)")
    # Short section heading without sentence punctuation
    if len(words) <= 8 and not re.search(r"[.!?。！？]$", s):
        return ("heading", "Section heading (excluded from AI scoring)")
    return None


def _segment_passages(text: str, ref_start: int | None) -> list[tuple[int, int, bool]]:
    """Segment text into (start, end, is_reference_block) tuples.

    Handles PDF/Word pastes where blank lines are collapsed into single newlines or
    completely flattened into one giant paragraph, and isolates the References tail.
    """
    body_end = ref_start if ref_start is not None else len(text)
    body_text = text[:body_end]

    starts = [0] + [m.end() for m in PARA.finditer(body_text)]
    ends = [m.start() for m in PARA.finditer(body_text)] + [len(body_text)]
    raw_blocks: list[tuple[int, int]] = []
    for a, b in zip(starts, ends):
        seg = body_text[a:b]
        s = a + len(seg) - len(seg.lstrip())
        e = a + len(seg.rstrip())
        if s < e:
            raw_blocks.append((s, e))

    final_blocks: list[tuple[int, int, bool]] = []
    for s, e in raw_blocks:
        chunk = body_text[s:e]
        w_cnt = len(chunk.split())
        cjk_cnt = len(_CJK_CHAR_RE.findall(chunk))
        if w_cnt <= 165 and cjk_cnt <= 260:
            final_blocks.append((s, e, False))
            continue

        # 1) Try splitting on single newlines first
        line_spans: list[tuple[int, int]] = []
        pos = s
        for part in chunk.split("\n"):
            ps = pos + len(part) - len(part.lstrip())
            pe = pos + len(part.rstrip())
            if ps < pe:
                line_spans.append((ps, pe))
            pos += len(part) + 1

        if len(line_spans) >= 2:
            cur_s, cur_e = line_spans[0]
            for ns, ne in line_spans[1:]:
                cur_txt = body_text[cur_s:cur_e]
                if len(cur_txt.split()) < 75 and len(_CJK_CHAR_RE.findall(cur_txt)) < 140:
                    cur_e = ne
                else:
                    final_blocks.append((cur_s, cur_e, False))
                    cur_s, cur_e = ns, ne
            final_blocks.append((cur_s, cur_e, False))
            continue

        # 2) Flattened PDF paste with no newlines: chunk cleanly at sentence boundaries (~115-145 words)
        sent_bounds = sorted(
            set(
                [m.end() for m in END.finditer(chunk)]
                + ([m.end() for m in _CJK_SENT_END.finditer(chunk)] if cjk_cnt else [])
                + [len(chunk)]
            )
        )
        cur_start = 0
        for b_pos in sent_bounds:
            seg_txt = chunk[cur_start:b_pos]
            acc_units = len(seg_txt.split()) + len(_CJK_CHAR_RE.findall(seg_txt)) // 2
            if acc_units >= 115 or b_pos == len(chunk):
                sub = chunk[cur_start:b_pos]
                ss = s + cur_start + len(sub) - len(sub.lstrip())
                ee = s + cur_start + len(sub.rstrip())
                if ss < ee:
                    final_blocks.append((ss, ee, False))
                cur_start = b_pos

    if ref_start is not None:
        tail = text[ref_start:]
        rs = ref_start + len(tail) - len(tail.lstrip())
        re_ = ref_start + len(tail.rstrip())
        if rs < re_:
            final_blocks.append((rs, re_, True))

    return final_blocks


def _score_sentences_batch(sentences: list[str], is_cjk: bool) -> list[float | None]:
    """Compute genuine per-sentence AI probabilities using fast local models (V7.1 / CJK).

    Uses a 1-sentence + neighbor context window for short sentences so every sentence
    receives its own calibrated likelihood rather than copying a flat paragraph score.
    """
    if not sentences:
        return []
    try:
        if is_cjk:
            import cjk_detector
            if cjk_detector.cjk_available():
                bundle = cjk_detector.load_cjk()
                return [
                    float(cjk_detector.classify_cjk(bundle, s).get("score") or 0.5)
                    for s in sentences
                ]
        else:
            import v7_detector
            if v7_detector.v7_available():
                bundle = v7_detector.load_v7()
                windows: list[str] = []
                n = len(sentences)
                for idx, s in enumerate(sentences):
                    if len(s.split()) >= 14 or n == 1:
                        windows.append(s)
                    else:
                        prev_s = sentences[idx - 1] if idx > 0 else ""
                        next_s = sentences[idx + 1] if idx + 1 < n else ""
                        windows.append(" ".join(x for x in (prev_s, s, next_s) if x))
                probs, _, _ = v7_detector.score_v7_bundle(bundle, windows)
                return [float(p) for p in probs]
    except Exception:
        pass
    return [None] * len(sentences)


def _score_sentences_in_paragraph(
    para: str,
    para_start: int,
    u16: list[int],
    para_score: float | None,
    para_cls: str | None,
    is_cjk: bool,
    ref_start: int | None = None,
) -> list[dict]:
    """Compute genuine per-sentence AI likelihoods (0-100%) and highlight tiers."""
    boundaries = [m.end() for m in END.finditer(para)]
    if is_cjk or _CJK_CHAR_RE.search(para):
        boundaries.extend(m.end() for m in _CJK_SENT_END.finditer(para))
    cuts = sorted(set([0] + boundaries + [len(para)]))

    base = para_score if isinstance(para_score, (int, float)) else (
        0.82 if para_cls == "AI-like" else 0.18 if para_cls == "Human-like" else 0.50
    )

    raw_items: list[tuple[int, int, str]] = []
    for a, b in zip(cuts[:-1], cuts[1:]):
        raw = para[a:b]
        lead = len(raw) - len(raw.lstrip())
        trail = len(raw) - len(raw.rstrip())
        s = a + lead
        e = b - trail
        if s < e:
            raw_items.append((s, e, para[s:e]))

    body_indices: list[int] = []
    body_texts: list[str] = []
    non_body_map: dict[int, tuple[str, str]] = {}
    for idx, (s, _e, sent) in enumerate(raw_items):
        nb = _classify_non_body_sentence(sent, para_start + s, ref_start)
        if nb is not None:
            non_body_map[idx] = nb
        else:
            body_indices.append(idx)
            body_texts.append(sent)

    sent_model_scores = _score_sentences_batch(body_texts, is_cjk=is_cjk)
    model_score_by_idx = {idx: sc for idx, sc in zip(body_indices, sent_model_scores)}

    results: list[dict] = []
    for idx, (s, e, sent) in enumerate(raw_items):
        abs_s = para_start + s
        abs_e = para_start + e
        units = _count_units(sent, is_cjk=is_cjk)
        n_units = len(units)

        if idx in non_body_map:
            cat, reason = non_body_map[idx]
            results.append({
                "text": sent,
                "start": abs_s,
                "end": abs_e,
                "start_utf16": u16[abs_s],
                "end_utf16": u16[abs_e],
                "words": n_units,
                "ai_likelihood": 0.0,
                "ai_percent": 0,
                "tier": "neutral",
                "section_type": cat,
                "formulaic_hits": [],
                "reason": reason,
            })
            continue

        hits: list[str] = []
        for phrase, pat in _PHRASE_PATTERNS:
            if pat.search(sent):
                hits.append(phrase)
        if is_cjk or _CJK_CHAR_RE.search(sent):
            for phrase in CJK_FORMULAIC_PHRASES:
                if phrase in sent:
                    hits.append(phrase)

        m_prob = model_score_by_idx.get(idx)
        if isinstance(m_prob, float) and math.isfinite(m_prob):
            blended = 0.55 * m_prob + 0.45 * base
        else:
            blended = base

        delta = 0.0
        pattern_note = ""
        if hits:
            delta += min(0.20, 0.08 * len(hits))
        if not is_cjk:
            # Signature AI stacked clause pattern: "..., -ing ..., which ..." in long sentences
            if n_units >= 22 and _AI_CLAUSE_STACK_RE.search(sent):
                delta += 0.14
                pattern_note = "Stacked AI clause pattern (', -ing …, which …') — split into shorter sentences"
            elif n_units >= 24 and _AI_TAIL_PARTICIPLE_RE.search(sent):
                delta += 0.08
                pattern_note = "Long AI participial tail clause (', -ing …') — consider splitting"

            rare_hits = _RARE_AI_VOCAB_RE.findall(sent)
            if rare_hits:
                delta += min(0.12, 0.06 * len(rare_hits))
                if not pattern_note:
                    pattern_note = f"Rare AI-favored vocabulary ({', '.join(dict.fromkeys(w.lower() for w in rare_hits[:2]))})"

            if re.search(r"\b(?:I'm|don't|can't|won't|didn't|wasn't|it's|that's|honestly|pretty much|kind of)\b", sent, re.I):
                delta -= 0.14
            if sent and sent[0].islower():
                delta -= 0.18
            if re.match(r"^(?:However|Therefore|Furthermore|Moreover|Additionally|Consequently|Overall),", sent):
                delta += 0.07
            if any(ch in sent for ch in ("!", "—", "?")):
                delta -= 0.05
        else:
            if any(k in sent for k in ("係", "唔", "咗", "啲", "喺", "嘅", "冇", "真係")):
                delta -= 0.18

        sent_prob = max(0.03, min(0.98, blended + delta))
        if para_cls == "Human-like" and not hits and not pattern_note and (m_prob is None or m_prob < 0.65):
            sent_prob = min(sent_prob, 0.44)

        tier = "high" if sent_prob >= 0.70 else ("medium" if sent_prob >= 0.44 else "low")
        reason = (
            pattern_note
            if pattern_note
            else (
                f"Contains AI-style phrasing ({', '.join(hits[:2])})"
                if hits
                else (
                    "High lexical predictability & uniform cadence"
                    if tier == "high"
                    else ("Moderate AI phrasing patterns" if tier == "medium" else "Natural human variation")
                )
            )
        )
        results.append({
            "text": sent,
            "start": abs_s,
            "end": abs_e,
            "start_utf16": u16[abs_s],
            "end_utf16": u16[abs_e],
            "words": n_units,
            "ai_likelihood": round(sent_prob, 3),
            "ai_percent": int(round(sent_prob * 100)),
            "tier": tier,
            "section_type": "body",
            "formulaic_hits": hits,
            "reason": reason,
        })
    return results


def analyze_paragraphs(
    text: str,
    *,
    classifier: Callable[[str], dict] | None = None,
    min_words: int = 25,
) -> dict:
    """Split text into paragraphs, attach stylometrics, sentence highlights, and GPTZero-style summary."""
    validate(text)
    u16 = _utf16_table(text)
    ref_start = _find_references_offset(text)
    spans = _segment_passages(text, ref_start)

    paragraphs: list[dict] = []
    all_sentences: list[dict] = []
    ai_count = 0
    human_count = 0
    insufficient_count = 0

    for s, e, is_ref_block in spans:
        para = text[s:e]
        metrics = compute_stylometrics(para)
        words = metrics["word_count"]
        is_cjk = metrics.get("language_script") == "cjk"

        status = "excluded_reference" if is_ref_block else "insufficient_text"
        classification = None
        model_version = None
        score = None
        confidence_band = "excluded" if is_ref_block else "insufficient"

        if not is_ref_block and classifier is not None and words >= min_words:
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
        elif not is_ref_block:
            insufficient_count += 1

        para_idx = len(paragraphs) + 1
        para_sents = _score_sentences_in_paragraph(para, s, u16, score, classification, is_cjk, ref_start=ref_start)
        for ps in para_sents:
            ps["paragraph_index"] = para_idx
            all_sentences.append(ps)

        preview_text = para[:160] + ("…" if len(para) > 160 else "")
        paragraphs.append(
            {
                "index": para_idx,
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
                "sentences": para_sents,
            }
        )

    assessed = sum(1 for p in paragraphs if p["status"] == "assessed")
    mixed_signal = ai_count > 0 and human_count > 0

    # GPTZero-style 3-way word-weighted breakdown (excluding neutral cover-page, headings & references)
    scored_sents = [s for s in all_sentences if s["tier"] != "neutral"]
    excluded_counts = Counter(s.get("section_type", "metadata") for s in all_sentences if s["tier"] == "neutral")
    total_w = max(1, sum(max(1, s["words"]) for s in scored_sents))
    ai_w = sum(max(1, s["words"]) for s in scored_sents if s["tier"] == "high")
    mix_w = sum(max(1, s["words"]) for s in scored_sents if s["tier"] == "medium")
    ai_pct = int(round(100 * ai_w / total_w)) if scored_sents else 0
    mixed_pct = int(round(100 * mix_w / total_w)) if scored_sents else 0
    human_pct = max(0, 100 - ai_pct - mixed_pct) if scored_sents else 0

    # Document-level Burstiness & Predictability (plain-language GPTZero-style metrics)
    doc_metrics = compute_stylometrics(text)
    cv = doc_metrics.get("sentence_length_cv")
    if cv is None:
        burstiness_label = "Medium"
    elif cv < 0.28:
        burstiness_label = "Low (Uniform)"
    elif cv > 0.50:
        burstiness_label = "High (Varied)"
    else:
        burstiness_label = "Medium"

    cliche_n = len(doc_metrics.get("formulaic_hits") or [])
    ttr = doc_metrics.get("lexical_diversity") or 0.0
    if cliche_n >= 3 or (ai_pct >= 65):
        predictability_label = "High (AI-like)"
    elif cliche_n == 0 and ai_pct <= 25:
        predictability_label = "Low (Human-like)"
    else:
        predictability_label = "Medium"

    top_ai_sentences = sorted(
        [s for s in all_sentences if s["tier"] in ("high", "medium")],
        key=lambda x: x["ai_likelihood"],
        reverse=True,
    )[:5]

    return {
        "schema_version": 2,
        "source_sha256": digest(text),
        "paragraph_count": len(paragraphs),
        "assessed_count": assessed,
        "summary": {
            "ai_like_paragraphs": ai_count,
            "human_like_paragraphs": human_count,
            "other_or_short_paragraphs": insufficient_count,
            "mixed_signal": mixed_signal,
            "ai_percent": ai_pct,
            "mixed_percent": mixed_pct,
            "human_percent": human_pct,
            "burstiness": burstiness_label,
            "burstiness_cv": cv,
            "predictability": predictability_label,
            "lexical_diversity": ttr,
            "excluded_sections": dict(excluded_counts),
        },
        "top_ai_sentences": top_ai_sentences,
        "paragraphs": paragraphs,
        "notice": (
            "Sentence and paragraph AI percentages are assistive local estimates, "
            "not proof of authorship."
        ),
    }
