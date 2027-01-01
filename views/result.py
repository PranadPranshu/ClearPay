import re
from decimal import Decimal, InvalidOperation

import pandas as pd
import streamlit as st

from core.models import WorkflowRun
from core.money import to_hundredths
from core.reporting import extraction_metadata, latest_stage_events, make_report, rule_details
from core.schemas import Decision, ExecutionStatus, Stage, StageEvent, StageStatus


DECISION_LABELS = {
    Decision.APPROVED: "Approved",
    Decision.MANUAL_REVIEW: "Manual review",
    Decision.BLOCKED: "Blocked",
}
DECISION_COLORS = {
    Decision.APPROVED: "#15803D",
    Decision.MANUAL_REVIEW: "#B45309",
    Decision.BLOCKED: "#DC2626",
}
RULE_STYLES = {
    "PASS": "color: #15803D; background-color: #F0FDF4",
    "WARNING": "color: #854D0E; background-color: #FEFCE8",
    "FAIL": "color: #B91C1C; background-color: #FEF2F2",
    "SKIPPED": "color: #475569; background-color: #F1F5F9",
}
MEASURES = {
    "authorised_paise": "Authorised PO net",
    "incoming_paise": "Incoming invoice net",
    "previously_approved_paise": "Previously approved net",
    "remaining_before_paise": "Capacity before processing",
    "projected_paise": "Projected cumulative billing",
    "excess_paise": "Projected amount above authorisation",
    "signed_variance_paise": "Signed variance",
    "allowed_tolerance_paise": "Allowed tolerance",
    "approved_after_paise": "Actual approved net after decision",
    "approved_overage_paise": "Actual approved amount above authorisation",
    "remaining_after_paise": "Capacity after decision",
}


def money(paise: int, currency: str = "INR") -> str:
    units, remainder = divmod(abs(paise), 100)
    digits = str(units)
    if currency == "INR" and len(digits) > 3:
        lead, tail = digits[:-3], digits[-3:]
        first = len(lead) % 2 or 2
        groups = [lead[:first], *(lead[i:i + 2] for i in range(first, len(lead), 2)), tail]
        digits = ",".join(groups)
    elif currency != "INR":
        digits = f"{units:,}"
    sign = "-" if paise < 0 else ""
    return f"{currency} {sign}{digits}.{remainder:02d}"


def invoice_money(value, currency: str | None) -> str:
    if value is None:
        return "Unavailable"
    try:
        paise = to_hundredths(Decimal(str(value)))
    except (InvalidOperation, ValueError):
        return str(value)
    return money(paise, currency) if currency else str(value)


def display_text(value: str | None) -> str:
    def replace(match):
        return invoice_money(match[1].replace(",", ""), "INR")
    return re.sub(r"\bINR (-?[\d,]+\.\d{2})(?!\d)", replace, value or "—")


def duration(ms: int | float | None) -> str:
    if ms is None:
        return "—"
    return f"{ms / 1000:,.2f} s" if ms >= 1000 else f"{ms:,.0f} ms"


def render_stage(row, event: StageEvent) -> None:
    elapsed = f" · {event.duration_ms:,} ms" if event.duration_ms is not None else ""
    with row.container():
        st.text(f"{event.stage.value} · {event.status.value.title()}{elapsed}")
        if event.stage == Stage.EXTRACTION and event.status == StageStatus.RUNNING:
            st.caption(event.description if event.output_summary else "Waiting for the extraction provider…")
        if event.error_details:
            st.caption(event.error_details)
        summary = [
            f"{key.replace('_', ' ').capitalize()} {value}"
            for key, value in event.output_summary.items() if value is not None and key != "attempt_history"
        ]
        if event.stage == Stage.EXTRACTION and (event.output_summary.get("attempts") or 0) > 1:
            summary.append("Fallback attempted" if event.output_summary.get("fallback_reason") else "Retry attempted")
        if summary:
            st.caption(" · ".join(summary))


