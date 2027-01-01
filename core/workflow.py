from collections.abc import Callable
from contextlib import ExitStack, contextmanager
from decimal import Decimal
from hashlib import sha256
from time import perf_counter_ns

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from core.decision import decide
from core.documents import MAX_FILE_BYTES, DocumentError, inspect_pdf
from core.extraction import ExtractionError, GeminiExtractor
from core.providers import ProviderExtractor
from core.matching import MatchResult, match_invoice
from core.models import ApprovedInvoice, WorkflowRun, utc_now
from core.money import format_paise, to_hundredths
from core.reconciliation import normalise_invoice_number, reconcile_invoice
from core.repository import Repository
from core.schemas import (
    Decision,
    ExecutionStatus,
    InvoiceExtract,
    RuleOutcome,
    RuleResult,
    Stage,
    StageEvent,
    StageStatus,
    StageSummary,
)
from core.validation import validate_invoice


StageCallback = Callable[[StageEvent], None]
InvoiceExtractor = Callable[[bytes], InvoiceExtract]


class WorkflowPersistenceError(Exception):
    """The workflow audit record could not be written."""


def elapsed_ms(started_ns: int) -> int:
    return (perf_counter_ns() - started_ns) // 1_000_000


def error_details(error: Exception) -> str:
    if isinstance(error, (DocumentError, ExtractionError)):
        return str(error)
    if isinstance(error, SQLAlchemyError):
        return "The database operation failed. Retry after the database is available."
    return "An unexpected processing error occurred. Retry the invoice or contact support."


def has_rule_failures(rules: list[RuleResult]) -> bool:
    return any(rule.outcome in (RuleOutcome.FAIL, RuleOutcome.WARNING) for rule in rules)


class StageRecorder:
    def __init__(self, callback: StageCallback | None):
        self.callback = callback
        self.events: list[StageEvent] = []
        self.persistence_started_ns: int | None = None

    def emit(self, event: StageEvent, *, publish: bool = True) -> None:
        self.events.append(event)
        if publish:
            self.publish(event)

    def publish(self, event: StageEvent) -> None:
        if self.callback is not None:
            try:
                self.callback(event)
            except Exception:
                # Progress delivery is best-effort. It cannot change the accounting result.
                pass

    @contextmanager
    def measure(self, stage: Stage, *, defer_completion: bool = False):
        started_ns = perf_counter_ns()
        if stage == Stage.PERSISTENCE:
            self.persistence_started_ns = started_ns
        self.emit(StageEvent(
            stage=stage, status=StageStatus.RUNNING, timestamp=utc_now(),
            description=f"{stage.value} started.",
        ))
        summary: StageSummary = {}
        try:
            yield summary
        except Exception as error:
            self.emit(StageEvent(
                stage=stage, status=StageStatus.FAILED, timestamp=utc_now(),
                duration_ms=elapsed_ms(started_ns), description=f"{stage.value} failed.",
                error_details=error_details(error), output_summary=summary,
            ))
            raise
        else:
            warning = summary.pop("checks_need_attention", False)
            self.emit(StageEvent(
                stage=stage, status=StageStatus.WARNING if warning else StageStatus.COMPLETED,
                timestamp=utc_now(), duration_ms=elapsed_ms(started_ns),
                description=f"{stage.value} finished.", output_summary=summary,
            ), publish=not defer_completion)

    def skip_remaining_checks(self) -> None:
        started = {event.stage for event in self.events}
        for stage in Stage:
            if stage not in started and stage != Stage.PERSISTENCE:
                self.emit(StageEvent(
                    stage=stage, status=StageStatus.SKIPPED, timestamp=utc_now(),
                    description="A prior stage failed.",
                ))

    def fail_uncommitted_persistence(self, error: Exception) -> None:
        if (
            self.persistence_started_ns is not None
            and self.events[-1].stage == Stage.PERSISTENCE
            and self.events[-1].status == StageStatus.COMPLETED
        ):
            self.events.pop()
            self.emit(StageEvent(
                stage=Stage.PERSISTENCE, status=StageStatus.FAILED, timestamp=utc_now(),
                duration_ms=elapsed_ms(self.persistence_started_ns),
                description="The persistence transaction failed.",
                error_details=error_details(error),
            ))

    def as_json(self) -> list[dict]:
        return [event.model_dump(mode="json") for event in self.events]


