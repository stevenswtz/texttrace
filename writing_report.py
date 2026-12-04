"""Local TextTrace AI Report data and PDF export."""
from datetime import datetime, timezone
from functools import lru_cache
from io import BytesIO
import json
import math
from pathlib import Path
import re
from textwrap import shorten
from uuid import uuid4

from pypdf import PdfWriter
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
import reportlab

LIMITATION = (
    "Probabilistic classifier for fully AI-generated, unedited English prose. "
    "AI detection is statistical and can produce errors across genres, editors, and language backgrounds. "
    "Never treat this result as proof of authorship or misconduct; verify provenance."
)
PASSAGE_NOTE = "Passage-level analysis is unavailable. The document model has no separately validated passage thresholds."
COVERAGE_NOTE = "Passage coverage is not assessed. A document classification does not establish coverage for individual passages."
METHOD = "Local document-level classification of the submitted text after upload extraction, where applicable."
MODEL_NAMES = {"v2_cpu": "TextTrace AI V2 Classical CPU", "v3_cpu": "TextTrace AI V3 Lightweight CPU",
               "v3_hybrid": "TextTrace AI V3 Hybrid Experimental",
               "v33_multigen": "V3.3 Multi-Generator Experimental",
               "v37_guarded": "V3.7 FPR-Guarded Experimental",
               "v38_guarded": "V3.8 Concordance-Guarded Experimental",
               "v50_fast": "TextTrace V5.0 Concordance-Guarded Experimental",
               "v50_hybrid": "TextTrace V5.0 Neural-Concordance Hybrid Experimental"}


RESULT_EXPLANATIONS = {
    "AI-like": "This document resembles fully AI-generated writing in the model's examples.",
    "Human-like": "This document resembles human writing in the model's examples. AI-generated documents can receive this result.",
    "Uncertain": "The model did not have enough evidence to classify this document.",
}
RISK_NOTE = "The score measures the model's signal for the whole document. The share written by AI is not assessed."
SCORE_FREE = "This model provides a classification without a separately reported score."
EXPERIMENTAL_ENGINES = frozenset(("v3_hybrid", "v3_cpu", "v33_multigen", "v37_guarded", "v38_guarded", "v50_fast", "v50_hybrid"))
EXPERIMENTAL_NOTE = "Experimental model. Reliability may differ on unfamiliar documents and writing styles."


def format_risk(score):
    raw = str(score)
    if "e" in raw:
        return raw + " / 1"
    decimals = len(raw.partition(".")[2])
    return f"{score:.{max(decimals, 3)}f} / 1"

PLAIN_LIMIT = "Mistakes are possible. Use this result alongside other evidence. It cannot establish who wrote the document or whether misconduct occurred."
ASSESSMENTS = (
    ("AI Writing Detection", "Document-level result"),
    ("Similarity / Plagiarism Analysis", "Not assessed in this report"),
    ("Writing Quality Feedback", "Not assessed in this report"),
)


def create_report(result, version, name, words, extra=None, text=""):
    info = {k: v for k, v in (extra or {}).items()
            if k in {"engine", "operating_mode", "fallback_note", "latency_ms", "model_warning",
                     "development_class_probability", "model_sha256"} and v is not None}
    if info.get("engine") not in {"v33_multigen", "v37_guarded", "v38_guarded", "v50_fast", "v50_hybrid"}:
        info.pop("development_class_probability", None)
    score = {"v3_hybrid": (extra or {}).get("calibrated_ai_risk"),
             "v33_multigen": info.get("development_class_probability"),
             "v37_guarded": info.get("development_class_probability"),
             "v38_guarded": info.get("development_class_probability"),
             "v50_fast": info.get("development_class_probability"),
             "v50_hybrid": info.get("development_class_probability")}.get(info.get("engine"))
    if type(score) not in (int, float) or not math.isfinite(score) or not 0 <= score <= 1:
        score = None
        info.pop("development_class_probability", None)
    return {
        "experimental_model": info.get("engine") in EXPERIMENTAL_ENGINES,
        "experimental_model_note": EXPERIMENTAL_NOTE if info.get("engine") in EXPERIMENTAL_ENGINES else None,
        "model_risk_score_source": ({"v3_hybrid": "calibrated_ai_risk",
                                     "v33_multigen": "development_class_probability",
                                     "v37_guarded": "development_class_probability",
                                     "v38_guarded": "development_class_probability",
                                     "v50_fast": "development_class_probability",
                                     "v50_hybrid": "development_class_probability"}.get(info.get("engine"))
                                    if score is not None else None),
        "report_id": uuid4().hex, "product": "TextTrace AI Report", "document": name,
        "analyzed_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model_name": MODEL_NAMES.get(info.get("engine"), "TextTrace AI local classifier"),
        "model_version": version, "result": result, "words": words,
        "limitations": LIMITATION, "methodology": METHOD,
        "estimated_ai_written_percentage": None, "model_risk_score": score,
        "confidence": {"status": "not_reported"},
        "passage_analysis": {"status": "unavailable", "coverage_percent": None,
                             "findings": [], "reason": PASSAGE_NOTE},
        "similarity": {"status": "not_assessed"}, "writing_quality": {"status": "not_assessed"},
        "original_text": text, **info,
    }


