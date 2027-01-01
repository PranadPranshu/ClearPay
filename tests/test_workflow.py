from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from decimal import Decimal
from hashlib import sha256
from threading import Barrier
from unittest.mock import Mock

import pytest
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from streamlit.testing.v1 import AppTest

from core.config import ROOT, SAMPLE_DIR
from core.extraction import ExtractionError
from core.models import ApprovedInvoice
from core.schemas import Decision, ExecutionStatus, Stage, StageStatus
from core.workflow import WorkflowOrchestrator


def ledger_for(repository, workspace_id):
    with repository.sessions() as session:
        return list(session.scalars(
            select(ApprovedInvoice).where(ApprovedInvoice.workspace_id == workspace_id)
        ))


def test_happy_path_stages_decision_and_ledger_persist(demo_workspace, invoice, happy_pdf):
    repository, workspace_id = demo_workspace
    mock = Mock(return_value=invoice)
    emitted = []
    workflow = WorkflowOrchestrator(repository, mock)
    run = workflow.run(workspace_id, "sample.pdf", happy_pdf, on_event=emitted.append)

    mock.assert_called_once_with(happy_pdf)
    assert run.execution_status == ExecutionStatus.COMPLETED
    assert run.final_decision == Decision.APPROVED
    assert run.file_hash == sha256(happy_pdf).hexdigest()
    assert run.matched_vendor_id == "V-001"
    assert run.matched_po_id == "PO-1001"
    assert run.duration_ms is not None and run.duration_ms >= 0
    assert run.extracted_invoice == invoice.model_dump(mode="json")
    assert [
        event.stage for event in emitted if event.status == StageStatus.COMPLETED
    ] == list(Stage)
    for started, finished in zip(emitted[::2], emitted[1::2], strict=True):
        assert started.stage == finished.stage
        assert started.status == StageStatus.RUNNING
        assert finished.timestamp >= started.timestamp
        assert finished.duration_ms is not None and finished.duration_ms >= 0

    persisted, = repository.list_runs(workspace_id)
    assert persisted.stage_events == [event.model_dump(mode="json") for event in emitted]
    assert persisted.final_decision == Decision.APPROVED
    approval, = ledger_for(repository, workspace_id)
    assert approval.run_id == run.run_id
    assert approval.normalised_invoice_number == "inv-1001"
    assert approval.net_amount == Decimal("24500.00")
    assert approval.tax_amount == Decimal("4410.00")
    assert approval.total_amount == Decimal("28910.00")
    assert repository.approved_net_by_po(workspace_id) == {"PO-1001": Decimal("24500.00")}


def test_changed_filename_and_layout_do_not_bypass_approved_duplicate(demo_workspace, invoice, happy_pdf):
    repository, workspace_id = demo_workspace
    workflow = WorkflowOrchestrator(repository, Mock(return_value=invoice))
    original = workflow.run(workspace_id, "A_happy_path.pdf", happy_pdf)
    duplicate = SAMPLE_DIR / "B_duplicate_new_layout.pdf"
    repeat = workflow.run(workspace_id, duplicate.name, duplicate.read_bytes())
    assert original.final_decision == Decision.APPROVED
    assert repeat.execution_status == ExecutionStatus.COMPLETED
    assert repeat.final_decision == Decision.BLOCKED
    assert "already been approved" in repeat.decision_reason
    assert repeat.file_hash != original.file_hash
    assert len(ledger_for(repository, workspace_id)) == 1


@pytest.mark.parametrize(
    ("contents", "failed_stage"),
    [(b"not a PDF", Stage.INGESTION), (None, Stage.EXTRACTION)],
)
def test_failed_workflow_records_error_and_skipped_stages(
    demo_workspace, happy_pdf, contents, failed_stage,
):
    repository, workspace_id = demo_workspace
    mock = Mock(side_effect=ExtractionError("Gemini could not be reached."))
    workflow = WorkflowOrchestrator(repository, mock)
    run = workflow.run(workspace_id, "failure.pdf", happy_pdf if contents is None else contents)
    assert run.execution_status == ExecutionStatus.FAILED
    assert run.final_decision is None
    stages = {event["stage"]: event for event in run.stage_events}
    assert stages[failed_stage.value]["status"] == StageStatus.FAILED
    assert stages[failed_stage.value]["error_details"]
    assert stages[Stage.VALIDATION.value]["status"] == StageStatus.SKIPPED
    assert stages[Stage.DECISION.value]["status"] == StageStatus.SKIPPED
    assert stages[Stage.PERSISTENCE.value]["status"] == StageStatus.COMPLETED
    assert repository.list_runs(workspace_id)[0].execution_status == ExecutionStatus.FAILED
    assert ledger_for(repository, workspace_id) == []
    assert mock.call_count == (1 if failed_stage == Stage.EXTRACTION else 0)


