"""Benchmark real Groq extraction against the bundled synthetic invoices."""
import argparse
import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep

from core.config import SAMPLE_DIR, Settings
from core.providers import ProviderExtractor
from core.reporting import extraction_metadata
from core.repository import Repository
from core.schemas import Decision, InvoiceExtract
from core.workflow import WorkflowOrchestrator
from scripts.generate_sample_invoices import INVOICES
from scripts.replay_scenarios import controlled_extract


EXPECTED = {
    "A": Decision.APPROVED, "B": Decision.BLOCKED, "C1": Decision.APPROVED,
    "C2": Decision.BLOCKED, "F": Decision.APPROVED, "H": Decision.MANUAL_REVIEW,
    "I": Decision.MANUAL_REVIEW,
}
FIELDS = (
    "invoice_number", "invoice_date", "vendor_name", "vendor_tax_id", "po_reference",
    "currency", "net_amount", "tax_amount", "total_amount",
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--priority", action="store_true", help="Run only A, F, H and I.")
    parser.add_argument("--pause", type=int, default=12, help="Seconds between requests.")
    args = parser.parse_args()
    if not 0 <= args.pause <= 60:
        parser.error("--pause must be between 0 and 60 seconds.")

    settings = Settings.load_local()
    if not settings.groq_api_key:
        raise SystemExit("Live benchmark blocked: GROQ_API_KEY is unset.")
    settings = replace(settings, extraction_provider="groq", fallback_provider=None)
    by_case = {fixture.filename.split("_")[0]: fixture for fixture in INVOICES}
    cases = ["A", "F", "H", "I"] if args.priority else [*EXPECTED, "A"]

    with TemporaryDirectory(prefix="clearpay-groq-") as folder:
        repository = Repository(f"sqlite:///{Path(folder) / 'benchmark.db'}")
        try:
            repository.initialize()
            workspace_id = repository.create_workspace()
            for index, case in enumerate(cases):
                if index:
                    sleep(args.pause)
                    if case == "A":
                        workspace_id = repository.create_workspace()
                fixture = by_case[case]
                expected_fields = controlled_extract(fixture)
                before = repository.approved_net_by_po(workspace_id)
                run = WorkflowOrchestrator(repository, ProviderExtractor(settings)).run(
                    workspace_id, fixture.filename, (SAMPLE_DIR / fixture.filename).read_bytes(),
                )
                metadata = extraction_metadata(run)
                actual_fields = run.extracted_invoice
                if actual_fields is not None:
                    extracted = InvoiceExtract.model_validate(actual_fields)
                    field_matches = {
                        name: getattr(extracted, name) == getattr(expected_fields, name)
                        for name in FIELDS
                    }
                else:
                    field_matches = None
                print(json.dumps({
                    "case": case, "file": fixture.filename, "repeat": case == "A" and bool(index),
                    "execution_status": run.execution_status,
                    "expected_decision": EXPECTED[case], "decision": run.final_decision,
                    "decision_reason": run.decision_reason, "extraction": metadata,
                    "fields": {key: actual_fields.get(key) for key in FIELDS} if actual_fields else None,
                    "fields_match_fixture": field_matches,
                    "ledger_before": before, "ledger_after": repository.approved_net_by_po(workspace_id),
                }, default=str), flush=True)
                if metadata["error_category"] in {"configuration", "http_400", "http_401", "http_403", "http_404", "http_429"}:
                    raise SystemExit("Stopped benchmark after an access, model, or quota error.")
        finally:
            repository.engine.dispose()


if __name__ == "__main__":
    main()
