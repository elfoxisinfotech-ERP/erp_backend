from uuid import UUID

from fastapi import APIRouter, Response, status

from app.api.db_dependency import PGSessionDep
from app.api.dependencies import (
    AdminUserDep,
    CurrentUserDep,
    UserServiceDep,
    assert_any_tab_view,
    assert_tab_permission,
)
from app.api.routes.user.user_model import Role, User
from app.api.security.permissions import EDIT_INVENTORY, MANAGE_PURCHASING, MANAGE_SALES, forbid, role_has
from sqlmodel import select
from app.api.routes.user.user_schemas import (
    PasswordChangeRequest,
    ProfileUpdate,
    RoleCreate,
    RoleRead,
    RoleUpdate,
    UserCreate,
    UserRead,
    UserRemove,
    UserRemoveResult,
    UserUpdate,
)
from app.api.schemas.common import MessageResponse
from app.api.schemas.pagination import PaginatedResponse, PaginationDep
from app.api.security.cookies import clear_auth_cookies

router = APIRouter(tags=["users"])


@router.get("/roles", response_model=PaginatedResponse[RoleRead])
async def list_roles(
    service: UserServiceDep,
    pagination: PaginationDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> PaginatedResponse[RoleRead]:
    await assert_tab_permission(session, user, "users", "view")
    return await service.list_roles(pagination)


@router.post("/roles", response_model=RoleRead, status_code=status.HTTP_201_CREATED)
async def create_role(
    data: RoleCreate, service: UserServiceDep, _: AdminUserDep
) -> RoleRead:
    return await service.create_role(data)


@router.get("/roles/{role_id}", response_model=RoleRead)
async def get_role(role_id: UUID, service: UserServiceDep, _: AdminUserDep) -> RoleRead:
    return await service.get_role(role_id)


@router.patch("/roles/{role_id}", response_model=RoleRead)
async def update_role(
    role_id: UUID, data: RoleUpdate, service: UserServiceDep, _: AdminUserDep
) -> RoleRead:
    return await service.update_role(role_id, data)


@router.delete("/roles/{role_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_role(role_id: UUID, service: UserServiceDep, _: AdminUserDep) -> None:
    await service.delete_role(role_id)


@router.get("/users/me", response_model=UserRead)
async def get_me(user: CurrentUserDep, service: UserServiceDep) -> UserRead:
    return await service.get_user(user.id)


@router.patch("/users/me", response_model=UserRead)
async def update_me(
    data: ProfileUpdate, user: CurrentUserDep, service: UserServiceDep
) -> UserRead:
    return await service.update_profile(user, data)


@router.post("/users/me/password", response_model=MessageResponse)
async def change_password(
    data: PasswordChangeRequest,
    user: CurrentUserDep,
    service: UserServiceDep,
    response: Response,
) -> MessageResponse:
    result = await service.change_password(user, data)
    clear_auth_cookies(response)
    return result


@router.get("/users", response_model=PaginatedResponse[UserRead])
async def list_users(
    service: UserServiceDep,
    pagination: PaginationDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> PaginatedResponse[UserRead]:
    await assert_tab_permission(session, user, "users", "view")
    return await service.list_users(pagination)


@router.get("/users/options")
async def user_options(session: PGSessionDep, user: CurrentUserDep) -> list[dict]:
    await assert_any_tab_view(
        session,
        user,
        ("users", "sales", "purchases", "production", "materials", "products", "departments"),
    )
    rows = await session.scalars(select(User).order_by(User.first_name))
    return [
        {"id": row.id, "first_name": row.first_name, "last_name": row.last_name}
        for row in rows
    ]


@router.post("/users", response_model=UserRead, status_code=status.HTTP_201_CREATED)
async def create_user(
    data: UserCreate,
    service: UserServiceDep,
    session: PGSessionDep,
    actor: CurrentUserDep,
) -> UserRead:
    await assert_tab_permission(session, actor, "users", "edit")
    return await service.create_user(data, actor)


@router.post("/users/me/access-notice/ack", response_model=UserRead)
async def ack_access_notice(user: CurrentUserDep, service: UserServiceDep) -> UserRead:
    return await service.ack_access_notice(user)


@router.get("/users/{user_id}", response_model=UserRead)
async def get_user(
    user_id: UUID,
    service: UserServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> UserRead:
    await assert_tab_permission(session, user, "users", "view")
    return await service.get_user(user_id)


@router.patch("/users/{user_id}", response_model=UserRead)
async def update_user(
    user_id: UUID,
    data: UserUpdate,
    service: UserServiceDep,
    session: PGSessionDep,
    actor: CurrentUserDep,
) -> UserRead:
    await assert_tab_permission(session, actor, "users", "edit")
    return await service.update_user(user_id, data, actor)


@router.post("/users/{user_id}/remove", response_model=UserRemoveResult)
async def remove_user(
    user_id: UUID,
    data: UserRemove,
    service: UserServiceDep,
    session: PGSessionDep,
    actor: CurrentUserDep,
) -> UserRemoveResult:
    await assert_tab_permission(session, actor, "users", "edit")
    return await service.remove_user(user_id, actor, reason=data.reason, notify=True)


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(
    user_id: UUID,
    service: UserServiceDep,
    session: PGSessionDep,
    actor: CurrentUserDep,
) -> None:
    await assert_tab_permission(session, actor, "users", "edit")
    await service.delete_user(user_id, actor)
