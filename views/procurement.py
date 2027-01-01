from decimal import Decimal

import streamlit as st

from core.billing import available_capacity
from core.money import to_hundredths
from core.repository import Repository
from core.schemas import PurchaseOrderStatus
from views.result import money


def show_procurement(repository: Repository, workspace_id: str) -> None:
    st.title("Procurement Data")
    st.caption("Vendor master and ledger-derived PO billing capacity for this workspace.")
    vendors = repository.list_vendors(workspace_id)
    orders = repository.list_purchase_orders(workspace_id)
    approved = repository.approved_net_by_po(workspace_id)
    names = {vendor.vendor_id: vendor.legal_name for vendor in vendors}

    st.subheader("Purchase orders")
    rows = []
    for order in orders:
        prior = to_hundredths(approved.get(order.po_id, Decimal(0)))
        authorised = to_hundredths(order.authorised_net_amount)
        available = available_capacity(order, prior)
        closed = order.status == PurchaseOrderStatus.CLOSED
        rows.append({
            "PO ID": order.po_id,
            "Vendor": names[order.vendor_id],
            "Description": order.description,
            "Currency": order.currency,
            "Authorised net": money(authorised, order.currency),
            "Approved net": money(prior, order.currency),
            "Remaining capacity": money(available, order.currency),
            "Billing policy": "Partial billing" if order.allow_partial_billing else "Full billing",
            "PO status": order.status.value.title(),
            "Capacity status": "Closed" if closed else "Available" if available else "Exhausted",
            "Utilisation": min(100.0, 100 * prior / authorised),
            "Approved overage": money(prior - authorised, order.currency) if prior > authorised else "—",
        })
    st.dataframe(
        rows, hide_index=True,
        column_order=(
            "PO ID", "Vendor", "Capacity status", "Billing policy", "Authorised net", "Approved net",
            "Remaining capacity", "Utilisation", "Approved overage", "PO status", "Currency", "Description",
        ),
        column_config={
            "PO ID": st.column_config.TextColumn(pinned=True),
            "Utilisation": st.column_config.ProgressColumn(
                "Net utilisation (%)", min_value=0, max_value=100, format="%.1f",
                help="Approved net ÷ authorised net. The visual is capped at 100%.",
            ),
        },
    )

    st.subheader("Vendor master")
    st.dataframe([{
        "Vendor ID": vendor.vendor_id,
        "Legal name": vendor.legal_name,
        "Registered aliases": ", ".join(vendor.known_aliases) or "—",
        "Status": vendor.status.value.title(),
    } for vendor in vendors], hide_index=True)
