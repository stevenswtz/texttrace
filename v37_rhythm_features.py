"""Data-only structural rhythm, topic-masked frame features, and JSON runtime."""
from functools import lru_cache
import json
import re
import unicodedata

import numpy as np
from scipy.special import expit
from sklearn.feature_extraction.text import CountVectorizer, TfidfTransformer

from dataset import MIN_WORDS, tokens
from model_io import MAX_MODEL_BYTES, finite_number
from pilot_model import load_pilot, score_texts
from research_pool import file_hash

ABBREV_RE = re.compile(
    r"\b(?:e\.g|i\.e|et\s+al|fig|figs|eq|eqs|vs|v|dr|mr|mrs|ms|prof|inc|ltd|co|corp|"
    r"no|nos|vol|vols|pp|ch|sec|cf|approx|est|dept|gov|rep|sen|jan|feb|mar|apr|jun|jul|"
    r"aug|sep|sept|oct|nov|dec|u\.s|u\.k|e\.u)\.",
    re.IGNORECASE,
)
DECIMAL_OR_ID_DOT = re.compile(r"(?<=\w)\.(?=\w)")
INITIAL_DOT = re.compile(r"\b([A-Z])\.")
FRAME_PATTERN = r"<[A-Z_]+>|[a-z']+|[.,;:?!()\"—]"

CLOSED_FUNCTION_WORDS = frozenset({
    "a", "an", "the", "this", "that", "these", "those", "my", "your", "his", "her", "its",
    "our", "their", "some", "any", "each", "every", "either", "neither", "both", "all",
    "many", "much", "more", "most", "few", "fewer", "less", "least", "several", "such",
    "no", "nor", "not", "only", "own", "same", "other", "another",
    "i", "me", "we", "us", "you", "he", "him", "she", "it", "they", "them", "who", "whom",
    "whose", "which", "what", "where", "when", "why", "how", "whether", "one", "ones",
    "in", "on", "at", "by", "for", "with", "about", "against", "between", "into", "through",
    "during", "before", "after", "above", "below", "to", "from", "up", "down", "out", "off",
    "over", "under", "again", "further", "then", "once", "of", "upon", "within", "without",
    "across", "among", "around", "behind", "beyond", "despite", "except", "including",
    "near", "since", "toward", "towards", "until", "via", "per",
    "and", "but", "or", "yet", "so", "for", "although", "though", "because", "unless",
    "while", "whereas", "if", "than", "as",
    "is", "am", "are", "was", "were", "be", "been", "being", "have", "has", "had", "having",
    "do", "does", "did", "doing", "will", "would", "shall", "should", "can", "could",
    "may", "might", "must",
    "however", "moreover", "furthermore", "additionally", "overall", "specifically",
    "importantly", "consequently", "therefore", "thus", "hence", "notably", "meanwhile",
    "ultimately", "nevertheless", "nonetheless", "conversely", "crucially", "essentially",
    "indeed", "instead", "otherwise", "similarly", "likewise", "particular", "especially",
    "example", "instance", "also", "too", "very", "just", "even", "still", "already",
})

DISCOURSE_STARTERS = frozenset({
    "however", "moreover", "furthermore", "additionally", "overall", "specifically",
    "importantly", "consequently", "therefore", "thus", "notably", "meanwhile",
    "ultimately", "nevertheless", "nonetheless", "conversely", "crucially", "essentially",
    "in", "for", "on", "by", "as",
})
LLM_SIGNPOST_STARTERS = frozenset({
    "however", "moreover", "furthermore", "additionally", "overall", "specifically",
    "importantly", "consequently", "therefore", "thus", "notably", "meanwhile",
    "ultimately", "nevertheless", "nonetheless", "conversely", "crucially", "essentially",
})


def normalize_flat(text):
    clean = unicodedata.normalize("NFKC", text)
    clean = clean.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    clean = clean.replace("—", " — ").replace("–", " — ")
    return " ".join(clean.split())


