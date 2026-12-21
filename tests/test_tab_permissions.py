from fastapi import HTTPException

from app.api.security.permissions import (
    DEFAULT_ROLE_TAB_PERMISSIONS,
    effective_tab_permissions,
    tab_allows,
    validate_tab_permissions,
)


def test_null_permissions_follow_the_role() -> None:
    admin = effective_tab_permissions(None, "admin")
    staff = effective_tab_permissions(None, "staff")
    super_admin = effective_tab_permissions(None, "super_admin")
    assert tab_allows(admin, "users", "edit")
    assert not tab_allows(admin, "staff", "view")
    assert tab_allows(staff, "materials", "view")
    assert not tab_allows(staff, "materials", "edit")
    assert tab_allows(staff, "production", "edit")
    assert tab_allows(super_admin, "users", "edit")
    assert DEFAULT_ROLE_TAB_PERMISSIONS["accountant"]["sales"]["view"] is True
    assert DEFAULT_ROLE_TAB_PERMISSIONS["accountant"]["users"]["view"] is False


def test_custom_permissions_override_the_role() -> None:
    stored = {
        "materials": {"view": True, "edit": False},
        "sales": {"view": False, "edit": False},
    }
    resolved = effective_tab_permissions(stored, "accountant")
    assert tab_allows(resolved, "materials", "view")
    assert not tab_allows(resolved, "materials", "edit")
    assert not tab_allows(resolved, "sales", "view")
    assert tab_allows(resolved, "purchases", "view")


def test_super_admin_keeps_personnel_access() -> None:
    stored = {"users": {"view": False, "edit": False}, "materials": {"view": True, "edit": True}}
    resolved = effective_tab_permissions(stored, "super_admin")
    assert tab_allows(resolved, "users", "view")
    assert tab_allows(resolved, "users", "edit")


def test_unknown_tab_key_is_rejected() -> None:
    try:
        validate_tab_permissions({"not_a_tab": {"view": True, "edit": False}})
    except HTTPException as exc:
        assert exc.status_code == 400
        assert "Unknown tab key" in str(exc.detail)
    else:
        raise AssertionError("unknown tab key should fail")


def test_edit_turns_view_on() -> None:
    cleaned = validate_tab_permissions({"materials": {"view": False, "edit": True}})
    assert cleaned is not None
    assert cleaned["materials"] == {"view": True, "edit": True}
