from core.models import PurchaseOrder
from core.money import to_hundredths
from core.schemas import PurchaseOrderStatus


def available_capacity(po: PurchaseOrder, approved_paise: int) -> int:
    if po.status != PurchaseOrderStatus.OPEN or (approved_paise and not po.allow_partial_billing):
        return 0
    return max(0, to_hundredths(po.authorised_net_amount) - approved_paise)


def allowed_tolerance(po: PurchaseOrder, authorised_paise: int) -> int:
    # Rates are hundredths of a percentage point. Floor the allowance to whole paise.
    rate_basis_points = to_hundredths(po.tolerance_percentage)
    return min(authorised_paise * rate_basis_points // 10_000,
               to_hundredths(po.tolerance_absolute_cap))