def split_sentences(text):
    flat = normalize_flat(text)
    if not flat:
        return []
    masked = ABBREV_RE.sub(lambda m: m.group(0).replace(".", "\x00"), flat)
    masked = DECIMAL_OR_ID_DOT.sub("\x00", masked)
    masked = INITIAL_DOT.sub(lambda m: m.group(1) + "\x00", masked)
    raw_parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])|[.!?]+$", masked)
    out = [part.replace("\x00", ".").strip() for part in raw_parts if part and part.strip()]
    return [s for s in out if tokens(s)] or [flat]


def _classify_open_token(tok):
    low = tok.lower()
    if low in CLOSED_FUNCTION_WORDS or "'" in low and low.split("'")[0] in CLOSED_FUNCTION_WORDS:
        return low
    if any(ch.isdigit() for ch in tok):
        return "<NUM>"
    if "_" in tok or (any(c.isupper() for c in tok[1:]) and any(c.islower() for c in tok)):
        return "<SYM>"
    if len(low) > 5 and low.endswith("ing"):
        return "<ING>"
    if len(low) > 4 and low.endswith("ed"):
        return "<ED>"
    if len(low) > 4 and low.endswith("ly"):
        return "<LY>"
    if len(low) > 5 and low.endswith(("tion", "sion", "ment", "ness", "ity", "ance", "ence")):
        return "<NOM>"
    if len(low) > 5 and low.endswith(("al", "ive", "ous", "ic", "able", "ible", "ent", "ant")):
        return "<ADJ>"
    n = len(low)
    return "<CW_S>" if n <= 5 else "<CW_M>" if n <= 8 else "<CW_L>"


@lru_cache(maxsize=8192)
def mask_topic_text(text):
    flat = normalize_flat(text)
    pieces = re.findall(r"[A-Za-z0-9_]+(?:'[A-Za-z]+)?|[.,;:?!()\"—]", flat)
    mapped = [p if len(p) == 1 and p in ".,;:?!()\"—" else _classify_open_token(p) for p in pieces]
    return " ".join(mapped)


