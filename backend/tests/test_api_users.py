from __future__ import annotations

import pytest
from unittest.mock import AsyncMock, patch

from helpers import unique_hostname
from starlette.testclient import TestClient

from app.auth import can_access_panel
from app.models import User


def test_users_list_create_delete(client: TestClient, auth_headers: dict[str, str]):
    users = client.get("/api/v1/users", headers=auth_headers)
    assert users.status_code == 200
    assert any(u["username"] == "admin" for u in users.json())

    username = unique_hostname("user")
    created = client.post(
        "/api/v1/users",
        headers=auth_headers,
        json={
            "username": username,
            "password": "TestPass123!",
            "email": f"{username}@example.test",
            "is_superuser": False,
            "role": "observer",
        },
    )
    assert created.status_code == 200, created.text
    user_id = created.json()["id"]

    directory = client.get("/api/v1/users/directory", headers=auth_headers)
    assert directory.status_code == 200

    deleted = client.post(f"/api/v1/users/{user_id}/delete", headers=auth_headers)
    assert deleted.status_code == 200


def test_change_my_password(client: TestClient, auth_headers: dict[str, str]):
    bad = client.post(
        "/api/v1/users/me/change-password",
        headers=auth_headers,
        json={"current_password": "wrong", "new_password": "NewPass123"},
    )
    assert bad.status_code == 400

    ok = client.post(
        "/api/v1/users/me/change-password",
        headers=auth_headers,
        json={"current_password": "admin123", "new_password": "AdminNew123"},
    )
    assert ok.status_code == 200, ok.text

    login_new = client.post(
        "/api/v1/auth/login/json",
        json={"username": "admin", "password": "AdminNew123", "return_token": True},
    )
    assert login_new.status_code == 200, login_new.text

    restore = client.post(
        "/api/v1/users/me/change-password",
        headers={"Authorization": f"Bearer {login_new.json()['access_token']}"},
        json={"current_password": "AdminNew123", "new_password": "admin123"},
    )
    assert restore.status_code == 200


