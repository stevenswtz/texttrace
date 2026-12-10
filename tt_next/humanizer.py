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

MODES = ("polish", "deep", "academic", "casual")
IMPERFECTION_LEVELS = ("none", "subtle", "student", "casual")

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
    ("seamless", ("smooth", "easy", "simple")),
    ("seamlessly", ("smoothly", "easily")),
    ("paramount", ("important", "key", "main")),
    ("intricate", ("complex", "detailed", "tricky")),
    ("ubiquitous", ("common", "everywhere", "widely used")),
    ("bolster", ("support", "help", "boost")),
    ("elucidate", ("explain", "show", "make clear")),
    ("exemplify", ("show", "illustrate")),
    ("delineate", ("outline", "describe", "show")),
    ("mitigate", ("reduce", "lower", "limit")),
    ("harness", ("use", "apply")),
    ("indispensable", ("needed", "key", "important")),
    ("holistic", ("overall", "full", "broad")),
    ("meticulous", ("careful", "close")),
    ("meticulously", ("carefully", "closely")),
    ("transformative", ("major", "big")),
    ("imperative", ("important", "needed")),
]


def _destack_ai_clauses(sent: str, rng: random.Random) -> tuple[str, int]:
    """Break AI's signature long ', -ing …, which …' stacked clauses into plain human sentences."""
    words = sent.split()
    if len(words) < 19:
        return sent, 0
    changes = 0

    # 1. Split ", which <verb>" tail into a clean second sentence ("... . This ...")
    m = re.search(r",\s+which\s+([a-z][^,;.!?]{18,}[.!?])$", sent)
    if m and len(sent[: m.start()].split()) >= 10:
        starter = rng.choice(("This ", "That ", "It "))
        sent = sent[: m.start()] + ". " + starter + m.group(1)
        changes += 1

    # 2. Split AI participial tail (", ensuring/allowing/highlighting/resulting in ...")
    if len(sent.split()) >= 20:
        m2 = re.search(
            r",\s+(ensuring|allowing|enabling|highlighting|making|providing|creating|leading\s+to|resulting\s+in)\s+([^.!?]{14,}[.!?])$",
            sent,
            re.IGNORECASE,
        )
        if m2 and len(sent[: m2.start()].split()) >= 10:
            verb = m2.group(1).lower()
            rest = m2.group(2)
            bridge_map = {
                "ensuring": "This makes sure ",
                "allowing": "This lets ",
                "enabling": "This lets ",
                "highlighting": "This shows ",
                "making": "This makes ",
                "providing": "It also gives ",
                "creating": "This creates ",
                "leading to": "This leads to ",
                "resulting in": "As a result, it leads to ",
            }
            bridge = bridge_map.get(verb, "This helps ")
            sent = sent[: m2.start()] + ". " + bridge + rest
            changes += 1

    return sent, changes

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

_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")

