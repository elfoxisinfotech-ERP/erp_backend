from uuid import UUID

from fastapi import APIRouter, File, HTTPException, UploadFile, status

from app.api.db_dependency import PGSessionDep
from app.api.dependencies import (
    AttachmentServiceDep,
    CurrentUserDep,
    PurchaseFlowServiceDep,
    PurchaseOrderServiceDep,
    RawMaterialServiceDep,
    assert_tab_permission,
)
from app.api.routes.user.user_model import Role
from app.api.routes.invoice.invoice_schemas import PaymentCreate
from app.api.routes.purchase_order.purchase_order_model import PurchasePayment
from app.api.security.permissions import (
    APPROVE_JOBS,
    MANAGE_PURCHASING,
    VIEW_ASSIGNED_WORK,
    VIEW_FINANCIALS,
    can_see_prices,
    forbid,
    role_has,
)
from app.api.routes.raw_material.raw_material_schemas import RawMaterialCreate, RawMaterialRead
from app.api.routes.purchase_order.purchase_order_schemas import (
    ReceiptInspect,
    PurchaseOrderProductCreate,
    PurchaseOrderProductRead,
    PurchaseOrderProductUpdate,
    PurchaseOrderRawMaterialCreate,
    PurchaseOrderRawMaterialRead,
    PurchaseOrderRawMaterialUpdate,
    PurchaseOrderUpdate,
)
from app.api.schemas.pagination import PaginatedResponse, PaginationDep

router = APIRouter(tags=["purchase orders"])


