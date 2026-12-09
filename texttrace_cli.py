"""TextTrace command-line interface.

Commands:
  texttrace serve     Launch the loopback-only local web portal & API.
  texttrace check     Run local document & optional paragraph stylometric analysis.
  texttrace coach     Run deterministic local writing coach & copyedit preview.
  texttrace doctor    Inspect local runtime, model integrity, and LLM provider status.
"""
from __future__ import annotations

import argparse
from importlib.util import find_spec
import json
from pathlib import Path
import platform
import sys

from dataset import MIN_WORDS
from document_input import extract_with_metadata
from tt_next import explain, workspace_store
from writing_coach import (
    check_revision,
    feedback as coach_feedback,
    light_edit,
    paragraph_spans,
    resolve_local_provider,
)


def _read_input(source: str) -> tuple[str, str]:
    if source == "-":
        text = sys.stdin.read()
        if not text.strip():
            raise ValueError("Standard input is empty.")
        return text, "stdin"
    path = Path(source).expanduser()
    if not path.is_file():
        raise ValueError(f"File not found: {path}")
    raw = path.read_bytes()
    if path.suffix.lower() in (".pdf", ".docx", ".txt", ".md"):
        ext_name = path.name if path.suffix.lower() != ".md" else f"{path.stem}.txt"
        extracted_text, _meta = extract_with_metadata(ext_name, raw)
        return extracted_text, path.name
    return raw.decode("utf-8"), path.name


def _cmd_serve(args: argparse.Namespace) -> int:
    import texttrace_server

    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print("Refusing non-loopback bind address for local privacy boundary.", file=sys.stderr)
        return 2
    from werkzeug.serving import run_simple

    app = texttrace_server.create_wsgi_app(research_enabled=not args.standard_preview)
    run_simple(args.host, args.port, app, threaded=True, use_reloader=False)
    return 0


def _cmd_check(args: argparse.Namespace) -> int:
    import texttrace_server

    try:
        text, label = _read_input(args.source)
    except (ValueError, UnicodeDecodeError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    engine = args.engine
    if engine == "auto":
        cat = texttrace_server.list_engines_catalog()
        engine = cat.get("default_engine") or "v2_cpu"

    try:
        report = texttrace_server.run_engine_inference(
            text, label, engine=engine, mode=args.mode, remember=False
        )
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    payload: dict = {
        "source": label,
        "engine": engine,
        "mode": args.mode,
        "result": report.get("result"),
        "score": report.get("model_risk_score"),
        "model_version": report.get("model_version"),
        "words": report.get("words") if report.get("words") is not None else report.get("word_count"),
        "notice": "Local assistive assessment, not proof of authorship.",
    }
    if args.paragraphs:
        def _classify(para_text: str) -> dict:
            return texttrace_server.run_engine_inference(
                para_text, "Paragraph", engine=engine, mode=args.mode, remember=False
            )
        payload["paragraph_analysis"] = explain.analyze_paragraphs(
            text, classifier=_classify, min_words=args.min_words
        )

    if args.format == "json":
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(f"Source:        {payload['source']}")
        print(f"Engine:        {payload['engine']} ({payload['model_version']})")
        print(f"Result:        {payload['result']}")
        if args.paragraphs:
            pa = payload["paragraph_analysis"]
            s = pa["summary"]
            print(
                f"Paragraphs:    {pa['paragraph_count']} total "
                f"({s['ai_like_paragraphs']} AI-like, {s['human_like_paragraphs']} Human-like, "
                f"mixed_signal={s['mixed_signal']})"
            )
            for p in pa["paragraphs"]:
                cls = p["classification"] or p["status"]
                notes = "; ".join(p["stylometrics"]["evidence_notes"]) or "No notable stylometric flags."
                print(f"  [P{p['index']}] {cls} ({p['stylometrics']['word_count']}w) — {notes}")
        print(f"Notice:        {payload['notice']}")

    if args.fail_on_ai and payload["result"] == "AI-like":
        return 2
    return 0


def _cmd_coach(args: argparse.Namespace) -> int:
    try:
        text, label = _read_input(args.source)
    except (ValueError, UnicodeDecodeError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    locked = [term.strip() for term in (args.lock or []) if term.strip()][:20]
    paragraphs = []
    for idx, (s, e) in enumerate(paragraph_spans(text), start=1):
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
            "index": idx,
            "original": para,
            "light_revision": revised,
            "safety_notes": notes,
            "findings": [
                {"passage": f.passage, "reason": f.reason, "revision": f.revision, "change": f.change}
                for f in items
            ],
        })

    payload = {"source": label, "paragraph_count": len(paragraphs), "paragraphs": paragraphs}
    if args.format == "json":
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(f"Source: {label} ({len(paragraphs)} paragraph(s))")
        for p in paragraphs:
            print(f"\n[Paragraph {p['index']}] {len(p['findings'])} finding(s)")
            for f in p["findings"]:
                print(f"  - {f['reason']}: {f['passage']!r}")
            if p["light_revision"]:
                print(f"  Suggested light copyedit: {p['light_revision']}")
            for note in p["safety_notes"]:
                print(f"  Safety note: {note}")
    return 0


