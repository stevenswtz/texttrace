"""Minimal SHA-256 file digest helper for local runtime artifact verification."""
from __future__ import annotations

import hashlib
from pathlib import Path


def file_hash(path: Path | str) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()
