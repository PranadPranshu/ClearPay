import json
from decimal import Decimal
from unittest.mock import Mock
from uuid import uuid4

import pytest
from streamlit.testing.v1 import AppTest

from core.config import ROOT, SAMPLE_DIR
from core.extraction import ExtractionError
from core.reporting import make_report
from core.repository import Repository
from core.schemas import Decision, ExecutionStatus
from core.workflow import WorkflowOrchestrator
from scripts.generate_sample_invoices import INVOICES
from scripts.replay_scenarios import controlled_extract
from views.dashboard import dashboard_metrics, filter_runs
from views.result import money


def process_fixture(repository, workspace_id, prefix):
    fixture = next(item for item in INVOICES if item.filename.startswith(f"{prefix}_"))
    result = controlled_extract(fixture)
    return WorkflowOrchestrator(repository, lambda _: result).run(
        workspace_id, fixture.filename, (SAMPLE_DIR / fixture.filename).read_bytes()
    )


def test_rollups_filter_and_ledger(demo_workspace, happy_pdf):
    repository, workspace = demo_workspace
    other = repository.create_workspace()
    assert dashboard_metrics([])["approval_rate"] is None
    a = process_fixture(repository, workspace, "A")
    b = process_fixture(repository, workspace, "B")
    e = process_fixture(repository, workspace, "E")
    failed = WorkflowOrchestrator(repository, Mock(side_effect=ExtractionError("Provider unavailable"))).run(
        workspace, "failed.pdf", happy_pdf,
    )
    running = repository.start_run(workspace, "running.pdf")
    process_fixture(repository, other, "A")

    runs = repository.list_runs(workspace)
    metrics = dashboard_metrics(runs)
    assert metrics["total"] == 5
    assert metrics["completed"] == 3
    assert metrics["decisions"] == {Decision.APPROVED: 1, Decision.MANUAL_REVIEW: 1, Decision.BLOCKED: 1}
    assert metrics["failed"] == 1 and metrics["approval_rate"] == pytest.approx(1 / 3)
    assert metrics["average_ms"] == pytest.approx(
        (a.duration_ms + b.duration_ms + e.duration_ms + failed.duration_ms) / 4
    )
    assert dashboard_metrics([failed, running])["approval_rate"] is None
    assert repository.approved_net_total(workspace) == Decimal("24500")
    assert [run.run_id for run in filter_runs(
        runs, decision="Blocked", vendor="ABC Office Supplies", search="inv-1001"
    )] == [b.run_id]
    assert [run.run_id for run in filter_runs(
        runs, decision="No business decision", status=ExecutionStatus.FAILED.value
    )] == [failed.run_id]
    assert [run.run_id for run in filter_runs(runs, search=e.run_id.upper())] == [e.run_id]
    assert repository.get_run(other, a.run_id) is None


def test_report_snapshot_survives_later_approvals(demo_workspace):
    repository, workspace = demo_workspace
    first = process_fixture(repository, workspace, "C1")
    original = make_report(repository.get_run(workspace, first.run_id))
    process_fixture(repository, workspace, "C3")
    assert make_report(repository.get_run(workspace, first.run_id)) == original
    filename, payload = original
    decoded = json.loads(payload)
    assert filename == f"clearpay_INV-2001_{first.run_id}.json"
    assert decoded["file_hash"] == first.file_hash
    assert decoded["reconciliation"]["capacity"]["remaining_after_paise"] == 4_000_000
    assert decoded["final_decision"] == "APPROVED"
    assert decoded["stage_events"] == first.stage_events
    assert decoded["extracted_invoice"] == first.extracted_invoice
    assert decoded["rule_results"] == first.rule_results
    assert workspace not in payload.decode("utf-8")
    assert "DATABASE_URL" not in payload.decode("utf-8")
    missing = make_report(repository.get_run(workspace, process_fixture(repository, workspace, "H").run_id))
    assert missing[0].startswith("clearpay_invoice_")
    candidate = json.loads(make_report(repository.get_run(
        workspace, process_fixture(repository, workspace, "E").run_id
    ))[1])
    assert [row["po_id"] for row in candidate["candidate_purchase_orders"]] == ["PO-1004", "PO-1005"]


