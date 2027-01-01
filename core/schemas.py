from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


class VendorStatus(StrEnum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"


class PurchaseOrderStatus(StrEnum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"


class ExecutionStatus(StrEnum):
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class Decision(StrEnum):
    APPROVED = "APPROVED"
    MANUAL_REVIEW = "MANUAL_REVIEW"
    BLOCKED = "BLOCKED"


class RuleOutcome(StrEnum):
    PASS = "PASS"
    WARNING = "WARNING"
    FAIL = "FAIL"
    SKIPPED = "SKIPPED"


class RuleSeverity(StrEnum):
    INFO = "INFO"
    REVIEW = "REVIEW"
    BLOCKING = "BLOCKING"


class Stage(StrEnum):
    INGESTION = "Document ingestion"
    EXTRACTION = "Intelligent extraction"
    VALIDATION = "Field validation"
    MATCHING = "Vendor and PO matching"
    RECONCILIATION = "Financial reconciliation"
    DECISION = "Decision"
    PERSISTENCE = "Persistence"


class StageStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    WARNING = "WARNING"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


class LineItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    line_total: Decimal | None = None


class FieldEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field_name: str
    source_page: Annotated[int, Field(ge=1)] | None = None
    source_excerpt: str | None = None


class InvoiceExtract(BaseModel):
    model_config = ConfigDict(extra="forbid")

    invoice_number: str | None = None
    invoice_date: str | None = None
    vendor_name: str | None = None
    vendor_tax_id: str | None = None
    po_reference: str | None = None
    currency: str | None = None
    net_amount: Decimal | None = None
    tax_amount: Decimal | None = None
    total_amount: Decimal | None = None
    line_items: list[LineItem] | None = None
    extraction_warnings: list[str] = Field(default_factory=list)
    evidence: list[FieldEvidence] = Field(default_factory=list)


class RuleResult(BaseModel):
    rule_id: str
    title: str
    outcome: RuleOutcome
    severity: RuleSeverity
    expected_value: str | None = None
    observed_value: str | None = None
    explanation: str
    recommended_action: str | None = None
    details: dict = Field(default_factory=dict)


StageSummary = dict[str, str | int | bool | None | list[dict[str, str | int | bool | None]]]


class StageEvent(BaseModel):
    stage: Stage
    status: StageStatus
    timestamp: datetime
    duration_ms: Annotated[int, Field(ge=0)] | None = None
    description: str
    error_details: str | None = None
    output_summary: StageSummary = Field(default_factory=dict)