@lru_cache(maxsize=8192)
def rhythm_features(text):
    flat = normalize_flat(text)
    words = tokens(flat)
    n = max(len(words), 1)
    sents = split_sentences(flat)
    sent_words = [tokens(s) for s in sents]
    lengths = np.asarray([len(sw) for sw in sent_words if sw], dtype=float)
    if lengths.size == 0:
        lengths = np.zeros(1, dtype=float)
    mean_l = max(float(np.mean(lengths)), 1.0)
    med_l = max(float(np.median(lengths)), 1.0)
    p10, p25, p75, p90 = np.percentile(lengths, [10, 25, 75, 90])
    if lengths.size >= 2:
        jumps = np.abs(np.diff(lengths)) / np.maximum(lengths[:-1] + lengths[1:], 1.0)
        jump_mean, jump_std = float(np.mean(jumps)), float(np.std(jumps))
        diffs = np.diff(lengths)
        turns = float(np.mean(diffs[:-1] * diffs[1:] < 0)) if diffs.size >= 2 else 0.0
    else:
        jump_mean = jump_std = turns = 0.0

    win = 50
    if len(words) >= win:
        ttrs, hapaxes = [], []
        for idx in range(0, len(words) - win + 1, 10):
            chunk = words[idx:idx + win]
            counts = {}
            for w in chunk:
                counts[w] = counts.get(w, 0) + 1
            ttrs.append(len(counts) / win)
            hapaxes.append(sum(v == 1 for v in counts.values()) / win)
        mattr_mean, mattr_std = float(np.mean(ttrs)), float(np.std(ttrs))
        hapax_mean = float(np.mean(hapaxes))
    else:
        uniq = len(set(words)) / n
        counts = {}
        for w in words:
            counts[w] = counts.get(w, 0) + 1
        mattr_mean, mattr_std = uniq, 0.0
        hapax_mean = sum(v == 1 for v in counts.values()) / n

    last_seen, echoes = {}, 0
    for idx, w in enumerate(words):
        if w in last_seen and idx - last_seen[w] <= 12:
            echoes += 1
        last_seen[w] = idx
    echo_rate = echoes / n

    wlens = np.asarray([len(w) for w in words], dtype=float) if words else np.zeros(1)
    if wlens.size >= 2:
        wjumps = float(np.mean(np.abs(np.diff(wlens)) / np.maximum(wlens[:-1] + wlens[1:], 1.0)))
    else:
        wjumps = 0.0
    wlen_cv = float(np.std(wlens)) / max(float(np.mean(wlens)), 1.0)

    firsts = [sw[0] for sw in sent_words if sw]
    ns = max(len(firsts), 1)
    signpost_rate = sum(f in LLM_SIGNPOST_STARTERS for f in firsts) / ns
    article_start = sum(f in {"the", "a", "an"} for f in firsts) / ns
    demo_start = sum(f in {"this", "these", "that", "those", "it", "such"} for f in firsts) / ns
    repeat_start = (
        sum(a == b for a, b in zip(firsts[:-1], firsts[1:])) / (len(firsts) - 1)
        if len(firsts) >= 2 else 0.0
    )
    start_div = len(set(firsts)) / ns
    comma_lead = sum(
        bool(re.match(r"^(?:[A-Za-z]+\s+){0,2}[A-Za-z]+,", s)) for s in sents
    ) / max(len(sents), 1)

    freq = {}
    for w in words:
        freq[w] = freq.get(w, 0) + 1
    coord = (freq.get("and", 0) + freq.get("or", 0)) / n
    contrast = sum(freq.get(k, 0) for k in ("but", "yet", "though", "although", "whereas", "while")) / n
    exemplify = sum(freq.get(k, 0) for k in ("such", "example", "instance", "particular", "especially")) / n
    voice_pron = sum(freq.get(k, 0) for k in ("we", "our", "us", "i", "my", "you", "your")) / n
    hedge = sum(freq.get(k, 0) for k in ("may", "might", "could", "often", "typically", "generally")) / n
    passive_aux = sum(freq.get(k, 0) for k in ("is", "are", "was", "were", "been", "being")) / n

    sent_commas = np.asarray([s.count(",") for s in sents], dtype=float) if sents else np.zeros(1)
    comma_per_sent = float(np.mean(sent_commas))
    comma_sent_std = float(np.std(sent_commas))
    semi_rate = flat.count(";") / n
    colon_rate = flat.count(":") / n
    qmark_rate = flat.count("?") / n
    exclam_rate = flat.count("!") / n
    quote_rate = flat.count('"') / n
    paren_rate = (flat.count("(") + flat.count(")")) / (2.0 * n)
    emdash_rate = flat.count(" — ") / n
    hyphen_word_rate = len(re.findall(r"[A-Za-z]-[A-Za-z]", flat)) / n
    contraction_rate = len(re.findall(r"\b[A-Za-z]+'(?:t|s|re|ve|ll|d|m)\b", flat)) / n

    clauses = [len(tokens(c)) for s in sents for c in re.split(r"[,;:()—]+", s) if tokens(c)]
    clause_arr = np.asarray(clauses, dtype=float) if clauses else np.zeros(1)
    clause_cv = float(np.std(clause_arr)) / max(float(np.mean(clause_arr)), 1.0)
    clauses_per_sent = len(clauses) / max(len(sents), 1)
    discourse_start = sum(f in DISCOURSE_STARTERS for f in firsts) / ns

    return [
        float(np.std(lengths)) / mean_l,
        float(p75 - p25) / med_l,
        float(p90 - p10) / med_l,
        jump_mean,
        jump_std,
        turns,
        float(np.mean(lengths <= 10)),
        float(np.mean(lengths >= 32)),
        mattr_mean,
        mattr_std,
        hapax_mean,
        echo_rate,
        wjumps,
        wlen_cv,
        signpost_rate,
        article_start,
        demo_start,
        repeat_start,
        start_div,
        comma_lead,
        discourse_start,
        coord,
        contrast,
        exemplify,
        voice_pron,
        hedge,
        passive_aux,
        comma_per_sent,
        comma_sent_std,
        semi_rate,
        colon_rate,
        qmark_rate,
        exclam_rate,
        quote_rate,
        paren_rate,
        emdash_rate,
        hyphen_word_rate,
        contraction_rate + 0.0,
        clause_cv,
        clauses_per_sent,
    ]


RHYTHM_DIM = len(rhythm_features("Sample sentence one. Sample sentence two."))