def test_admin_rename_service_account(client: TestClient, auth_headers: dict[str, str]):
    old_name = unique_hostname("rename-me")
    new_name = unique_hostname("renamed")
    created = client.post(
        "/api/v1/users",
        headers=auth_headers,
        json={
            "username": old_name,
            "password": "RenameMe1!",
            "is_superuser": False,
            "role": "observer",
        },
    )
    assert created.status_code == 200, created.text
    user_id = created.json()["id"]

    updated = client.patch(
        f"/api/v1/users/{user_id}",
        headers=auth_headers,
        json={"username": new_name, "full_name": "Renamed User"},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["username"] == new_name
    assert updated.json()["full_name"] == "Renamed User"

    login = client.post(
        "/api/v1/auth/login/json",
        json={"username": new_name, "password": "RenameMe1!", "return_token": True},
    )
    assert login.status_code == 200, login.text

    client.post(f"/api/v1/users/{user_id}/delete", headers=auth_headers)


def test_directory_users_have_no_panel_access():
    ldap_user = User(
        username="ldap.user",
        hashed_password="x",
        is_active=True,
        is_superuser=False,
        role="directory",
        is_ldap=True,
    )
    assert can_access_panel(ldap_user) is False

    service_user = User(
        username="admin",
        hashed_password="x",
        is_active=True,
        is_superuser=True,
        role="editor",
        is_ldap=False,
    )
    assert can_access_panel(service_user) is True


@pytest.mark.asyncio
async def test_authenticate_user_rejects_directory_account():
    from app.auth import authenticate_user

    ldap_user = User(
        username="ldap.user",
        hashed_password="x",
        is_active=True,
        is_superuser=False,
        role="directory",
        is_ldap=True,
    )
    with patch("app.auth.get_user_by_username", new=AsyncMock(return_value=ldap_user)):
        result = await authenticate_user(AsyncMock(), "ldap.user", "any-password")
    assert result is None


def test_users_ldap_status(client: TestClient, auth_headers: dict[str, str]):
    r = client.get("/api/v1/users/admin/ldap/status", headers=auth_headers)
    assert r.status_code == 200
    assert "configured" in r.json()


class _LdapAttr:
    def __init__(self, value):
        self.value = value


class _LdapEntry:
    def __init__(self, attrs: dict[str, str]):
        self._attrs = {k: _LdapAttr(v) for k, v in attrs.items()}
        self.entry_dn = "CN=test,DC=example,DC=local"

    def __contains__(self, key: str) -> bool:
        return key in self._attrs

    def __getitem__(self, key: str) -> _LdapAttr:
        return self._attrs[key]


class _FakeLdapConn:
    def __init__(self, entries: list[_LdapEntry]):
        self.entries = entries

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def search(self, **kwargs):
        return True


def _patch_ldap_sync(monkeypatch: pytest.MonkeyPatch, entries: list[_LdapEntry]):
    from app.ldap_config import EffectiveLdapConfig

    eff = EffectiveLdapConfig(
        enabled=True,
        allow_anonymous=True,
        uri="ldap://example.local",
        bind_dn="",
        bind_password="",
        user_search_base="DC=example,DC=local",
        user_filter="(&(objectClass=user)(objectCategory=person))",
        username_attr="sAMAccountName",
        display_name_attr="displayName",
        email_attr="mail",
        sync_limit=500,
    )

    async def fake_cfg(db):
        return eff, None

    monkeypatch.setattr("app.routers.users.get_effective_ldap_config", fake_cfg)
    monkeypatch.setattr("ldap3.Server", lambda *a, **k: object())
    monkeypatch.setattr("ldap3.Connection", lambda *a, **k: _FakeLdapConn(entries))


def test_ldap_sync_does_not_convert_local_admin(
    client: TestClient, auth_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
):
    """Domain user 'admin' must not wipe the local Corax bootstrap admin."""
    from app.config import settings

    new_ldap_user = unique_hostname("ldap-new")
    _patch_ldap_sync(
        monkeypatch,
        [
            _LdapEntry(
                {
                    "sAMAccountName": "admin",
                    "displayName": "AD Admin",
                    "mail": "admin@example.local",
                }
            ),
            _LdapEntry(
                {
                    "sAMAccountName": new_ldap_user,
                    "displayName": "LDAP New",
                    "mail": f"{new_ldap_user}@example.local",
                }
            ),
        ],
    )

    before = client.get("/api/v1/users", headers=auth_headers)
    assert before.status_code == 200
    admin_before = next(u for u in before.json() if u["username"].lower() == "admin")
    assert admin_before["is_ldap"] is False
    assert admin_before["is_superuser"] is True

    sync = client.post("/api/v1/users/admin/ldap/sync", headers=auth_headers)
    assert sync.status_code == 200, sync.text
    body = sync.json()
    assert body["collision_count"] >= 1
    assert any(name.lower() == "admin" for name in body["collision_usernames"])
    assert body["created_count"] >= 1
    assert any(
        e["username"] == new_ldap_user and e["created"] and e["one_time_password"]
        for e in body["entries"]
    )

    after = client.get("/api/v1/users", headers=auth_headers)
    assert after.status_code == 200
    admin_after = next(u for u in after.json() if u["username"].lower() == "admin")
    assert admin_after["is_ldap"] is False
    assert admin_after["is_superuser"] is True
    assert admin_after["role"] != "directory"

    password = (settings.bootstrap_admin_password or "admin123").strip()
    login = client.post(
        "/api/v1/auth/login/json",
        json={"username": "admin", "password": password, "return_token": True},
    )
    assert login.status_code == 200, login.text

    created_id = next(u["id"] for u in after.json() if u["username"] == new_ldap_user)
    client.post(f"/api/v1/users/{created_id}/delete", headers=auth_headers)


def test_ldap_sync_updates_existing_directory_only(
    client: TestClient, auth_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
):
    from app.auth import hash_password
    from app.database import AsyncSessionLocal

    username = unique_hostname("dir-user")

    async def _seed() -> int:
        async with AsyncSessionLocal() as db:
            row = User(
                username=username,
                email="old@example.local",
                full_name="Old Name",
                hashed_password=hash_password("unused-pass"),
                is_superuser=False,
                role="directory",
                is_active=True,
                is_ldap=True,
            )
            db.add(row)
            await db.commit()
            await db.refresh(row)
            return int(row.id)

    user_id = client.portal.call(_seed)

    _patch_ldap_sync(
        monkeypatch,
        [
            _LdapEntry(
                {
                    "sAMAccountName": username,
                    "displayName": "New Directory Name",
                    "mail": "new@example.local",
                }
            )
        ],
    )

    sync = client.post("/api/v1/users/admin/ldap/sync", headers=auth_headers)
    assert sync.status_code == 200, sync.text
    body = sync.json()
    assert body["created_count"] == 0
    assert body["collision_count"] == 0
    assert body["skipped_count"] == 1

    users = client.get("/api/v1/users", headers=auth_headers)
    row = next(u for u in users.json() if u["username"] == username)
    assert row["is_ldap"] is True
    assert row["role"] == "directory"
    assert row["full_name"] == "New Directory Name"
    assert row["email"] == "new@example.local"

    client.post(f"/api/v1/users/{user_id}/delete", headers=auth_headers)
