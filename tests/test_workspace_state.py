"""Regression tests for Streamlit page lifecycle and source ownership."""
from streamlit.testing.v1 import AppTest

from document_input import extract_text
from writing_coach import export_docx


class Upload:
    name = "work.docx"
    file_id = "fixture-docx"

    def __init__(self, text):
        self.data = export_docx(text)
        self.size = len(self.data)

    def getvalue(self):
        return self.data


def button(app, label, sidebar=False):
    area = app.sidebar if sidebar else app
    return next(control for control in area.button if control.label == label)


def click(app, label, sidebar=False):
    button(app, label, sidebar).click().run()
    assert not app.exception


def test_docx_handoffs_replacement_and_source_lifetime(monkeypatch):
    import streamlit as st

    entered = "First paragraph.\n\nIF ready:\n  Start, then record the result.\n\n" + "test sample " * 60
    upload = Upload(entered)
    source = extract_text(upload.name, upload.data)
    app = AppTest.from_file("app.py", default_timeout=15).run()

    app.radio[0].set_value("Upload a document")
    with monkeypatch.context() as fixture:
        fixture.setattr(st, "file_uploader", lambda *args, **kwargs: upload)
        app.run()
        click(app, "Analyze text")
    rid = app.session_state["writing_report"]["report_id"]
    click(app, "Open Writing Coach")
    assert app.text_area[0].value == source
    assert app.session_state["coach_baseline"] == source
    app.text_area[0].set_value("Private revised draft.").run()
    click(app, "New scan", sidebar=True)
    assert app.session_state["writing_report"]["report_id"] == rid
    assert button(app, "Open Writing Coach")
    click(app, "Open Writing Coach")
    assert app.text_area[0].value == "Private revised draft."
    click(app, "Keep current document")
    assert app.text_area[0].value == "Private revised draft."
    click(app, "New scan", sidebar=True)
    click(app, "Open Writing Coach")
    click(app, "Replace with analyzed text")
    assert app.text_area[0].value == source
    click(app, "New scan", sidebar=True)
    click(app, "Compare in Local Similarity")
    assert app.text_area[0].value == source
    app.text_area[0].set_value("My comparison target").run()
    app.text_area[1].set_value("Keep this reference").run()
    click(app, "Reports", sidebar=True)
    click(app, "Compare in Local Similarity")
    click(app, "Keep current document")
    assert [item.value for item in app.text_area] == ["My comparison target", "Keep this reference"]
    click(app, "Clear local workspace", sidebar=True)
    click(app, "Confirm clear", sidebar=True)
    assert not app.text_area[0].value and not app.text_area[1].value


def test_batch_and_model_settings_are_session_scoped(monkeypatch):
    import streamlit as st

    upload = Upload("Example prose. " * 60)
    app = AppTest.from_file("app.py", default_timeout=15).run()
    click(app, "Batch Analysis", sidebar=True)
    with monkeypatch.context() as fixture:
        fixture.setattr(st, "file_uploader", lambda *args, **kwargs: [upload])
        app.run()
        click(app, "Analyze batch")
    click(app, "Settings", sidebar=True)
    settings = next(widget for widget in app.selectbox if widget.label == "Detection engine in Settings")
    settings.set_value("v3_cpu").run()
    assert not app.exception and app.sidebar.selectbox[0].value == "v3_cpu"
    next(widget for widget in app.radio if widget.label == "Operating mode in Settings").set_value("sensitive").run()
    assert app.sidebar.radio[0].value == "sensitive"
    click(app, "Batch Analysis", sidebar=True)
    assert app.session_state["batch_report"][0][0] == "v2_cpu"
    assert any("previous batch run" in item.value for item in app.info)


def test_coach_upload_loads_once_then_protects_current_draft(monkeypatch):
    import streamlit as st

    app = AppTest.from_file("app.py", default_timeout=15).run()
    click(app, "Writing Coach", sidebar=True)
    upload = Upload("Automatically loaded text.\n\nAnother paragraph.")
    monkeypatch.setattr(st, "file_uploader", lambda *args, **kwargs: upload)
    app.run()
    assert app.text_area[0].value == "Automatically loaded text.\n\nAnother paragraph."
    app.text_area[0].set_value("Preserve my edit.").run()
    upload = Upload("A different document.")
    app.run()
    assert app.text_area[0].value == "Preserve my edit."
    click(app, "Keep current draft")
    assert app.text_area[0].value == "Preserve my edit."
    upload = Upload("An explicitly accepted replacement.")
    app.run()
    click(app, "Replace with upload")
    assert app.session_state["coach_baseline"] == "An explicitly accepted replacement."


def test_qwen_unwraps_only_verified_echoed_context():
    import json

    from coach_mlx_worker import unwrap_target

    supplied = json.dumps({"target": "Original", "neighboring_text": "Source"})
    assert unwrap_target('{"target":"Revised","neighboring_text":"Source"}', supplied) == "Revised"
    changed = '{"target":"Revised","neighboring_text":"Invented"}'
    assert unwrap_target(changed, supplied) == changed


def test_clear_scan_does_not_restore_pasted_text_or_discard_saved_report():
    app = AppTest.from_file("app.py", default_timeout=15).run()
    app.text_area[0].set_value("sample document " * 60).run()
    click(app, "Analyze text")
    rid = app.session_state["trace_latest_report"]["report_id"]
    click(app, "Clear document")
    assert app.text_area[0].value == ""
    click(app, "Reports", sidebar=True)
    assert app.session_state["trace_latest_report"]["report_id"] == rid
    click(app, "New scan", sidebar=True)
    assert app.text_area[0].value == ""