class WorkflowOrchestrator:
    def __init__(self, repository: Repository, extract_invoice: InvoiceExtractor):
        self.repository = repository
        self.extract_invoice = extract_invoice

    def run(
        self,
        workspace_id: str,
        filename: str,
        pdf_bytes: bytes,
        *,
        on_event: StageCallback | None = None,
    ) -> WorkflowRun:
        started_ns = perf_counter_ns()
        run = self.repository.start_run(workspace_id, filename)
        events = StageRecorder(on_event)
        try:
            with events.measure(Stage.INGESTION) as summary:
                if pdf_bytes and len(pdf_bytes) <= MAX_FILE_BYTES:
                    run.file_hash = sha256(pdf_bytes).hexdigest()
                inspected = inspect_pdf(pdf_bytes)
                summary.update(
                    pages=inspected.page_count, pages_with_text=inspected.text_pages,
                    predominantly_scanned=inspected.predominantly_scanned,
                )

            with events.measure(Stage.EXTRACTION) as summary:
                try:
                    if isinstance(self.extract_invoice, (GeminiExtractor, ProviderExtractor)):
                        invoice = self.extract_invoice(
                            pdf_bytes,
                            on_attempt=lambda details: events.emit(StageEvent(
                                stage=Stage.EXTRACTION,
                                status=StageStatus.RUNNING,
                                timestamp=utc_now(),
                                description=(
                                    f'Switching to {details["attempt_provider"].title()}…'
                                    if details.get("fallback_reason")
                                    else "Retrying with the extraction provider…"
                                    if details["attempts"] == 2
                                    else "Waiting for the extraction provider…"
                                ),
                                output_summary=details,
                            )),
                        )
                    else:
                        invoice = self.extract_invoice(pdf_bytes)
                finally:
                    details = getattr(self.extract_invoice, "details", None)
                    if isinstance(details, dict):
                        summary.update(details)
                run.extracted_invoice = invoice.model_dump(mode="json")
                summary.update(
                    invoice_number=invoice.invoice_number, vendor=invoice.vendor_name,
                    purchase_order=invoice.po_reference, warnings=len(invoice.extraction_warnings),
                )

            with events.measure(Stage.VALIDATION) as summary:
                validation = validate_invoice(invoice)
                run.rule_results = [rule.model_dump(mode="json") for rule in validation.rules]
                summary.update(
                    rules=len(validation.rules),
                    checks_need_attention=has_rule_failures(validation.rules),
                )

            with events.measure(Stage.MATCHING) as summary:
                matching = match_invoice(
                    invoice, self.repository.list_vendors(workspace_id),
                    self.repository.list_purchase_orders(workspace_id),
                    approved_net=(
                        self.repository.approved_net_by_po(workspace_id)
                        if not (invoice.po_reference or "").strip() else None
                    ),
                )
                vendor_id = matching.vendor.vendor_id if matching.vendor else None
                po_id = matching.purchase_order.po_id if matching.purchase_order else None
                run.matched_vendor_id = vendor_id
                run.matched_po_id = po_id
                run.candidate_po_ids = [row["po_id"] for row in matching.candidates]
                run.rule_results += [rule.model_dump(mode="json") for rule in matching.rules]
                summary.update(
                    vendor_id=vendor_id, purchase_order=po_id,
                    checks_need_attention=has_rule_failures(matching.rules),
                )

            with ExitStack() as transaction:
                with events.measure(Stage.RECONCILIATION) as summary:
                    session = transaction.enter_context(
                        self.repository.approval_transaction(workspace_id, po_id)
                    )
                    reconciliation, previously_approved = self.reconcile(
                        session, run, invoice, matching, validation.net_paise
                    )
                    all_rules = validation.rules + matching.rules + reconciliation
                    run.rule_results += [rule.model_dump(mode="json") for rule in reconciliation]
                    summary.update(
                        rules=len(reconciliation), previously_approved=format_paise(
                            to_hundredths(previously_approved)
                        ),
                        checks_need_attention=has_rule_failures(reconciliation),
                    )

                with events.measure(Stage.DECISION) as summary:
                    result = decide(all_rules, invoice_number=invoice.invoice_number, po_id=po_id)
                    run.execution_status = ExecutionStatus.COMPLETED
                    run.final_decision = result.decision
                    run.decision_reason = result.reason
                    run.recommended_next_action = result.next_action
                    if result.decision == Decision.APPROVED:
                        for rule in run.rule_results:
                            if rule["rule_id"] == "po_capacity":
                                details = rule["details"]
                                details["approved_after_paise"] = details["projected_paise"]
                                details["approved_overage_paise"] = max(
                                    0, details["approved_after_paise"] - details["authorised_paise"]
                                )
                                details["remaining_after_paise"] = (
                                    details["remaining_before_paise"] - details["incoming_paise"]
                                    if details["partial_billing"] else 0
                                )
                    summary["rules_evaluated"] = len(all_rules)

                self.persist(session, run, events, started_ns, invoice)
        except Exception as error:
            self.persist_failed(run, events, started_ns, error)
            return run

        events.publish(events.events[-1])
        return run

    def reconcile(
        self, session: Session, run: WorkflowRun, invoice: InvoiceExtract, matching: MatchResult,
        net_paise: int | None,
    ) -> tuple[list[RuleResult], Decimal]:
        duplicate = False
        if run.matched_vendor_id and invoice.invoice_number and invoice.invoice_number.strip():
            duplicate = self.repository.has_approved_invoice(
                session, run.workspace_id, run.matched_vendor_id,
                normalise_invoice_number(invoice.invoice_number),
            )
        prior = Decimal("0.00")
        if run.matched_po_id:
            prior = self.repository.approved_net_for_po(session, run.workspace_id, run.matched_po_id)
        return reconcile_invoice(
            matching, net_paise, invoice_number=invoice.invoice_number,
            duplicate=duplicate, previously_approved=prior,
        ), prior

    @staticmethod
    def build_ledger_entry(run: WorkflowRun, invoice: InvoiceExtract) -> ApprovedInvoice:
        if (
            not run.matched_vendor_id or not run.matched_po_id or not invoice.invoice_number
            or invoice.net_amount is None or invoice.tax_amount is None or invoice.total_amount is None
        ):
            raise WorkflowPersistenceError("The approval record is incomplete.")
        return ApprovedInvoice(
            workspace_id=run.workspace_id, run_id=run.run_id, vendor_id=run.matched_vendor_id,
            normalised_invoice_number=normalise_invoice_number(invoice.invoice_number),
            po_id=run.matched_po_id, net_amount=invoice.net_amount, tax_amount=invoice.tax_amount,
            total_amount=invoice.total_amount, currency="INR",
        )

    def persist(
        self, session: Session, run: WorkflowRun, events: StageRecorder, started_ns: int,
        invoice: InvoiceExtract | None = None,
    ) -> None:
        with events.measure(Stage.PERSISTENCE, defer_completion=True) as summary:
            run.completed_at = utc_now()
            run.duration_ms = elapsed_ms(started_ns)
            persisted = session.merge(run)
            approved = run.final_decision == Decision.APPROVED
            if approved:
                if invoice is None:
                    raise WorkflowPersistenceError("The extracted invoice is unavailable.")
                session.add(self.build_ledger_entry(run, invoice))
            session.flush()
            summary.update(audit_record=True, ledger_entry=approved)
        persisted.stage_events = run.stage_events = events.as_json()

    def persist_failed(
        self, run: WorkflowRun, events: StageRecorder, started_ns: int, error: Exception
    ) -> None:
        run.execution_status = ExecutionStatus.FAILED
        run.final_decision = None
        for rule in run.rule_results:
            details = rule.get("details", {})
            if "remaining_before_paise" in details:
                details["remaining_after_paise"] = details["remaining_before_paise"]
                details["approved_after_paise"] = details["previously_approved_paise"]
                details["approved_overage_paise"] = max(
                    0, details["approved_after_paise"] - details["authorised_paise"]
                )
        run.decision_reason = error_details(error)
        run.recommended_next_action = "Resolve the error and process the invoice again."
        events.fail_uncommitted_persistence(error)
        events.skip_remaining_checks()
        persistence_already_reported = events.persistence_started_ns is not None
        try:
            with self.repository.sessions.begin() as session:
                if persistence_already_reported:
                    run.completed_at = utc_now()
                    run.duration_ms = elapsed_ms(started_ns)
                    run.stage_events = events.as_json()
                    session.merge(run)
                else:
                    self.persist(session, run, events, started_ns)
        except SQLAlchemyError as persistence_error:
            events.fail_uncommitted_persistence(persistence_error)
            raise WorkflowPersistenceError("The failed run could not be saved.") from None
        if not persistence_already_reported:
            events.publish(events.events[-1])