def test_incomplete_invoice_does_not_consume_balance_and_can_be_retried(
    demo_workspace, happy_pdf, invoice,
):
    repository, workspace_id = demo_workspace
    incomplete = invoice.model_copy(update={"tax_amount": None, "po_reference": None})
    workflow = WorkflowOrchestrator(repository, Mock(side_effect=[incomplete, invoice]))
    review = workflow.run(workspace_id, "incomplete.pdf", happy_pdf)
    assert review.final_decision == Decision.MANUAL_REVIEW
    assert ledger_for(repository, workspace_id) == []
    assert repository.list_runs(workspace_id)[0].final_decision == Decision.MANUAL_REVIEW
    retry = workflow.run(workspace_id, "corrected.pdf", happy_pdf)
    assert retry.final_decision == Decision.APPROVED
    assert len(ledger_for(repository, workspace_id)) == 1


def test_commit_failure_never_exposes_approval(demo_workspace, happy_pdf, invoice, monkeypatch):
    repository, workspace_id = demo_workspace
    original = repository.approval_transaction

    @contextmanager
    def fail_before_commit(*args):
        with original(*args) as session:
            yield session
            raise SQLAlchemyError("forced rollback")

    monkeypatch.setattr(repository, "approval_transaction", fail_before_commit)
    events = []
    run = WorkflowOrchestrator(repository, Mock(return_value=invoice)).run(
        workspace_id, "rollback.pdf", happy_pdf, on_event=events.append,
    )
    assert run.execution_status == ExecutionStatus.FAILED
    assert run.final_decision is None
    assert ledger_for(repository, workspace_id) == []
    assert events[-1].stage == Stage.PERSISTENCE
    assert events[-1].status == StageStatus.FAILED
    saved, = repository.list_runs(workspace_id)
    assert saved.execution_status == ExecutionStatus.FAILED
    assert saved.final_decision is None


def test_overlapping_sqlite_runs_cannot_both_spend_a_full_po(demo_workspace, happy_pdf, invoice):
    repository, workspace_id = demo_workspace
    barrier = Barrier(2, timeout=5)

    def process(number):
        def extract(_):
            barrier.wait()
            return invoice.model_copy(update={"invoice_number": number})

        return WorkflowOrchestrator(repository, extract).run(workspace_id, f"{number}.pdf", happy_pdf)

    with ThreadPoolExecutor(max_workers=2) as executor:
        runs = list(executor.map(process, ["INV-A", "INV-B"]))

    assert all(run.execution_status == ExecutionStatus.COMPLETED for run in runs)
    assert {run.final_decision for run in runs} == {Decision.APPROVED, Decision.BLOCKED}
    blocked = next(run for run in runs if run.final_decision == Decision.BLOCKED)
    assert "exhausted" in blocked.decision_reason
    assert len(ledger_for(repository, workspace_id)) == 1


@pytest.mark.parametrize("upload", [False, True])
def test_streamlit_button_processes_pdf_and_refreshes_procurement(
    tmp_path, monkeypatch, invoice, happy_pdf, upload,
):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'streamlit.db'}")
    fake_extractor = Mock(return_value=invoice)
    monkeypatch.setattr("views.process_invoice.ProviderExtractor", lambda settings: fake_extractor)
    app = AppTest.from_file(ROOT / "app.py").run()
    if upload:
        app.radio(key="invoice_source").set_value("Upload PDF").run()
        app.file_uploader[0].set_value(("upload.pdf", happy_pdf, "application/pdf")).run()
    app.button(key="invoice_process").click().run()

    assert not app.exception and not app.error
    fake_extractor.assert_called_once_with(happy_pdf)
    assert app.success[0].value == "APPROVED"
    assert any("Persistence · Completed" in element.value for element in app.text)
    app.sidebar.radio(key="navigation").set_value("Procurement Data").run()
    po = app.dataframe[0].value.set_index("PO ID").loc["PO-1001"]
    assert po["Approved net"] == "INR 24,500.00"
    assert po["Remaining capacity"] == "INR 0.00"
