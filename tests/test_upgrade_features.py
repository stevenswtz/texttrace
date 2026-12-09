"""Tests for TextTrace public-ready upgrades:
- Paragraph-level explainable stylometrics & /api/paragraph-analysis
- Loopback-only LocalOpenAICompat rewrite provider
- Persistent SQLite WorkspaceStore & /api/drafts API
- texttrace_cli commands (doctor, coach, check)
"""
from __future__ import annotations

import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from werkzeug.test import Client
from werkzeug.wrappers import Response

import texttrace_cli
import texttrace_server
from tt_next import explain, rewrite, workspace_store
from writing_coach import CoachError, LocalOpenAICompat, resolve_local_provider


SAMPLE_DOC = (
    "Furthermore, it is important to note that modern writing workflows play a pivotal role in "
    "organizational communication. Moreover, clear structure helps readers follow complex ideas "
    "with minimal friction. Additionally, consistent tone supports clarity across every section. "
    "Consequently, teams adopt comprehensive guidelines to ensure reliable outcomes.\n\n"
    "I spilled coffee on my notebook before the 8 a.m. standup, so half my notes are smudged! "
    "Still, we caught the bug—turned out a stale cache key broke pagination on mobile. "
    "Short fix: drop the old key, ship a test, move on."
)


class ExplainableParagraphTests(unittest.TestCase):
    def test_stylometrics_detects_formulaic_vs_varied(self):
        p1, p2 = SAMPLE_DOC.split("\n\n")
        m1 = explain.compute_stylometrics(p1)
        m2 = explain.compute_stylometrics(p2)
        self.assertGreaterEqual(len(m1["formulaic_hits"]), 4)
        self.assertEqual(m2["formulaic_hits"], [])
        self.assertTrue(any("Formulaic" in n for n in m1["evidence_notes"]))
        self.assertGreater(m2["punctuation_variety"], m1["punctuation_variety"])

    def test_analyze_paragraphs_with_mock_classifier_detects_mixed_signal(self):
        calls = []

        def fake_classifier(para: str) -> dict:
            calls.append(para)
            if "Furthermore" in para:
                return {"result": "AI-like", "model_version": "mock-v2"}
            return {"result": "Human-like", "model_version": "mock-v2"}

        res = explain.analyze_paragraphs(SAMPLE_DOC, classifier=fake_classifier, min_words=20)
        self.assertEqual(res["paragraph_count"], 2)
        self.assertEqual(res["assessed_count"], 2)
        self.assertTrue(res["summary"]["mixed_signal"])
        self.assertEqual(res["summary"]["ai_like_paragraphs"], 1)
        self.assertEqual(res["summary"]["human_like_paragraphs"], 1)
        self.assertEqual(len(calls), 2)

    def test_http_paragraph_analysis_endpoint(self):
        client = Client(texttrace_server.create_wsgi_app(research_enabled=True), Response)
        resp = client.post("/api/paragraph-analysis", json={"text": SAMPLE_DOC})
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["paragraph_count"], 2)
        self.assertIn("stylometrics", data["paragraphs"][0])
        self.assertIn("notice", data)


class LocalOpenAICompatTests(unittest.TestCase):
    def test_rejects_non_loopback_urls(self):
        p = LocalOpenAICompat(base_url="https://api.openai.com/v1", model="gpt-4o")
        msg = p.availability()
        self.assertIsNotNone(msg)
        self.assertIn("loopback", msg.lower())
        with self.assertRaises(CoachError) as ctx:
            p.generate("Edit", "Hello")
        self.assertEqual(ctx.exception.code, "unavailable")

    def test_accepts_loopback_and_preserves_protected_terms(self):
        p = LocalOpenAICompat(base_url="http://127.0.0.1:11434/v1", model="llama3.2")
        self.assertIsNone(p.availability())

        fake_body = json.dumps({
            "choices": [{"message": {"content": "The [[KEEP_0]] metric improved by [[KEEP_1]]."}}]
        }).encode("utf-8")

        class _FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return fake_body

        with mock.patch("urllib.request.urlopen", return_value=_FakeResp()):
            text = "The F1-score metric was improved by 12%."
            prop = rewrite.preview(
                text,
                0,
                len(text),
                mode="clarity",
                strength="light",
                locked=["F1-score"],
                provider=p,
            )
            self.assertEqual(prop["status"], "review_required")
            self.assertIn("F1-score", prop["revision"])
            self.assertIn("12%", prop["revision"])
            self.assertEqual(prop["engine"], "local_openai_compat:llama3.2")

    def test_resolve_local_provider_switches_on_env(self):
        with mock.patch.dict(os.environ, {"TEXTTRACE_LOCAL_LLM_URL": "http://localhost:11434/v1"}):
            self.assertIsInstance(resolve_local_provider(), LocalOpenAICompat)
        with mock.patch.dict(os.environ, {"TEXTTRACE_LOCAL_LLM_URL": ""}):
            self.assertNotIsInstance(resolve_local_provider(), LocalOpenAICompat)


