from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.config import auth_settings, db_settings
from main import app


def _csrf(client: TestClient) -> dict[str, str]:
    token = client.cookies.get("csrf_token")
    assert token
    return {"x-csrf-token": token}


def _login(client: TestClient, email: str, password: str) -> dict:
    response = client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return response.json()


async def _scalar(sql: str, params: dict | None = None):
    engine = create_async_engine(
        db_settings.POSTGRES_URL,
        poolclass=NullPool,
        connect_args={
            "ssl": db_settings.POSTGRES_SSL,
            "statement_cache_size": 0,
            "prepared_statement_cache_size": 0,
        },
    )
    try:
        async with engine.connect() as conn:
            result = await conn.execute(text(sql), params or {})
            return result.scalar()
    finally:
        await engine.dispose()


def test_legacy_null_super_admin_and_restricted_tabs() -> None:
    password = f"Tmp-{uuid4().hex[:12]}"
    email = f"tab-http-{uuid4().hex[:10]}@example.invalid"
    created_id = None
    with TestClient(app) as client:
        me = _login(client, auth_settings.SUPER_ADMIN_EMAIL, auth_settings.SUPER_ADMIN_PASSWORD)
        assert me["tab_permissions"] is None
        assert me["effective_tab_permissions"]["users"]["edit"] is True
        profile = client.get("/api/users/me")
        assert profile.status_code == 200
        assert profile.json()["effective_tab_permissions"]["materials"]["view"] is True

        roles = client.get("/api/roles?page=1&page_size=100")
        assert roles.status_code == 200
        accountant_id = next(row["id"] for row in roles.json()["items"] if row["role_name"] == "accountant")
        created = client.post(
            "/api/users",
            headers=_csrf(client),
            json={
                "first_name": "Tab",
                "last_name": "Check",
                "email": email,
                "password": password,
                "role_id": accountant_id,
            },
        )
        assert created.status_code == 201, created.text
        created_id = created.json()["id"]
        try:
            unknown = client.patch(
                f"/api/users/{created_id}",
                headers=_csrf(client),
                json={"tab_permissions": {"not_a_tab": {"view": True, "edit": False}}},
            )
            assert unknown.status_code == 400

            saved = client.patch(
                f"/api/users/{created_id}",
                headers=_csrf(client),
                json={
                    "tab_permissions": {
                        "dashboard": {"view": True, "edit": False},
                        "materials": {"view": True, "edit": False},
                        "sales": {"view": False, "edit": False},
                        "users": {"view": False, "edit": False},
                        "settings": {"view": False, "edit": False},
                    }
                },
            )
            assert saved.status_code == 200, saved.text

            client.post("/api/auth/logout", headers=_csrf(client))
            restricted = _login(client, email, password)
            assert restricted["effective_tab_permissions"]["materials"]["view"] is True
            assert restricted["effective_tab_permissions"]["materials"]["edit"] is False
            materials = client.get("/api/raw-materials/?page=1&page_size=5")
            assert materials.status_code == 200
            assert client.get("/api/dashboard").status_code == 200
            denied_sales = client.get("/api/sales/?page=1&page_size=5")
            assert denied_sales.status_code == 403
            denied_users = client.get("/api/users?page=1&page_size=5")
            assert denied_users.status_code == 403
            sample = materials.json()["items"][0]
            write = client.post(
                "/api/raw-materials/",
                headers=_csrf(client),
                json={
                    "name": "Should not save",
                    "quantity": "0",
                    "measurement_unit_id": sample["measurement_unit_id"],
                    "category_id": sample["category_id"],
                },
            )
            assert write.status_code == 403
        finally:
            client.post("/api/auth/logout", headers=_csrf(client))
            _login(client, auth_settings.SUPER_ADMIN_EMAIL, auth_settings.SUPER_ADMIN_PASSWORD)
            if created_id:
                removed = client.request(
                    "DELETE",
                    f"/api/users/{created_id}",
                    headers=_csrf(client),
                )
                assert removed.status_code in {204, 404}


def test_parts_filter_and_ledger_match_movements() -> None:
    import asyncio

    with TestClient(app) as client:
        _login(client, auth_settings.SUPER_ADMIN_EMAIL, auth_settings.SUPER_ADMIN_PASSWORD)
        parts = client.get("/api/raw-materials/?page=1&page_size=100&item_class=PART")
        assert parts.status_code == 200
        items = parts.json()["items"]
        assert items
        assert all(row["item_class"] == "PART" for row in items)
        raw = client.get("/api/raw-materials/?page=1&page_size=100&item_class=RAW_MATERIAL")
        assert raw.status_code == 200
        assert all(row["item_class"] == "RAW_MATERIAL" for row in raw.json()["items"])

        item_id = items[0]["id"]
        ledger = client.get(f"/api/raw-materials/{item_id}/ledger?limit=50&offset=0")
        assert ledger.status_code == 200
        body = ledger.json()
        counted = asyncio.run(
            _scalar(
                "SELECT count(*) FROM inventory_movements WHERE raw_material_id = :item_id",
                {"item_id": item_id},
            )
        )
        assert body["total_entries"] == int(counted or 0)
        dates = [row["date"] for row in body["entries"]]
        assert dates == sorted(dates, reverse=True)
        assert body["stock_by_location"][0]["location_name"] == "Plant"
