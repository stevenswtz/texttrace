"""Multi-mode local prose humanizer with protected-term guardrails.

Rewrites stiff, formulaic, or AI-like prose into natural human writing using:
  - Protected-term masking ([[KEEP_n]]) so facts, numbers, quotes, citations, and locked terms stay intact
  - Formulaic transition & nominalization restructuring
  - Seeded vocabulary diversification (different variations on each regenerate)
  - Natural contractions & sentence-rhythm burstiness (split/merge/clause variation)
  - Optional realistic human imperfections (off / subtle / casual)
  - Optional local LLM supercharging (Ollama / LM Studio / MLX) when configured
"""
from __future__ import annotations

from difflib import SequenceMatcher
import json
import random
import re
from typing import Any

from writing_coach import check_revision, protect, restore

MODES = ("polish", "deep", "casual")
IMPERFECTION_LEVELS = ("none", "subtle", "casual")

# ---------------------------------------------------------------------------
# Stage A: Formulaic transitions & stiff multi-word phrases
# ---------------------------------------------------------------------------
_PHRASE_REWRITES: list[tuple[str, tuple[str, ...]]] = [
    (r"\bFurthermore,\s+", ("On top of that, ", "Also, ", "Beyond that, ", "")),
    (r"\bMoreover,\s+", ("Plus, ", "What's more, ", "Also, ", "")),
    (r"\bAdditionally,\s+", ("Also, ", "On top of that, ", "And ", "")),
    (r"\bIn conclusion,\s+", ("Overall, ", "All in all, ", "Bottom line, ", "In short, ")),
    (r"\bTo summarize,\s+", ("In short, ", "Overall, ", "Put simply, ")),
    (r"\bIn summary,\s+", ("In short, ", "All in all, ", "Overall, ")),
    (r"\bIt is important to note that\s+", ("Worth noting: ", "Keep in mind that ", "")),
    (r"\bIt is worth noting that\s+", ("One thing to keep in mind is ", "Notably, ", "")),
    (r"\bConsequently,\s+", ("So ", "As a result, ", "Because of that, ")),
    (r"\bTherefore,\s+", ("So ", "That's why ", "As a result, ")),
    (r"\bThus,\s+", ("So ", "Because of this, ", "That means ")),
    (r"\bHowever,\s+", ("Still, ", "That said, ", "Even so, ", "But ")),
    (r"\bNevertheless,\s+", ("Even so, ", "Still, ", "All the same, ")),
    (r"\bOn the other hand,\s+", ("Then again, ", "By contrast, ", "At the same time, ")),
    (r"\bNotably,\s+", ("", "Interestingly, ", "In particular, ")),
    (r"\bIn today['’]s (?:fast-paced |modern |digital )?(?:world|society|era|age)\b", ("these days", "today", "right now")),
    (r"\bplays a (?:pivotal|crucial|vital|key) role in\b", ("is a huge part of", "heavily shapes", "plays a big part in", "is central to")),
    (r"\bplay a (?:pivotal|crucial|vital|key) role in\b", ("are a huge part of", "heavily shape", "play a big part in")),
    (r"\bin order to\b", ("to",)),
    (r"\bdue to the fact that\b", ("because", "since")),
    (r"\bin spite of the fact that\b", ("although", "even though")),
    (r"\bat this point in time\b", ("now", "right now")),
    (r"\bin the event that\b", ("if",)),
    (r"\bfor the purpose of\b", ("for",)),
    (r"\bhas the ability to\b", ("can",)),
    (r"\bhave the ability to\b", ("can",)),
    (r"\btake into consideration\b", ("consider", "think through", "weigh")),
    (r"\ba large number of\b", ("a lot of", "plenty of", "many")),
    (r"\ba myriad of\b", ("tons of", "plenty of", "a bunch of")),
    (r"\bwith regard to\b", ("about", "regarding", "when it comes to")),
    (r"\bthere is a need to\b", ("we need to", "teams need to")),
    (r"\bis essential for ensuring\b", ("really matters for", "is key to keeping")),
    (r"\bacross diverse domains\b", ("across different fields", "in all sorts of areas", "across lots of industries")),
    (r"\bstreamlined workflows\b", ("smoother workflows", "cleaner day-to-day work", "simpler workflows")),
    (r"\benhanced productivity\b", ("better productivity", "higher output", "stronger productivity")),
    (r"\bmake a decision\b", ("decide", "make a call")),
    (r"\bin close proximity to\b", ("near", "close to")),
    (r"\bprior to\b", ("before",)),
    (r"\bsubsequent to\b", ("after",)),
    (r"\bdelve into\b", ("dig into", "look closely at", "unpack")),
    (r"\bdelves into\b", ("digs into", "looks closely at", "unpacks")),
    (r"\bfosters\b", ("encourages", "drives", "supports", "builds")),
    (r"\bfoster\b", ("encourage", "drive", "support", "build")),
    (r"\bmust\b", ("have to", "need to", "really need to")),
]

