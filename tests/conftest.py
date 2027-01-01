import pytest

from core.config import SAMPLE_DIR
from core.repository import Repository
from core.schemas import InvoiceExtract


@pytest.fixture
def invoice():
    return InvoiceExtract(
        invoice_number="INV-1001", invoice_date="2026-12-15",
        vendor_name="ABC Office Supplies", vendor_tax_id="DEMO-TAX-ABC-001",
        po_reference="PO-1001", currency="INR", net_amount="24500",
        tax_amount="4410", total_amount="28910",
    )


@pytest.fixture
def happy_pdf():
    return (SAMPLE_DIR / "A_happy_path.pdf").read_bytes()


@pytest.fixture
def demo_workspace(tmp_path):
    repository = Repository(f"sqlite:///{tmp_path / 'workflow.db'}")
    repository.initialize()
    try:
        yield repository, repository.create_workspace()
    finally:
        repository.engine.dispose()