def show_reconciliation(run: WorkflowRun) -> None:
    capacity = rule_details(run, "po_capacity")
    tolerance = rule_details(run, "po_amount")
    if capacity:
        actual = capacity.get("approved_after_paise")
        authorised = capacity.get("authorised_paise")
        partial = capacity.get("partial_billing")
        variance_rows = []
        if partial and capacity.get("incoming_paise") is not None:
            available = capacity["remaining_before_paise"]
            variance = capacity["incoming_paise"] - available
            variance_rows.append({"Measure": "Variance vs. available capacity", "Value": money(variance)})
            if available:
                percent = Decimal(variance) * 100 / available
                variance_rows.append({"Measure": "Variance vs. available capacity (%)", "Value": f"{percent:.4f}%"})
        if partial and authorised and actual is not None:
            st.progress(
                min(1.0, max(0.0, actual / authorised)),
                text=f"Committed utilisation · {money(actual)} of {money(authorised)}",
            )
        with st.container(border=True):
            st.markdown("**Purchase order reconciliation · net amounts**")
            amounts = capacity | tolerance
            st.table([
                {"Measure": label, "Value": money(amounts[key])}
                for key, label in MEASURES.items() if amounts.get(key) is not None
            ] + variance_rows + ([{"Measure": "Variance percentage", "Value": f'{tolerance["variance_percent"]}%'}]
                 if tolerance.get("variance_percent") is not None else []))
    elif run.matched_po_id:
        st.caption("Financial reconciliation details are unavailable for this run. See the rule results.")
    candidates = rule_details(run, "po_match").get("candidates", [])
    if candidates:
        st.subheader("Candidate purchase orders")
        st.info("Candidate purchase orders are suggestions. Human confirmation is required before approval.")
        st.dataframe([{
            "Rank": rank,
            "PO": row["po_id"], "Description": row["description"],
            "Authorised net": money(row["authorised_paise"]),
            "Approved net": money(row["previously_approved_paise"]),
            "Remaining capacity": money(row["remaining_paise"]),
            "Amount variance": money(row["variance_paise"]),
            "Ranking explanation": row["ranking_explanation"],
        } for rank, row in enumerate(candidates, 1)], hide_index=True)
    elif not capacity and not run.matched_po_id:
        st.caption("No matched purchase order. See the rule results for the reason.")


def show_rules(run: WorkflowRun) -> None:
    if not run.rule_results:
        st.caption("No rules were evaluated.")
        return
    order = {"FAIL": 0, "WARNING": 1, "PASS": 2, "SKIPPED": 3}
    severity = {"BLOCKING": 0, "REVIEW": 1, "INFO": 2}
    rules = sorted(run.rule_results, key=lambda r: (
        order.get(r["outcome"], 4), severity.get(r.get("severity"), 3),
    ))
    counts = {outcome: sum(rule["outcome"] == outcome for rule in rules) for outcome in order}
    st.caption(
        f'{counts["PASS"]} passed · {counts["FAIL"]} failed · '
        f'{counts["WARNING"]} warnings · {counts["SKIPPED"]} skipped'
    )
    frame = pd.DataFrame([{
        "Rule": rule["title"], "Outcome": rule["outcome"], "Severity": rule.get("severity") or "—",
        "Expected": display_text(rule.get("expected_value")), "Observed": display_text(rule.get("observed_value")),
        "Explanation": display_text(rule.get("explanation")), "Next action": rule.get("recommended_action") or "—",
    } for rule in rules])
    st.dataframe(frame.style.map(lambda value: RULE_STYLES.get(value, ""), subset=["Outcome"]), hide_index=True)
    attention = [rule for rule in rules if rule["outcome"] in ("FAIL", "WARNING")]
    if attention:
        with st.expander("Failed checks and warnings", expanded=True):
            for rule in attention:
                st.text(f'{rule["title"]} · {rule.get("severity") or "—"}')
                st.text(display_text(rule.get("explanation")))