class WorkspaceStoreTests(unittest.TestCase):
    def test_sqlite_crud_and_http_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "workspace.sqlite"
            with mock.patch.dict(os.environ, {"TEXTTRACE_WORKSPACE_DB": str(db_path)}):
                client = Client(texttrace_server.create_wsgi_app(research_enabled=False), Response)

                # Save a named draft
                r1 = client.post("/api/drafts", json={"title": "Intro Draft", "text": "Hello local SQLite."})
                self.assertEqual(r1.status_code, 201)
                draft = r1.get_json()
                draft_id = draft["draft_id"]

                # List drafts
                r2 = client.get("/api/drafts")
                self.assertEqual(r2.status_code, 200)
                self.assertEqual(len(r2.get_json()["drafts"]), 1)

                # Fetch single draft
                r3 = client.get(f"/api/drafts/{draft_id}")
                self.assertEqual(r3.status_code, 200)
                self.assertEqual(r3.get_json()["text"], "Hello local SQLite.")

                # Cross-origin DELETE blocked
                r_bad = client.delete(f"/api/drafts/{draft_id}", headers={"Origin": "https://evil.example"})
                self.assertEqual(r_bad.status_code, 403)

                # Valid DELETE
                r4 = client.delete(f"/api/drafts/{draft_id}")
                self.assertEqual(r4.status_code, 200)
                self.assertEqual(client.get(f"/api/drafts/{draft_id}").status_code, 404)


class CLITests(unittest.TestCase):
    def test_doctor_and_coach_json(self):
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            rc = texttrace_cli.main(["doctor", "--format", "json"])
        self.assertEqual(rc, 0)
        info = json.loads(buf.getvalue())
        self.assertIn("v2_artifact_verified", info)
        self.assertIn("dependencies", info)

        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as fh:
            fh.write("In order to utilize this tool, it is important to note that we test it.")
            fname = fh.name
        try:
            buf2 = io.StringIO()
            with mock.patch("sys.stdout", buf2):
                rc2 = texttrace_cli.main(["coach", fname, "--format", "json"])
            self.assertEqual(rc2, 0)
            coach_out = json.loads(buf2.getvalue())
            self.assertEqual(coach_out["paragraph_count"], 1)
        finally:
            Path(fname).unlink(missing_ok=True)


