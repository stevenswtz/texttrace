"""Loopback-only TextTrace AI V5.0 Web Application & REST API Backend (Werkzeug WSGI)."""
import argparse
from collections import OrderedDict
from contextlib import closing
from functools import lru_cache
from hashlib import file_digest
import json
import mimetypes
from pathlib import Path
import sqlite3
import threading
from time import perf_counter

from werkzeug.serving import run_simple
from werkzeug.wrappers import Request, Response

from dataset import MAX_CHARS, MIN_WORDS, tokens
from document_input import extract_with_metadata
from local_tools import MAX_BATCH_BYTES, MAX_BATCH_FILES, batch_csv, display_filename, exact_matches, writing_feedback
import model_io
from pilot_model import load_pilot
from v3_model import analyze_document, available_engines
import v33_runtime
import v37_runtime
import v38_runtime
import v50_runtime
import v7_detector
import v8_detector
import v9_perplexity
import v10_detector
import binoculars_mlx
from writing_coach import (
    CloudAPIProvider,
    CoachError,
    LocalMLX,
    LocalOpenAICompat,
    check_revision,
    detect_loopback_llm,
    feedback as coach_feedback,
    light_edit,
    paragraph_spans,
    resolve_local_provider,
)
from writing_report import create_report, export_pdf
from tt_next import spans, rewrite, explain, workspace_store, humanizer
from tt_next import blind_review

ROOT = Path(__file__).resolve().parent
WEB_DIR = ROOT / "web_portal"
MODELS_DIR = model_io.MODEL_PATH.parent
V3_SPEC_PATH = MODELS_DIR / "v30/v30_hybrid_spec.json"
V2_PATH = MODELS_DIR / "detector-v2.json"

V2_SHA256 = "494c0948e64aabc6ab26cd69df2b531d2aec7aa349ba30d4b7d9e4b06b7021e1"


@lru_cache(maxsize=4)
def _artifact_hash(path, identity):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def verified_v2():
    try:
        if V2_PATH.resolve() != V2_PATH or not V2_PATH.is_file():
            return False
        stat = V2_PATH.stat()
        identity = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
        return _artifact_hash(V2_PATH, identity) == V2_SHA256
    except OSError:
        return False


_REPORT_LOCK = threading.Lock()
_RECENT_REPORTS: "OrderedDict[str, dict]" = OrderedDict()
MAX_SAVED_REPORTS = 24
_RUNTIME_LLM_CFG: dict[str, str] = {"url": "", "model": ""}
_RUNTIME_CLOUD_CFG: dict[str, str] = {"provider": "openai", "api_key": "", "base_url": "", "model": ""}


def _active_cloud_provider() -> CloudAPIProvider:
    return CloudAPIProvider(
        provider_type=_RUNTIME_CLOUD_CFG["provider"],
        api_key=_RUNTIME_CLOUD_CFG["api_key"],
        base_url=_RUNTIME_CLOUD_CFG["base_url"],
        model=_RUNTIME_CLOUD_CFG["model"],
    )


def _active_local_provider():
    if _RUNTIME_LLM_CFG["url"]:
        return LocalOpenAICompat(base_url=_RUNTIME_LLM_CFG["url"], model=_RUNTIME_LLM_CFG["model"] or "llama3.2")
    return resolve_local_provider()


def _json_response(payload, status: int = 200) -> Response:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    resp = Response(body, status=status, content_type="application/json; charset=utf-8")
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _remember_report(report: dict) -> None:
    with _REPORT_LOCK:
        _RECENT_REPORTS[report["report_id"]] = report
        _RECENT_REPORTS.move_to_end(report["report_id"])
        while len(_RECENT_REPORTS) > MAX_SAVED_REPORTS:
            _RECENT_REPORTS.popitem(last=False)


def _development_run_status(db_path=None):
    try:
        from research_lab.contracts.paths import DEFAULT_LAB_ROOT
        from v51_corpus_audit import MANIFESTS
    except ImportError:
        return []

    path = db_path or DEFAULT_LAB_ROOT / "state.sqlite"
    if path.resolve() != path or not path.is_file():
        return []
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.3)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("""
                SELECT substr(j.run_hash, 1, 12) AS run, j.status, j.backend,
                       j.updated_at, j.heartbeat_at, c.completed_steps, c.total_steps
                FROM jobs j LEFT JOIN checkpoints c ON c.run_hash = j.run_hash
                WHERE json_extract(j.spec_json, '$.dataset_manifest_id') IN (?, ?)
                  AND json_extract(j.spec_json, '$.output_class') = 'development'
                ORDER BY j.updated_at DESC LIMIT 20
                """, MANIFESTS)
            return [dict(row) for row in rows]
    except sqlite3.Error:
        return []


