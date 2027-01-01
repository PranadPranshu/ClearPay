from collections import Counter, defaultdict
from statistics import mean

import altair as alt
import streamlit as st

from core.models import WorkflowRun
from core.reporting import latest_stage_events
from core.repository import Repository
from core.schemas import Decision, ExecutionStatus, Stage
from core.money import to_hundredths
from views.result import DECISION_COLORS, DECISION_LABELS, duration, invoice_money, money, show_result


ALL = "All"
NO_DECISION = "No business decision"
MISSING_VENDOR = "Unidentified vendor"


def decision_label(run: WorkflowRun) -> str:
    return DECISION_LABELS.get(run.final_decision, NO_DECISION)


def vendor_label(run: WorkflowRun) -> str:
    return (run.extracted_invoice or {}).get("vendor_name") or MISSING_VENDOR


def dashboard_metrics(runs: list[WorkflowRun]) -> dict:
    decisions = Counter(
        run.final_decision for run in runs
        if run.execution_status == ExecutionStatus.COMPLETED and run.final_decision is not None
    )
    completed = sum(decisions.values())
    samples = [
        run.duration_ms for run in runs if run.duration_ms is not None
        and run.execution_status in (ExecutionStatus.COMPLETED, ExecutionStatus.FAILED)
    ]
    return {
        "total": len(runs),
        "completed": completed,
        "decisions": decisions,
        "failed": sum(run.execution_status == ExecutionStatus.FAILED for run in runs),
        "approval_rate": decisions[Decision.APPROVED] / completed if completed else None,
        "average_ms": mean(samples) if samples else None,
    }


def filter_runs(runs, *, decision=ALL, status=ALL, vendor=ALL, search="") -> list[WorkflowRun]:
    query = search.casefold().strip()
    return [
        run for run in runs if (decision == ALL or decision_label(run) == decision)
        and (status == ALL or run.execution_status.value == status)
        and (vendor == ALL or vendor_label(run) == vendor)
        and (not query or query in run.run_id.casefold()
             or query in str((run.extracted_invoice or {}).get("invoice_number") or "").casefold())
    ]


def show_metrics(metrics: dict, approved_paise: int) -> None:
    counts = metrics["decisions"]
    rate = metrics["approval_rate"]
    for group in (
        (("Total workflow runs", metrics["total"], None),
         ("Completed decision runs", metrics["completed"], None),
         ("Failed executions", metrics["failed"], None)),
        (("Approved", counts[Decision.APPROVED], None),
         ("Manual review", counts[Decision.MANUAL_REVIEW], None),
         ("Blocked", counts[Decision.BLOCKED], None)),
        (("Straight-through approval", f"{rate:.1%}" if rate is not None else "—",
          "Approved runs divided by all completed business-decision runs."),
         ("Total approved net", money(approved_paise), "Net amounts in the approved invoice ledger."),
         ("Average processing time", duration(metrics["average_ms"]),
          "Completed and failed runs with recorded durations.")),
    ):
        for column, (label, value, help_text) in zip(st.columns(3), group):
            column.metric(label, value, help=help_text, border=True)