class V7DetectorTests(unittest.TestCase):
    def test_v7_catalog_and_inference_when_present(self):
        import v7_detector
        if not v7_detector.v7_available():
            self.skipTest("V7 artifact not present in this checkout")
        cat = texttrace_server.list_engines_catalog()
        ids = {e["id"] for e in cat["engines"]}
        self.assertIn("v7_multiview", ids)
        rep = texttrace_server.run_engine_inference(
            SAMPLE_DOC, "Sample", engine="v7_multiview", mode="strict", remember=False
        )
        self.assertIn(rep["result"], ("AI-like", "Human-like", "Uncertain"))
        self.assertTrue(rep["model_version"].startswith("texttrace-v7."))
        self.assertIn("channels", rep["v50_diagnostics"])

    def test_v7_cjk_and_short_human_guards(self):
        import v7_detector
        if not v7_detector.v7_available():
            self.skipTest("V7 artifact not present in this checkout")
        b = v7_detector.load_v7()
        # Casual Cantonese must NOT be falsely stamped AI-like (Human-like with CJK model)
        zh_human = "今朝返工差啲遲到，落樓買杯凍啡仲要排長龍，結果趕到地鐵門閂前最後一秒先入到車廂。"
        r_zh = v7_detector.classify_v7(b, zh_human, mode="strict")
        self.assertEqual(r_zh["result"], "Human-like")

        # Formulaic Traditional Chinese AI prose detected cleanly
        zh_ai = "總而言之，人工智能在當今社會扮演著至關重要的角色。值得注意的是，深入探討這項技術對教育與職場的影響不言而喻。與此同時，這也是一把雙刃劍，我們必須審慎面對並制定完善的應對策略。"
        r_zh_ai = v7_detector.classify_v7(b, zh_ai, mode="strict")
        self.assertEqual(r_zh_ai["result"], "AI-like")

        # Short casual English paragraph (~34w) must NOT be falsely stamped AI-like
        en_human = (
            "Wait honestly I just woke up late, grabbed a coffee from the corner shop, "
            "and barely made the MTR before the doors shut. Today's meeting dragged on "
            "forever and nobody agreed on the deadline."
        )
        r_en = v7_detector.classify_v7(b, en_human, mode="strict")
        self.assertNotEqual(r_en["result"], "AI-like")

    def test_cjk_stylometrics_and_llm_config_endpoint(self):
        zh_ai = "總而言之，人工智能在當今社會扮演著至關重要的角色。值得注意的是，深入探討這項技術不言而喻。"
        m = explain.compute_stylometrics(zh_ai)
        self.assertEqual(m["language_script"], "cjk")
        self.assertGreaterEqual(m["word_count"], 35)
        self.assertGreaterEqual(len(m["formulaic_hits"]), 4)

        client = Client(texttrace_server.create_wsgi_app(research_enabled=True), Response)
        r_bad = client.post("/api/llm/config", json={"base_url": "https://api.openai.com/v1", "model": "gpt-4o"})
        self.assertEqual(r_bad.status_code, 400)
        r_ok = client.post("/api/llm/config", json={"base_url": "http://127.0.0.1:11434/v1", "model": "llama3.2"})
        self.assertEqual(r_ok.status_code, 200)
        self.assertTrue(r_ok.get_json()["ready"])
        # Reset runtime config
        client.post("/api/llm/config", json={"base_url": "", "model": ""})

    def test_humanizer_endpoint_variations_and_protected_terms(self):
        client = Client(texttrace_server.create_wsgi_app(research_enabled=True), Response)
        src = (
            "Furthermore, it is important to note that DeBERTa-v3 plays a pivotal role in transforming "
            "workflows, which can significantly improve F1-score by 12%. In conclusion, organizations "
            "must utilize comprehensive strategies."
        )
        r1 = client.post(
            "/api/humanize",
            json={
                "text": src,
                "mode": "deep",
                "imperfections": "casual",
                "locked_terms": ["DeBERTa-v3", "F1-score"],
                "seed": 1,
                "rescan": True,
            },
        )
        self.assertEqual(r1.status_code, 200)
        d1 = r1.get_json()
        self.assertTrue(d1["changed"])
        self.assertIn("DeBERTa-v3", d1["humanized"])
        self.assertIn("F1-score", d1["humanized"])
        self.assertIn("12%", d1["humanized"])
        self.assertTrue(len(d1["changes_summary"]) >= 2)
        self.assertIsNotNone(d1["rescan"])

        r2 = client.post(
            "/api/humanize",
            json={"text": src, "mode": "deep", "imperfections": "casual", "locked_terms": ["DeBERTa-v3", "F1-score"], "seed": 2, "rescan": False},
        )
        self.assertEqual(r2.status_code, 200)
        self.assertNotEqual(d1["humanized"], r2.get_json()["humanized"])

        # Chinese humanizer rewrites Traditional AI prose into natural human-like Chinese
        zh_src = "總而言之，人工智能在當今社會扮演著至關重要的角色。值得注意的是，深入探討這項技術對教育與職場的影響不言而喻。與此同時，這也是一把雙刃劍，我們必須審慎面對並制定完善的應對策略。"
        r_zh = client.post(
            "/api/humanize",
            json={"text": zh_src, "mode": "deep", "imperfections": "casual", "seed": 1, "rescan": True},
        )
        self.assertEqual(r_zh.status_code, 200)
        dz = r_zh.get_json()
        self.assertTrue(dz["changed"])
        self.assertEqual(dz["rescan"]["before_result"], "AI-like")
        self.assertEqual(dz["rescan"]["after_result"], "Human-like")

    def test_v8_neural_hybrid_when_present(self):
        import v8_detector
        if not v8_detector.v8_available():
            self.skipTest("V8 neural hybrid artifact not present in this checkout")
        cat = texttrace_server.list_engines_catalog()
        ids = {e["id"] for e in cat["engines"]}
        self.assertIn("v8_neural_hybrid", ids)
        rep = texttrace_server.run_engine_inference(
            SAMPLE_DOC, "Sample", engine="v8_neural_hybrid", mode="strict", remember=False
        )
        self.assertIn(rep["result"], ("AI-like", "Human-like", "Uncertain"))
        self.assertEqual(rep["model_version"], "texttrace-v8-neural-hybrid")
        self.assertIn("minilm_l6_neural", rep["v50_diagnostics"]["channels"])


if __name__ == "__main__":
    unittest.main()
