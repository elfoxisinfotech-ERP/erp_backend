from typing import Any, Literal

from fastapi import HTTPException, status

MANAGE_ADMINS = "manage_admins"
MANAGE_STAFF_USERS = "manage_staff_users"
VIEW_FINANCIALS = "view_financials"
APPROVE_JOBS = "approve_jobs"
EDIT_INVENTORY = "edit_inventory"
VIEW_INVENTORY = "view_inventory"
VIEW_ASSIGNED_WORK = "view_assigned_work"
MANAGE_SALES = "manage_sales"
MANAGE_PURCHASING = "manage_purchasing"
VIEW_SUPPLIERS = "view_suppliers"
MANAGE_COMPANY = "manage_company"
VIEW_REPORTS = "view_reports"

_ALL = frozenset(
    {
        MANAGE_ADMINS,
        MANAGE_STAFF_USERS,
        VIEW_FINANCIALS,
        APPROVE_JOBS,
        EDIT_INVENTORY,
        VIEW_INVENTORY,
        VIEW_ASSIGNED_WORK,
        MANAGE_SALES,
        MANAGE_PURCHASING,
        VIEW_SUPPLIERS,
        MANAGE_COMPANY,
        VIEW_REPORTS,
    }
)

ROLE_CAPABILITIES: dict[str, frozenset[str]] = {
    "super_admin": _ALL,
    "admin": _ALL - {MANAGE_ADMINS},
    "accountant": frozenset(
        {
            APPROVE_JOBS,
            EDIT_INVENTORY,
            VIEW_INVENTORY,
            VIEW_ASSIGNED_WORK,
            MANAGE_SALES,
            MANAGE_PURCHASING,
            VIEW_SUPPLIERS,
            VIEW_REPORTS,
        }
    ),
    "staff": frozenset({VIEW_ASSIGNED_WORK, VIEW_INVENTORY}),
}

_PRIVILEGED_ROLES = frozenset({"super_admin", "admin"})


def role_has(role_name: str | None, capability: str) -> bool:
    if role_name is None:
        return False
    return capability in ROLE_CAPABILITIES.get(role_name, frozenset())


def can_see_prices(role_name: str | None) -> bool:
    return role_has(role_name, EDIT_INVENTORY) or role_has(role_name, VIEW_FINANCIALS)


def can_manage_role(actor_role: str | None, target_role: str) -> bool:
    if actor_role == "super_admin":
        return True
    if actor_role == "admin":
        return target_role not in _PRIVILEGED_ROLES
    return False


def forbid(detail: str = "You do not have access to this action") -> None:
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


# Sidebar tabs. Keys match the frontend registry.
TAB_PERMISSION_REGISTRY: dict[str, str] = {
    "dashboard": "Dashboard",
    "reports": "Analytics & Reports",
    "payments": "Payments",
    "production": "Production Floor",
    "staff": "Operator Station",
    "departments": "Departments",
    "products": "Products Catalog",
    "materials": "Raw Materials",
    "purchases": "Purchase Orders",
    "sales": "Sales",
    "dispatch": "Dispatch",
    "customers": "Customer Clients",
    "suppliers": "Supplier Vendors",
    "accountant": "Approval Queue",
    "activity": "Activity log",
    "users": "Personnel & Access",
    "settings": "Company Profile",
}

TabMode = Literal["view", "edit"]
TabMap = dict[str, dict[str, bool]]


def _tabs(**overrides: dict[str, bool]) -> TabMap:
    base = {key: {"view": False, "edit": False} for key in TAB_PERMISSION_REGISTRY}
    for key, value in overrides.items():
        base[key] = {"view": bool(value.get("view")), "edit": bool(value.get("edit"))}
    return base


def _open(*keys: str, edit: bool = True) -> dict[str, dict[str, bool]]:
    return {key: {"view": True, "edit": edit} for key in keys}