# ---------------------------------------------------------------------------
# Stage B: Overused AI vocabulary -> natural human synonym pools
# ---------------------------------------------------------------------------
_VOCAB_POOLS: list[tuple[str, tuple[str, ...]]] = [
    ("utilize", ("use", "rely on", "work with")),
    ("utilizes", ("uses", "relies on", "works with")),
    ("utilizing", ("using", "relying on", "working with")),
    ("leverage", ("use", "tap into", "put to work")),
    ("leverages", ("uses", "taps into")),
    ("leveraging", ("using", "tapping into", "leaning on")),
    ("comprehensive", ("thorough", "full", "complete", "well-rounded")),
    ("innovative", ("fresh", "new", "clever", "modern")),
    ("pivotal", ("major", "big", "central", "key")),
    ("crucial", ("vital", "key", "big", "essential")),
    ("underscore", ("highlight", "point to", "show")),
    ("underscores", ("highlights", "points to", "shows")),
    ("multifaceted", ("complex", "layered", "many-sided")),
    ("ever-evolving", ("fast-changing", "constantly shifting", "rapidly changing")),
    ("landscape", ("space", "field", "scene")),
    ("navigate", ("handle", "work through", "deal with")),
    ("navigating", ("handling", "working through", "dealing with")),
    ("facilitate", ("help", "support", "make easier")),
    ("facilitates", ("helps", "supports", "makes easier")),
    ("enhance", ("improve", "boost", "sharpen")),
    ("enhances", ("improves", "boosts", "sharpens")),
    ("enhanced", ("better", "stronger", "improved")),
    ("robust", ("solid", "strong", "reliable")),
    ("seamless", ("smooth", "easy", "effortless")),
    ("seamlessly", ("smoothly", "easily")),
    ("paramount", ("top", "huge", "critical")),
    ("testament", ("proof", "sign", "reminder")),
    ("realm", ("area", "field", "world")),
    ("tapestry", ("mix", "blend", "patchwork")),
    ("optimize", ("improve", "tune", "tighten up")),
    ("implement", ("roll out", "set up", "put in place")),
    ("demonstrate", ("show", "prove", "make clear")),
    ("demonstrates", ("shows", "proves")),
    ("significant", ("major", "real", "noticeable", "big")),
    ("significantly", ("heavily", "sharply", "deeply", "strongly")),
    ("effectively", ("well", "properly", "in a practical way")),
    ("strategies", ("plans", "approaches", "ways of working")),
    ("strategy", ("plan", "approach", "game plan")),
    ("solutions", ("tools", "setups", "options", "approaches")),
    ("solution", ("fix", "tool", "approach")),
    ("factors", ("things", "details", "issues", "parts")),
    ("individuals", ("people", "users", "folks")),
    ("organizations", ("companies", "teams", "groups")),
    ("organization", ("company", "team", "group")),
    ("commence", ("start", "kick off")),
    ("subsequently", ("later", "after that", "then")),
    ("endeavor", ("try", "effort")),
    ("numerous", ("many", "plenty of", "a bunch of")),
    ("transforming", ("reshaping", "changing", "shaking up")),
    ("revolutionized", ("shaken up", "changed", "reshaped")),
    ("remarkable", ("impressive", "surprising", "strong")),
    ("anomalies", ("odd patterns", "issues", "glitches")),
    ("equitable", ("fair", "balanced")),
    ("expenditures", ("costs", "spending")),
    ("prioritize", ("focus on", "put first")),
    ("municipalities", ("cities", "local governments")),
    ("aesthetics", ("looks", "visual appeal")),
    ("asynchronous", ("async", "non-live")),
    ("accountability", ("ownership", "clear responsibility")),
]