def list_engines_catalog() -> dict:
    engines = []
    raw_list, _ = available_engines(V3_SPEC_PATH, V2_PATH)
    mode_map = {
        "v2_cpu": [{"id": "default", "label": "Original Production Cutoff (Default)"}],
        "v3_cpu": [
            {"id": "balanced", "label": "Balanced (<=5% target FPR)"},
            {"id": "sensitive", "label": "Sensitive (<=10% target FPR)"},
        ],
        "v3_hybrid": [
            {"id": "balanced", "label": "Balanced (<=5% target FPR)"},
            {"id": "sensitive", "label": "Sensitive (<=10% target FPR)"},
        ],
    }
    for key, label in raw_list:
        if key == "v2_cpu" and not verified_v2():
            continue
        engines.append({
            "id": key,
            "name": "V2 Classical CPU · Production Default" if key == "v2_cpu" else label,
            "experimental": key != "v2_cpu",
            "production_default": key == "v2_cpu",
            "modes": mode_map.get(key, [{"id": "default", "label": "Default"}]),
        })
    for avail_fn, eng_id, eng_name, modes in (
        (v33_runtime.available, v33_runtime.ENGINE, v33_runtime.NAME, [{"id": "default", "label": "Default (0.55)"}]),
        (v37_runtime.available, v37_runtime.ENGINE, v37_runtime.NAME, [{"id": m, "label": d} for m, (_, _, d) in v37_runtime.MODES.items()]),
        (v38_runtime.available, v38_runtime.ENGINE, v38_runtime.NAME, [{"id": m, "label": d} for m, (_, _, d) in v38_runtime.MODES.items()]),
        (v50_runtime.available, v50_runtime.ENGINE, v50_runtime.NAME, [{"id": m, "label": d} for m, (_, _, d) in v50_runtime.MODES.items()]),
        (v50_runtime.hybrid_available, v50_runtime.HYBRID_ENGINE, v50_runtime.HYBRID_NAME, [{"id": m, "label": d} for m, (_, _, d) in v50_runtime.MODES.items() if m != "commercial_cleared"]),
    ):
        if V2_PATH.is_file() and avail_fn():
            engines.append({"id": eng_id, "name": eng_name, "experimental": True, "production_default": False, "modes": modes})
    if v7_detector.v7_available():
        engines.insert(0, {
            "id": "v7_multiview",
            "name": "V7.1 Hybrid Super-Stack (CPU · Recommended)",
            "experimental": False,
            "production_default": True,
            "modes": [
                {"id": "strict", "label": "Strict (<=0.5% target FPR)"},
                {"id": "balanced", "label": "Balanced (<=1% target FPR)"},
                {"id": "sensitive", "label": "Sensitive (<=2% target FPR)"},
                {"id": "high_recall", "label": "High Recall (<=5% target FPR)"},
            ],
        })
    if v8_detector.v8_available():
        engines.insert(0, {
            "id": "v8_neural_hybrid",
            "name": "V8 Neural + Classical Hybrid (MiniLM-L6 + V7.1)",
            "experimental": False,
            "production_default": False,
            "modes": [
                {"id": "strict", "label": "Strict (<=0.5% target FPR)"},
                {"id": "balanced", "label": "Balanced (<=1% target FPR)"},
                {"id": "sensitive", "label": "Sensitive (<=2% target FPR)"},
                {"id": "high_recall", "label": "High Recall (<=5% target FPR)"},
            ],
        })
    if v10_detector.v10_available():
        engines.append({
            "id": "v10_modernbert",
            "name": "V10 ModernBERT Hybrid (RAID/MAGE Adversarial · 149M)",
            "experimental": False,
            "production_default": False,
            "modes": [
                {"id": "strict", "label": "Strict (Lowest FPR)"},
                {"id": "balanced", "label": "Balanced"},
                {"id": "sensitive", "label": "Sensitive"},
                {"id": "high_recall", "label": "High Recall"},
            ],
        })
    if v9_perplexity.v9_available():
        engines.insert(0, {
            "id": "v9_deep_mlx",
            "name": "V9 Deep Scan (V7.1 + Apple Silicon MLX · Recommended)",
            "experimental": False,
            "production_default": True,
            "modes": [
                {"id": "strict", "label": "Strict (Lowest FPR)"},
                {"id": "balanced", "label": "Balanced"},
                {"id": "sensitive", "label": "Sensitive"},
                {"id": "high_recall", "label": "High Recall"},
            ],
        })
    if binoculars_mlx.binoculars_available():
        engines.insert(0, {
            "id": "v11_binoculars",
            "name": "V11 Binoculars Dual-Model (Qwen2.5-3B Base+Instruct + V7.1 · Recommended)",
            "experimental": False,
            "production_default": True,
            "modes": [
                {"id": "strict", "label": "Strict (Lowest FPR)"},
                {"id": "balanced", "label": "Balanced"},
                {"id": "sensitive", "label": "Sensitive"},
                {"id": "high_recall", "label": "High Recall"},
            ],
        })
    default_eng = (
        "v11_binoculars"
        if binoculars_mlx.binoculars_available()
        else (
            "v9_deep_mlx"
            if v9_perplexity.v9_available()
            else ("v7_multiview" if v7_detector.v7_available() else ("v2_cpu" if verified_v2() else None))
        )
    )
    return {"default_engine": default_eng, "engines": engines, "mlx_available": v9_perplexity.v9_available()}


