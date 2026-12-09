from pathlib import Path
import json
import pytest

_HAS_STREAMLIT_APP = (Path(__file__).resolve().parent.parent / "app.py").is_file()
_NEED_STREAMLIT_APP = pytest.mark.skipif(not _HAS_STREAMLIT_APP, reason="Legacy Streamlit app.py removed in favor of Web Portal")
from streamlit.testing.v1 import AppTest

from writing_coach import LEVELS, MAX_PASSAGE, check_revision, diff_html, feedback, paragraph_spans, suggest


class FakeProvider:
    def __init__(self, text):
        self.text = text
        self.calls = []

    def generate(self, instruction, passage):
        self.calls.append((instruction, passage))
        return self.text


def button(app, label):
    return next(element for element in app.button if element.label == label)


def test_light_edit_and_preservation():
    original = 'In order to compare results, call it “in order to” and record 12.5% [3].'
    revised, notes = suggest(original, LEVELS[0])
    assert revised == 'To compare results, call it “in order to” and record 12.5% [3].'
    assert notes == []
    assert any(item.revision == "To" for item in feedback(original))


@pytest.mark.parametrize("index", range(3))
def test_local_provider_for_all_modes(index):
    provider = FakeProvider("We compared [[KEEP_0]] samples.")
    original = "We wanted to compare [[unused]] and used 12 samples."
    revised, _ = suggest(original, LEVELS[index], provider, structural_approved=True)
    assert revised == "We compared 12 samples."
    assert "12" not in provider.calls[0][1]
    assert "Never invent" in provider.calls[0][0]


def test_missing_model_malformed_output_and_structural_permission():
    with pytest.raises(ValueError, match="needs the local model"):
        suggest("A paragraph.", LEVELS[1])
    provider = FakeProvider("I used 33 samples.")
    with pytest.raises(ValueError, match="Approve"):
        suggest("I used 12 samples.", LEVELS[2], provider)
    assert provider.calls == []
    with pytest.raises(ValueError, match="protected text"):
        suggest("I used 12 samples.", LEVELS[1], provider)
    with pytest.raises(ValueError, match="protected content"):
        check_revision("I used 12 samples.", "I used 12 samples and tested 13 others.")
    with pytest.raises(ValueError, match="characters"):
        suggest("x" * (MAX_PASSAGE + 1), LEVELS[0])
    with pytest.raises(ValueError, match="Reference list"):
        suggest("References\nStudent, A. (2018).", LEVELS[0])


def test_custom_protection_negation_paragraphs_and_html_escape():
    provider = FakeProvider("We used [[KEEP_0]] only briefly.")
    with pytest.raises(ValueError, match="Negation"):
        suggest("We did not use sqlite for very long.", LEVELS[1], provider, locked=("sqlite",))
    assert "sqlite" not in provider.calls[0][1]
    text = "First.\r\n \r\nSecond.\n\nThird."
    assert [text[start:end] for start, end in paragraph_spans(text)] == ["First.", "Second.", "Third."]
    rendered = diff_html("<script>", "<b>")
    assert "<script>" not in rendered and "<b>" not in rendered
    assert "<del " in rendered and "<ins " in rendered


@_NEED_STREAMLIT_APP
def test_streamlit_preview_reject_accept_undo_clear():
    app = AppTest.from_file("app.py", default_timeout=15).run()
    assert app.sidebar.selectbox[0].value == "v2_cpu"
    app.sidebar.selectbox[1].set_value("Writing Coach").run()
    original = "First paragraph.\n\nIn order to make progress, revise the the draft."
    revised = "First paragraph.\n\nTo make progress, revise the draft."
    app.text_area[0].set_value(original).run()
    next(w for w in app.selectbox if w.label == "Paragraph").set_value(1).run()
    button(app, "Preview revision").click().run()
    assert not app.exception and app.code[0].value == revised.split("\n\n")[1]
    button(app, "Reject revision").click().run()
    assert not app.code and app.text_area[0].value == original
    button(app, "Preview revision").click().run()
    button(app, "Accept revision").click().run()
    assert app.text_area[0].value == revised and app.get("download_button")
    button(app, "Undo accepted revision").click().run()
    assert app.text_area[0].value == original
    button(app, "Clear local workspace").click().run()
    button(app, "Confirm clear").click().run()
    assert not app.exception and not app.text_area[0].value


@_NEED_STREAMLIT_APP
def test_streamlit_upload_switch_and_load(monkeypatch):
    import streamlit as st

    class File:
        name = "notes.txt"

        def getvalue(self):
            return b"First section.\n\nSecond section."

    app = AppTest.from_file("app.py", default_timeout=15).run()
    monkeypatch.setattr(st, "file_uploader", lambda *args, **kwargs: File())
    app.sidebar.selectbox[1].set_value("Writing Coach").run()
    assert not app.exception
    assert app.text_area[0].value == "First section.\n\nSecond section."
    assert len(next(w for w in app.selectbox if w.label == "Paragraph").options) == 2


def test_local_model_unavailable_keeps_feedback(tmp_path, monkeypatch):
    import writing_coach

    monkeypatch.setattr(writing_coach, "MODEL_DIR", tmp_path)
    with pytest.raises(ValueError, match="model files are missing"):
        suggest("In order to finish, we will edit the draft.", LEVELS[1], writing_coach.LocalMLX())
    assert feedback("In order to finish, we will edit the draft.")