def show_extraction(run: WorkflowRun) -> None:
    metadata = extraction_metadata(run)
    if any(value is not None for value in metadata.values()):
        st.table([{
            "Primary provider": metadata["configured_primary_provider"] or "Unavailable",
            "Result provider": metadata["actual_provider"] or "Unavailable",
            "Extraction route": metadata["route"] or "Unavailable",
            "Reported model": metadata["actual_model"] or "Unavailable",
            "Configured model": metadata["configured_model"] or "Unavailable",
            "Attempts": metadata["attempts"] if metadata["attempts"] is not None else "Unavailable",
            "Elapsed": duration(metadata["duration_ms"]),
        }])
    if metadata["fallback_reason"]:
        st.caption(f'Fallback reason · {metadata["fallback_reason"]}')
    if metadata["attempt_history"]:
        st.dataframe([{
            "Attempt": index,
            "Provider": attempt["provider"],
            "Model": attempt["actual_model"] or attempt["configured_model"] or "Unavailable",
            "Route": attempt["route"] or "Unavailable",
            "Request sent": attempt["request_sent"],
            "Elapsed": duration(attempt["duration_ms"]),
            "Error category": attempt["error_category"] or "—",
        } for index, attempt in enumerate(metadata["attempt_history"], 1)], hide_index=True)
    with st.expander("Extracted fields, line items and source evidence", expanded=True):
        st.caption("Page references and source excerpts are AI-reported.")
        if run.extracted_invoice is None:
            st.caption("No extracted invoice is available for this run.")
        else:
            invoice = run.extracted_invoice
            if invoice.get("line_items"):
                st.markdown("**Line items**")
                st.dataframe([{
                    "Description": item["description"],
                    "Quantity": item.get("quantity"),
                    "Unit price": invoice_money(item.get("unit_price"), invoice.get("currency")),
                    "Line total": invoice_money(item.get("line_total"), invoice.get("currency")),
                } for item in invoice["line_items"]], hide_index=True)
            if invoice.get("evidence"):
                st.markdown("**Source evidence**")
                st.dataframe([{
                    "Field": item["field_name"],
                    "Page": item.get("source_page"),
                    "Excerpt": item.get("source_excerpt") or "Unavailable",
                } for item in invoice["evidence"]], hide_index=True)
            for warning in invoice.get("extraction_warnings", []):
                st.warning(warning)
            st.json(invoice, expanded=False)


def show_timings(run: WorkflowRun) -> None:
    stages = latest_stage_events(run)
    if not stages:
        st.caption("No stage events were recorded.")
        return
    st.dataframe([{
        "Stage": stage,
        "Status": event["status"].title(),
        "Elapsed": duration(event.get("duration_ms")),
        "Summary": " · ".join(
            f"{key.replace('_', ' ').capitalize()} {value}"
            for key, value in event.get("output_summary", {}).items()
            if value is not None and key != "attempt_history"
        ),
        "Error": event.get("error_details") or "—",
    } for stage, event in stages.items()], hide_index=True)


def show_result(run: WorkflowRun, *, include_timings: bool = False) -> None:
    st.subheader("Invoice result")
    st.text(run.input_filename)
    st.caption(f"Run {run.run_id} · {run.created_at:%d %b %Y, %H:%M UTC} · Processing {duration(run.duration_ms)}")
    if run.execution_status == ExecutionStatus.FAILED:
        st.error("EXECUTION FAILED · No financial approval was made")
    elif run.final_decision == Decision.APPROVED:
        st.success("APPROVED")
        st.caption("Eligible for downstream payment approval.")
    elif run.final_decision == Decision.MANUAL_REVIEW:
        st.warning("MANUAL REVIEW")
    elif run.final_decision == Decision.BLOCKED:
        st.error("BLOCKED")
    else:
        st.info(f"Execution status · {run.execution_status.value.title()}")
    if run.decision_reason:
        st.text(display_text(run.decision_reason))
    if run.recommended_next_action:
        st.text(f"Next action · {run.recommended_next_action}")

    invoice = run.extracted_invoice or {}
    if invoice:
        currency = invoice.get("currency")
        with st.container(border=True):
            for column, (label, value) in zip(st.columns(3), (
                ("Invoice number", invoice.get("invoice_number")),
                ("Vendor", invoice.get("vendor_name")),
                ("Matched PO", run.matched_po_id),
            )):
                column.metric(label, value or "Unavailable")
            st.caption(f'Invoice date · {invoice.get("invoice_date") or "Unavailable"}   /   Currency · {currency or "Unavailable"}')
            for column, (label, key) in zip(st.columns(3), (
                ("Invoice net", "net_amount"), ("Tax", "tax_amount"), ("Invoice total incl. tax", "total_amount"),
            )):
                column.metric(label, invoice_money(invoice.get(key), currency))
    filename, report = make_report(run)
    st.download_button("Download reconciliation JSON", report, filename, mime="application/json", on_click="ignore")
    labels = ["Reconciliation", "Rule results", "Extraction evidence"]
    if include_timings:
        labels.append("Stage timings")
    tabs = st.tabs(labels)
    with tabs[0]:
        show_reconciliation(run)
    with tabs[1]:
        show_rules(run)
    with tabs[2]:
        show_extraction(run)
    if include_timings:
        with tabs[3]:
            show_timings(run)