def run_engine_inference(text: str, doc_name: str, engine: str = "v2_cpu", mode: str = "balanced", *, remember=True) -> dict:
    if engine == "v2_cpu" and not verified_v2():
        raise ValueError("V2 integrity verification failed. Restore the verified local V2 artifact.")
    if engine not in {"v2_cpu", "v3_cpu", "v3_hybrid", v33_runtime.ENGINE, v37_runtime.ENGINE,
                      v38_runtime.ENGINE, v50_runtime.ENGINE, v50_runtime.HYBRID_ENGINE, "v7_multiview", "v8_neural_hybrid", "v9_deep_mlx", "v10_modernbert", "v11_binoculars"}:
        raise ValueError("Unsupported analysis engine.")
    t0 = perf_counter()
    words = len(tokens(text))
    diagnostics = None
    if engine == v33_runtime.ENGINE:
        out = v33_runtime.analyze(text)
    elif engine == v37_runtime.ENGINE:
        eff = mode if mode in v37_runtime.MODES else "conservative"
        out = v37_runtime.analyze(text, mode=eff)
    elif engine == v38_runtime.ENGINE:
        eff = mode if mode in v38_runtime.MODES else "conservative"
        out = v38_runtime.analyze(text, mode=eff)
    elif engine == v50_runtime.ENGINE:
        eff = mode if mode in v50_runtime.MODES else "balanced"
        out = v50_runtime.analyze(text, mode=eff, use_hybrid=False, include_diagnostics=True)
        diagnostics = out.get("diagnostics")
    elif engine == v50_runtime.HYBRID_ENGINE:
        eff = mode if mode in ("conservative", "balanced") else "balanced"
        out = v50_runtime.analyze(text, mode=eff, use_hybrid=True, include_diagnostics=True)
        diagnostics = out.get("diagnostics")
    elif engine == "v7_multiview":
        eff = mode if mode in ("strict", "balanced", "sensitive", "high_recall") else "strict"
        bundle = v7_detector.load_v7()
        v7_res = v7_detector.classify_v7(bundle, text, mode=eff)
        out = {
            "engine": "v7_multiview",
            "classification": v7_res["result"],
            "model_version": v7_res["model_version"],
            "score": v7_res["score"],
            "mode": eff,
            "latency_ms": round((perf_counter() - t0) * 1000.0, 2),
        }
        diagnostics = {
            "channels": v7_res["channels"],
            "threshold_high": v7_res["threshold_high"],
            "threshold_low": v7_res["threshold_low"],
            **({"language_warning": v7_res["language_warning"]} if v7_res.get("language_warning") else {}),
            **({"short_text_warning": v7_res["short_text_warning"]} if v7_res.get("short_text_warning") else {}),
        }
    elif engine == "v11_binoculars":
        eff = mode if mode in ("strict", "balanced", "sensitive", "high_recall") else "strict"
        b_res = binoculars_mlx.classify_binoculars_hybrid(text, mode=eff)
        out = {
            "engine": "v11_binoculars",
            "classification": b_res["result"],
            "model_version": b_res["model_version"],
            "score": b_res["score"],
            "mode": eff,
            "latency_ms": round((perf_counter() - t0) * 1000.0, 2),
        }
        diagnostics = {
            "channels": b_res["channels"],
            "threshold_high": b_res["threshold_high"],
            "threshold_low": b_res["threshold_low"],
            "binoculars_score": b_res["binoculars_score"],
            "perplexity": b_res["perplexity"],
            "mlx_ms": b_res["mlx_ms"],
        }
    elif engine == "v10_modernbert":
        eff = mode if mode in ("strict", "balanced", "sensitive", "high_recall") else "strict"
        v10_res = v10_detector.classify_v10(text, mode=eff, use_mlx=True)
        out = {
            "engine": "v10_modernbert",
            "classification": v10_res["result"],
            "model_version": v10_res["model_version"],
            "score": v10_res["score"],
            "mode": eff,
            "latency_ms": round((perf_counter() - t0) * 1000.0, 2),
        }
        diagnostics = {
            "channels": v10_res["channels"],
            "threshold_high": v10_res["threshold_high"],
            "threshold_low": v10_res["threshold_low"],
            **({"perplexity": v10_res["perplexity"]} if "perplexity" in v10_res else {}),
            **({"curvature_z": v10_res["curvature_z"]} if "curvature_z" in v10_res else {}),
        }
    elif engine == "v9_deep_mlx":
        eff = mode if mode in ("strict", "balanced", "sensitive", "high_recall") else "strict"
        v9_res = v9_perplexity.classify_v9(text, mode=eff)
        out = {
            "engine": "v9_deep_mlx",
            "classification": v9_res["result"],
            "model_version": v9_res["model_version"],
            "score": v9_res["score"],
            "mode": eff,
            "latency_ms": round((perf_counter() - t0) * 1000.0, 2),
        }
        diagnostics = {
            "channels": v9_res["channels"],
            "threshold_high": v9_res["threshold_high"],
            "threshold_low": v9_res["threshold_low"],
            "perplexity": v9_res["perplexity"],
            "curvature_z": v9_res["curvature_z"],
            "mlx_ms": v9_res["mlx_ms"],
        }
    elif engine == "v8_neural_hybrid":
        eff = mode if mode in ("strict", "balanced", "sensitive", "high_recall") else "strict"
        v8_res = v8_detector.classify_v8(text, mode=eff)
        out = {
            "engine": "v8_neural_hybrid",
            "classification": v8_res["result"],
            "model_version": v8_res["model_version"],
            "score": v8_res["score"],
            "mode": eff,
            "latency_ms": round((perf_counter() - t0) * 1000.0, 2),
        }
        diagnostics = {"channels": v8_res["channels"], "threshold_high": v8_res["threshold_high"], "threshold_low": v8_res["threshold_low"]}
    else:
        eff = mode if mode in ("balanced", "sensitive") else "balanced"
        out = analyze_document(text, mode=eff, engine=engine, spec_path=V3_SPEC_PATH, v2_path=V2_PATH)
        out.setdefault("latency_ms", round((perf_counter() - t0) * 1000.0, 2))

    if out.get("engine") != engine:
        raise ValueError("The selected engine is unavailable. Select another engine explicitly.")
    report = create_report(out["classification"], out["model_version"], doc_name, words, out, text)
    if report.get("model_risk_score") is None and isinstance(out.get("score"), (int, float)):
        report["model_risk_score"] = round(float(out["score"]), 4)
    if engine == "v2_cpu":
        spec, _ = load_pilot(V2_PATH)
        report["threshold_description"] = (
            f"Original decision margin · AI ≥ {spec['ai_min']:.4f} · Human ≤ {spec['human_max']:.4f}"
        )
    if diagnostics is not None:
        report["v50_diagnostics"] = diagnostics
    report["structure_summary"] = writing_feedback(text) if text.strip() else None
    if remember:
        _remember_report(report)
    return report


