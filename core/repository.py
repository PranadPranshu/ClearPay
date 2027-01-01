from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import URL, create_engine, event, func, select
from sqlalchemy.orm import Session, sessionmaker

from core.config import DATA_DIR
from core.models import ApprovedInvoice, Base, PurchaseOrder, Vendor, WorkflowRun, Workspace
from core.procurement import read_purchase_orders, read_vendors


class Repository:
    def __init__(self, database_url: URL | str):
        self.engine = create_engine(database_url, hide_parameters=True)
        if self.engine.dialect.name == "sqlite":
            event.listen(self.engine, "connect", self._enable_sqlite_foreign_keys)
        self.sessions = sessionmaker(self.engine, expire_on_commit=False)

    @staticmethod
    def _enable_sqlite_foreign_keys(connection, _record):
        cursor = connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
        finally:
            cursor.close()

    def initialize(self) -> None:
        Base.metadata.create_all(self.engine)

    def create_workspace(self, data_dir: Path = DATA_DIR) -> str:
        workspace_id = str(uuid4())
        vendors = read_vendors(data_dir / "vendors.csv", workspace_id)
        purchase_orders = read_purchase_orders(data_dir / "purchase_orders.csv", workspace_id)
        with self.sessions.begin() as session:
            session.add(Workspace(workspace_id=workspace_id))
            session.flush()
            session.add_all(vendors)
            session.flush()
            session.add_all(purchase_orders)
        return workspace_id

    def list_vendors(self, workspace_id: str) -> list[Vendor]:
        with self.sessions() as session:
            query = select(Vendor).where(Vendor.workspace_id == workspace_id)
            return list(session.scalars(query.order_by(Vendor.vendor_id)))

    def list_purchase_orders(self, workspace_id: str) -> list[PurchaseOrder]:
        with self.sessions() as session:
            query = select(PurchaseOrder).where(PurchaseOrder.workspace_id == workspace_id)
            return list(session.scalars(query.order_by(PurchaseOrder.po_id)))

    def list_runs(self, workspace_id: str) -> list[WorkflowRun]:
        with self.sessions() as session:
            query = select(WorkflowRun).where(WorkflowRun.workspace_id == workspace_id)
            return list(session.scalars(query.order_by(WorkflowRun.created_at.desc(), WorkflowRun.run_id)))

    def workspace_exists(self, token: str) -> bool:
        if len(token) != 36:
            return False
        try:
            workspace_id = UUID(token)
        except ValueError:
            return False
        if workspace_id.version != 4 or str(workspace_id) != token:
            return False
        with self.sessions() as session:
            return session.get(Workspace, token) is not None

    def get_run(self, workspace_id: str, run_id: str) -> WorkflowRun | None:
        with self.sessions() as session:
            return session.get(WorkflowRun, (workspace_id, run_id))

    def approved_net_total(self, workspace_id: str) -> Decimal:
        with self.sessions() as session:
            query = select(func.sum(ApprovedInvoice.net_amount)).where(
                ApprovedInvoice.workspace_id == workspace_id
            )
            return session.scalar(query) or Decimal("0.00")

    def start_run(self, workspace_id: str, filename: str) -> WorkflowRun:
        run = WorkflowRun(workspace_id=workspace_id, run_id=str(uuid4()), input_filename=filename)
        with self.sessions.begin() as session:
            session.add(run)
        return run

    @contextmanager
    def approval_transaction(self, workspace_id: str, po_id: str | None):
        with self.sessions.begin() as session:
            if self.engine.dialect.name == "sqlite":
                # Lock before reading the ledger so two approvers cannot use the same snapshot.
                session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            elif po_id is not None:
                session.get(PurchaseOrder, (workspace_id, po_id), with_for_update=True)
            yield session

    def has_approved_invoice(
        self, session: Session, workspace_id: str, vendor_id: str, invoice_number: str
    ) -> bool:
        query = select(ApprovedInvoice.run_id).where(
            ApprovedInvoice.workspace_id == workspace_id,
            ApprovedInvoice.vendor_id == vendor_id,
            ApprovedInvoice.normalised_invoice_number == invoice_number,
        )
        return session.scalar(query) is not None

    def approved_net_for_po(
        self, session: Session, workspace_id: str, po_id: str
    ) -> Decimal:
        query = select(func.sum(ApprovedInvoice.net_amount)).where(
            ApprovedInvoice.workspace_id == workspace_id, ApprovedInvoice.po_id == po_id
        )
        return session.scalar(query) or Decimal("0.00")

    def approved_net_by_po(self, workspace_id: str) -> dict[str, Decimal]:
        with self.sessions() as session:
            query = (
                select(ApprovedInvoice.po_id, func.sum(ApprovedInvoice.net_amount))
                .where(ApprovedInvoice.workspace_id == workspace_id)
                .group_by(ApprovedInvoice.po_id)
            )
            return {po_id: net for po_id, net in session.execute(query)}
