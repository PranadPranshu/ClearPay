from datetime import date
from decimal import Decimal
from pathlib import Path

import pandas as pd

from core.models import PurchaseOrder, Vendor
from core.schemas import PurchaseOrderStatus, VendorStatus


def read_vendors(path: Path, workspace_id: str) -> list[Vendor]:
    rows = pd.read_csv(path, dtype=str, keep_default_na=False)
    return [
        Vendor(
            workspace_id=workspace_id,
            vendor_id=row.vendor_id,
            legal_name=row.legal_name,
            known_aliases=row.known_aliases.split("|") if row.known_aliases else [],
            tax_registration_id=row.tax_registration_id or None,
            status=VendorStatus(row.status),
        )
        for row in rows.itertuples(index=False)
    ]


def read_purchase_orders(path: Path, workspace_id: str) -> list[PurchaseOrder]:
    rows = pd.read_csv(path, dtype=str, keep_default_na=False)
    return [
        PurchaseOrder(
            workspace_id=workspace_id,
            po_id=row.po_id,
            vendor_id=row.vendor_id,
            description=row.description,
            currency=row.currency,
            authorised_net_amount=Decimal(row.authorised_net_amount),
            issue_date=date.fromisoformat(row.issue_date),
            status=PurchaseOrderStatus(row.status),
            allow_partial_billing={"true": True, "false": False}[row.allow_partial_billing],
            tolerance_percentage=Decimal(row.tolerance_percentage),
            tolerance_absolute_cap=Decimal(row.tolerance_absolute_cap),
        )
        for row in rows.itertuples(index=False)
    ]