def _load_benchmarks_payload() -> dict:
    from v50_detector import V50_STYLE_DIM, v38_style_vector
    try:
        from v51_feature_inventory import ordered_features
        features = ordered_features()
    except ImportError:
        features = []
    payload: dict = {"production_default": "v7_multiview" if v7_detector.v7_available() else "v2_cpu",
                     "style_dimensions": {"v38": len(v38_style_vector("")), "v50": V50_STYLE_DIM},
                     "features": features}
    for key, rel_path in (
        ("v7_multiview", "reports/v7_multiview/results.json"),
        ("v8_neural_hybrid", "reports/v8_neural_hybrid/results.json"),
    ):
        rp = ROOT / rel_path
        if rp.is_file() and not rp.is_symlink() and rp.stat().st_size < 350000:
            payload[key] = json.loads(rp.read_text(encoding="utf-8"))
    diagnostic = ROOT / "reports/v53/research.json"
    if diagnostic.is_file() and not diagnostic.is_symlink() and diagnostic.stat().st_size < 350000:
        payload["v53_research"] = json.loads(diagnostic.read_text(encoding="utf-8"))
    comparison = ROOT / "reports/v54/frozen_comparison.json"
    if comparison.is_file() and not comparison.is_symlink() and comparison.stat().st_size < 50000:
        payload["v54_frozen_comparison"] = json.loads(comparison.read_text(encoding="utf-8"))
    floor = ROOT / "reports/v55/floor_comparison.json"
    if floor.resolve() == floor and floor.is_file() and floor.stat().st_size < 150000:
        payload["v55_floor_comparison"] = json.loads(floor.read_text(encoding="utf-8"))
    audit = ROOT / "reports/v51/corpus_audit.json"
    if audit.is_file() and not audit.is_symlink() and audit.stat().st_size < 150000:
        payload["corpus_audit"] = json.loads(audit.read_text(encoding="utf-8"))
    probe = ROOT / "reports/v51/style_probe.json"
    if probe.is_file() and not probe.is_symlink() and probe.stat().st_size < 150000:
        payload["style_probe"] = json.loads(probe.read_text(encoding="utf-8"))
    catalog = Path("/Volumes/DevSSD/texttrace_lab/manifests")
    names = (
        "v50_mega_v1_public_research_v1_connected_components_v1_a594c1782e9d",
        "v50_cleared_v1_commercial_cleared_v1_connected_components_v1_acefd15131ca",
    )
    payload["datasets"] = []
    for name in names:
        path = catalog / f"{name}.json"
        if path.resolve() == path and path.is_file() and path.stat().st_size < 50000:
            metadata = json.loads(path.read_text(encoding="utf-8"))
            if metadata["manifest_id"] == name and metadata["cohort_class"] == "development":
                fields = ("manifest_id", "n_records", "n_pairs", "n_clusters", "partitions",
                          "quarantine_counts", "source_policy_version", "corpus_sha256", "shard_sha256")
                payload["datasets"].append({field: metadata[field] for field in fields})
    v50_p = ROOT / "reports/v50_benchmark/results.json"
    if v50_p.is_file():
        raw = json.loads(v50_p.read_text(encoding="utf-8"))
        s1 = raw.get("stage1_mega_75k", {})
        s2 = raw.get("stage2_neural_arena", {})
        s3 = raw.get("stage3_lodo_and_logo", {})
        s4 = raw.get("stage4_external_and_latency", {})
        payload["v50"] = {
            "corpus_manifest_id": raw.get("corpus_manifest_id"),
            "corpus_sha256": raw.get("corpus_sha256"),
            "stage1_mega_75k": {
                "n_train": s1.get("n_train"),
                "n_val": s1.get("n_val"),
                "models": {
                    m: {"thresholds": {"0.55": {"overall": b["thresholds"]["0.55"]["overall"]}, "0.85": {"overall": b["thresholds"]["0.85"]["overall"]}}, "wall_seconds": b.get("wall_seconds")}
                    for m, b in s1.get("models", {}).items()
                },
            },
            "stage2_neural_arena": {
                "n_train": s2.get("n_train"),
                "n_val": s2.get("n_val"),
                "models": {
                    m: {"thresholds": {"0.55": {"overall": b["thresholds"]["0.55"]["overall"]}}, "wall_seconds": b.get("wall_seconds")}
                    for m, b in s2.get("models", {}).items()
                },
            },
            "stage3_lodo_and_logo": {
                "lodo_n_docs": s3.get("lodo_n_docs"),
                "lodo_by_register": s3.get("lodo_by_register"),
                "logo_unseen_families": s3.get("logo_unseen_families"),
            },
            "stage4_external_and_latency": {
                "runtime_measurements": s4.get("runtime_measurements"),
                "controlled_universal_val": {
                    m: b["thresholds"]["0.55"]["overall"] for m, b in s4.get("controlled_universal_val", {}).items()
                },
                "v24_external_8family_diag": {
                    m: b["thresholds"]["0.55"]["overall"] for m, b in s4.get("v24_external_8family_diag", {}).items()
                },
            },
        }
    return payload


def _handle_extract(req: Request) -> Response:
    upload = req.files.get("file")
    if upload is None:
        return _json_response({"error": "No file uploaded."}, status=400)
    try:
        name = display_filename(upload.filename or "upload.txt")
        text, metadata = extract_with_metadata(name, upload.read(4_000_001))
    except ValueError as exc:
        return _json_response({"error": str(exc)}, status=400)
    return _json_response({"text": text, "extraction": metadata, "words": len(tokens(text))})


def _handle_analyze(req: Request, *, research_enabled=True) -> Response:
    extraction = None
    if req.mimetype == "multipart/form-data":
        upload = req.files.get("file")
        if upload is None:
            return _json_response({"error": "No file uploaded."}, status=400)
        raw_bytes = upload.read(4_000_001)
        doc_name = display_filename(upload.filename or "upload.txt")
        try:
            text, extraction = extract_with_metadata(doc_name, raw_bytes)
        except ValueError as exc:
            return _json_response({"error": str(exc)}, status=400)
        engine = str(req.form.get("engine") or "v2_cpu")
        mode = str(req.form.get("mode") or "balanced")
        compare = req.form.get("compare_engine")
        additional = req.form.getlist("comparison_engines")
        include_features = req.form.get("document_features") == "true"
    else:
        data = req.get_json(silent=True)
        if not isinstance(data, dict):
            return _json_response({"error": "Expected a JSON object."}, status=400)
        text = str(data.get("text") or "")
        doc_name = display_filename(str(data.get("document_name") or "Pasted document"))
        engine = str(data.get("engine") or "v2_cpu")
        mode = str(data.get("mode") or "balanced")
        compare = data.get("compare_engine")
        additional = data.get("comparison_engines", [])
        include_features = data.get("document_features") is True

    if not research_enabled and (engine != "v2_cpu" or compare or additional or include_features):
        return _json_response({"error": "Research features are disabled in this preview."}, status=403)

    if not isinstance(additional, list) or len(additional) > 3 or any(
        not isinstance(item, str) or len(item) > 64 for item in additional
    ):
        return _json_response({"error": "Select up to three comparison engines."}, status=400)
    requested = list(dict.fromkeys(item for item in [compare, *additional]
                                   if isinstance(item, str) and item and item != engine))
    if len(requested) > 3:
        return _json_response({"error": "Select up to three comparison engines."}, status=400)

    if len(text) > MAX_CHARS or "\x00" in text:
        return _json_response({"error": f"Enter plain text of at most {MAX_CHARS:,} characters."}, status=400)
    if not text.strip():
        return _json_response({"error": "Enter or upload non-empty English text."}, status=400)

    try:
        report = run_engine_inference(text, doc_name, engine=engine, mode=mode, remember=research_enabled)
    except Exception as exc:
        msg = f"Inference failed: {exc}" if research_enabled else "Analysis unavailable."
        return _json_response({"error": msg}, status=400)
    if extraction:
        report["extraction"] = extraction
    response = dict(report)
    if include_features and report["words"] >= MIN_WORDS:
        from v50_detector import v50_style_vector
        from math import isfinite
        response["document_features"] = [float(value) if isfinite(value) else None
                                         for value in v50_style_vector(text)]
    comparisons, errors = [], []
    for item in requested:
        try:
            comparison = run_engine_inference(text, doc_name, engine=item, mode="balanced")
            comparisons.append({key: value for key, value in comparison.items() if key != "original_text"})
        except (ValueError, OSError, RuntimeError):
            errors.append(item if item in {"v2_cpu", "v3_cpu", "v3_hybrid", v33_runtime.ENGINE,
                                           v37_runtime.ENGINE, v38_runtime.ENGINE,
                                           v50_runtime.ENGINE, v50_runtime.HYBRID_ENGINE} else "unknown model")
    if comparisons:
        response["comparison"] = comparisons[0]
        response["comparisons"] = comparisons
    if errors:
        response["comparison_error"] = "Comparison unavailable for: " + ", ".join(errors)
    if research_enabled:
        _remember_report(response)
    return _json_response(response)