# Chinese (Traditional + Simplified) AI cliché -> natural human pools
_CJK_PHRASE_REWRITES: list[tuple[str, tuple[str, ...]]] = [
    ("總而言之，", ("說到底，", "總結來說，", "講到尾，", "")),
    ("总而言之，", ("说到底，", "说白了，", "归根结底，", "")),
    ("綜上所述，", ("整體來看，", "說到底，", "簡單來講，", "")),
    ("综上所述，", ("整体来看，", "说到底，", "简单来说，", "")),
    ("值得注意的是，", ("其實，", "要留意的是，", "有一點挺明顯，", "")),
    ("不可否認，", ("確實，", "老實講，", "不得不說，")),
    ("不可否认，", ("确实，", "老实说，", "不得不承认，")),
    ("與此同時，", ("另外，", "同時，", "加上，", "但另一方面，")),
    ("与此同时，", ("另外，", "同时，", "加上，", "另一方面，")),
    ("由此可見，", ("所以看得出來，", "這樣看來，", "可見")),
    ("由此可见，", ("所以看得出来，", "这样看来，", "可见")),
    ("換句話說，", ("也就是說，", "簡單講，", "講白啲，")),
    ("换句话说，", ("也就是说，", "简单说，", "说白了，")),
    ("扮演著至關重要的角色", ("影響非常大", "分量很重", "起著很大作用", "佔了很關鍵的位置")),
    ("扮演着至关重要的角色", ("影响非常大", "分量很重", "起着很大作用")),
    ("至關重要", ("非常關鍵", "很重要", "少不了")),
    ("至关重要", ("非常关键", "很重要", "少不了")),
    ("是一把雙刃劍", ("有利也有弊", "有好有壞", "好壞參半")),
    ("是一把双刃剑", ("有利也有弊", "有好有坏", "好坏参半")),
    ("不言而喻", ("大家心裡都有數", "其實很明顯", "不用多說")),
    ("顯而易見", ("很明顯", "一眼就看得出", "相當清楚")),
    ("显而易见", ("很明显", "一眼就看得出", "相当清楚")),
    ("在當今社會", ("現在", "在這個年代", "如今")),
    ("在当今社会", ("现在", "在这个年代", "如今")),
    ("深入探討", ("仔細聊聊", "認真看看", "拆開來講")),
    ("深入探讨", ("仔细聊聊", "认真看看", "拆开来讲")),
    ("審慎面對", ("小心處理", "認真應對", "多留個心眼")),
    ("审慎面对", ("小心处理", "认真应对", "多留个心眼")),
    ("制定完善的應對策略", ("想好實際的應對辦法", "提前做好準備", "訂一套切實的做法")),
    ("制定完善的应对策略", ("想好实际的应对办法", "提前做好准备", "订一套切实的做法")),
    ("顯著提高", ("明顯提升", "拉高不少", "大幅加快")),
    ("显著提高", ("明显提升", "拉高不少", "大幅加快")),
    ("各行各業", ("不同行業", "很多領域", "各個圈子")),
    ("各行各业", ("不同行业", "很多领域", "各个圈子")),
    ("人工智能", ("AI", "AI 技術", "人工智能")),
    ("首先，", ("先說一點，", "一方面，", "")),
    ("其次，", ("再來，", "另外，", "還有，")),
    ("此外，", ("另外，", "還有，", "加上，")),
    ("我們必須", ("我們得", "大家需要", "真的要")),
    ("我们必须", ("我们得", "大家需要", "真的要")),
    ("帶來巨大的發展機遇", ("帶來不少新機會", "打開很多新可能", "創造很多空間")),
    ("带来巨大的发展机遇", ("带来不少新机会", "打开很多新可能", "创造很多空间")),
    ("減少重複性勞動", ("省下很多重複工夫", "少做很多機械活")),
    ("减少重复性劳动", ("省下很多重复工夫", "少做很多机械活")),
    ("更加個性化的服務體驗", ("更貼合個人需要的體驗", "更個人化的服務")),
    ("更加个性化的服务体验", ("更贴合个人需要的体验", "更个性化的服务")),
]