def test_indian_formatting():
    assert money(12_345_678) == "INR 1,23,456.78"
    assert money(-101) == "INR -1.01"
    assert money(0) == "INR 0.00"


@pytest.fixture
def app_with_database(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'phase4.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("CLEARPAY_COOLDOWN_SECONDS", "0")
    app = AppTest.from_file(ROOT / "app.py").run()
    assert not app.exception
    repository = Repository(url)
    try:
        yield app, repository
    finally:
        repository.engine.dispose()


def test_workspace_reset_resume_and_history(app_with_database, monkeypatch, invoice):
    app, repository = app_with_database
    extractor = Mock(return_value=invoice)
    monkeypatch.setattr("views.process_invoice.ProviderExtractor", lambda _: extractor)
    first_workspace = app.query_params["workspace"]
    assert repository.workspace_exists(first_workspace)
    app.sidebar.radio(key="navigation").set_value("Operations Dashboard").run()
    assert any("No invoices processed yet" in item.value for item in app.info)
    app.sidebar.radio(key="navigation").set_value("Process Invoice").run()
    app.button(key="invoice_process").click().run()
    first_run, = repository.list_runs(first_workspace)
    app.sidebar.radio(key="navigation").set_value("Operations Dashboard").run()
    assert app.query_params["workspace"] == first_workspace
    assert next(metric.value for metric in app.metric if metric.label == "Total approved net") == "INR 24,500.00"
    app.text_input(key="history_search").set_value(first_run.run_id[:8]).run()
    app.selectbox(key="history_run").set_value(first_run.run_id).run()
    assert app.success[0].value == "APPROVED"
    assert app.get("download_button")
    extractor.assert_called_once()

    app.sidebar.button(key="new_workspace").click().run()
    second_workspace = app.query_params["workspace"]
    assert first_workspace != second_workspace
    assert repository.list_runs(second_workspace) == []
    assert repository.approved_net_total(second_workspace) == Decimal(0)
    assert "last_invoice_run_id" not in app.session_state
    app.sidebar.radio(key="navigation").set_value("Procurement Data").run()
    po = app.dataframe[0].value.set_index("PO ID").loc["PO-1001"]
    assert po["Remaining capacity"] == "INR 24,500.00"

    resumed = AppTest.from_file(ROOT / "app.py")
    resumed.query_params["workspace"] = first_workspace
    resumed.run()
    resumed.sidebar.radio(key="navigation").set_value("Operations Dashboard").run()
    assert resumed.session_state.workspace_id == first_workspace
    assert len(resumed.dataframe[0].value) == 1
    assert resumed.dataframe[0].value.iloc[0]["Invoice number"] == "INV-1001"
    assert not resumed.exception
    extractor.assert_called_once()


@pytest.mark.parametrize("token", ["not-a-workspace", str(uuid4())])
def test_unavailable_workspace_is_replaced(app_with_database, token):
    app, repository = app_with_database
    app.query_params["workspace"] = token
    app.run()
    assert not app.exception
    assert app.query_params["workspace"] != token
    assert repository.workspace_exists(app.query_params["workspace"])
    assert any("workspace link is unavailable" in message.value for message in app.info)


def test_controlled_ui_sequence_updates_procurement_and_candidates(app_with_database, monkeypatch):
    app, repository = app_with_database
    expected = {
        "A": Decision.APPROVED, "B": Decision.BLOCKED, "C1": Decision.APPROVED,
        "C2": Decision.BLOCKED, "D1": Decision.APPROVED, "E": Decision.MANUAL_REVIEW,
    }
    extracts = [controlled_extract(next(item for item in INVOICES if item.filename.startswith(f"{key}_")))
                for key in expected]
    extractor = Mock(side_effect=extracts)
    monkeypatch.setattr("views.process_invoice.ProviderExtractor", lambda _: extractor)
    workspace = app.session_state.workspace_id
    for index, (prefix, decision) in enumerate(expected.items(), 1):
        sample = next(path for path in SAMPLE_DIR.glob(f"{prefix}_*.pdf"))
        app.selectbox(key="invoice_sample").set_value(sample).run()
        assert extractor.call_count == index - 1
        app.button(key="invoice_process").click().run()
        assert not app.exception
        assert repository.get_run(workspace, app.session_state.last_invoice_run_id).final_decision == decision
        assert any("Persistence · Completed" in line.value for line in app.text)

    candidates = next(frame.value for frame in app.dataframe if "Ranking explanation" in frame.value.columns)
    assert list(candidates["PO"]) == ["PO-1004", "PO-1005"]
    app.sidebar.radio(key="navigation").set_value("Procurement Data").run()
    po = app.dataframe[0].value.set_index("PO ID")
    assert po.loc["PO-1002", "Remaining capacity"] == "INR 40,000.00"
    assert po.loc["PO-1002", "Approved net"] == "INR 60,000.00"
    assert po.loc["PO-1003", "Approved overage"] == "INR 200.00"
    assert po.loc["PO-1003", "Remaining capacity"] == "INR 0.00"
    assert po.loc["PO-1003", "Capacity status"] == "Exhausted"
    assert extractor.call_count == 6


def test_provider_failure_retry_records_a_new_run(app_with_database, invoice, monkeypatch):
    app, repository = app_with_database
    extractor = Mock(side_effect=[ExtractionError("Provider unavailable"), invoice])
    monkeypatch.setattr("views.process_invoice.ProviderExtractor", lambda _: extractor)
    workspace = app.session_state.workspace_id
    app.button(key="invoice_process").click().run()
    assert any("No financial approval was made" in item.value for item in app.error)
    assert any("Field validation · Skipped" in item.value for item in app.text)
    assert repository.approved_net_total(workspace) == 0
    app.sidebar.radio(key="navigation").set_value("Operations Dashboard").run()
    assert not app.exception
    assert any("No completed business decisions" in item.value for item in app.caption)
    app.sidebar.radio(key="navigation").set_value("Process Invoice").run()
    assert app.button(key="invoice_process").label == "Retry Invoice"
    app.button(key="invoice_process").click().run()
    assert {run.execution_status for run in repository.list_runs(workspace)} == {
        ExecutionStatus.FAILED, ExecutionStatus.COMPLETED,
    }


def test_session_cooldown_is_shared_across_workspaces(app_with_database, invoice, monkeypatch):
    app, repository = app_with_database
    monkeypatch.setenv("CLEARPAY_COOLDOWN_SECONDS", "60")
    extractor = Mock(return_value=invoice)
    monkeypatch.setattr("views.process_invoice.ProviderExtractor", lambda _: extractor)
    app.button(key="invoice_process").click().run()
    app.sidebar.button(key="new_workspace").click().run()
    workspace = app.session_state.workspace_id
    app.button(key="invoice_process").click().run()
    assert extractor.call_count == 1
    assert not repository.list_runs(workspace)
    assert any("seconds before processing again" in item.value for item in app.info)


def test_shared_demo_submission_limit(monkeypatch):
    from collections import deque
    from threading import Lock
    from views import process_invoice

    window = (Lock(), deque())
    clock = iter((0, 10, 60, 120, 86400))
    monkeypatch.setattr(process_invoice, "demo_request_window", lambda: window)
    monkeypatch.setattr(process_invoice, "monotonic", lambda: next(clock))
    monkeypatch.setenv("CLEARPAY_DEMO_REQUESTS_PER_MINUTE", "1")
    monkeypatch.setenv("CLEARPAY_DEMO_REQUESTS_PER_DAY", "2")
    assert process_invoice.admit_demo_request()
    assert not process_invoice.admit_demo_request()
    assert process_invoice.admit_demo_request()
    assert not process_invoice.admit_demo_request()
    assert process_invoice.admit_demo_request()
