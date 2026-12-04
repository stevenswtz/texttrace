"""Read the pre-existing development blind packet without opening its model key."""
from hashlib import sha256
from html import unescape
import json
from pathlib import Path
import re

try:
    from research_lab.contracts.paths import DEFAULT_LAB_ROOT, assert_safe_regular_file
except ImportError:
    DEFAULT_LAB_ROOT = Path.home() / ".texttrace"

    def assert_safe_regular_file(path: Path) -> Path:
        p = Path(path)
        if p.is_symlink() or not p.is_file():
            raise ValueError(f"Expected a regular file: {p}")
        return p

ARTIFACT_SHA256 = "c1540e59bed6f15549ce58907f3b926b118e1e39df1777a3e8a81ab3b6665748"
FIXTURES_SHA256 = "0253be9bd94429825c05c201518c8395d9e7b8a749caac2bc949c44dcc2ee9da"
ARTIFACT_NAME = "TextTrace_Editing_Blind_Review.html"
BASE = DEFAULT_LAB_ROOT / "autonomous_v2/bulk-tier-b-v1"
FIXTURES = Path(__file__).resolve().parents[1] / "reports/editing_benchmark/fixtures.jsonl"
SCHEMA = "texttrace.blind-edit-review/v1"
CASE = re.compile(
    r'<section><h2>([^<]+) · ([^<]+)</h2><h3>Original</h3><p>([^<]*)</p>'
    r'<p class="note">([^<]*)</p><div class="grid">(.*?)</div></section>', re.S,
)
CANDIDATE = re.compile(
    r"<article><h3>([^<]+)</h3><p>([^<]*)</p>"
    r"(<p class='note'>Raw output\. A safeguard rejected this draft\.</p>)?</article>", re.S,
)


def digest(data):
    return sha256(data).hexdigest()


def load_packet():
    artifact = assert_safe_regular_file(BASE / ARTIFACT_NAME, base_dir=BASE)
    raw = artifact.read_bytes()
    fixtures = FIXTURES.read_bytes()
    if digest(raw) != ARTIFACT_SHA256 or digest(fixtures) != FIXTURES_SHA256:
        raise ValueError("The approved blind review packet has changed.")
    return parse_packet(raw, fixtures)


def parse_packet(raw, fixtures):
    # The frozen exporter escapes every field. Read its exact cards as data.
    # No HTML from the source packet enters the browser interface.
    expected = [json.loads(line) for line in fixtures.splitlines() if line.strip()]
    cases, rejected = [], 0
    for (ident, task, source, request, body), fixture in zip(
        CASE.findall(raw.decode("utf-8")), expected, strict=True,
    ):
        actual = tuple(map(unescape, (ident, task, source, request)))
        if actual != (fixture["id"], fixture["task"], fixture["source"], fixture["review_note"]):
            raise ValueError("Blind packet case does not match its original fixture.")
        candidates = []
        entries = list(CANDIDATE.finditer(body))
        if "".join(entry[0] for entry in entries) != body or len(entries) > 26:
            raise ValueError("Blind packet candidate layout is invalid.")
        for ordinal, entry in enumerate(entries):
            candidate_id, text, failure = entry.groups()
            if candidate_id != f"{ident}/{chr(65+ordinal)}":
                raise ValueError("Blind packet candidate order is invalid.")
            if failure:
                rejected += 1
                continue
            text = unescape(text)
            candidates.append({"id": candidate_id, "text": text,
                               "sha256": digest(text.encode("utf-8"))})
        cases.append({"id": ident, "category": task, "original": actual[2],
                      "request": actual[3], "candidates": candidates})
    return {"schema": SCHEMA, "artifact_sha256": digest(raw), "fixtures_sha256": digest(fixtures),
            "excluded_safeguard_rejections": rejected, "cases": cases}


def validate_review(review, packet):
    """Validate a locally exported score sheet against exact published candidate text."""
    identity = ("schema", "artifact_sha256", "fixtures_sha256")
    if not isinstance(review, dict) or set(review) != {*identity, "ratings"} or any(
        review[k] != packet[k] for k in identity
    ):
        raise ValueError("Review belongs to a different blind packet.")
    candidates = {candidate["id"]: (case["id"], candidate["sha256"])
                  for case in packet["cases"] for candidate in case["candidates"]}
    ratings = review["ratings"]
    if not isinstance(ratings, list) or len(ratings) > len(candidates):
        raise ValueError("Invalid number of ratings.")
    fields = {"case_id", "candidate_id", "candidate_sha256", "fidelity", "fluency", "adherence",
              "unnecessary_change", "critical_error", "notes"}
    seen = set()
    for row in ratings:
        if not isinstance(row, dict) or set(row) != fields:
            raise ValueError("Invalid review fields.")
        candidate_id = row["candidate_id"]
        if (not isinstance(candidate_id, str) or candidate_id in seen
                or candidates.get(candidate_id) != (row["case_id"], row["candidate_sha256"])):
            raise ValueError("Unknown, altered, or repeated candidate.")
        if any(type(row[k]) is not int or row[k] not in (0, 1, 2) for k in ("fidelity", "fluency", "adherence")):
            raise ValueError("Choose ratings from 0 to 2.")
        if (any(type(row[k]) is not bool for k in ("unnecessary_change", "critical_error"))
                or not isinstance(row["notes"], str) or len(row["notes"]) > 2000):
            raise ValueError("Invalid flags or notes.")
        seen.add(candidate_id)
    return {"reviewed_candidates": len(seen), "remaining_candidates": len(candidates) - len(seen)}