def show_charts(runs: list[WorkflowRun], metrics: dict) -> None:
    decisions, timings = st.columns(2)
    with decisions:
        with st.container(border=True):
            st.markdown("**Decision distribution**")
            if metrics["completed"]:
                labels = list(DECISION_LABELS.values())
                rows = [{"Decision": label, "Runs": metrics["decisions"][decision]}
                        for decision, label in DECISION_LABELS.items()]
                chart = alt.Chart(alt.Data(values=rows)).mark_bar(size=23, cornerRadiusEnd=4).encode(
                    x=alt.X("Runs:Q", axis=alt.Axis(tickMinStep=1)),
                    y=alt.Y("Decision:N", sort=labels, title=None),
                    color=alt.Color("Decision:N", legend=None, scale=alt.Scale(
                        domain=labels, range=list(DECISION_COLORS.values()),
                    )),
                    tooltip=["Decision:N", "Runs:Q"],
                ).properties(height=184)
                st.altair_chart(chart, width="stretch")
            else:
                st.caption("No completed business decisions.")
    with timings:
        with st.container(border=True):
            st.markdown("**Average stage latency**")
            samples = defaultdict(list)
            for run in runs:
                for stage, item in latest_stage_events(run).items():
                    if item.get("duration_ms") is not None:
                        samples[stage].append(item["duration_ms"])
            if samples:
                rows = [
                    {"Stage": stage.value, "Seconds": mean(samples[stage.value]) / 1000,
                     "Samples": len(samples[stage.value])}
                    for stage in Stage if samples[stage.value]
                ]
                chart = alt.Chart(alt.Data(values=rows)).mark_bar(
                    size=14, cornerRadiusEnd=4, color="#0F766E",
                ).encode(
                    x=alt.X("Seconds:Q", title="Seconds"),
                    y=alt.Y("Stage:N", sort=[stage.value for stage in Stage], title=None),
                    tooltip=["Stage:N", alt.Tooltip("Seconds:Q", format=".3f"), "Samples:Q"],
                ).properties(height=184)
                st.altair_chart(chart, width="stretch")
            else:
                st.caption("No recorded stage timings.")


def show_history(repository: Repository, workspace_id: str, runs: list[WorkflowRun]) -> None:
    st.subheader("Run history")
    decision_col, status_col, vendor_col, search_col = st.columns(4)
    decision = decision_col.selectbox("Decision", [ALL, *DECISION_LABELS.values(), NO_DECISION],
                                      key="history_decision")
    status = status_col.selectbox("Execution status", [ALL, *(value.value for value in ExecutionStatus)],
                                  key="history_status")
    vendor = vendor_col.selectbox("Vendor", [ALL, *sorted({vendor_label(run) for run in runs})],
                                  key="history_vendor")
    search = search_col.text_input("Invoice number or run ID", key="history_search")
    filtered = filter_runs(runs, decision=decision, status=status, vendor=vendor, search=search)
    if not filtered:
        st.caption("No runs match these filters.")
        return
    rows = []
    for run in filtered:
        invoice = run.extracted_invoice or {}
        rows.append({
            "Timestamp (UTC)": run.created_at.strftime("%Y-%m-%d %H:%M:%S"),
            "Invoice number": invoice.get("invoice_number") or "—",
            "Vendor": vendor_label(run), "Matched PO": run.matched_po_id or "—",
            "Invoice net": invoice_money(invoice.get("net_amount"), invoice.get("currency")),
            "Execution status": run.execution_status.value.title(),
            "Business decision": decision_label(run), "Processing duration": duration(run.duration_ms),
        })
    st.dataframe(rows, hide_index=True)
    by_id = {run.run_id: run for run in filtered}

    def run_label(run_id: str) -> str:
        run = by_id[run_id]
        label = (run.extracted_invoice or {}).get("invoice_number") or run.input_filename
        return f"{run.created_at:%d %b %H:%M:%S} · {label} · {run.run_id[:8]}"

    run_id = st.selectbox(
        "Inspect a recorded run", by_id, index=None, format_func=run_label, key="history_run",
        placeholder="Select a run",
    )
    if run_id is not None:
        run = repository.get_run(workspace_id, run_id)
        if run is not None:
            show_result(run, include_timings=True)


def show_dashboard(repository: Repository, workspace_id: str) -> None:
    st.title("Operations Dashboard")
    st.caption("Invoice decisions and processing performance for this workspace.")
    runs = repository.list_runs(workspace_id)
    metrics = dashboard_metrics(runs)
    approved = to_hundredths(repository.approved_net_total(workspace_id))
    show_metrics(metrics, approved)
    if not runs:
        st.info("No invoices processed yet. Use Process Invoice to create the first run.")
        return
    show_charts(runs, metrics)
    show_history(repository, workspace_id, runs)