def test_structural_lead_selection_preserves_exact_details():
    text = "We observed 15 requests. The queue needs a second attendant."
    reordered = "The queue needs a second attendant. We observed 15 requests."
    assert suggest(text, LEVELS[2], structural_approved=True, lead_sentence=1)[0] == reordered
    provider = FakeProvider("The queue needs a second attendant. We observed [[KEEP_0]] requests.")
    assert suggest(text, LEVELS[2], provider, structural_approved=True, lead_sentence=1)[0] == reordered
    assert json.loads(provider.calls[0][1])["target"].startswith("The queue needs")


@_NEED_STREAMLIT_APP
def test_streamlit_structural_review_required():
    app = AppTest.from_file("app.py", default_timeout=15).run()
    app.sidebar.selectbox[1].set_value("Writing Coach").run()
    app.text_area[0].set_value("The line doubled. My suggestion is to add a sign.").run()
    next(w for w in app.selectbox if w.label == "Rewrite level").set_value(LEVELS[2]).run()
    assert button(app, "Preview revision").disabled
    app.checkbox[0].check().run()
    next(w for w in app.selectbox if w.label == "Move a sentence to the start").set_value(1).run()
    app.checkbox[1].uncheck().run()
    button(app, "Preview revision").click().run()
    assert button(app, "Accept revision").disabled
    app.checkbox[-1].check().run()
    button(app, "Accept revision").click().run()
    assert app.text_area[0].value == "My suggestion is to add a sign. The line doubled."


def test_style_and_author_sample_are_independent():
    from writing_coach import STYLES

    source = "We already checked the sample."
    instructions = []
    for style in STYLES:
        provider = FakeProvider(source)
        suggest(source, LEVELS[1], provider, style=style, voice="Here is my short sample.",
                context="The previous paragraph describes the method.")
        instruction, payload = provider.calls[0]
        instructions.append(instruction)
        assert json.loads(payload) == {"target": source, "own_voice_sample": "Here is my short sample.",
                                       "neighboring_text": "The previous paragraph describes the method."}
    assert len(set(instructions)) == 3


def test_validation_blocks_unit_and_intent_drift_and_new_repetition():
    with pytest.raises(ValueError, match="protected content"):
        check_revision("We measured at 37 °C.", "We measured at 37 °F.", locked=("37",))
    with pytest.raises(ValueError, match="proposal"):
        check_revision("I propose a new waiting line.", "The station marked a new waiting line.")
    with pytest.raises(ValueError, match="repeated"):
        check_revision("We measured the length of the line.",
                       "We measured the length of the line. We measured the length of the line.")


def test_chunking_and_plain_docx_roundtrip():
    from document_input import extract_text
    from writing_coach import export_docx, revision_chunks

    first = "The ferry came into view across the harbour."
    text = " ".join([first] * 100)
    chunks = revision_chunks(text, (0, len(text)))
    assert len(chunks) > 1
    assert all(0 < b - a <= MAX_PASSAGE for a, b in chunks)
    assert " ".join(text[a:b] for a, b in chunks) == text
    source = "An opening – with café.\nA continuation.\n\nThe last paragraph."
    assert extract_text("draft.docx", export_docx(source)) == source


@_NEED_STREAMLIT_APP
def test_streamlit_batch_approval_offsets_rejection_and_workspace_undo():
    app = AppTest.from_file("app.py", default_timeout=15).run()
    next(b for b in app.sidebar.button if b.label == "Writing Coach").click().run()
    original = "In order to continue, we read.\n\nWe checked the the paper.\n\nReferences\n\nDo not touch the the reference."
    app.text_area[0].set_value(original).run()
    assert len(app.multiselect[0].options) == 2
    app.multiselect[0].set_value([0, 1]).run()
    button(app, "Draft selected passages").click().run()
    button(app, "Apply passage").click().run()
    assert app.text_area[0].value.startswith("To continue")
    button(app, "Apply passage").click().run()
    assert app.text_area[0].value == original.replace("In order to", "To").replace("the the paper", "the paper")
    next(b for b in app.sidebar.button if b.label == "Reports").click().run()
    next(b for b in app.sidebar.button if b.label == "Writing Coach").click().run()
    button(app, "Undo accepted revision").click().run()
    assert app.text_area[0].value == original.replace("In order to", "To")
    app.multiselect[0].set_value([1]).run()
    button(app, "Draft selected passages").click().run()
    button(app, "Discard passage").click().run()
    assert app.text_area[0].value == original.replace("In order to", "To")


@pytest.mark.parametrize(("before", "after", "reason"), [
    ("The town library should open later.", "The library should open later.", "Geographic qualifier"),
    ("The lab may publish the results.", "The lab will publish the results.", "Modal wording"),
    ("They arrived before the deadline.", "They arrived after the deadline.", "Time reference"),
    ("The team did not test the sample.", "The team did test the sample.", "Negation"),
])
def test_rejects_changed_claim_signals(before, after, reason):
    with pytest.raises(ValueError, match=reason):
        check_revision(before, after)


def test_default_style_keeps_unnecessary_copy_and_labels_structural_fallback():
    polished = "At dusk, the ferry drew away from the quay. The tide was calm."
    provider = FakeProvider("At dusk, the ferry departed the quay. The tide was calm.")
    revised, notes = suggest(polished, LEVELS[1], provider)
    assert revised == polished and "clear editing need" in notes[0]
    technical = "In order to verify the reading, we used 12 samples."
    revised, notes = suggest(technical, LEVELS[2], FakeProvider("We verified the reading."),
                             structural_approved=True)
    assert revised == "To verify the reading, we used 12 samples."
    assert "only contains rules-based copyedits" in notes[0]


def test_geographic_qualifier_cannot_be_lost_during_generation():
    provider = FakeProvider("The library should stay open.")
    text = "The town library should stay open."
    with pytest.raises(ValueError, match="Geographic qualifier"):
        suggest(text, LEVELS[1], provider)
