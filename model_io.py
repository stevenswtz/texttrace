"""Read and write a data-only representation of the fitted baseline."""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
from sklearn.feature_extraction.text import CountVectorizer, TfidfTransformer

MAX_FEATURES = 80_000
MAX_MODEL_BYTES = 32_000_000
MODEL_PATH = Path(__file__).resolve().parent / "models" / "detector.json"
VECTORIZER_OPTIONS = {"ngram_range": (1, 2)}
TFIDF_OPTIONS = {"sublinear_tf": True}


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            json.dump(data, handle, ensure_ascii=False, allow_nan=False)
            handle.write("\n")
            handle.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def export_model(model, report):
    vectorizer = model.named_steps["tfidf"]
    classifier = model.named_steps["clf"]
    return {
        "version": 1,
        "terms": vectorizer.get_feature_names_out().tolist(),
        "idf": vectorizer.idf_.tolist(),
        "weights": classifier.coef_[0].tolist(),
        "intercept": float(classifier.intercept_[0]),
        "report": report,
    }


def finite_number(value):
    return type(value) in (int, float) and abs(value) <= 1e9


def load_model(path):
    with path.open("rb") as handle:
        raw = handle.read(MAX_MODEL_BYTES + 1)
    if len(raw) > MAX_MODEL_BYTES:
        raise ValueError("Model JSON exceeds the size limit")
    spec = json.loads(raw)
    if not isinstance(spec, dict) or spec.get("version") != 1:
        raise ValueError("Unsupported model JSON version")
    terms = spec.get("terms")
    if (not isinstance(terms, list) or not 1 <= len(terms) <= MAX_FEATURES
            or any(not isinstance(term, str) or not term for term in terms)
            or len(set(terms)) != len(terms)):
        raise ValueError("Invalid model vocabulary")
    for key in ("idf", "weights"):
        values = spec.get(key)
        if (not isinstance(values, list) or len(values) != len(terms)
                or not all(finite_number(value) for value in values)):
            raise ValueError(f"Invalid model {key}")
    if any(value <= 0 for value in spec["idf"]) or not finite_number(spec.get("intercept")):
        raise ValueError("Invalid model IDF or intercept")

    vectorizer = CountVectorizer(vocabulary={term: i for i, term in enumerate(terms)}, **VECTORIZER_OPTIONS)
    transformer = TfidfTransformer(**TFIDF_OPTIONS)
    transformer.idf_ = np.asarray(spec["idf"], dtype=float)
    return vectorizer, transformer, np.asarray(spec["weights"], dtype=float), spec["intercept"]


def classify(model, text):
    vectorizer, transformer, weights, intercept = model
    counts = vectorizer.transform([text])
    if not counts.nnz:
        return None
    # LogisticRegression sorts classes as [ai, human], so positive favors human.
    margin = (transformer.transform(counts) @ weights)[0] + intercept
    return "human" if margin > 0 else "ai"