def _handle_batch(req: Request) -> Response:
    uploads = req.files.getlist("files")
    if not 1 <= len(uploads) <= MAX_BATCH_FILES:
        return _json_response({"error": f"Select between 1 and {MAX_BATCH_FILES} documents."}, status=400)
    engine = str(req.form.get("engine") or "v2_cpu")
    mode = str(req.form.get("mode") or "balanced")

    total_bytes = 0
    rows, reports = [], []
    for up in uploads:
        raw = up.read(4_000_001)
        total_bytes += len(raw)
        if total_bytes > MAX_BATCH_BYTES:
            return _json_response({"error": "Batch uploads must total at most 16 MB."}, status=400)
        name = display_filename(up.filename or "upload.txt")
        row = {
            "filename": name, "words": None, "model": None, "classification": None,
            "risk_score": None, "uncertain": None, "status": "Error", "error": None, "report_id": None,
        }
        try:
            body, evidence = extract_with_metadata(name, raw)
            rep = run_engine_inference(body, name, engine=engine, mode=mode)
            rep["extraction"] = evidence
            row.update(
                words=rep["words"], model=rep["model_name"], classification=rep["result"],
                risk_score=rep["model_risk_score"], uncertain=(rep["result"] == "Uncertain"),
                status="Analyzed", report_id=rep["report_id"],
            )
            reports.append({k: v for k, v in rep.items() if k != "original_text"})
        except ValueError as exc:
            row["error"] = str(exc)
        rows.append(row)

    csv_str = batch_csv([{k: v for k, v in r.items() if k != "report_id"} for r in rows]) if rows else ""
    return _json_response({"rows": rows, "reports": reports, "csv": csv_str})


def _handle_pdf(req: Request) -> Response:
    data = req.get_json(silent=True) or {}
    report_id = str(data.get("report_id") or "")
    full = bool(data.get("full", False))
    include_orig = bool(data.get("include_original", True))
    with _REPORT_LOCK:
        rep = _RECENT_REPORTS.get(report_id)
    if rep is None and isinstance(data.get("report"), dict):
        rep = data["report"]
    if rep is None:
        return _json_response({"error": "Report not found in local session."}, status=404)
    pdf_bytes = export_pdf(rep, full=full, include_original=include_orig, standard=data.get("standard") is True)
    fname = f"texttrace-{'full' if full else 'summary'}-{rep['report_id'][:8]}.pdf"
    resp = Response(pdf_bytes, status=200, content_type="application/pdf")
    resp.headers["Content-Disposition"] = f'attachment; filename="{fname}"'
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


def _handle_similarity(req: Request) -> Response:
    data = req.get_json(silent=True) or {}
    doc = str(data.get("document") or "")
    ref = str(data.get("reference") or "")
    ref_id = str(data.get("reference_id") or "").strip()
    min_w = max(5, min(30, int(data.get("minimum_words") or 8)))
    if not (doc.strip() and ref.strip() and ref_id):
        return _json_response({"error": "Enter document text, authorized reference text, and a reference ID."}, status=400)
    try:
        hits = exact_matches(doc, ref, minimum=min_w)
    except ValueError as exc:
        return _json_response({"error": str(exc)}, status=400)
    return _json_response({"reference_id": ref_id, "minimum_words": min_w, "hit_count": len(hits), "hits": hits})


def _handle_coach(req: Request) -> Response:
    data = req.get_json(silent=True) or {}
    text = str(data.get("text") or "")
    locked = [s.strip() for s in (data.get("locked_terms") or []) if str(s).strip()][:20]
    if not text.strip():
        return _json_response({"error": "Enter draft text for local writing review."}, status=400)
    if len(text) > MAX_CHARS:
        return _json_response({"error": f"Draft exceeds {MAX_CHARS:,} characters."}, status=400)

    spans = list(paragraph_spans(text))
    paragraphs = []
    for idx, (s, e) in enumerate(spans):
        para = text[s:e]
        items = coach_feedback(para)
        revised, notes = None, []
        try:
            cand = light_edit(para, locked=locked)
            if cand != para:
                notes = check_revision(para, cand, locked=locked)
                revised = cand
        except ValueError:
            revised = None
        paragraphs.append({
            "index": idx + 1,
            "original": para,
            "words": len(tokens(para)),
            "light_revision": revised,
            "safety_notes": notes,
            "findings": [
                {"passage": f.passage, "reason": f.reason, "revision": f.revision, "change": f.change}
                for f in items
            ],
        })
    mlx_note = LocalMLX.availability()
    active_provider = _active_local_provider()
    active_note = active_provider.availability()
    return _json_response({
        "paragraph_count": len(paragraphs),
        "paragraphs": paragraphs,
        "structure": writing_feedback(text),
        "mlx_provider_available": mlx_note is None,
        "mlx_status_note": mlx_note or "Local Qwen3-4B MLX snapshot ready.",
        "local_llm_provider": getattr(active_provider, "name", "local"),
        "local_llm_available": active_note is None,
        "local_llm_status_note": active_note or f"{getattr(active_provider, 'name', 'Local provider')} ready.",
    })


def _next_payload(req):
    payload = req.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ValueError("Expected a JSON object.")
    text = payload.get("text")
    spans.validate(text)
    return payload, text