def meta_design(z_lex, z_frame, z_rhythm):
    z_lex = np.asarray(z_lex, dtype=float)
    z_frame = np.asarray(z_frame, dtype=float)
    z_rhythm = np.asarray(z_rhythm, dtype=float)
    return np.column_stack([
        np.minimum(z_lex, 0.0),
        2.5 * np.tanh(np.maximum(z_lex, 0.0) / 2.5),
        z_frame,
        z_rhythm,
    ])


def load_v37_bundle(path):
    raw = path.read_bytes()
    if len(raw) > MAX_MODEL_BYTES:
        raise ValueError("V3.7 bundle exceeds size limit")
    spec = json.loads(raw)
    if not isinstance(spec, dict) or spec.get("schema") != "texttrace-v37-fpr-guarded-v1":
        raise ValueError("Invalid V3.7 bundle schema")
    lex_path = path.parent / spec["lexical_file"]
    if file_hash(lex_path) != spec["lexical_sha256"]:
        raise ValueError("Lexical sub-artifact hash mismatch")
    lexical = load_pilot(lex_path)

    frame_spec = spec["frame"]
    terms, idf, f_weights = frame_spec["terms"], frame_spec["idf"], frame_spec["weights"]
    if (len(terms) != len(idf) or len(terms) != len(f_weights) or not terms
            or not all(finite_number(x) and x > 0 for x in idf)
            or not all(map(finite_number, f_weights))
            or not finite_number(frame_spec["intercept"])):
        raise ValueError("Invalid topic-masked frame parameters")
    f_vec = CountVectorizer(
        vocabulary={t: i for i, t in enumerate(terms)},
        ngram_range=(1, 3),
        token_pattern=FRAME_PATTERN,
        lowercase=False,
    )
    f_tfidf = TfidfTransformer(sublinear_tf=True)
    f_tfidf.idf_ = np.asarray(idf, dtype=float)

    r_spec = spec["rhythm"]
    if (len(r_spec["center"]) != RHYTHM_DIM or len(r_spec["scale"]) != RHYTHM_DIM
            or len(r_spec["weights"]) != RHYTHM_DIM
            or not all(finite_number(s) and s > 0 for s in r_spec["scale"])
            or not all(map(finite_number, r_spec["center"]))
            or not all(map(finite_number, r_spec["weights"]))
            or not finite_number(r_spec["intercept"])):
        raise ValueError("Invalid rhythm channel parameters")

    m_spec = spec["meta"]
    if (len(m_spec["weights"]) != 4 or any(not finite_number(w) or w < -1e-9 for w in m_spec["weights"])
            or not finite_number(m_spec["intercept"])):
        raise ValueError("Invalid non-negative meta-combiner parameters")

    return {
        "spec": spec,
        "lexical": lexical,
        "frame": (f_vec, f_tfidf, np.asarray(f_weights, dtype=float), float(frame_spec["intercept"])),
        "rhythm": (
            np.asarray(r_spec["center"], dtype=float),
            np.asarray(r_spec["scale"], dtype=float),
            float(r_spec["clip"]),
            np.asarray(r_spec["weights"], dtype=float),
            float(r_spec["intercept"]),
        ),
        "meta": (np.asarray(m_spec["weights"], dtype=float), float(m_spec["intercept"])),
    }


def score_v37_bundle(bundle, texts):
    z_lex, lex_known = score_texts(bundle["lexical"], texts)
    masked = [mask_topic_text(t) for t in texts]
    f_vec, f_tfidf, f_w, f_b = bundle["frame"]
    f_mat = f_tfidf.transform(f_vec.transform(masked))
    z_frame = np.asarray(f_mat @ f_w, dtype=float) + f_b
    frame_known = np.asarray(f_mat.getnnz(axis=1) > 0)

    center, scale, clip_val, r_w, r_b = bundle["rhythm"]
    r_mat = np.asarray([rhythm_features(t) for t in texts], dtype=float)
    r_norm = np.clip((r_mat - center) / scale, -clip_val, clip_val)
    z_rhythm = r_norm @ r_w + r_b

    m_w, m_b = bundle["meta"]
    eta = meta_design(z_lex, z_frame, z_rhythm) @ m_w + m_b
    long_enough = np.asarray([len(tokens(t)) >= MIN_WORDS for t in texts])
    known = lex_known & frame_known & long_enough
    return expit(eta), known


