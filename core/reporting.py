"""Read the stored evidence for a run without recomputing its decision."""
import json
import re

from core.models import WorkflowRun
from core.schemas import Stage


def rule_details(run: WorkflowRun, rule_id: str) -> dict:
    return next((rule.get("details") or {} for rule in run.rule_results
                 if rule["rule_id"] == rule_id), {})


def latest_stage_events(run: WorkflowRun) -> dict[str, dict]:
    return {event["stage"]: event for event in run.stage_events}


def extraction_metadata(run: WorkflowRun) -> dict:
    event = latest_stage_events(run).get(Stage.EXTRACTION.value, {})
    details = event.get("output_summary", {})
    return {
        **{key: details.get(key) for key in (
            "configured_primary_provider", "actual_provider", "route", "configured_model",
            "actual_model", "attempts", "error_category", "fallback_reason", "attempt_history",
        )},
        "duration_ms": details.get("extraction_elapsed_ms", event.get("duration_ms")),
        "error_details": event.get("error_details"),
    }


def make_report(run: WorkflowRun) -> tuple[str, bytes]:
    invoice_number = (run.extracted_invoice or {}).get("invoice_number")
    safe_number = re.sub(r"[^a-zA-Z0-9_-]+", "_", invoice_number or "").strip("_-")[:48]
    filename = f"clearpay_{safe_number or 'invoice'}_{run.run_id}.json"
    report = {
        "run_id": run.run_id,
        "created_at": run.created_at.isoformat(),
        "completed_at": run.completed_at.isoformat() if run.completed_at else None,
        "input_filename": run.input_filename,
        "file_hash": run.file_hash,
        "execution_status": run.execution_status.value,
        "duration_ms": run.duration_ms,
        "extracted_invoice": run.extracted_invoice,
        "matched_vendor_id": run.matched_vendor_id,
        "matched_po_id": run.matched_po_id,
        "candidate_po_ids": run.candidate_po_ids,
        "candidate_purchase_orders": rule_details(run, "po_match").get("candidates", []),
        "rule_results": run.rule_results,
        "reconciliation": {
            "capacity": rule_details(run, "po_capacity"),
            "amount": rule_details(run, "po_amount"),
        },
        "final_decision": run.final_decision.value if run.final_decision else None,
        "decision_reason": run.decision_reason,
        "recommended_action": run.recommended_next_action,
        "stage_events": run.stage_events,
        "extraction_metadata": extraction_metadata(run),
    }
    return filename, (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