def _handle_sentences(req):
    try:
        _, text = _next_payload(req)
        result = spans.analyze(text)
        if len(result["spans"]) > 5000:
            raise ValueError("This document contains too many sentence boundaries. Inspect a shorter passage.")
    except ValueError as exc:
        return _json_response({"error": str(exc)}, status=400)
    return _json_response(result)


def _handle_passage(req):
    try:
        data, text = _next_payload(req)
        start, end = spans.from_utf16(text, data.get("start_utf16"), data.get("end_utf16"))
    except ValueError as exc:
        return _json_response({"error": str(exc)}, status=422)
    passage = text[start:end]
    words = len(tokens(passage))
    result = {"schema_version": 1, "source_sha256": spans.digest(text), "start_utf16": data["start_utf16"],
              "end_utf16": data["end_utf16"], "scope": "document_model_on_passage",
              "words": words, "min_words": MIN_WORDS}
    if words < MIN_WORDS:
        return _json_response({**result, "status": "insufficient_text", "classification": None})
    try:
        report = run_engine_inference(passage, "Selected passage", engine="v2_cpu", remember=False)
    except (ValueError, OSError, RuntimeError):
        return _json_response({"error": "The Frozen V2 document model is unavailable."}, status=503)
    return _json_response({**result, "status": "assessed", "classification": report["result"],
                           "model_version": report["model_version"]})


def _handle_paragraphs(req):
    try:
        data, text = _next_payload(req)
    except ValueError as exc:
        return _json_response({"error": str(exc)}, status=400)
    default_eng = "v7_multiview" if v7_detector.v7_available() else "v2_cpu"
    engine = str(data.get("engine") or default_eng)
    mode = str(data.get("mode") or ("strict" if engine in ("v7_multiview", "v8_neural_hybrid") else "balanced"))
    raw_min = data.get("min_words")
    min_words = max(15, min(200, int(raw_min))) if isinstance(raw_min, int) else 25

    # For long documents (>350 words), use fast CPU V7.1/CJK for per-passage breakdown
    # so 2,000+ word essays return in <0.2s with zero Metal GPU contention, while
    # /api/analyze still runs the full V11 Binoculars / V10 ModernBERT document scan.
    para_engine = engine
    if engine in ("v11_binoculars", "v9_deep_mlx", "v10_modernbert") and len(text.split()) > 350:
        if v7_detector.v7_available():
            para_engine = "v7_multiview"

    def _classify(para_text):
        return run_engine_inference(para_text, "Paragraph", engine=para_engine, mode=mode, remember=False)
    result = explain.analyze_paragraphs(text, classifier=_classify, min_words=min_words)
    result["engine"] = engine
    result["paragraph_engine"] = para_engine
    result["mode"] = mode
    return _json_response(result)


def _handle_humanize(req: Request) -> Response:
    data = req.get_json(silent=True)
    if not isinstance(data, dict):
        return _json_response({"error": "Expected a JSON object."}, status=400)
    text = str(data.get("text") or "")
    if not text.strip():
        return _json_response({"error": "Enter non-empty text to humanize."}, status=400)
    if len(text) > MAX_CHARS or "\x00" in text:
        return _json_response({"error": f"Enter plain text of at most {MAX_CHARS:,} characters."}, status=400)

    mode = str(data.get("mode") or "deep")
    imperfections = str(data.get("imperfections") or "subtle")
    locked = [str(s).strip() for s in (data.get("locked_terms") or []) if str(s).strip()][:20]
    seed = int(data.get("seed") or 1)
    use_llm = bool(data.get("use_llm", False))
    use_cloud = bool(data.get("use_cloud", False))
    auto_loop = bool(data.get("auto_loop", False))
    max_rounds = int(data.get("max_rounds") or 2)
    custom_instruction = str(data.get("instructions") or "")
    rescan = bool(data.get("rescan", True))
    engine = str(data.get("engine") or ("v7_multiview" if v7_detector.v7_available() else "v2_cpu"))
    detect_mode = str(data.get("detect_mode") or ("strict" if engine in ("v7_multiview", "v8_neural_hybrid", "v9_deep_mlx", "v10_modernbert") else "balanced"))

    provider = None
    if use_cloud:
        cloud = _active_cloud_provider()
        unavailable = cloud.availability()
        if unavailable:
            return _json_response({"error": unavailable, "code": "unavailable"}, status=503)
        provider = cloud
    elif use_llm:
        cand = _active_local_provider()
        if cand.availability() is None:
            provider = cand
        elif v9_perplexity.v9_available():
            from mlx_rewriter import DirectMLXProvider
            provider = DirectMLXProvider()
        else:
            return _json_response({"error": f"Local LLM unavailable: {cand.availability()}", "code": "unavailable"}, status=503)

    def _scorer(candidate_text: str) -> dict:
        return run_engine_inference(candidate_text, "Humanize Check", engine=engine, mode=detect_mode, remember=False)

    try:
        out = humanizer.humanize_text(
            text,
            mode=mode,
            imperfections=imperfections,
            locked=locked,
            seed=seed,
            provider=provider,
            custom_instruction=custom_instruction,
            auto_loop=auto_loop,
            max_rounds=max_rounds,
            scorer=_scorer if auto_loop else None,
        )
    except (CoachError, ValueError) as exc:
        return _json_response({"error": str(exc)}, status=422)

    if rescan:
        try:
            before_rep = run_engine_inference(text, "Before Humanize", engine=engine, mode=detect_mode, remember=False)
            after_rep = run_engine_inference(out["humanized"], "After Humanize", engine=engine, mode=detect_mode, remember=False)
            out["rescan"] = {
                "engine": engine,
                "mode": detect_mode,
                "before_result": before_rep.get("result"),
                "before_score": before_rep.get("model_risk_score"),
                "after_result": after_rep.get("result"),
                "after_score": after_rep.get("model_risk_score"),
            }
        except (ValueError, OSError, RuntimeError):
            out["rescan"] = None

    return _json_response(out)