def _humanize_cjk_paragraph(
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

    hits = 0
    for phrase, pool in _CJK_PHRASE_REWRITES:
        if phrase in masked:
            masked = masked.replace(phrase, rng.choice(pool))
            hits += 1
    if hits:
        summary.append(f"Replaced {hits} robotic Chinese AI phrase(s)")

    # Rhythm & punctuation variation in deep / casual mode
    struct_hits = 0
    if mode in ("deep", "casual"):
        if "；" in masked:
            masked = masked.replace("；", "。", 1)
            struct_hits += 1
        if "並且" in masked:
            masked = masked.replace("並且", rng.choice(("，而且", "，也")), 1)
            struct_hits += 1
        if "并且" in masked:
            masked = masked.replace("并且", rng.choice(("，而且", "，也")), 1)
            struct_hits += 1
    if struct_hits:
        summary.append(f"Adjusted {struct_hits} Chinese clause rhythm break(s)")

    # Optional natural human quirks
    eff_imp = "subtle" if (mode == "casual" and imperfections == "none") else imperfections
    imp_hits = 0
    if eff_imp in ("subtle", "student", "casual"):
        if "並" in masked and rng.random() < 0.7:
            masked = masked.replace("並", "，順便", 1) if eff_imp in ("student", "casual") else masked.replace("並", "，再", 1)
            imp_hits += 1
        if eff_imp == "student" and "的" in masked and rng.random() < 0.65:
            # Slight colloquial relaxation in Chinese drafts ("因此，" -> "所以")
            new_m, n = re.subn(r"因此，", "所以", masked, count=1)
            if n:
                masked = new_m
                imp_hits += 1
        if eff_imp == "casual" and "。" in masked:
            # Replace one formal period with a conversational dash or ellipsis-free comma flow
            parts = masked.split("。")
            if len(parts) >= 3 and parts[1].strip():
                parts[0] = parts[0] + "——" + parts[1].lstrip()
                parts.pop(1)
                masked = "。".join(parts)
                imp_hits += 1
    if imp_hits:
        summary.append(f"Added {imp_hits} natural Chinese human quirk(s) ({eff_imp})")

    masked = re.sub(r"[，,]{2,}", "，", masked).strip()
    masked = re.sub(r"^[，,、]+", "", masked).strip()
    restored = restore(masked, values)
    return restored, summary, []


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
    """Add realistic, readable human quirks / non-100% grammar touches (never mangling facts or protected markers)."""
    if level == "none":
        return para, 0
    changes = 0
    max_quirks = 2 if level == "subtle" else (4 if level == "student" else 5)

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

    # 2. Relax comma before "and" / "so" / "but" in one mid-sentence spot
    if changes < max_quirks:
        new_p, n = re.subn(r",\s+(and|so|but)\s+([a-z])", r" \1 \2", para, count=1)
        if n:
            para = new_p
            changes += n

    if level in ("student", "casual"):
        # 3. Realistic non-100% student grammar quirks (still 100% readable, never gibberish)
        if changes < max_quirks:
            # Drop comma after short introductory adverb ("Actually, " -> "Actually ")
            new_p, n = re.subn(
                r"\b(Actually|Honestly|Basically|Overall|Still|Also|In fact|At first),\s+([a-z])",
                r"\1 \2",
                para,
                count=1,
            )
            if n:
                para = new_p
                changes += n
        if changes < max_quirks:
            # Casual "a lot of" / "less" / "kind of" / "a bit"
            new_p, n = re.subn(r"\bmany\s+(of\s+the\s+)?", "a lot of ", para, count=1, flags=re.I)
            if n:
                para = new_p
                changes += n
        if changes < max_quirks:
            new_p, n = re.subn(r"\bfewer\b", "less", para, count=1, flags=re.I)
            if n:
                para = new_p
                changes += n
        if changes < max_quirks:
            # Light comma-splice / casual connector relaxation (". However, " -> ", though ")
            new_p, n = re.subn(r"\.\s+(?:However|Yet),\s+([A-Z])", lambda m: ", though " + m.group(1).lower(), para, count=1)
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
            new_p, n = re.subn(r"\b(really|very|quite)\s+(important|big|useful|helpful|good|clear)\b", r"pretty \2", para, count=1, flags=re.I)
            if n:
                para = new_p
                changes += n
        if level == "student" and changes < max_quirks:
            # Subtle student-draft phrasing: "due to the fact that" / "in order to" / "slightly" -> "a bit"
            new_p, n = re.subn(r"\bslightly\b", "a bit", para, count=1, flags=re.I)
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

    # Stage D: Sentence structure, AI clause de-stacking & burstiness
    sents_raw = re.split(r"(?<=[.!?])\s+", masked)
    destacked_sents: list[str] = []
    destack_hits = 0
    for s_item in sents_raw:
        ds, dh = _destack_ai_clauses(s_item, rng)
        destacked_sents.append(ds)
        destack_hits += dh
    if destack_hits:
        masked = " ".join(destacked_sents)
        summary.append(f"Split {destack_hits} stacked AI clause(s) (', -ing / , which')")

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
    round_num: int = 1,
) -> tuple[str, list[str], list[str]]:
    masked, values = protect(para, locked)
    is_cjk = len(_CJK_RE.findall(para)) >= 12
    lang_hint = (
        "Write in the exact same Chinese script (Traditional/Simplified/Cantonese) as the input. "
        "Keep roughly the same length as the input—do not pad with extra sentences or insert stray English words."
        if is_cjk
        else "Write in natural everyday English and keep roughly the same length as the input."
    )
    mode_prompt = {
        "polish": (
            "Rewrite this passage so it reads like authentic, clear human writing. "
            "Remove robotic AI transitions and clichés, vary vocabulary naturally, and keep the tone grounded."
        ),
        "deep": (
            "Completely re-express this passage in an authentic human voice. "
            "Dramatically vary sentence lengths (mix short punchy sentences with longer ones), change sentence "
            "openings and grammar structures, use natural contractions, and replace textbook vocabulary with everyday phrasing. "
            "Keep every core fact intact."
        ),
        "academic": (
            "Rewrite this passage in an authentic university-student academic voice—clear, direct, and grounded, "
            "with varied sentence lengths (mix brief statements with detailed explanations) and ZERO robotic AI transitions "
            "('Furthermore', 'Moreover', 'In conclusion'). Keep all technical terms, numbers, and citations intact."
        ),
        "casual": (
            "Rewrite this passage in a relaxed, real-person conversational voice with varied rhythm, "
            "everyday wording, and natural flow."
        ),
    }[mode]
    imp_prompt = {
        "none": "Keep grammar clean and natural.",
        "subtle": "Add 1–2 subtle human quirks (drop an optional 'that', start a sentence with 'But' or 'So', or use slightly relaxed punctuation) so it doesn't feel 100% textbook-perfect.",
        "student": (
            "Write like a real human student's draft rather than 100%-perfect textbook prose: include 2–3 natural, "
            "readable imperfections (such as a relaxed comma, slightly uneven sentence flow, informal connector like "
            "'a bit' or 'pretty much', or minor colloquial phrasing) while keeping the meaning 100% clear."
        ),
        "casual": "Include a few light, realistic human imperfections (informal phrasing, relaxed comma placement, a conversational aside or minor colloquial grammar quirk) while staying completely clear and readable.",
    }[imperfections]
    retry_hint = ""
    if round_num == 2:
        retry_hint = (
            " IMPORTANT: Rewrite from a totally fresh angle—flip the sentence order, start with a blunt 5–8 word "
            "sentence, then follow with a longer concrete explanation. Avoid smooth textbook transitions and pick "
            "unexpected everyday verbs instead of predictable corporate words."
        )
    elif round_num >= 3:
        retry_hint = (
            " CRITICAL: Make this sound unmistakably like a real person talking/writing informally—uneven sentence "
            "lengths (short fragments mixed with longer thoughts), casual contractions, plain spoken phrasing, "
            "and a couple of light natural imperfections. Zero polished essay tone."
        )

    system = (
        f"{mode_prompt} {imp_prompt} {lang_hint}{retry_hint} "
        "STYLE RULES: Never stack long ', -ing …, which …' clauses into one sentence—split them into "
        "direct human patterns like 'It is [adj] that … because …' or two short sentences. "
        "Use common everyday words and feel free to naturally repeat simple words (like 'use', 'show', 'important', 'problem') "
        "instead of rotating through rare formal synonyms. "
        "CRITICAL: Keep every [[KEEP_n]] marker verbatim, exactly once, and in order. "
        "Never invent facts, numbers, or citations. Do not add rhetorical sign-offs like 'Got it?' or 'Right?'. "
        "Output ONLY the rewritten passage with no preamble or quotes."
    )
    if custom_instruction.strip():
        system += f" User preference: {custom_instruction.strip()[:240]}"

    # Higher temperature + repetition penalty breaks self-perplexity trap without rambling
    temp = min(0.94 if is_cjk else 1.02, 0.82 + 0.06 * (round_num - 1))
    est_max_toks = max(96, min(480, int(len(masked) * (1.4 if is_cjk else 0.42))))
    try:
        generated = provider.generate(system, masked, temperature=temp, max_tokens=est_max_toks)
    except TypeError:
        generated = provider.generate(system, json.dumps({"target": masked}, ensure_ascii=False))

    if generated.startswith("{"):
        try:
            parsed = json.loads(generated)
            if isinstance(parsed, dict) and isinstance(parsed.get("target"), str):
                generated = parsed["target"]
        except json.JSONDecodeError:
            pass
    restored = restore(generated.strip(), values)

    # Post-LLM anti-cliché & natural imperfection polish so residual AI phrases never slip back in
    if not is_cjk:
        try:
            restored, _, _ = _humanize_paragraph_rules(
                restored, mode="polish", imperfections=imperfections, locked=locked, seed=round_num * 31
            )
        except ValueError:
            pass
    else:
        try:
            restored, _, _ = _humanize_cjk_paragraph(
                restored, mode="polish", imperfections=imperfections, locked=locked, seed=round_num * 31
            )
        except ValueError:
            pass

    safety_notes: list[str] = []
    if not is_cjk:
        try:
            safety_notes = check_revision(para, restored, locked=locked)
        except ValueError as exc:
            safety_notes = [str(exc)]
    return restored, [f"Neural rewrite via {getattr(provider, 'name', 'local LLM')} ({mode}, round {round_num})"], safety_notes


