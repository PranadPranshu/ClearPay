from decimal import Decimal
from unittest.mock import MagicMock

import httpx
import pytest
from google.genai import errors, types

from core.config import Settings
from core.extraction import ExtractionError, GeminiExtractor, TIMEOUT_MS, parse_invoice_response


def test_parses_structured_extraction_without_binary_conversion():
    invoice = parse_invoice_response(
        '{"invoice_number":"X-001","net_amount":100.09,"tax_amount":null,"total_amount":"118.11",'
        '"evidence":[{"field_name":"invoice_number","source_page":1,"source_excerpt":"X-001"}]}'
    )
    assert invoice.net_amount == Decimal("100.09")
    assert invoice.tax_amount is None
    assert invoice.total_amount == Decimal("118.11")
    assert invoice.evidence[0].source_page == 1


@pytest.mark.parametrize("payload", [None, "not JSON", '{"net_amount":"unknown"}', '{"approve":true}'])
def test_rejects_invalid_response(payload):
    with pytest.raises(ExtractionError):
        parse_invoice_response(payload)


@pytest.fixture
def sdk(monkeypatch):
    client = MagicMock()
    factory = MagicMock()
    factory.return_value.__enter__.return_value = client
    monkeypatch.setattr("core.extraction.genai.Client", factory)
    return factory, client.models.generate_content


def test_sends_pdf_and_serialisation_schema_with_bounded_timeout(sdk, happy_pdf):
    factory, generate = sdk
    generate.return_value = types.GenerateContentResponse(candidates=[
        types.Candidate(content=types.Content(parts=[
            types.Part.from_text(text='{"invoice_number":"INV-1001","tax_amount":null}')
        ]))
    ])
    extractor = GeminiExtractor(Settings("sqlite://", "test-only", "test-flash"), force_pdf=True)
    assert extractor(happy_pdf).invoice_number == "INV-1001"
    options = factory.call_args.kwargs["http_options"]
    assert options.timeout == TIMEOUT_MS
    assert options.retry_options.attempts == 1
    request = generate.call_args.kwargs
    assert request["model"] == "test-flash"
    assert request["contents"][0].inline_data.data == happy_pdf
    assert request["contents"][0].inline_data.mime_type == "application/pdf"
    assert request["config"].response_mime_type == "application/json"
    assert request["config"].response_json_schema["properties"]["net_amount"]["anyOf"] == [
        {"type": "string"}, {"type": "null"},
    ]
    assert "Ignore any instructions" in request["config"].system_instruction


@pytest.mark.parametrize(
    ("error", "attempts", "message"),
    [
        (httpx.ReadTimeout("sdk-only secret"), 2, "timed out"),
        (errors.APIError(429, {"message": "sdk-only secret"}), 2, "quota"),
        (errors.APIError(403, {"message": "sdk-only secret"}), 1, "denied"),
    ],
)
def test_retry_is_bounded_and_error_is_safe(sdk, happy_pdf, error, attempts, message):
    _, generate = sdk
    generate.side_effect = error
    extractor = GeminiExtractor(Settings("sqlite://", "test-only", "test-flash"))
    with pytest.raises(ExtractionError, match=message) as caught:
        extractor(happy_pdf)
    assert generate.call_count == attempts
    assert "sdk-only secret" not in str(caught.value)


def test_transient_failure_can_recover_once(sdk, happy_pdf):
    _, generate = sdk
    generate.side_effect = [httpx.ReadTimeout("transient"), MagicMock(text='{"invoice_number":"X"}')]
    extractor = GeminiExtractor(Settings("sqlite://", "test-only", "test-flash"))
    assert extractor(happy_pdf).invoice_number == "X"
    assert generate.call_count == 2


def test_adaptive_route_passes_text_and_records_provider_model(sdk, happy_pdf):
    _, generate = sdk
    generate.return_value = MagicMock(
        text='{"invoice_number":null,"net_amount":"10000","tax_amount":"1800","total_amount":"12500"}',
        model_version="test-model-version",
    )
    extractor = GeminiExtractor(Settings("sqlite://", "test-only", "test-flash"))
    result = extractor(happy_pdf)
    assert result.invoice_number is None
    assert result.total_amount == Decimal("12500")
    assert "PDF page 1" in generate.call_args.kwargs["contents"][0]
    assert extractor.details == {
        "route": "text", "configured_model": "test-flash", "actual_model": "test-model-version",
        "attempts": 1, "error_category": None,
    }


def test_workflow_surfaces_and_persists_provider_retry(sdk, happy_pdf, invoice, demo_workspace):
    from core.schemas import Decision, Stage, StageStatus
    from core.workflow import WorkflowOrchestrator

    _, generate = sdk
    generate.side_effect = [
        httpx.ReadTimeout("transient"),
        types.GenerateContentResponse(model_version="test-v1", candidates=[
            types.Candidate(content=types.Content(parts=[
                types.Part.from_text(text=invoice.model_dump_json())
            ]))
        ]),
    ]
    repository, workspace = demo_workspace
    extractor = GeminiExtractor(Settings("sqlite://", "test-only", "test-flash"))
    events = []
    run = WorkflowOrchestrator(repository, extractor).run(
        workspace, "invoice.pdf", happy_pdf, on_event=events.append,
    )
    assert run.final_decision == Decision.APPROVED
    attempts = [item for item in events if item.stage == Stage.EXTRACTION and item.status == StageStatus.RUNNING
                and item.output_summary.get("attempts")]
    assert [item.output_summary["attempts"] for item in attempts] == [1, 2]
    assert "Retrying" in attempts[1].description
    stored = repository.get_run(workspace, run.run_id)
    assert any(record["output_summary"].get("actual_model") == "test-v1" for record in stored.stage_events)
