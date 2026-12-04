"""Session-only document handoffs and widget lifetime helpers."""
import streamlit as st

from app_shell import go


def keep_widgets(*keys):
    # Reassert application-owned values before rendering widgets. Streamlit otherwise
    # discards widget state when its page is no longer rendered.
    state = st.session_state
    for key in keys:
        if key in state:
            state[key] = state[key]


def start_coach(text, name, warnings=()):
    state = st.session_state
    for key in ("coach_undo", "coach_queue", "coach_queue_draft", "coach_proposal",
                "coach_structural_confirmed", "coach_paragraph"):
        state.pop(key, None)
    state.update(coach_editor=text, coach_last_draft=text, coach_baseline=text,
                 coach_source=name, coach_loaded_notes=warnings)


def apply_transfer():
    state = st.session_state
    page, text, name, warnings = state.pop("trace_handoff")
    if page == "Writing Coach":
        start_coach(text, name, warnings)
    else:
        state["trace_similarity_target"] = text


def reject_transfer():
    st.session_state.pop("trace_handoff", None)


def request_transfer(page, report):
    state = st.session_state
    text = report["original_text"]
    state["trace_handoff"] = (page, text, report["document"], report.get("extraction", {}).get("warnings", ()))
    prior = state.get("coach_last_draft" if page == "Writing Coach" else "trace_similarity_target", "")
    if not prior.strip():
        apply_transfer()
    elif prior == text:
        reject_transfer()
    go(page)


def review_transfer(page):
    pending = st.session_state.get("trace_handoff")
    if pending and pending[0] == page:
        st.warning(f"Replace the current document with the analyzed text from {pending[2]}?")
        left, right = st.columns(2)
        left.button("Replace with analyzed text", on_click=apply_transfer)
        right.button("Keep current document", on_click=reject_transfer)