def _split_for_humanize(text: str) -> list[tuple[str, bool]]:
    """Split a full document into [(chunk_text, should_rewrite), ...].

    Automatically isolates References/Bibliography, Cover Page/Student Metadata,
    and standalone Headings/Tables so they are preserved verbatim, and chunks
    flattened PDF/Word pastes (>175 words) cleanly at sentence boundaries so
    long essays are never truncated by LLM max_tokens.
    """
    from tt_next.explain import _classify_non_body_sentence, _find_references_offset

    ref_start = _find_references_offset(text)
    body = text[:ref_start] if ref_start is not None else text
    tail = text[ref_start:] if ref_start is not None else ""

    raw_parts = re.split(r"(\r?\n[ \t]*\r?\n+)", body)
    chunks: list[tuple[str, bool]] = []

    for part in raw_parts:
        if not part.strip():
            chunks.append((part, False))
            continue

        # Check if the whole short block is cover/header/table metadata
        if len(part.split()) <= 55 and _classify_non_body_sentence(part, 0, None) is not None:
            chunks.append((part, False))
            continue

        # If a single block is huge (>175 words, e.g. flattened PDF paste), split into ~125-word chunks
        if len(part.split()) > 175:
            lines = [ln for ln in part.split("\n") if ln.strip()]
            if len(lines) >= 2:
                buf: list[str] = []
                buf_w = 0
                for ln in lines:
                    if len(ln.split()) <= 45 and _classify_non_body_sentence(ln, 0, None) is not None:
                        if buf:
                            chunks.append((" ".join(buf), True))
                            chunks.append(("\n\n", False))
                            buf, buf_w = [], 0
                        chunks.append((ln, False))
                        chunks.append(("\n\n", False))
                        continue
                    buf.append(ln)
                    buf_w += len(ln.split())
                    if buf_w >= 120:
                        chunks.append((" ".join(buf), True))
                        chunks.append(("\n\n", False))
                        buf, buf_w = [], 0
                if buf:
                    chunks.append((" ".join(buf), True))
            else:
                sents = re.findall(r"[^.!?。！？]+[.!?。！？]*[\"”’」』)]*\s*", part) or [part]
                buf_s: list[str] = []
                buf_w = 0
                for s_item in sents:
                    buf_s.append(s_item.strip())
                    buf_w += len(s_item.split())
                    if buf_w >= 125:
                        chunks.append((" ".join(buf_s), True))
                        chunks.append(("\n\n", False))
                        buf_s, buf_w = [], 0
                if buf_s:
                    chunks.append((" ".join(buf_s), True))
        else:
            chunks.append((part, True))

    if tail:
        if chunks and chunks[-1][0].strip():
            chunks.append(("\n\n", False))
        chunks.append((tail, False))

    return chunks