_ADMIN_TABS = tuple(key for key in TAB_PERMISSION_REGISTRY if key != "staff")
_ACCOUNTANT_TABS = (
    "dashboard",
    "reports",
    "payments",
    "production",
    "departments",
    "products",
    "materials",
    "purchases",
    "sales",
    "dispatch",
    "customers",
    "suppliers",
    "accountant",
    "activity",
)
_STAFF_VIEW = ("dashboard", "production", "staff", "products", "materials", "purchases")
_STAFF_EDIT = ("production", "staff")

DEFAULT_ROLE_TAB_PERMISSIONS: dict[str, TabMap] = {
    "super_admin": _tabs(**_open(*_ADMIN_TABS)),
    "admin": _tabs(**_open(*_ADMIN_TABS)),
    "accountant": _tabs(**_open(*_ACCOUNTANT_TABS)),
    "staff": _tabs(**{**_open(*_STAFF_VIEW, edit=False), **_open(*_STAFF_EDIT, edit=True)}),
}


def validate_tab_permissions(raw: Any) -> TabMap | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="tab_permissions must be an object")
    if "sales_dispatch" in raw:
        raw = dict(raw)
        raw.setdefault("sales", raw["sales_dispatch"])
        raw.setdefault("dispatch", raw["sales_dispatch"])
        raw.pop("sales_dispatch", None)
    unknown = [key for key in raw if key not in TAB_PERMISSION_REGISTRY]
    if unknown:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown tab key: {unknown[0]}",
        )
    cleaned: TabMap = {}
    for key, value in raw.items():
        if not isinstance(value, dict):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Tab {key} must include view and edit",
            )
        view = bool(value.get("view"))
        edit = bool(value.get("edit"))
        if edit:
            view = True
        if not view:
            edit = False
        cleaned[key] = {"view": view, "edit": edit}
    return cleaned


def effective_tab_permissions(stored: Any, role_name: str | None) -> TabMap:
    defaults = DEFAULT_ROLE_TAB_PERMISSIONS.get(role_name or "", _tabs())
    resolved = {key: dict(value) for key, value in defaults.items()}
    if isinstance(stored, dict):
        custom = validate_tab_permissions(stored) or {}
        for key, value in custom.items():
            resolved[key] = value
        if "dispatch" not in custom:
            source = custom.get("sales") or custom.get("sales_dispatch")
            if source:
                resolved["dispatch"] = dict(source)
        if "sales" not in custom and custom.get("sales_dispatch"):
            resolved["sales"] = dict(custom["sales_dispatch"])
        for key in TAB_PERMISSION_REGISTRY:
            resolved.setdefault(key, {"view": False, "edit": False})
    if role_name == "super_admin":
        resolved["users"] = {"view": True, "edit": True}
    return resolved


def tab_allows(permissions: TabMap, tab_key: str, mode: TabMode = "view") -> bool:
    entry = permissions.get(tab_key) or {}
    if mode == "edit":
        return bool(entry.get("edit"))
    return bool(entry.get("view"))


def access_notice_from_maps(before: TabMap, after: TabMap) -> dict | None:
    restricted: list[dict[str, str]] = []
    available: list[dict[str, object]] = []
    changed = False
    for key, label in TAB_PERMISSION_REGISTRY.items():
        old = before.get(key) or {"view": False, "edit": False}
        new = after.get(key) or {"view": False, "edit": False}
        if bool(old.get("view")) != bool(new.get("view")) or bool(old.get("edit")) != bool(new.get("edit")):
            changed = True
        if old.get("view") and not new.get("view"):
            restricted.append({"tab": key, "label": label, "lost": "view"})
        elif old.get("edit") and new.get("view") and not new.get("edit"):
            restricted.append({"tab": key, "label": label, "lost": "edit"})
        if new.get("view"):
            available.append(
                {
                    "tab": key,
                    "label": label,
                    "view": True,
                    "edit": bool(new.get("edit")),
                }
            )
    if not changed:
        return None
    return {"restricted": restricted, "available": available}


def any_tab_view(permissions: TabMap, keys: tuple[str, ...]) -> bool:
    return any(tab_allows(permissions, key, "view") for key in keys)