_CONTRACTIONS: list[tuple[str, str]] = [
    (r"\bit is\b", "it's"),
    (r"\bthat is\b", "that's"),
    (r"\bthere is\b", "there's"),
    (r"\bdo not\b", "don't"),
    (r"\bdoes not\b", "doesn't"),
    (r"\bdid not\b", "didn't"),
    (r"\bcannot\b", "can't"),
    (r"\bcan not\b", "can't"),
    (r"\bwill not\b", "won't"),
    (r"\bwould not\b", "wouldn't"),
    (r"\bcould not\b", "couldn't"),
    (r"\bshould not\b", "shouldn't"),
    (r"\bthey are\b", "they're"),
    (r"\bwe are\b", "we're"),
    (r"\byou are\b", "you're"),
    (r"\bwe have\b", "we've"),
    (r"\bthey have\b", "they've"),
    (r"\bis not\b", "isn't"),
    (r"\bare not\b", "aren't"),
    (r"\bwas not\b", "wasn't"),
    (r"\bwere not\b", "weren't"),
    (r"\bhave not\b", "haven't"),
    (r"\bhas not\b", "hasn't"),
]

_HUMAN_LEADINS = (
    "Honestly, ",
    "In practice, ",
    "Put simply, ",
    "The thing is, ",
    "Realistically, ",
)


def _match_case(original: str, replacement: str) -> str:
    if not replacement:
        return ""
    if original.isupper() and len(original) > 1:
        return replacement.upper()
    if original[:1].isupper():
        return replacement[:1].upper() + replacement[1:]
    return replacement


def _word_diff(before: str, after: str) -> list[dict[str, str]]:
    a = re.findall(r"\s+|\w+|[^\w\s]", before)
    b = re.findall(r"\s+|\w+|[^\w\s]", after)
    ops: list[dict[str, str]] = []
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        ops.append({"op": tag, "before": "".join(a[i1:i2]), "after": "".join(b[j1:j2])})
    return ops


