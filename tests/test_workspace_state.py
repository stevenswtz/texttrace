"""Regression tests for local workspace state, DOCX extraction, and HTTP report/draft lifecycle."""
from __future__ import annotations

import io
import os
from pathlib import Path
import tempfile
from unittest import mock

from werkzeug.test import Client
from werkzeug.wrappers import Response

from document_input import extract_text
import texttrace_server as server
from writing_coach import export_docx


def _client(research: bool = True) -> Client:
    return Client(server.create_wsgi_app(research_enabled=research), Response)


def test_docx_roundtrip_and_extract_endpoint():
    entered = "First paragraph.\n\nIF ready:\n  Start, then record the result.\n\n" + "test sample " * 40
    raw_docx = export_docx(entered)
    extracted = extract_text("work.docx", raw_docx)
    assert "First paragraph." in extracted
    assert "Start, then record the result." in extracted

    resp = _client().post(
        "/api/extract",
        data={"file": (io.BytesIO(raw_docx), "work.docx")},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 200
    assert resp.json["text"] == extracted
    assert resp.json["words"] >= 80


def test_draft_persistence_and_report_history_lifecycle():
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "workspace.sqlite"
        with mock.patch.dict(os.environ, {"TEXTTRACE_WORKSPACE_DB": str(db_path)}):
            c = _client(research=True)

            # Save two drafts and verify update semantics
            r1 = c.post("/api/drafts", json={"title": "Draft A", "text": "Initial paragraph text."})
            assert r1.status_code == 201
            did = r1.json["draft_id"]

            r2 = c.post("/api/drafts", json={"draft_id": did, "title": "Draft A v2", "text": "Updated text."})
            assert r2.status_code == 201
            assert r2.json["draft_id"] == did
            assert r2.json["title"] == "Draft A v2"

            listed = c.get("/api/drafts?include_text=1")
            assert listed.status_code == 200
            assert len(listed.json["drafts"]) == 1
            assert listed.json["drafts"][0]["text"] == "Updated text."

            # Clear reports endpoint works cleanly
            cleared = c.post("/api/reports/clear")
            assert cleared.status_code == 200
            assert cleared.json["cleared"] is True
            assert c.get("/api/reports").json["reports"] == []