def _handle_drafts(req: Request, draft_id: str | None = None) -> Response:
    store = workspace_store.WorkspaceStore()
    if req.method == "GET" and draft_id is None:
        include_text = req.args.get("include_text") in ("1", "true", "yes")
        return _json_response({"drafts": store.list_drafts(include_text=include_text)})
    if req.method == "GET" and draft_id is not None:
        item = store.get_draft(draft_id)
        if item is None:
            return _json_response({"error": "Draft not found in local workspace."}, status=404)
        return _json_response(item)
    if req.method == "POST" and draft_id is None:
        data = req.get_json(silent=True) or {}
        if not isinstance(data, dict):
            return _json_response({"error": "Expected a JSON object."}, status=400)
        try:
            saved = store.save_draft(
                title=str(data.get("title") or ""),
                text=data.get("text") if isinstance(data.get("text"), str) else "",
                draft_id=data.get("draft_id") if isinstance(data.get("draft_id"), str) else None,
                is_autosave=bool(data.get("is_autosave")),
            )
        except ValueError as exc:
            return _json_response({"error": str(exc)}, status=422)
        return _json_response(saved, status=201)
    if req.method == "DELETE" and draft_id is not None:
        deleted = store.delete_draft(draft_id)
        if not deleted:
            return _json_response({"error": "Draft not found in local workspace."}, status=404)
        return _json_response({"deleted": True, "draft_id": draft_id})
    return _json_response({"error": "Method not allowed."}, status=405)


def _handle_rewrite(req):
    try:
        data, text = _next_payload(req)
        start, end = spans.from_utf16(text, data.get("start_utf16"), data.get("end_utf16"))
        method = data.get("method", "local")
        mode, strength = data.get("mode"), data.get("strength")
        terms = data.get("locked_terms", [])
        instructions = data.get("instructions", "")
        if method not in ("local", "rules") or not isinstance(mode, str) or not isinstance(strength, str):
            raise ValueError("Choose a rewrite mode and strength.")
        if method == "rules":
            proposal = rewrite.preview(text, start, end, mode=mode, strength=strength, locked=terms,
                                       instructions=instructions)
        else:
            provider = _active_local_provider()
            if isinstance(provider, LocalOpenAICompat):
                unavailable = provider.availability()
                if unavailable:
                    return _json_response({"error": unavailable, "code": "unavailable"}, status=503)
                proposal = rewrite.preview(text, start, end, mode=mode, strength=strength, locked=terms,
                                           instructions=instructions, provider=provider)
            else:
                if provider.availability():
                    return _json_response({"error": "The pinned local rewrite model is unavailable. Rules copyedit is available.", "code": "unavailable"}, status=503)
                try:
                    import psutil
                    from research_lab.autonomous.cli import lock
                    from research_lab.contracts.paths import DEFAULT_LAB_ROOT
                    generation_lock = DEFAULT_LAB_ROOT / "autonomous_v2/bulk-tier-b-v1/generation.lock"
                    with lock(generation_lock):
                        if psutil.virtual_memory().available < 4 * 2**30:
                            return _json_response({"error": "The local model needs 4 GiB of available memory. Try later or use rules copyedit.", "code": "resources"}, status=503)
                        proposal = rewrite.preview(text, start, end, mode=mode, strength=strength, locked=terms,
                                                   instructions=instructions, provider=provider)
                except ImportError:
                    proposal = rewrite.preview(text, start, end, mode=mode, strength=strength, locked=terms,
                                               instructions=instructions, provider=provider)
                except RuntimeError:
                    return _json_response({"error": "Local generation is busy. Try again after the current worker checkpoint.", "code": "busy"}, status=409)
    except CoachError as exc:
        return _json_response({"error": str(exc), "code": exc.code}, status=409 if exc.code == "busy" else 422)
    except ValueError as exc:
        return _json_response({"error": str(exc)}, status=422)
    return _json_response(proposal)