def humanize_text(
    text: str,
    *,
    mode: str = "deep",
    imperfections: str = "subtle",
    locked: list[str] | None = None,
    seed: int = 1,
    provider: Any = None,
    custom_instruction: str = "",
    auto_loop: bool = False,
    max_rounds: int = 3,
    scorer: Any = None,
) -> dict[str, Any]:
    """Humanize a multi-paragraph document with smart chunking, metadata preservation & per-paragraph Auto-Loop."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Enter non-empty text to humanize.")
    if mode not in MODES:
        raise ValueError(f"Unsupported humanize mode. Choose from: {', '.join(MODES)}.")
    if imperfections not in IMPERFECTION_LEVELS:
        raise ValueError(f"Unsupported imperfections level. Choose from: {', '.join(IMPERFECTION_LEVELS)}.")

    locked_clean = [s.strip() for s in (locked or []) if isinstance(s, str) and s.strip()][:20]
    chunks = _split_for_humanize(text)
    rounds = max(1, min(3, int(max_rounds))) if (auto_loop and scorer is not None) else 1

    def _rewrite_one_para(para: str, para_idx: int, round_num: int) -> tuple[str, list[str], list[str], str]:
        if provider is not None:
            used_eng = getattr(provider, "name", "local_llm")
            revised, changes, notes = _humanize_paragraph_llm(
                para,
                mode=mode,
                imperfections=imperfections,
                locked=locked_clean,
                provider=provider,
                custom_instruction=custom_instruction,
                round_num=round_num,
            )
            return revised, changes, notes, used_eng
        cjk_count = len(_CJK_RE.findall(para))
        if cjk_count >= 12 and cjk_count >= len(re.findall(r"[A-Za-z]+", para)):
            revised, changes, notes = _humanize_cjk_paragraph(
                para,
                mode=mode,
                imperfections=imperfections,
                locked=locked_clean,
                seed=(seed + round_num - 1) * 97 + para_idx * 13,
            )
        else:
            revised, changes, notes = _humanize_paragraph_rules(
                para,
                mode=mode,
                imperfections=imperfections,
                locked=locked_clean,
                seed=(seed + round_num - 1) * 97 + para_idx * 13,
            )
        return revised, changes, notes, "local_humanizer_cpu"

    rebuilt_parts: list[str] = []
    all_changes: list[str] = []
    all_notes: list[str] = []
    used_engine = "local_humanizer_cpu"
    para_idx = 0
    max_rounds_run = 1
    preserved_meta = 0

    for chunk_txt, should_rewrite in chunks:
        if not should_rewrite:
            rebuilt_parts.append(chunk_txt)
            if chunk_txt.strip():
                preserved_meta += 1
            continue

        para_idx += 1
        # Per-paragraph smart Auto-Loop: keep already-human paragraphs untouched,
        # and refine AI-like paragraphs up to `rounds` times keeping the lowest AI% version.
        if rounds > 1 and scorer is not None and len(chunk_txt.split()) >= 25:
            orig_rep = scorer(chunk_txt)
            orig_sc = orig_rep.get("model_risk_score")
            if isinstance(orig_sc, (int, float)) and orig_sc <= 0.38:
                rebuilt_parts.append(chunk_txt)
                continue

        best_p, best_c, best_n, used_engine = _rewrite_one_para(chunk_txt, para_idx, 1)
        if rounds > 1 and scorer is not None and len(best_p.split()) >= 25:
            p_rep = scorer(best_p)
            best_sc = p_rep.get("model_risk_score")
            best_res = p_rep.get("result")
            for r_idx in range(2, rounds + 1):
                if best_res == "Human-like" or (isinstance(best_sc, (int, float)) and best_sc <= 0.40):
                    break
                try:
                    cand_p, cand_c, cand_n, _ = _rewrite_one_para(chunk_txt, para_idx, r_idx)
                    max_rounds_run = max(max_rounds_run, r_idx)
                    c_rep = scorer(cand_p)
                    c_sc = c_rep.get("model_risk_score")
                    if isinstance(c_sc, (int, float)) and (best_sc is None or c_sc < best_sc):
                        best_p, best_c, best_n = cand_p, cand_c, cand_n
                        best_sc = c_sc
                        best_res = c_rep.get("result")
                except ValueError:
                    continue

        rebuilt_parts.append(best_p)
        all_changes.extend(best_c)
        all_notes.extend(best_n)

    best_text = "".join(rebuilt_parts)
    best_changes = list(dict.fromkeys(all_changes))
    best_notes = list(dict.fromkeys(all_notes))
    if preserved_meta:
        best_changes.append(f"Preserved {preserved_meta} cover/heading/reference block(s) verbatim")
    if max_rounds_run > 1:
        best_changes.append(f"Per-paragraph Auto-Loop refined up to {max_rounds_run} rounds (lowest AI% kept)")

    return {
        "original": text,
        "humanized": best_text,
        "changed": best_text != text,
        "mode": mode,
        "imperfections": imperfections,
        "seed": seed,
        "rounds_run": max_rounds_run,
        "engine": used_engine,
        "changes_summary": best_changes,
        "safety_notes": best_notes,
        "diff": _word_diff(text, best_text),
    }