def _restructure_sentences(para: str, rng: random.Random, *, mode: str) -> tuple[str, int]:
    """Vary sentence length, clause boundaries, and openings for human burstiness."""
    changes = 0
    # 1. Break semicolon-linked formal clauses into two punchier sentences
    def _split_semi(m: re.Match) -> str:
        nonlocal changes
        changes += 1
        word = m.group(1).lower()
        bridge = {"however": "Still, ", "moreover": "Plus, ", "therefore": "So ", "consequently": "So "}.get(word, "")
        return f". {bridge}"

    para = re.sub(r";\s*(however|moreover|therefore|consequently),?\s+", _split_semi, para, flags=re.I)

    # 2. Break monotonous ", which ..." relative clauses into shorter punchy follow-ups
    if mode in ("deep", "casual"):
        def _break_which(m: re.Match) -> str:
            nonlocal changes
            if rng.random() < 0.7:
                changes += 1
                starter = rng.choice((". That ", ". And that ", " — and that "))
                return starter
            return m.group(0)

        para = re.sub(r",\s+which\s+", _break_which, para)

    # 3. Convert stiff "While X, Y" openings into more conversational contrast
    if mode in ("deep", "casual"):
        def _flip_while(m: re.Match) -> str:
            nonlocal changes
            changes += 1
            return rng.choice(("Sure, ", "Even though ")) + m.group(1)

        para = re.sub(r"(^|[.!?]\s+)While\s+([a-z])", _flip_while, para)

    # 4. Split overly long sentences (> 26 words) at ", and " or ", but " to increase burstiness
    sents = re.split(r"(?<=[.!?])\s+", para.strip())
    rebuilt: list[str] = []
    for idx, s in enumerate(sents):
        words = s.split()
        if mode in ("deep", "casual") and len(words) > 25:
            m = re.search(r",\s+(and|but|so)\s+", s[len(s) // 3 :])
            if m:
                split_at = len(s) // 3 + m.start()
                conj = m.group(1).capitalize()
                rest = s[len(s) // 3 + m.end() :]
                s = s[:split_at].rstrip() + f". {conj} " + rest
                changes += 1
        # Occasionally add a subtle human lead-in on sentence 2 in deep/casual mode
        if (
            mode in ("deep", "casual")
            and idx == 1
            and len(sents) >= 2
            and not re.match(r"^(Honestly|In practice|Put simply|The thing is|Still|But|And|So|Sure|Even)\b", s)
            and rng.random() < 0.55
        ):
            lead = rng.choice(_HUMAN_LEADINS)
            # Lowercase first word if not an acronym/proper-ish pronoun 'I' or marker
            if s and s[0].isupper() and not s.startswith(("I ", "I'", "[[KEEP_")) and (len(s) < 2 or s[1].islower()):
                s = lead + s[0].lower() + s[1:]
            else:
                s = lead + s
            changes += 1
        rebuilt.append(s)

    out = " ".join(rebuilt)
    # Fix double capitalization or stray spaces after stripping openers
    out = re.sub(r"([.!?]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), out)
    if out and out[0].islower() and not out.startswith("[[KEEP_"):
        out = out[0].upper() + out[1:]
    out = re.sub(r"[ \t]{2,}", " ", out)
    return out, changes


def _apply_imperfections(para: str, rng: random.Random, *, level: str) -> tuple[str, int]:
    """Add realistic, readable human quirks (never mangling facts or protected markers)."""
    if level == "none":
        return para, 0
    changes = 0
    max_quirks = 2 if level == "subtle" else 4

    # 1. Drop optional "that" after common verbs ("shows that the" -> "shows the")
    if changes < max_quirks:
        new_p, n = re.subn(
            r"\b(shows?|means?|think|believe|suggests?|found|noticed|realized)\s+that\s+(the|this|these|it|we|they|a)\b",
            r"\1 \2",
            para,
            count=1,
            flags=re.I,
        )
        if n:
            para = new_p
            changes += n

    # 2. Relax comma before "and" / "so" in one mid-sentence spot
    if changes < max_quirks:
        new_p, n = re.subn(r",\s+(and|so)\s+([a-z])", r" \1 \2", para, count=1)
        if n:
            para = new_p
            changes += n

    if level == "casual":
        # 3. Colloquial "fewer" -> "less" or "often" -> "pretty often" / "very" -> "pretty"
        if changes < max_quirks:
            new_p, n = re.subn(r"\bfewer\b", "less", para, count=1, flags=re.I)
            if n:
                para = new_p
                changes += n
        if changes < max_quirks:
            new_p, n = re.subn(r"\boften\b", rng.choice(("pretty often", "usually", "a lot of the time")), para, count=1, flags=re.I)
            if n:
                para = new_p
                changes += n
        # 4. Replace em-dash with casual spaced hyphen once
        if changes < max_quirks and "—" in para:
            para = para.replace("—", " - ", 1)
            changes += 1
        # 5. Soft conversational qualifier & light human quirks
        if changes < max_quirks:
            new_p, n = re.subn(r"\bcan (help|reduce|improve|make|produce|impact|affect|change)\b", r"can actually \1", para, count=1, flags=re.I)
            if n:
                para = new_p
                changes += n
        if changes < max_quirks:
            new_p, n = re.subn(r"\blong-term\b", "long term", para, count=1)
            if n:
                para = new_p
                changes += n
        if changes < max_quirks:
            new_p, n = re.subn(r"\b(really|very)\s+(important|big|useful|helpful|good)\b", r"pretty \2", para, count=1, flags=re.I)
            if n:
                para = new_p
                changes += n

    return para, changes


def _humanize_paragraph_rules(
    para: str,
    *,
    mode: str,
    imperfections: str,
    locked: list[str],
    seed: int,
) -> tuple[str, list[str], list[str]]:
    rng = random.Random(seed)
    masked, values = protect(para, locked)
    summary: list[str] = []

    # Stage A: Formulaic transitions & stiff phrases
    phrase_hits = 0
    for pattern, pool in _PHRASE_REWRITES:
        def _repl_phrase(m: re.Match, _pool=pool) -> str:
            nonlocal phrase_hits
            phrase_hits += 1
            choice = rng.choice(_pool)
            return _match_case(m.group(0), choice) if choice else ""

        masked = re.sub(pattern, _repl_phrase, masked, flags=re.I)
    if phrase_hits:
        summary.append(f"Replaced {phrase_hits} stiff/formulaic phrase(s)")

    # Stage B: Vocabulary diversification
    vocab_hits = 0
    used_syns: set[str] = set()
    for word, pool in _VOCAB_POOLS:
        pat = re.compile(r"\b" + re.escape(word) + r"\b", re.I)
        if not pat.search(masked):
            continue

        def _repl_word(m: re.Match, _pool=pool) -> str:
            nonlocal vocab_hits
            vocab_hits += 1
            candidates = [c for c in _pool if c not in used_syns] or list(_pool)
            pick = rng.choice(candidates)
            used_syns.add(pick)
            return _match_case(m.group(0), pick)

        masked = pat.sub(_repl_word, masked)
    if vocab_hits:
        summary.append(f"Diversified {vocab_hits} overused AI vocabulary term(s)")

    # Stage C: Natural contractions (deep & casual)
    if mode in ("deep", "casual"):
        c_hits = 0
        for pattern, repl in _CONTRACTIONS:
            def _repl_c(m: re.Match, _r=repl) -> str:
                nonlocal c_hits
                c_hits += 1
                return _match_case(m.group(0), _r)

            masked = re.sub(pattern, _repl_c, masked, flags=re.I)
        if c_hits:
            summary.append(f"Applied {c_hits} natural contraction(s)")

    # Stage D: Sentence structure & burstiness
    masked, struct_hits = _restructure_sentences(masked, rng, mode=mode)
    if struct_hits:
        summary.append(f"Restructured {struct_hits} sentence/clause rhythm pattern(s)")

    # Stage E: Optional human imperfections
    eff_imp = imperfections
    if mode == "casual" and eff_imp == "none":
        eff_imp = "subtle"
    masked, imp_hits = _apply_imperfections(masked, rng, level=eff_imp)
    if imp_hits:
        summary.append(f"Added {imp_hits} natural human quirk(s) ({eff_imp})")

    # Cleanup whitespace & mid-sentence capitalization artifacts after stacked opener rewrites
    masked = re.sub(r",\s+(Worth noting:|Keep in mind that|One thing to keep in mind is|Notably,)", lambda m: ", " + m.group(1)[0].lower() + m.group(1)[1:], masked)
    masked = re.sub(r"[ \t]{2,}", " ", masked).strip()
    masked = re.sub(r"\s+([,.;:!?])", r"\1", masked)
    if masked and masked[0].islower() and not masked.startswith("[[KEEP_"):
        masked = masked[0].upper() + masked[1:]

    restored = restore(masked, values)
    safety_notes: list[str] = []
    try:
        safety_notes = check_revision(para, restored, locked=locked)
    except ValueError as exc:
        safety_notes = [str(exc)]
    return restored, summary, safety_notes


def _humanize_paragraph_llm(
    para: str,
    *,
    mode: str,
    imperfections: str,
    locked: list[str],
    provider: Any,
    custom_instruction: str = "",
) -> tuple[str, list[str], list[str]]:
    masked, values = protect(para, locked)
    mode_prompt = {
        "polish": (
            "Rewrite this paragraph so it reads like natural, clear human writing. "
            "Remove robotic AI transitions and clichés, vary vocabulary naturally, and keep the tone grounded."
        ),
        "deep": (
            "Deeply rewrite this paragraph into natural human prose with varied sentence lengths (mix short punchy "
            "sentences with longer ones), different sentence structures, natural contractions, and everyday vocabulary. "
            "Break uniform AI rhythm completely while keeping every fact and meaning intact."
        ),
        "casual": (
            "Rewrite this paragraph in a relaxed, authentic everyday human voice with varied sentence rhythm, "
            "contractions, conversational transitions, and natural phrasing."
        ),
    }[mode]
    imp_prompt = {
        "none": "Keep grammar clean and natural.",
        "subtle": "Include 1-2 very subtle, natural human quirks (like dropping an optional 'that', starting a sentence with 'But' or 'So', or relaxed comma placement) so it doesn't feel 100% textbook-sterile.",
        "casual": "Include a few light, realistic human imperfections (informal phrasing, relaxed punctuation, conversational fragments or minor colloquial grammar quirks) while keeping it completely clear and readable.",
    }[imperfections]

    system = (
        f"{mode_prompt} {imp_prompt} "
        "CRITICAL: Keep every [[KEEP_n]] marker verbatim, exactly once, and in order. "
        "Never invent facts, numbers, or citations. Return ONLY the rewritten paragraph."
    )
    if custom_instruction.strip():
        system += f" User preference: {custom_instruction.strip()[:240]}"

    payload = json.dumps({"target": masked}, ensure_ascii=False)
    generated = provider.generate(system, payload)
    # Unwrap JSON if model echoed JSON
    if generated.startswith("{"):
        try:
            parsed = json.loads(generated)
            if isinstance(parsed, dict) and isinstance(parsed.get("target"), str):
                generated = parsed["target"]
        except json.JSONDecodeError:
            pass
    restored = restore(generated.strip(), values)
    safety_notes: list[str] = []
    try:
        safety_notes = check_revision(para, restored, locked=locked)
    except ValueError as exc:
        safety_notes = [str(exc)]
    return restored, [f"Rewritten via local LLM ({getattr(provider, 'name', 'local')}) in {mode} mode"], safety_notes


def humanize_text(
    text: str,
    *,
    mode: str = "deep",
    imperfections: str = "subtle",
    locked: list[str] | None = None,
    seed: int = 1,
    provider: Any = None,
    custom_instruction: str = "",
) -> dict[str, Any]:
    """Humanize a multi-paragraph document while preserving paragraph breaks and protected terms."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Enter non-empty text to humanize.")
    if mode not in MODES:
        raise ValueError(f"Unsupported humanize mode. Choose from: {', '.join(MODES)}.")
    if imperfections not in IMPERFECTION_LEVELS:
        raise ValueError(f"Unsupported imperfections level. Choose from: {', '.join(IMPERFECTION_LEVELS)}.")

    locked_clean = [s.strip() for s in (locked or []) if isinstance(s, str) and s.strip()][:20]
    parts = re.split(r"(\r?\n[ \t]*\r?\n+)", text)

    rebuilt_parts: list[str] = []
    all_changes: list[str] = []
    all_notes: list[str] = []
    para_idx = 0
    used_engine = "local_humanizer_cpu"

    for part in parts:
        if not part.strip():
            rebuilt_parts.append(part)
            continue
        para_idx += 1
        if provider is not None:
            used_engine = getattr(provider, "name", "local_llm")
            revised, changes, notes = _humanize_paragraph_llm(
                part,
                mode=mode,
                imperfections=imperfections,
                locked=locked_clean,
                provider=provider,
                custom_instruction=custom_instruction,
            )
        else:
            revised, changes, notes = _humanize_paragraph_rules(
                part,
                mode=mode,
                imperfections=imperfections,
                locked=locked_clean,
                seed=seed * 97 + para_idx * 13,
            )
        rebuilt_parts.append(revised)
        all_changes.extend(changes)
        all_notes.extend(notes)

    humanized = "".join(rebuilt_parts)
    # Deduplicate summary lines while preserving order
    unique_changes = list(dict.fromkeys(all_changes))
    unique_notes = list(dict.fromkeys(all_notes))

    return {
        "original": text,
        "humanized": humanized,
        "changed": humanized != text,
        "mode": mode,
        "imperfections": imperfections,
        "seed": seed,
        "engine": used_engine,
        "changes_summary": unique_changes,
        "safety_notes": unique_notes,
        "diff": _word_diff(text, humanized),
    }