def _cmd_doctor(args: argparse.Namespace) -> int:
    import texttrace_server
    import v7_detector
    import v8_detector

    provider = resolve_local_provider()
    provider_note = provider.availability()
    deps = {pkg: find_spec(pkg) is not None for pkg in ("werkzeug", "numpy", "sklearn", "pypdf", "reportlab", "joblib")}
    v7_ready = v7_detector.v7_available()
    v8_ready = v8_detector.v8_available()
    info = {
        "python": platform.python_version(),
        "platform": f"{sys.platform} ({platform.machine()})",
        "v2_artifact_verified": texttrace_server.verified_v2(),
        "v7_multiview_available": v7_ready,
        "v8_neural_hybrid_available": v8_ready,
        "local_llm_provider": getattr(provider, "name", "local"),
        "local_llm_ready": provider_note is None,
        "local_llm_status": provider_note or "ready",
        "workspace_db": str(workspace_store.default_db_path()),
        "dependencies": deps,
    }
    if args.format == "json":
        print(json.dumps(info, indent=2))
    else:
        print("TextTrace Doctor")
        print(f"  Python:               {info['python']} on {info['platform']}")
        print(f"  Frozen V2 verified:   {info['v2_artifact_verified']}")
        print(f"  V7.1 Super-Stack:     {'ready' if v7_ready else 'not trained'}")
        print(f"  V8 Neural Hybrid:     {'ready' if v8_ready else 'not trained'}")
        print(f"  Local LLM provider:   {info['local_llm_provider']} ({info['local_llm_status']})")
        print(f"  Workspace SQLite DB:  {info['workspace_db']}")
        missing = [k for k, ok in deps.items() if not ok]
        print(f"  Core dependencies:    {'all installed' if not missing else 'missing ' + ', '.join(missing)}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="texttrace",
        description="Local-first AI prose analysis, paragraph stylometrics, and guarded writing coach.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_serve = sub.add_parser("serve", help="Run the loopback-only TextTrace web portal & REST API")
    p_serve.add_argument("--host", default="127.0.0.1", help="Loopback host (default: 127.0.0.1)")
    p_serve.add_argument("--port", type=int, default=8080, help="Port number (default: 8080)")
    p_serve.add_argument("--standard-preview", action="store_true", help="Disable research routes")
    p_serve.set_defaults(func=_cmd_serve)

    p_check = sub.add_parser("check", help="Analyze a local file (.txt/.md/.docx/.pdf) or stdin ('-')")
    p_check.add_argument("source", help="Path to file or '-' for stdin")
    p_check.add_argument("--engine", default="auto", help="Engine ID (default: auto -> v7_multiview if available, else v2_cpu)")
    p_check.add_argument("--mode", default="strict", help="Operating mode (e.g. strict, balanced, sensitive)")
    p_check.add_argument("--paragraphs", action="store_true", help="Include paragraph-level stylometrics & assessments")
    p_check.add_argument("--min-words", type=int, default=25, help="Minimum words/units per paragraph for model assessment (default: 25)")
    p_check.add_argument("--format", choices=("text", "json"), default="text", help="Output format")
    p_check.add_argument("--fail-on-ai", action="store_true", help="Exit with code 2 if result is AI-like")
    p_check.set_defaults(func=_cmd_check)

    p_coach = sub.add_parser("coach", help="Run deterministic local writing coach & copyedit preview")
    p_coach.add_argument("source", help="Path to file or '-' for stdin")
    p_coach.add_argument("--lock", action="append", help="Protected term to preserve verbatim (repeatable)")
    p_coach.add_argument("--format", choices=("text", "json"), default="text", help="Output format")
    p_coach.set_defaults(func=_cmd_coach)

    p_doc = sub.add_parser("doctor", help="Check local environment, model integrity, and LLM provider status")
    p_doc.add_argument("--format", choices=("text", "json"), default="text", help="Output format")
    p_doc.set_defaults(func=_cmd_doctor)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
