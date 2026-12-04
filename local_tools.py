"""Bounded local batch analysis and deterministic document utilities."""
from collections import Counter
import csv
from io import StringIO
import json
import re

from dataset import MAX_CHARS, tokens
from document_input import extract_with_metadata

MAX_BATCH_FILES = 8
MAX_BATCH_BYTES = 16_000_000


def display_filename(value):
    name = value.replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(c for c in name if c.isprintable()).strip()
    if not name or name in {".", ".."}:
        return "upload"
    if len(name) > 180:
        stem, dot, ext = name.rpartition(".")
        name = stem[:160] + dot + ext[:19] if dot else name[:180]
    return name


def batch_analyze(uploads, analyze):
    if not 1 <= len(uploads) <= MAX_BATCH_FILES:
        raise ValueError(f"Select between 1 and {MAX_BATCH_FILES} documents.")
    if sum(upload.size for upload in uploads) > MAX_BATCH_BYTES:
        raise ValueError("Batch uploads must total at most 16 MB.")
    rows, reports = [], []
    for upload in uploads:
        name = display_filename(upload.name)
        row = {"filename": name, "words": None, "model": None, "classification": None,
               "uncertain": None, "status": "Error", "error": None}
        try:
            body, evidence = extract_with_metadata(name, upload.getvalue())
        except ValueError as exc:
            row["error"] = str(exc)  # The extractor emits fixed user-safe messages.
        else:
            row["words"] = len(tokens(body))
            try:
                report = analyze(body, name, row["words"])
            except (OSError, ValueError, RecursionError, FloatingPointError):
                row["error"] = "The selected model could not analyze this document."
            else:
                report["extraction"] = evidence
                row.update(model=report["model_name"], classification=report["result"],
                           uncertain=report["result"] == "Uncertain", status="Analyzed")
                reports.append(report)
        rows.append(row)
    return rows, reports


def batch_csv(rows):
    out = StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=list(rows[0]))
    writer.writeheader()
    for row in rows:
        writer.writerow({k: "'" + v if isinstance(v, str) and re.match(r"^[\s]*[=+@-]", v) else v
                         for k, v in row.items()})
    return out.getvalue()


def batch_json(rows):
    return json.dumps(rows, indent=2, ensure_ascii=False)


def writing_feedback(source):
    paragraphs = [p for p in re.split(r"\n[ \t]*\n+", source) if p.strip()]
    sentences = [p for p in re.split(r"(?<=[.!?])\s+", source.strip()) if p]
    long = [{"sentence_index": i, "words": len(tokens(sentence)), "excerpt": sentence[:180]}
            for i, sentence in enumerate(sentences, 1) if len(tokens(sentence)) > 32]
    words = tokens(source)
    repeated = Counter(zip(words, words[1:], words[2:]))
    return {"paragraphs": len(paragraphs), "sentences_estimated": len(sentences),
            "long_sentence_candidates": long[:12],
            "repeated_phrases": [{"phrase": " ".join(key), "count": count}
                                 for key, count in repeated.most_common(8) if count >= 3]}


def exact_matches(document, reference, minimum=8, max_hits=20):
    """Return real case-insensitive token spans with original codepoint offsets."""
    if len(document) > MAX_CHARS or len(reference) > MAX_CHARS:
        raise ValueError("Each input must fit the document character limit.")
    left, right = [[m for m in re.finditer(r"\w+", s)] for s in (document, reference)]
    a, b = ([m.group().casefold() for m in seq] for seq in (left, right))
    index = {}
    for j in range(max(0, len(b) - minimum + 1)):
        signature = tuple(b[j:j + minimum])
        positions = index.setdefault(signature, [])
        if len(positions) < 16:
            positions.append(j)
    hits, i = [], 0
    while i + minimum <= len(a) and len(hits) < max_hits:
        positions = index.get(tuple(a[i:i + minimum]))
        if not positions:
            i += 1
            continue
        count, j = minimum, positions[0]
        for candidate in positions:
            length = minimum
            while i + length < len(a) and candidate + length < len(b) and a[i + length] == b[candidate + length]:
                length += 1
            if length > count:
                count, j = length, candidate
        start, end = left[i].start(), left[i + count - 1].end()
        ref_start, ref_end = right[j].start(), right[j + count - 1].end()
        hits.append({"document_start": start, "document_end": end, "reference_start": ref_start,
                     "reference_end": ref_end, "words": count, "document_passage": document[start:end],
                     "reference_passage": reference[ref_start:ref_end]})
        i += count
    return hits
