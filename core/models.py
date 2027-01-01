from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

from core.money import to_hundredths
from core.schemas import Decision, ExecutionStatus, PurchaseOrderStatus, VendorStatus


class Hundredths(TypeDecorator):
    """Persist Decimal values as integer hundredths, including on SQLite."""

    impl = BigInteger
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return to_hundredths(value) if value is not None else None

    def process_result_value(self, value, dialect):
        return Decimal(value).scaleb(-2) if value is not None else None


class UTCTimestamp(TypeDecorator):
    """Return aware UTC timestamps from both supported database dialects."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.utcoffset() is None:
            raise ValueError("Expected a timezone-aware timestamp")
        return value.astimezone(UTC)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def utc_now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class Workspace(Base):
    __tablename__ = "workspaces"

    workspace_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UTCTimestamp(), default=utc_now)


class Vendor(Base):
    __tablename__ = "vendors"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.workspace_id"), primary_key=True
    )
    vendor_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    legal_name: Mapped[str]
    known_aliases: Mapped[list[str]] = mapped_column(JSON)
    tax_registration_id: Mapped[str | None]
    status: Mapped[VendorStatus] = mapped_column(
        Enum(VendorStatus, native_enum=False, create_constraint=True)
    )


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "vendor_id"], ["vendors.workspace_id", "vendors.vendor_id"]
        ),
        UniqueConstraint("workspace_id", "po_id", "vendor_id"),
        CheckConstraint("authorised_net_amount > 0"),
        CheckConstraint("tolerance_percentage >= 0 AND tolerance_absolute_cap >= 0"),
    )

    workspace_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    po_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    vendor_id: Mapped[str] = mapped_column(String(32))
    description: Mapped[str]
    currency: Mapped[str] = mapped_column(String(3))
    authorised_net_amount: Mapped[Decimal] = mapped_column(Hundredths())
    issue_date: Mapped[date]
    status: Mapped[PurchaseOrderStatus] = mapped_column(
        Enum(PurchaseOrderStatus, native_enum=False, create_constraint=True)
    )
    allow_partial_billing: Mapped[bool]
    tolerance_percentage: Mapped[Decimal] = mapped_column(Hundredths())
    tolerance_absolute_cap: Mapped[Decimal] = mapped_column(Hundredths())


class WorkflowRun(Base):
    __tablename__ = "workflow_runs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "matched_vendor_id"], ["vendors.workspace_id", "vendors.vendor_id"]
        ),
        ForeignKeyConstraint(
            ["workspace_id", "matched_po_id"],
            ["purchase_orders.workspace_id", "purchase_orders.po_id"],
        ),
        Index("ix_workflow_runs_workspace_created", "workspace_id", "created_at"),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.workspace_id"), primary_key=True
    )
    run_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    input_filename: Mapped[str]
    file_hash: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCTimestamp(), default=utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(UTCTimestamp())
    duration_ms: Mapped[int | None]
    execution_status: Mapped[ExecutionStatus] = mapped_column(
        Enum(ExecutionStatus, native_enum=False, create_constraint=True),
        default=ExecutionStatus.RUNNING,
    )
    extracted_invoice: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    matched_vendor_id: Mapped[str | None] = mapped_column(String(32))
    matched_po_id: Mapped[str | None] = mapped_column(String(32))
    candidate_po_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    rule_results: Mapped[list[dict]] = mapped_column(JSON, default=list)
    stage_events: Mapped[list[dict]] = mapped_column(JSON, default=list)
    final_decision: Mapped[Decision | None] = mapped_column(
        Enum(Decision, native_enum=False, create_constraint=True)
    )
    decision_reason: Mapped[str | None]
    recommended_next_action: Mapped[str | None]


class ApprovedInvoice(Base):
    __tablename__ = "approved_invoices"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "run_id"], ["workflow_runs.workspace_id", "workflow_runs.run_id"]
        ),
        ForeignKeyConstraint(
            ["workspace_id", "po_id", "vendor_id"],
            [
                "purchase_orders.workspace_id",
                "purchase_orders.po_id",
                "purchase_orders.vendor_id",
            ],
        ),
        UniqueConstraint(
            "workspace_id", "vendor_id", "normalised_invoice_number",
            name="uq_approved_invoice_vendor_number",
        ),
        Index("ix_approved_invoices_workspace_po", "workspace_id", "po_id"),
        CheckConstraint("net_amount > 0 AND tax_amount >= 0 AND total_amount > 0"),
    )

    workspace_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    vendor_id: Mapped[str] = mapped_column(String(32))
    normalised_invoice_number: Mapped[str]
    po_id: Mapped[str] = mapped_column(String(32))
    net_amount: Mapped[Decimal] = mapped_column(Hundredths())
    tax_amount: Mapped[Decimal] = mapped_column(Hundredths())
    total_amount: Mapped[Decimal] = mapped_column(Hundredths())
    currency: Mapped[str] = mapped_column(String(3))
    approved_at: Mapped[datetime] = mapped_column(UTCTimestamp(), default=utc_now)
