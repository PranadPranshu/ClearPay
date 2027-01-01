from collections import deque
from math import ceil
from os import environ
from threading import Lock
from time import monotonic

import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from core.config import SAMPLE_DIR, Settings
from core.documents import DocumentError, preview_pdf
from core.providers import ProviderExtractor
from core.repository import Repository
from core.schemas import ExecutionStatus, Stage, StageEvent
from core.workflow import WorkflowOrchestrator, WorkflowPersistenceError
from views.result import render_stage, show_result


SAMPLES = {
    "A": ("A · Exact match", "Approve an invoice whose net amount exactly matches its PO."),
    "B": ("B · Duplicate", "Process A first. This PDF has a different layout and reuses A’s vendor and invoice number."),
    "C1": ("C1 · Partial billing", "Start the C sequence. Approve INR 60,000 and leave INR 40,000 on the PO."),
    "C2": ("C2 · Cumulative overbilling", "Process after C1. The proposed cumulative amount exceeds the PO limit."),
    "C3": ("C3 · Complete partial billing", "Process after C1 and C2. The final INR 40,000 uses the remaining capacity."),
    "D1": ("D1 · Within tolerance", "Apply the full-billing tolerance to an INR 200 variance."),
    "D2": ("D2 · Outside tolerance", "Route an INR 2,500 variance on a separate PO to manual review."),
    "E": ("E · Missing PO", "Rank two eligible purchase orders for analyst confirmation."),
    "F": ("F · Scanned document", "Exercise the multimodal extraction route with a scanned invoice."),
    "G": ("G · Alternative invoice layout", "Extract a supplier bill whose field names and layout differ from the standard invoice."),
    "H": ("H · Missing invoice number", "Route the invoice to manual review when the supplier invoice number is absent."),
    "I": ("I · Incorrect arithmetic", "Show the discrepancy between the printed total and the net plus tax."),
}


def select_document() -> tuple[str, bytes] | None:
    source = st.radio(
        "Invoice source", ("Bundled sample", "Upload PDF"), horizontal=True, key="invoice_source"
    )
    if source == "Bundled sample":
        samples = sorted(SAMPLE_DIR.glob("*.pdf"))
        if not samples:
            st.info("Generate the sample invoices to preview a bundled PDF.")
            return None
        sample = st.selectbox(
            "Sample invoice", samples, key="invoice_sample",
            format_func=lambda path: SAMPLES.get(path.name.split("_")[0], (path.name, ""))[0],
        )
        st.caption(SAMPLES.get(sample.name.split("_")[0], ("", ""))[1])
        st.caption("Start a new demo workspace to repeat an approval sequence.")
        return sample.name, sample.read_bytes()
    upload = st.file_uploader("Choose an invoice PDF", type=["pdf"], key="invoice_upload")
    return (upload.name, upload.getvalue()) if upload is not None else None


def show_preview(filename: str, contents: bytes) -> None:
    st.text(filename)
    st.caption(f"{len(contents) / 1024:,.1f} KB")
    try:
        preview = preview_pdf(contents)
    except DocumentError as error:
        st.error(str(error))
        return

    pages = "1 page" if preview.page_count == 1 else f"{preview.page_count} pages"
    if preview.predominantly_scanned:
        classification = "Predominantly scanned"
    elif preview.text_pages == preview.page_count:
        classification = "Text-based"
    else:
        classification = "Mixed or limited text"
    first_page = (
        "Selectable text on first page" if preview.first_page_has_text
        else "No selectable text on first page"
    )
    st.caption(f"{pages} · {classification} · {first_page}")
    st.image(preview.first_page_png, caption="Page 1", width=360)


def cooldown_seconds() -> int:
    try:
        return max(0, int(environ.get("CLEARPAY_COOLDOWN_SECONDS", "3")))
    except ValueError:
        return 3


@st.cache_resource
def demo_request_window():
    return Lock(), deque()


def admit_demo_request() -> bool:
    try:
        per_minute = int(environ.get("CLEARPAY_DEMO_REQUESTS_PER_MINUTE", "0"))
        per_day = int(environ.get("CLEARPAY_DEMO_REQUESTS_PER_DAY", "0"))
    except ValueError:
        return False
    if per_minute <= 0 and per_day <= 0:
        return True
    lock, submissions = demo_request_window()
    with lock:
        now = monotonic()
        window = 86_400 if per_day > 0 else 60
        while submissions and now - submissions[0] >= window:
            submissions.popleft()
        if per_day > 0 and len(submissions) >= per_day:
            return False
        if per_minute > 0 and sum(now - stamp < 60 for stamp in submissions) >= per_minute:
            return False
        submissions.append(now)
        return True


def show_process_invoice(repository: Repository, workspace_id: str, settings: Settings) -> None:
    st.title("Process Invoice")
    st.caption("Reconcile a supplier invoice against workspace procurement records.")
    st.info(
        "Demonstration environment. Upload synthetic or non-confidential invoices only. "
        "Document contents may be sent to an external AI extraction provider."
    )

    latest_id = st.session_state.get("last_invoice_run_id")
    latest = repository.get_run(workspace_id, latest_id) if latest_id else None
    controls, preview = st.columns([1, 1.3])
    with controls:
        with st.container(border=True):
            st.subheader("Invoice input")
            selected = select_document()
            button = st.empty()
            action = (
                "Retry Invoice" if latest and latest.execution_status == ExecutionStatus.FAILED
                and selected and selected[0] == latest.input_filename else "Process Invoice"
            )
            start = button.button(action, type="primary", key="invoice_process", disabled=selected is None)
    with preview:
        with st.container(border=True):
            st.subheader("Document preview")
            if selected:
                show_preview(*selected)
            else:
                st.caption("Choose a PDF to preview its first page.")

    if start and selected is not None and not st.session_state.get("processing_invoice"):
        elapsed = monotonic() - st.session_state.get("last_submission_at", float("-inf"))
        if elapsed < cooldown_seconds():
            st.info(f"Wait {ceil(cooldown_seconds() - elapsed)} seconds before processing again.")
        elif not admit_demo_request():
            st.info("This demo has reached its shared request limit. Wait before trying again.")
        else:
            button.empty()
            st.session_state.processing_invoice = True
            st.session_state.last_submission_at = monotonic()
            st.subheader("Workflow progress")
            rows = {stage: st.empty() for stage in Stage}
            for stage, row in rows.items():
                row.text(f"{stage.value} · Pending")
            try:
                workflow = WorkflowOrchestrator(repository, ProviderExtractor(settings))
                run = workflow.run(
                    workspace_id, *selected, on_event=lambda event: render_stage(rows[event.stage], event),
                )
                st.session_state.last_invoice_run_id = run.run_id
            except (WorkflowPersistenceError, SQLAlchemyError):
                st.error("The run could not be saved. Open the dashboard to check its recorded status before retrying.")
                return
            finally:
                st.session_state.processing_invoice = False
            st.rerun()

    if latest is not None:
        show_result(latest)
        with st.expander("Workflow progress", expanded=latest.execution_status == ExecutionStatus.FAILED):
            terminal = {event["stage"]: event for event in latest.stage_events}
            for stage in Stage:
                row = st.empty()
                if stage.value in terminal:
                    render_stage(row, StageEvent.model_validate(terminal[stage.value]))
                else:
                    row.text(f"{stage.value} · Pending")
