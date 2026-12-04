"""Data-only CPU inference for the V2 linear models."""

from functools import lru_cache
import json
import re
import unicodedata

import numpy as np
from scipy.sparse import csr_matrix
from sklearn.feature_extraction.text import CountVectorizer, TfidfTransformer

from dataset import MIN_WORDS, tokens
from model_io import MAX_MODEL_BYTES, finite_number

OPTIONS = {
    "word": {"analyzer": "word", "ngram_range": (1, 2)},
    "char": {"analyzer": "char", "ngram_range": (3, 5)},
}
FUNCTION_WORDS = ("and", "but", "or", "so", "the", "a", "to", "in", "of", "for",
                  "it", "we", "they", "you", "he", "she", "i", "that", "this", "with")


def normalize_source_robust(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    text = re.sub(r"https?://\S+|\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b", " ", text)
    text = re.sub(r"\d+(?:[.,:/-]\d+)*", " 0 ", text)
    return " ".join(re.findall(r"\w+|[.!?]", text))


def style_features(text):
    words = tokens(text)
    n = max(1, len(words))
    counts = {word: words.count(word) / n for word in FUNCTION_WORDS}
    sentences = [len(tokens(part)) for part in re.split(r"[.!?]+", text) if part.strip()] or [0]
    paragraphs = max(1, len(re.split(r"\n\s*\n", text.strip())))
    return [
        np.mean(sentences), np.std(sentences), np.mean([len(word) for word in words] or [0]),
        len(set(words)) / n, sum(len(word) > 6 for word in words) / n,
        n / paragraphs, *(text.count(char) / n for char in ',;:!?()"—'), *counts.values(),
    ]


def predict_labels(scores, human_max, ai_min, known):
    scores = np.asarray(scores)
    return np.select(
        [known & (scores >= ai_min), known & (scores <= human_max)],
        ["ai", "human"], default="insufficient",
    )


def export_blocks(blocks, classifier, human_max, ai_min, metadata):
    encoded = []
    offset = 0
    for name, fitted in blocks:
        if name == "style":
            width = len(fitted)
            block = {"kind": name, "scale": fitted.tolist()}
        else:
            terms = fitted.get_feature_names_out().tolist()
            width = len(terms)
            block = {"kind": name, "terms": terms, "idf": fitted.idf_.tolist()}
        block["weights"] = classifier.coef_[0, offset:offset + width].tolist()
        encoded.append(block)
        offset += width
    if list(classifier.classes_) != [0, 1]:
        raise ValueError("V2 requires numeric classes [human=0, ai=1]")
    return {
        "version": 2, "blocks": encoded, "intercept": float(classifier.intercept_[0]),
        "human_max": float(human_max), "ai_min": float(ai_min), "metadata": metadata,
    }


@lru_cache(maxsize=2)
def _load(path, mtime, size):
    if size > MAX_MODEL_BYTES:
        raise ValueError("Model exceeds size limit")
    with path.open("rb") as handle:
        raw = handle.read(MAX_MODEL_BYTES + 1)
    if len(raw) > MAX_MODEL_BYTES:
        raise ValueError("Model exceeds size limit")
    spec = json.loads(raw)
    if not isinstance(spec, dict) or spec.get("version") != 2:
        raise ValueError("Expected V2 model data")
    if not all(finite_number(spec.get(key)) for key in ("human_max", "ai_min", "intercept")):
        raise ValueError("Invalid threshold or intercept")
    if spec["human_max"] >= spec["ai_min"]:
        raise ValueError("Thresholds must leave an abstention band")
    meta = spec.get("metadata")
    if not isinstance(meta, dict) or not isinstance(meta.get("model_version"), str):
        raise ValueError("Missing model version")
    if not isinstance(spec.get("blocks"), list) or not 1 <= len(spec["blocks"]) <= 3:
        raise ValueError("Invalid feature blocks")
    blocks = []
    seen = set()
    for block in spec["blocks"]:
        if not isinstance(block, dict) or (name := block.get("kind")) not in ("word", "char", "style") or name in seen:
            raise ValueError("Unknown or repeated feature kind")
        seen.add(name)
        weights = block.get("weights")
        if not isinstance(weights, list) or not 1 <= len(weights) <= 80_000 or not all(map(finite_number, weights)):
            raise ValueError("Invalid model weights")
        if name == "style":
            scale = block.get("scale")
            if (not isinstance(scale, list) or len(scale) != len(weights)
                    or len(scale) != len(style_features(""))
                    or not all(finite_number(value) and value > 0 for value in scale)):
                raise ValueError("Invalid style scaling")
            fitted = np.asarray(scale)
        else:
            terms, idf = block.get("terms"), block.get("idf")
            if (not isinstance(terms, list) or not isinstance(idf, list)
                    or len(terms) != len(weights) or len(idf) != len(weights)
                    or any(not isinstance(term, str) or not term for term in terms)
                    or len(set(terms)) != len(terms)
                    or not all(finite_number(value) and value > 0 for value in idf)):
                raise ValueError("Invalid vocabulary or IDF")
            vectorizer = CountVectorizer(vocabulary={term: i for i, term in enumerate(terms)}, **OPTIONS[name])
            transformer = TfidfTransformer(sublinear_tf=True)
            transformer.idf_ = np.asarray(idf)
            fitted = vectorizer, transformer
        blocks.append((name, fitted, np.asarray(weights)))
    return spec, blocks


def load_pilot(path):
    stat = path.stat()
    return _load(path, stat.st_mtime_ns, stat.st_size)


def score_texts(model, texts):
    spec, blocks = model
    if spec.get("metadata", {}).get("normalization") == "source_robust":
        proc_texts = [normalize_source_robust(t) for t in texts]
    else:
        proc_texts = texts
    scores = np.full(len(texts), spec["intercept"], dtype=float)
    known = np.zeros(len(texts), dtype=bool)
    for name, fitted, weights in blocks:
        if name == "style":
            features = csr_matrix(np.asarray([style_features(text) for text in texts]) / fitted)
        else:
            vectorizer, transformer = fitted
            features = transformer.transform(vectorizer.transform(proc_texts))
        known |= features.getnnz(axis=1) > 0
        scores += features @ weights
    return scores, known


def infer(model, text):
    spec, _ = model
    if len(tokens(text)) < MIN_WORDS:
        return "insufficient"
    scores, known = score_texts(model, [text])
    return str(predict_labels(scores, spec["human_max"], spec["ai_min"], known)[0])