def create_wsgi_app(*, research_enabled=True):
    def catalog():
        if research_enabled:
            return list_engines_catalog()
        ready = verified_v2()
        engine = {"id": "v2_cpu", "name": "TextTrace", "modes": [{"id": "default", "label": "Default"}]}
        return {"engines": [engine] if ready else [], "default_engine": "v2_cpu" if ready else None,
                "research_enabled": False}

    @Request.application
    def application(req: Request) -> Response:
        path = req.path
        if not research_enabled and path in (
            "/api/benchmarks", "/api/research/progress", "/api/batch", "/api/report/pdf",
            "/api/coach", "/api/similarity", "/api/sentence-analysis", "/api/passage-analysis", "/api/rewrite/preview",
            "/api/research/editing-review",
        ):
            return _json_response({"error": "Not found."}, status=404)
        if path.startswith("/api/") and req.method in ("POST", "DELETE"):
            req.max_content_length = MAX_BATCH_BYTES + 1024 * 1024 if research_enabled else 5_000_000
            if req.content_length is not None and req.content_length > req.max_content_length:
                return _json_response({"error": "Request exceeds the local upload limit."}, status=413)
            origin = req.headers.get("Origin")
            if origin and origin != req.host_url.rstrip("/"):
                return _json_response({"error": "Cross-origin requests are disabled."}, status=403)
        if path == "/api/health" and req.method == "GET":
            cat = catalog()
            return _json_response({
                "status": "ok",
                "service": "TextTrace AI Local Engine",
                "loopback_only": True,
                "min_words": MIN_WORDS,
                "max_chars": MAX_CHARS,
                **cat,
            })
        if path == "/api/engines" and req.method == "GET":
            return _json_response(catalog())
        if path == "/api/benchmarks" and req.method == "GET":
            return _json_response(_load_benchmarks_payload())
        if path == "/api/research/editing-review" and req.method in ("GET", "POST"):
            try:
                packet = blind_review.load_packet()
            except (ValueError, OSError):
                return _json_response({"error": "The approved blind editing packet is unavailable or has changed."}, status=503)
            if req.method == "GET":
                return _json_response(packet)
            if req.content_length is None or req.content_length > 1_000_000:
                return _json_response({"error": "Use a review JSON file under 1 MB."}, status=413)
            try:
                return _json_response(blind_review.validate_review(req.get_json(silent=True), packet))
            except ValueError as exc:
                return _json_response({"error": str(exc)}, status=422)
        if path == "/api/research/progress" and req.method == "GET":
            status = ROOT / "reports/v55/run_status.json"
            runs = _development_run_status()
            autonomous = None
            continuous = None
            try:
                from research_lab.autonomous.monitor import aggregate_status
                from research_lab.contracts.paths import DEFAULT_LAB_ROOT
                autonomous = aggregate_status(DEFAULT_LAB_ROOT)
                from research_lab.continuous.monitor import summary as continuous_summary
                continuous = continuous_summary(DEFAULT_LAB_ROOT)
            except ImportError:
                pass
            if status.resolve() == status and status.is_file() and status.stat().st_size < 4096:
                receipt = json.loads(status.read_text(encoding="utf-8"))
                summary = {key: receipt.get(key) for key in
                    ("procedure", "stage", "completed", "total", "updated_utc", "elapsed_seconds")}
                return _json_response({**summary, "runs": runs, "autonomous": autonomous, "continuous": continuous})
            return _json_response({"runs": runs, "autonomous": autonomous, "continuous": continuous})
        if path == "/api/reports" and req.method == "GET":
            if not research_enabled:
                return _json_response({"reports": []})
            with _REPORT_LOCK:
                items = [
                    {k: v for k, v in rep.items() if k != "original_text"}
                    for rep in reversed(list(_RECENT_REPORTS.values()))
                ]
            return _json_response({"reports": items})
        if path == "/api/reports/clear" and req.method == "POST":
            if not research_enabled:
                return _json_response({"cleared": True})
            with _REPORT_LOCK:
                _RECENT_REPORTS.clear()
            return _json_response({"cleared": True})
        if path == "/api/extract" and req.method == "POST":
            return _handle_extract(req)
        if path == "/api/analyze" and req.method == "POST":
            return _handle_analyze(req, research_enabled=research_enabled)
        if path == "/api/batch" and req.method == "POST":
            return _handle_batch(req)
        if path == "/api/report/pdf" and req.method == "POST":
            return _handle_pdf(req)
        if path == "/api/similarity" and req.method == "POST":
            return _handle_similarity(req)
        if path == "/api/sentence-analysis" and req.method == "POST":
            return _handle_sentences(req)
        if path == "/api/passage-analysis" and req.method == "POST":
            return _handle_passage(req)
        if path == "/api/paragraph-analysis" and req.method == "POST":
            return _handle_paragraphs(req)
        if path == "/api/drafts" and req.method in ("GET", "POST"):
            return _handle_drafts(req)
        if path.startswith("/api/drafts/") and req.method in ("GET", "DELETE"):
            draft_id = path[len("/api/drafts/"):].strip("/")
            if "/" not in draft_id and draft_id:
                return _handle_drafts(req, draft_id=draft_id)
        if path == "/api/rewrite/preview" and req.method == "POST":
            return _handle_rewrite(req)
        if path == "/api/humanize" and req.method == "POST":
            return _handle_humanize(req)
        if path == "/api/coach" and req.method == "POST":
            return _handle_coach(req)
        if path == "/api/llm/cloud" and req.method in ("GET", "POST"):
            if req.method == "POST":
                data = req.get_json(silent=True) or {}
                prov = str(data.get("provider") or "openai").strip().lower()
                if prov not in CloudAPIProvider.PRESETS:
                    return _json_response({"error": "Unsupported cloud provider."}, status=400)
                _RUNTIME_CLOUD_CFG["provider"] = prov
                if "api_key" in data:
                    _RUNTIME_CLOUD_CFG["api_key"] = str(data.get("api_key") or "").strip()
                _RUNTIME_CLOUD_CFG["base_url"] = str(data.get("base_url") or "").strip()
                _RUNTIME_CLOUD_CFG["model"] = str(data.get("model") or "").strip()
            active_c = _active_cloud_provider()
            note_c = active_c.availability()
            return _json_response({
                "provider": active_c.provider_type,
                "model": active_c.model,
                "base_url": active_c.base_url,
                "has_key": bool(active_c.api_key),
                "ready": note_c is None,
                "status": note_c or f"{active_c.name} ready",
                "presets": {k: {"base_url": v[0], "model": v[1]} for k, v in CloudAPIProvider.PRESETS.items()},
            })
        if path == "/api/llm/config" and req.method in ("GET", "POST"):
            if req.method == "POST":
                data = req.get_json(silent=True) or {}
                url = str(data.get("base_url") or "").strip()
                model = str(data.get("model") or "").strip()
                if url:
                    err = LocalOpenAICompat.validate_loopback_url(url)
                    if err:
                        return _json_response({"error": err}, status=400)
                _RUNTIME_LLM_CFG["url"] = url
                _RUNTIME_LLM_CFG["model"] = model
            active = _active_local_provider()
            note = active.availability()
            detected = detect_loopback_llm() if req.args.get("probe") in ("1", "true") else None
            return _json_response({
                "provider": getattr(active, "name", "local"),
                "ready": note is None,
                "status": note or "ready",
                "base_url": _RUNTIME_LLM_CFG["url"] or getattr(active, "base_url", ""),
                "model": _RUNTIME_LLM_CFG["model"] or getattr(active, "model", ""),
                "detected": detected,
            })

        rel = "index.html" if path in ("/", "/index.html") else path.lstrip("/")
        if ".." in Path(rel).parts:
            return _json_response({"error": "Forbidden"}, status=403)
        target = (WEB_DIR / rel).resolve()
        try:
            target.relative_to(WEB_DIR.resolve())
        except ValueError:
            return _json_response({"error": "Forbidden"}, status=403)
        if not target.is_file() or target.is_symlink():
            target = WEB_DIR / "index.html"
            if not target.is_file():
                return _json_response({"error": "Not found"}, status=404)
        mime, _ = mimetypes.guess_type(str(target))
        resp = Response(target.read_bytes(), status=200, content_type=mime or "text/html; charset=utf-8")
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        return resp

    return application


def main() -> None:
    import webbrowser
    p = argparse.ArgumentParser(description="Run TextTrace local web portal & API")
    p.add_argument("--host", default="127.0.0.1", help="Loopback bind address (default 127.0.0.1)")
    p.add_argument("--port", type=int, default=8080, help="Port number (default 8080)")
    p.add_argument("--open", action="store_true", help="Automatically open the portal in your default browser")
    p.add_argument("--standard-preview", action="store_true", help="Disable research endpoints for local release rehearsal")
    args = p.parse_args()
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        raise SystemExit("Refusing non-loopback bind address for local privacy boundary.")
    if args.open:
        url = f"http://{args.host}:{args.port}"
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    run_simple(args.host, args.port, create_wsgi_app(research_enabled=not args.standard_preview), threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()



