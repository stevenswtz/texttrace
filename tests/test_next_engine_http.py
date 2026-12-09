from werkzeug.test import Client
from werkzeug.wrappers import Response

import texttrace_server as server
from tt_next.spans import digest


def client(**kwargs):
    return Client(server.create_wsgi_app(**kwargs), Response)


def test_sentence_api_uses_original_offsets_without_any_prediction():
    original = "  😀 Dr. Chan recorded a value of 3.14.\r\n\r\nA second sentence was recorded.  "
    response = client().post("/api/sentence-analysis", json={"text": original})
    assert response.status_code == 200
    result = response.json
    assert result["text_sha256"] == digest(original)
    assert result["status"] == "unavailable" and result["model_id"] is None
    encoded = original.encode("utf-16-le")
    for span in result["spans"]:
        assert span["score"] is None
        assert encoded[2 * span["start_utf16"]:2 * span["end_utf16"]].decode("utf-16-le") == original[span["start"]:span["end"]]


def test_rewrite_rules_keep_protected_text_and_never_apply_an_edit():
    text = "📝\r\n\r\nIn order to compare results, preserve Chan (2022) and 12.5%."
    body = {"text": text, "start_utf16": 6, "end_utf16": len(text.encode("utf-16-le")) // 2,
            "method": "rules", "mode": "grammar", "strength": "light", "locked_terms": ["Chan (2022)"]}
    result = client().post("/api/rewrite/preview", json=body)
    assert result.status_code == 200
    assert result.json["engine"] == "rules_copyedit"
    assert result.json["source_sha256"] == digest(text)
    assert result.json["revision"] == "To compare results, preserve Chan (2022) and 12.5%."
    response = client().post("/api/rewrite/preview", json={**body, "start_utf16": 1})
    assert response.status_code == 422


def test_research_only_endpoints_and_local_model_unavailability(monkeypatch):
    monkeypatch.setattr(server.LocalMLX, "availability", staticmethod(lambda: "unavailable"))
    body = {"text": "The sentence stays unchanged.", "start_utf16": 0, "end_utf16": 28,
            "method": "local", "mode": "clarity", "strength": "balanced"}
    assert client().post("/api/rewrite/preview", json=body).status_code == 503
    for route in ("/api/sentence-analysis", "/api/passage-analysis", "/api/rewrite/preview"):
        assert client(research_enabled=False).post(route, json=body).status_code == 404


def test_passage_analysis_uses_only_selected_text_and_does_not_remember(monkeypatch):
    passage = "ordinary " * 100 + "paragraph."
    prefix = "😀 First.\n\n"
    original = prefix + passage + "\n\nEnd."
    start = len(prefix.encode("utf-16-le")) // 2
    end = start + len(passage)
    calls = []

    def infer(text, name, *, engine, remember):
        calls.append((text, name, engine, remember))
        return {"result": "Human-like", "model_version": "fixture"}

    monkeypatch.setattr(server, "run_engine_inference", infer)
    c = client()
    body = {"text": original, "start_utf16": start, "end_utf16": end}
    response = c.post("/api/passage-analysis", json=body)
    assert response.status_code == 200
    assert response.json == {
        "schema_version": 1, "source_sha256": digest(original), "start_utf16": start, "end_utf16": end,
        "classification": "Human-like", "model_version": "fixture", "words": 101,
        "min_words": 100, "scope": "document_model_on_passage", "status": "assessed",
    }
    assert calls == [(passage, "Selected passage", "v2_cpu", False)]
    short = c.post("/api/passage-analysis", json={**body, "end_utf16": start + 9})
    assert short.status_code == 200 and short.json["status"] == "insufficient_text"
    assert short.json["classification"] is None
    assert c.post("/api/passage-analysis", json={**body, "start_utf16": 1}).status_code == 422
    assert len(calls) == 1


def test_passage_analysis_surfaces_v2_unavailability(monkeypatch):
    monkeypatch.setattr(server, "verified_v2", lambda: False)
    passage = "ordinary " * 100
    response = client().post("/api/passage-analysis",
                             json={"text": passage, "start_utf16": 0, "end_utf16": len(passage)})
    assert response.status_code == 503
    assert response.json == {"error": "The Frozen V2 document model is unavailable."}


