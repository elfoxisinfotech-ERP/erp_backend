from uuid import uuid4

from fastapi.testclient import TestClient

from app.config import auth_settings
from main import app
from tests.test_tab_http import _csrf, _login


def test_access_change_notice_appears_on_next_login_and_clears_on_ack() -> None:
    password = f"Tmp-{uuid4().hex[:12]}"
    email = f"notice-{uuid4().hex[:10]}@example.invalid"
    created_id = None
    with TestClient(app) as admin:
        _login(admin, auth_settings.SUPER_ADMIN_EMAIL, auth_settings.SUPER_ADMIN_PASSWORD)
        roles = admin.get("/api/roles?page=1&page_size=100")
        accountant_id = next(row["id"] for row in roles.json()["items"] if row["role_name"] == "accountant")
        created = admin.post(
            "/api/users",
            headers=_csrf(admin),
            json={
                "first_name": "Notice",
                "last_name": "Check",
                "email": email,
                "password": password,
                "role_id": accountant_id,
            },
        )
        assert created.status_code == 201, created.text
        created_id = created.json()["id"]
        try:
            with TestClient(app) as member:
                first = _login(member, email, password)
                assert first.get("access_notice") in (None, {})
            saved = admin.patch(
                f"/api/users/{created_id}",
                headers=_csrf(admin),
                json={
                    "tab_permissions": {
                        "dashboard": {"view": True, "edit": False},
                        "materials": {"view": True, "edit": False},
                        "sales": {"view": False, "edit": False},
                    }
                },
            )
            assert saved.status_code == 200, saved.text
            with TestClient(app) as member:
                again = _login(member, email, password)
                notice = again["access_notice"]
                assert notice is not None
                lost = {(row["tab"], row["lost"]) for row in notice["restricted"]}
                assert ("sales", "view") in lost
                me = member.get("/api/users/me")
                assert me.json()["access_notice"]["restricted"]
                ack = member.post("/api/users/me/access-notice/ack", headers=_csrf(member))
                assert ack.status_code == 200, ack.text
                assert ack.json()["access_notice"] is None
                cleared = member.get("/api/users/me")
                assert cleared.json()["access_notice"] is None
        finally:
            admin.post(
                f"/api/users/{created_id}/remove",
                headers=_csrf(admin),
                json={"reason": "access notice test cleanup"},
            )
