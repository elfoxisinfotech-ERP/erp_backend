from app.api.routes.user.user_model import User
from app.api.routes.user.user_schemas import UserRead
from app.api.security.permissions import access_notice_from_maps, effective_tab_permissions


def test_user_read_has_access_notice_field() -> None:
    assert "access_notice" in User.model_fields
    assert "access_notice" in UserRead.model_fields


def test_notice_lists_lost_view_and_lost_edit() -> None:
    before = effective_tab_permissions(None, "accountant")
    after = effective_tab_permissions(
        {
            "sales": {"view": False, "edit": False},
            "materials": {"view": True, "edit": False},
        },
        "accountant",
    )
    notice = access_notice_from_maps(before, after)
    assert notice is not None
    lost = {(row["tab"], row["lost"]) for row in notice["restricted"]}
    assert ("sales", "view") in lost
    assert ("materials", "edit") in lost
    available = {row["tab"] for row in notice["available"]}
    assert "materials" in available
    assert "sales" not in available


def test_same_map_writes_no_notice() -> None:
    current = effective_tab_permissions(None, "staff")
    assert access_notice_from_maps(current, current) is None
