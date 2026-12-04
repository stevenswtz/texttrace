"""Validation and leakage checks for local English corpora."""

import csv
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass

MIN_WORDS = 100
MAX_CHARS = 75_000
GROUP_FIELDS = ("source_group", "author_id", "prompt_id", "topic_id")
FIELDS = ("text", "label", *GROUP_FIELDS)
LABELS = ("human", "ai")

# Support large multiline CSV fields while separately bounding document length.
csv.field_size_limit(4 * MAX_CHARS)


def tokens(value):
    return re.findall(r"\w+", unicodedata.normalize("NFKC", value).casefold())


def normalized(value):
    return " ".join(tokens(value))


@dataclass(frozen=True)
class Document:
    text: str
    label: str
    keys: tuple
    location: str


def read_csv(path):
    documents = []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, strict=True)
        headers = reader.fieldnames or []
        if len(headers) != len(set(headers)) or not set(FIELDS[:3]) <= set(headers):
            raise ValueError(f"{path}: requires unique text,label,source_group headers")
        for row in reader:
            location = f"{path}:{reader.line_num}"
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f"{location}: wrong number of CSV fields")
            label = row["label"].strip().lower()
            if label not in LABELS:
                raise ValueError(f"{location}: label must be human or ai")
            text = row["text"].strip()
            if not MIN_WORDS <= len(tokens(text)) or len(text) > MAX_CHARS or "\x00" in text:
                raise ValueError(f"{location}: requires {MIN_WORDS}+ words, at most {MAX_CHARS} characters and no NUL")
            keys = tuple(
                (field, key)
                for field in GROUP_FIELDS
                if (key := " ".join(unicodedata.normalize("NFKC", row.get(field, "")).casefold().split()))
            )
            if not keys or keys[0][0] != "source_group":
                raise ValueError(f"{location}: source_group is required")
            documents.append(Document(text, label, keys, location))
    return documents


def near_pairs(token_rows):
    """Find Jaccard >= 0.8 on word trigrams using an exact prefix filter."""
    shingles = [
        set(zip(words, words[1:], words[2:]))
        for words in token_rows
    ]
    frequencies = Counter(shingle for row in shingles for shingle in row)
    index = defaultdict(list)
    for i, row in enumerate(shingles):
        if not row:
            continue
        # High-similarity sets have at least ceil(0.8 * size) shared shingles
        # and must share a token in these globally ordered prefixes.
        prefix_length = len(row) - ((4 * len(row) + 4) // 5) + 1
        prefix = sorted(row, key=lambda shingle: (frequencies[shingle], shingle))[:prefix_length]
        candidates = {j for shingle in prefix for j in index[shingle]}
        for j in sorted(candidates):
            other = shingles[j]
            if 5 * min(len(row), len(other)) < 4 * max(len(row), len(other)):
                continue
            overlap = len(row & other)
            if 5 * overlap >= 4 * (len(row) + len(other) - overlap):
                yield j, i
        for shingle in prefix:
            index[shingle].append(i)


def group_and_dedupe(training, external):
    documents = training + external
    boundary = len(training)
    parent = list(range(len(documents)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def link(j, i, reason):
        if j < boundary <= i:
            raise ValueError(f"External overlap ({reason}): {documents[j].location} and {documents[i].location}")
        left, right = sorted((root(j), root(i)))
        parent[right] = left

    seen_keys = {}
    seen_text = {}
    kept = []
    token_rows = []
    for i, doc in enumerate(documents):
        for key in doc.keys:
            link(seen_keys.setdefault(key, i), i, key[0])
        words = tokens(doc.text)
        j = seen_text.setdefault(tuple(words), i)
        link(j, i, "normalized duplicate")
        if j == i:
            kept.append(i)
            token_rows.append(words)
        elif documents[j].label != doc.label:
            raise ValueError(f"Conflicting labels on duplicate: {documents[j].location} and {doc.location}")

    for j, i in near_pairs(token_rows):
        link(kept[j], kept[i], "near duplicate")

    train_rows = [(documents[i], root(i)) for i in kept if i < boundary]
    external_rows = [(documents[i], root(i)) for i in kept if i >= boundary]
    return train_rows, external_rows