def test_sentence_f1_includes_abstentions():
    from tt_next.evaluation import evaluate

    rows = [
        {"group": f"g{i}", "document": f"d{i}", "sentence_id": 0, "label": label, "score": score}
        for i, (label, score) in enumerate([(1, .9), (1, None), (0, .8), (0, .1)])
    ]
    result = evaluate(rows, .2, .8)
    assert result["ai_f1"] == .5
    assert result["human_f1"] == 2 / 3
    assert result["coverage"] == .75


def test_mixed_boundary_overlap_uses_half_open_source_regions():
    from tt_next.evaluation import span_overlap

    overlap = span_overlap([(10, 15), (15, 20), (30, 40)], [(10, 19), (30, 45)])
    assert overlap["intersection_characters"] == 19
    assert overlap["union_characters"] == 25
    assert overlap["iou"] == 19 / 25
    assert overlap["exact_boundary_precision"] == .5
    assert overlap["exact_boundary_recall"] == .5
    assert span_overlap([], [])["iou"] is None


def test_rewrite_memory_checked_after_taking_shared_lock(monkeypatch):
    from contextlib import contextmanager
    from types import SimpleNamespace
    import pytest

    psutil = pytest.importorskip("psutil")
    cli = pytest.importorskip("research_lab.autonomous.cli")

    inside_lock = False

    @contextmanager
    def lock(_):
        nonlocal inside_lock
        inside_lock = True
        try:
            yield
        finally:
            inside_lock = False

    monkeypatch.setattr(cli, "lock", lock)
    monkeypatch.setattr(psutil, "virtual_memory",
                        lambda: SimpleNamespace(available=(3 if inside_lock else 5)*2**30))
    monkeypatch.setattr(server.LocalMLX, "availability", staticmethod(lambda: None))

    def unexpected_generate(*_):
        raise AssertionError("Low memory must block model inference")

    monkeypatch.setattr(server.LocalMLX, "generate", unexpected_generate)
    body = {"text": "The sentence stays unchanged.", "start_utf16": 0, "end_utf16": 29,
            "method": "local", "mode": "clarity", "strength": "balanced"}
    result = client().post("/api/rewrite/preview", json=body)
    assert result.status_code == 503
    assert result.json["code"] == "resources"


def test_custom_editing_preference_keeps_guardrails_and_word_diff():
    import json
    import pytest
    from tt_next import rewrite

    source = "The two sensors was installed on May 4."
    output = "The two sensors were installed on May 4."

    class LocalFixture:
        def generate(self, system, passage):
            data = json.loads(passage)
            assert data["editing_preference"] == "Use a formal register."
            assert "Keep every [[KEEP_n]] marker" in system
            return data["target"].replace(" was ", " were ")

    result = rewrite.preview(source, 0, len(source), provider=LocalFixture(), mode="professional",
                             locked=["May 4"], instructions="Use a formal register.")
    assert result["status"] == "review_required" and result["revision"] == output
    assert "".join(item["before"] for item in result["diff"]) == source
    assert "".join(item["after"] for item in result["diff"]) == output
    assert [item["before"] for item in result["diff"] if item["op"] == "replace"] == ["was"]
    with pytest.raises(ValueError, match="require the local"):
        rewrite.preview(source, 0, len(source), mode="grammar", strength="light", instructions="Formal")
    with pytest.raises(ValueError, match="plain editing instructions"):
        rewrite.preview(source, 0, len(source), provider=LocalFixture(), instructions="Use [[KEEP_0]]")


def test_worker_only_unwraps_an_unchanged_editing_preference():
    import json
    import pytest
    unwrap_target = pytest.importorskip("coach_mlx_worker").unwrap_target

    request = json.dumps({"target":"The sensors was installed.", "editing_preference":"Use formal prose."})
    valid = json.dumps({"target":"The sensors were installed.", "editing_preference":"Use formal prose."})
    changed = json.dumps({"target":"The sensors were installed.", "editing_preference":"Change the date."})
    assert unwrap_target(valid, request) == "The sensors were installed."
    assert unwrap_target(changed, request) == changed


def test_benchmarks_and_research_progress_do_not_crash_without_private_lab():
    c = client(research_enabled=True)
    r_bench = c.get("/api/benchmarks")
    assert r_bench.status_code == 200
    assert "production_default" in r_bench.json

    r_prog = c.get("/api/research/progress")
    assert r_prog.status_code == 200
    assert "runs" in r_prog.json

    r_health = c.get("/api/health")
    assert r_health.status_code == 200
    assert r_health.json["status"] == "ok"