@router.post(
    "/purchase-orders/items",
    response_model=RawMaterialRead,
    status_code=status.HTTP_201_CREATED,
    response_model_exclude_none=True,
)
async def create_purchase_item(
    data: RawMaterialCreate,
    service: RawMaterialServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> RawMaterialRead:
    role_name = await _purchase_role(session, user, "edit")
    return await service.create_material(data, show_prices=can_see_prices(role_name))


@router.get(
    "/purchase-orders/raw-materials",
    response_model=PaginatedResponse[PurchaseOrderRawMaterialRead],
)
async def list_material_orders(
    service: PurchaseOrderServiceDep,
    pagination: PaginationDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> PaginatedResponse[PurchaseOrderRawMaterialRead]:
    await _purchase_role(session, user)
    return await service.list_material_orders(pagination)


@router.post(
    "/purchase-orders/raw-materials",
    response_model=PurchaseOrderRawMaterialRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_material_order(
    data: PurchaseOrderRawMaterialCreate,
    service: PurchaseOrderServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> PurchaseOrderRawMaterialRead:
    await _purchase_role(session, user, "edit")
    return await service.create_material_order(data)


@router.get(
    "/purchase-orders/raw-materials/{order_id}",
    response_model=PurchaseOrderRawMaterialRead,
)
async def get_material_order(
    order_id: UUID,
    service: PurchaseOrderServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> PurchaseOrderRawMaterialRead:
    await _purchase_role(session, user)
    return await service.get_material_order(order_id)


@router.patch(
    "/purchase-orders/raw-materials/{order_id}",
    response_model=PurchaseOrderRawMaterialRead,
)
async def update_material_order(
    order_id: UUID,
    data: PurchaseOrderRawMaterialUpdate,
    service: PurchaseOrderServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> PurchaseOrderRawMaterialRead:
    await _purchase_role(session, user, "edit")
    return await service.update_material_order(order_id, data)


@router.delete(
    "/purchase-orders/raw-materials/{order_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_material_order(
    order_id: UUID,
    service: PurchaseOrderServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> None:
    await _purchase_role(session, user, "edit")
    await service.delete_material_order(order_id)


@router.get(
    "/purchase-orders/products",
    response_model=PaginatedResponse[PurchaseOrderProductRead],
)
async def list_product_orders(
    service: PurchaseOrderServiceDep,
    pagination: PaginationDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> PaginatedResponse[PurchaseOrderProductRead]:
    await _purchase_role(session, user)
    return await service.list_product_orders(pagination)


@router.post(
    "/purchase-orders/products",
    response_model=PurchaseOrderProductRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_product_order(
    data: PurchaseOrderProductCreate,
    service: PurchaseOrderServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> PurchaseOrderProductRead:
    await _purchase_role(session, user, "edit")
    return await service.create_product_order(data)


@router.get(
    "/purchase-orders/products/{order_id}",
    response_model=PurchaseOrderProductRead,
)
async def get_product_order(
    order_id: UUID,
    service: PurchaseOrderServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> PurchaseOrderProductRead:
    await _purchase_role(session, user)
    return await service.get_product_order(order_id)


@router.patch(
    "/purchase-orders/products/{order_id}",
    response_model=PurchaseOrderProductRead,
)
async def update_product_order(
    order_id: UUID,
    data: PurchaseOrderProductUpdate,
    service: PurchaseOrderServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> PurchaseOrderProductRead:
    await _purchase_role(session, user, "edit")
    return await service.update_product_order(order_id, data)


@router.delete(
    "/purchase-orders/products/{order_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_product_order(
    order_id: UUID,
    service: PurchaseOrderServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> None:
    await _purchase_role(session, user, "edit")
    await service.delete_product_order(order_id)


async def _purchase_role(session: PGSessionDep, user: CurrentUserDep, mode: str = "view") -> str:
    return await assert_tab_permission(session, user, "purchases", "edit" if mode == "edit" else "view")


@router.get("/purchase-orders")
async def list_purchase_orders(
    service: PurchaseFlowServiceDep, session: PGSessionDep, user: CurrentUserDep
) -> list[dict]:
    name = await _purchase_role(session, user)
    staff = name == "staff"
    return await service.list_orders(show_prices=can_see_prices(name), staff_view=staff)


@router.get("/purchase-requests")
async def list_purchase_requests(
    service: PurchaseFlowServiceDep, session: PGSessionDep, user: CurrentUserDep
) -> list[dict]:
    name = await _purchase_role(session, user)
    await assert_tab_permission(session, user, "purchases", "edit")
    return await service.list_requests()


@router.post("/purchase-orders/{order_id}/attachments")
async def add_purchase_attachment(
    order_id: UUID,
    data: dict,
    service: PurchaseFlowServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> dict:
    await _purchase_role(session, user, "edit")
    return await service.add_attachment(order_id, data)


@router.delete("/purchase-orders/{order_id}/attachments/{link_id}")
async def remove_purchase_attachment(
    order_id: UUID,
    link_id: UUID,
    service: PurchaseFlowServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> dict:
    await _purchase_role(session, user, "edit")
    return await service.remove_attachment(order_id, link_id)


@router.post("/purchase-orders", status_code=status.HTTP_201_CREATED)
async def create_purchase_order(
    data: dict,
    service: PurchaseFlowServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> dict:
    await _purchase_role(session, user, "edit")
    return await service.create_order(data, user)


@router.patch("/purchase-orders/{order_id}")
async def update_purchase_order(
    order_id: UUID,
    data: PurchaseOrderUpdate,
    service: PurchaseFlowServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> dict:
    await _purchase_role(session, user, "edit")
    return await service.update_order(order_id, data, user)


@router.post("/purchase-orders/{order_id}/account")
async def account_purchase_materials(
    order_id: UUID,
    service: PurchaseFlowServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> dict:
    await _purchase_role(session, user, "edit")
    return await service.account_materials(order_id, user)


@router.post("/purchase-orders/{order_id}/restore")
async def restore_purchase_order(
    order_id: UUID,
    service: PurchaseFlowServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> dict:
    await _purchase_role(session, user, "edit")
    return await service.restore_order(order_id, user)


@router.post("/purchase-orders/{order_id}/payments")
async def add_purchase_payment(
    order_id: UUID,
    data: PaymentCreate,
    service: PurchaseFlowServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> dict:
    await _purchase_role(session, user)
    await assert_tab_permission(session, user, "accountant", "edit")
    return await service.add_payment(order_id, data, user)


@router.post("/purchase-orders/{order_id}/payments/{payment_id}/photo", status_code=status.HTTP_204_NO_CONTENT)
async def replace_purchase_payment_photo(
    order_id: UUID,
    payment_id: UUID,
    session: PGSessionDep,
    user: CurrentUserDep,
    attachments: AttachmentServiceDep,
    file: UploadFile = File(...),
) -> None:
    name = await _purchase_role(session, user)
    if not role_has(name, VIEW_FINANCIALS):
        forbid()
    payment = await session.get(PurchasePayment, payment_id)
    if payment is None or payment.purchase_order_id != order_id:
        raise HTTPException(status_code=404, detail="Payment not found")
    await attachments.replace_linked_photo(session, payment, file, user)


@router.post("/purchase-orders/{order_id}/inspect")
async def inspect_purchase_receipt(
    order_id: UUID,
    data: ReceiptInspect,
    service: PurchaseFlowServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> dict:
    await _purchase_role(session, user, "edit")
    return await service.inspect_receipt(order_id, data, user)


@router.post("/purchase-orders/{order_id}/arrived")
async def mark_purchase_arrived(
    order_id: UUID,
    data: dict,
    service: PurchaseFlowServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> dict:
    await _purchase_role(session, user, "edit")
    return await service.mark_arrived(order_id, data)


@router.post("/purchase-orders/{order_id}/verify")
async def verify_purchase_order(
    order_id: UUID,
    data: dict,
    service: PurchaseFlowServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> dict:
    await _purchase_role(session, user, "edit")
    return await service.verify(order_id, user, data.get("plate_mismatch_note"))