def report_json(report):
    return json.dumps(report, indent=2, ensure_ascii=False)


@lru_cache(maxsize=1)
def body_font():
    paths = [
        Path("/System/Library/Fonts/Supplemental/Arial Unicode.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path(reportlab.__file__).parent / "fonts" / "Vera.ttf",
    ]
    for path in paths:
        if path.is_file():
            font = TTFont("TraceBody", str(path))
            pdfmetrics.registerFont(font)
            pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
            return font
    raise RuntimeError("ReportLab body font unavailable")


def visible_runs(value):
    supported = body_font().face.charToGlyph
    current, buffer = None, []
    for character in value:
        code = ord(character)
        if code in supported:
            font = "TraceBody"
        elif 0x3400 <= code <= 0x9FFF:
            font = "STSong-Light"
        else:
            font, character = "TraceBody", f"[U+{code:04X}]"
        if current is not None and current != font:
            yield current, "".join(buffer)
            buffer.clear()
        current = font
        buffer.append(character)
    if buffer:
        yield current, "".join(buffer)


def wrap(line, width, size):
    """Wrap at whitespace where possible, preserving the original visual sequence."""
    measure = lambda s: sum(pdfmetrics.stringWidth(part, font, size) for font, part in visible_runs(s))
    if not line:
        yield ""
        return
    current, used = "", 0
    for part in re.findall(r"\S+|\s+", line.expandtabs(4)):
        length = measure(part)
        if current and used + length > width:
            yield current
            current, used = "", 0
        if length <= width:
            current += part
            used += length
            continue
        for char in part:
            char_width = measure(char)
            if used + char_width > width and current:
                yield current
                current, used = "", 0
            current += char
            used += char_width
    if current:
        yield current


STANDARD_RESULTS = {
    "Human-like": "Likely human-written",
    "AI-like": "Likely AI-generated",
    "Uncertain": "Inconclusive result",
}
STANDARD_LIMIT = "This estimate can be wrong. It cannot verify who wrote the document."


def export_pdf(report, *, full=False, include_original=True, standard=False):
    body_font()
    buffer = BytesIO()
    page = Canvas(buffer, pagesize=A4)
    appendix = full and include_original and bool(report["original_text"])
    edition = "Full Report" if full else "Analysis Summary"
    page.setTitle(f"TextTrace AI | {edition}")
    page.setSubject(f"Document-level writing analysis | {report['report_id']}")
    page.setAuthor("TextTrace AI")
    width, height = A4
    left, right = 54, width - 54
    ink, sky, mute = HexColor("#171717"), HexColor("#171717"), HexColor("#606060")
    y = 0

    def draw(text, x, baseline, size, color):
        page.setFillColor(color)
        for font, value in visible_runs(text):
            page.setFont(font, size)
            page.drawString(x, baseline, value)
            x += pdfmetrics.stringWidth(value, font, size)

    def line(text, size=10, color=ink, *, x=left, edge=right):
        nonlocal y
        for part in wrap(text, edge - x, size):
            if y < 65:
                footer()
                page.showPage()
                if in_appendix:
                    document_header(continued=True)
                else:
                    summary_header(continued=True)
            draw(part, x, y, size, color)
            y -= size * 1.45

    def title(value, size):
        nonlocal y
        page.setFont("Helvetica-Bold", size)
        page.setFillColor(ink)
        page.drawString(left, y, value)
        y -= size + 12

    def footer():
        page.setStrokeColor(HexColor("#E5E5E5"))
        page.line(left, 48, right, 48)
        page.setFillColor(mute)
        page.setFont("Helvetica", 8)
        page.drawString(left, 31, f"TextTrace AI Report  |  {report['report_id']}")
        page.drawRightString(right, 31, f"Page {page.getPageNumber()}")

    in_appendix = False

    def summary_header(continued=False):
        nonlocal y
        page.setFillColor(sky)
        page.rect(0, height - 5, width, 5, stroke=0, fill=1)
        y = height - 55
        title(edition + (" (continued)" if continued else ""), 23)
        line("TEXTTRACE AI  /  DOCUMENT-LEVEL WRITING ANALYSIS", 8, mute)
        y -= 12

    def document_header(continued=False):
        nonlocal y
        y = height - 55
        title("Appendix / Extracted source text" + (" (continued)" if continued else ""), 16)
        line("Source text supplied to the classifier. This appendix contains no passage-level findings.", 9, mute)
        if not continued:
            line("The attached UTF-8 file preserves the exact text. Unsupported glyphs appear as Unicode code points.", 9, mute)
        y -= 10

    tint, accent = "#FAFAFA", "#171717"
    summary_header()
    risk = None if standard else report["model_risk_score"]
    card_top = y + 6
    card_height = 106 if risk is not None else 76
    page.setFillColor(HexColor(tint))
    page.roundRect(left, card_top - card_height, right - left, card_height, 8, stroke=0, fill=1)
    y -= 23
    page.setFont("Helvetica-Bold", 23)
    page.setFillColor(HexColor(accent))
    page.drawString(left + 14, y, STANDARD_RESULTS[report["result"]] if standard else report["result"])
    y -= 18
    explanation = RESULT_EXPLANATIONS[report["result"]]
    if standard:
        explanation = ("The scan could not reliably distinguish between human and AI writing."
                       if report["result"] == "Uncertain" else "The scan compared writing patterns across the document.")
    line(explanation, 10, x=left + 14, edge=right - 14)
    if risk is not None:
        line(f"Model risk score: {format_risk(risk)}", 10, HexColor(accent), x=left + 14, edge=right - 14)
        line(RISK_NOTE, 8.5, mute, x=left + 14, edge=right - 14)
    y = card_top - card_height - 22

    title("Analysis details", 15)
    line("Document", 9, mute)
    name = report["document"]
    name = name if len(name) <= 95 else f"{name[:54]} … {name[-34:]}"
    line(shorten(name, width=95, placeholder=" …"), 9.5)
    y -= 8
    column = left + (right - left) / 2
    details = [(("Words in submitted text", f"{report['words']:,}"),
                ("Analysis date (UTC)", report["analyzed_at_utc"].replace("T", " ").removesuffix("+00:00")))]
    if not standard:
        details.extend([
            (("Model", report["model_name"]), ("Version", report["model_version"])),
            (("Mode", report.get("operating_mode", "Default")), ("Report ID", report["report_id"])),
        ])
    for first, second in details:
        start = y
        line(first[0], 9, mute, edge=column - 12)
        line(str(first[1]), 9.5, edge=column - 12)
        bottom = y
        y = start
        line(second[0], 9, mute, x=column)
        line(str(second[1]), 9.5, x=column)
        y = min(bottom, y) - 8

    y -= 8
    title("What this report covers", 15)
    for label, status in ASSESSMENTS:
        draw(label, left, y, 10, ink)
        draw(status, column, y, 10, mute)
        y -= 19
    y -= 3
    if standard:
        title("What to keep in mind", 14)
        line(STANDARD_LIMIT, 9)
        if report.get("experimental_model_note") or report.get("model_warning"):
            line("This scan used an experimental detector.", 8.5, mute)
    else:
        line(PASSAGE_NOTE, 8.5, mute)
        y -= 9
        title("Methodology and limitations", 14)
        line(report["methodology"], 9)
        line(report["limitations"], 9)
        if risk is None:
            line(SCORE_FREE, 8.5, mute)
        else:
            line("Score calibration was measured on development data. Reliability may differ on unfamiliar sources.", 8.5, mute)
        for warning in (report.get("experimental_model_note"), report.get("model_warning"), report.get("fallback_note")):
            if warning:
                line(warning, 8.5, mute)
    for warning in report.get("extraction", {}).get("warnings", []):
        line(warning, 8.5, mute)

    if appendix:
        footer()
        page.showPage()
        in_appendix = True
        document_header()
        for original_line in re.split(r"\r\n|\r|\n", report["original_text"]):
            line(original_line)
    footer()
    page.save()
    if not appendix:
        return buffer.getvalue()
    writer = PdfWriter(clone_from=BytesIO(buffer.getvalue()))
    writer.add_attachment("original-text.txt", report["original_text"].encode("utf-8"))
    exported = BytesIO()
    writer.write(exported)
    return exported.getvalue()
