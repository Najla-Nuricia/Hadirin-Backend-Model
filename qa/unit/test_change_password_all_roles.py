"""Unit and HTTP route tests for password change flows across Admin, Dosen, and Mahasiswa."""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import jwt
import pytest
from fastapi.testclient import TestClient

from app.api.deps import (
    get_admin_auth_service,
    get_auth_service,
    get_dosen_repository,
    get_dosen_service,
    get_mahasiswa_repository,
    get_settings,
)
from app.core.config import Settings
from app.core.exceptions import (
    BadRequestError,
    ExternalServiceError,
    NotFoundError,
)
from app.core.security import create_access_token
from app.main import create_app
from app.schemas.admin_auth import AdminChangePasswordRequest
from app.schemas.auth import ChangePasswordRequest
from app.schemas.dosen import DosenChangePasswordRequest
from app.services.admin_auth_service import AdminAuthService
from app.services.auth_service import AuthService
from app.services.dosen_service import DosenService


def _test_settings() -> Settings:
    return Settings(
        supabase_url="https://example.supabase.co",
        supabase_service_key="service-role-key",
        jwt_secret_key="test-secret-key-32-chars-long-12345",
        admin_username="adminhadirin",
        admin_email="admin@hadirin.polinema.ac.id",
    )


class _InMemoryAuthRepo:
    """In-memory Supabase Auth double verifying email/password and updating passwords."""

    def __init__(self, users: dict[str, tuple[str, str]]) -> None:
        # email -> (auth_user_id, password)
        self.users = dict(users)

    def verify_credentials(self, email: str, password: str) -> str | None:
        entry = self.users.get(email.strip().lower())
        if entry and entry[1] == password:
            return entry[0]
        return None

    def update_auth_password(self, auth_user_id: str, new_password: str) -> None:
        for email, (uid, _old_pw) in list(self.users.items()):
            if uid == auth_user_id:
                self.users[email] = (uid, new_password)
                return
        raise ExternalServiceError("User tidak ditemukan di Auth.")


# ── Service-level Positive, Negative, and Edge Cases ────────────────────────


def test_admin_change_password_success_and_wrong_current() -> None:
    auth_repo = MagicMock()
    auth_repo.verify_credentials.side_effect = (
        lambda email, pw: "uid-admin" if pw == "admin123" else None
    )
    admin_repo = MagicMock()
    admin_repo.get_by_auth_user_id.return_value = {
        "email": "admin@hadirin.polinema.ac.id",
        "auth_user_id": "uid-admin",
    }
    service = AdminAuthService(
        auth_repo=auth_repo,
        admin_repo=admin_repo,
        settings=MagicMock(admin_email="admin@hadirin.polinema.ac.id"),
    )

    result = service.change_password(
        {"auth_user_id": "uid-admin"},
        AdminChangePasswordRequest(
            current_password="admin123",
            new_password="newpassword123",
            confirm_password="newpassword123",
        ),
    )

    assert "berhasil" in result.message.lower()
    auth_repo.update_auth_password.assert_called_once_with(
        "uid-admin", "newpassword123"
    )

    with pytest.raises(BadRequestError, match="tidak sesuai"):
        service.change_password(
            {"auth_user_id": "uid-admin"},
            AdminChangePasswordRequest(
                current_password="wrong-password",
                new_password="newpassword123",
                confirm_password="newpassword123",
            ),
        )


def test_admin_change_password_negative_and_edge_cases() -> None:
    auth_repo = MagicMock()
    admin_repo = MagicMock()
    admin_repo.get_by_auth_user_id.return_value = None
    admin_repo.list_all.return_value = []
    service = AdminAuthService(
        auth_repo=auth_repo,
        admin_repo=admin_repo,
        settings=_test_settings(),
    )

    # Confirm password tidak cocok -> ditolak sebelum verify_credentials.
    with pytest.raises(BadRequestError, match="tidak cocok"):
        service.change_password(
            {"auth_user_id": "uid-admin"},
            AdminChangePasswordRequest(
                current_password="admin123",
                new_password="newpassword123",
                confirm_password="different123",
            ),
        )
    auth_repo.verify_credentials.assert_not_called()

    # Password baru sama dengan lama -> ditolak sebelum verify_credentials.
    with pytest.raises(BadRequestError, match="tidak boleh sama"):
        service.change_password(
            {"auth_user_id": "uid-admin"},
            AdminChangePasswordRequest(
                current_password="admin123",
                new_password="admin123",
                confirm_password="admin123",
            ),
        )
    auth_repo.verify_credentials.assert_not_called()

    # Tanpa auth_user_id di JWT dan tabel admin kosong -> NotFoundError.
    with pytest.raises(NotFoundError, match="admin"):
        service.change_password(
            {"auth_user_id": ""},
            AdminChangePasswordRequest(
                current_password="admin123",
                new_password="newpassword123",
            ),
        )

    # Edge case: password panjang 100 karakter (> 72 byte bcrypt) & confirm_password None tetap sukses.
    long_pw = "A" * 100
    auth_repo.verify_credentials.return_value = "uid-admin"
    res = service.change_password(
        {"auth_user_id": "uid-admin"},
        AdminChangePasswordRequest(
            current_password="admin123",
            new_password=long_pw,
            confirm_password=None,
        ),
    )
    assert "berhasil" in res.message.lower()
    auth_repo.verify_credentials.assert_called_once_with(
        "admin@hadirin.polinema.ac.id", "admin123"
    )
    auth_repo.update_auth_password.assert_called_once_with("uid-admin", long_pw)


def test_dosen_change_password_success_and_wrong_current() -> None:
    auth_repo = MagicMock()
    auth_repo.verify_credentials.side_effect = (
        lambda email, pw: "uid-dosen" if pw == "dosen123" else None
    )
    service = DosenService(
        dosen_repo=MagicMock(),
        auth_repo=auth_repo,
        settings=MagicMock(),
    )

    result = service.change_password(
        {"email": "dosen@polinema.ac.id", "auth_user_id": "uid-dosen"},
        DosenChangePasswordRequest(
            current_password="dosen123",
            new_password="newpassword123",
            confirm_password="newpassword123",
        ),
    )

    assert "berhasil" in result.message.lower()
    auth_repo.update_auth_password.assert_called_once_with(
        "uid-dosen", "newpassword123"
    )

    with pytest.raises(BadRequestError, match="tidak sesuai"):
        service.change_password(
            {"email": "dosen@polinema.ac.id", "auth_user_id": "uid-dosen"},
            DosenChangePasswordRequest(
                current_password="wrong-password",
                new_password="newpassword123",
                confirm_password="newpassword123",
            ),
        )


def test_dosen_change_password_negative_and_edge_cases() -> None:
    # auth_repo None -> ExternalServiceError.
    no_auth_service = DosenService(
        dosen_repo=MagicMock(), auth_repo=None, settings=_test_settings()
    )
    with pytest.raises(ExternalServiceError):
        no_auth_service.change_password(
            {"email": "dosen@polinema.ac.id", "auth_user_id": "uid-dosen"},
            DosenChangePasswordRequest(
                current_password="dosen123",
                new_password="newpassword123",
            ),
        )

    auth_repo = MagicMock()
    service = DosenService(
        dosen_repo=MagicMock(), auth_repo=auth_repo, settings=_test_settings()
    )

    # Konfirmasi tidak cocok.
    with pytest.raises(BadRequestError, match="tidak cocok"):
        service.change_password(
            {"email": "dosen@polinema.ac.id", "auth_user_id": "uid-dosen"},
            DosenChangePasswordRequest(
                current_password="dosen123",
                new_password="newpassword123",
                confirm_password="mismatch123",
            ),
        )

    # Password baru sama dengan saat ini.
    with pytest.raises(BadRequestError, match="tidak boleh sama"):
        service.change_password(
            {"email": "dosen@polinema.ac.id", "auth_user_id": "uid-dosen"},
            DosenChangePasswordRequest(
                current_password="dosen123",
                new_password="dosen123",
            ),
        )

    # Akun dosen belum terhubung ke Supabase Auth (email atau auth_user_id kosong).
    for incomplete in [
        {"email": "", "auth_user_id": "uid-dosen"},
        {"email": "dosen@polinema.ac.id", "auth_user_id": ""},
    ]:
        with pytest.raises(NotFoundError, match="Supabase Auth"):
            service.change_password(
                incomplete,
                DosenChangePasswordRequest(
                    current_password="dosen123",
                    new_password="newpassword123",
                ),
            )

    # Edge case: password 90 karakter (> 72 byte bcrypt) sukses tanpa crash.
    long_pw = "D" * 90
    auth_repo.verify_credentials.return_value = "uid-dosen"
    res = service.change_password(
        {"email": "dosen@polinema.ac.id", "auth_user_id": "uid-dosen"},
        DosenChangePasswordRequest(
            current_password="dosen123",
            new_password=long_pw,
        ),
    )
    assert "berhasil" in res.message.lower()
    auth_repo.update_auth_password.assert_called_once_with("uid-dosen", long_pw)


def test_mahasiswa_change_password_success_and_wrong_current() -> None:
    auth_repo = MagicMock()
    auth_repo.verify_credentials.side_effect = (
        lambda email, pw: "uid-mhs"
        if email == "2341720001@student.hadirin.local" and pw == "mhs12345"
        else None
    )
    mahasiswa_repo = MagicMock()
    mahasiswa_repo.get_by_nim.return_value = {
        "nim": "2341720001",
        "email": None,
        "auth_user_id": "uid-mhs",
    }
    settings = MagicMock()
    settings.synthetic_email_for_nim.side_effect = (
        lambda nim: f"{nim}@student.hadirin.local"
    )
    service = AuthService(
        auth_repo=auth_repo,
        mahasiswa_repo=mahasiswa_repo,
        whitelist_nim_repo=MagicMock(),
        foto_wajah_repo=MagicMock(),
        settings=settings,
    )

    result = service.change_password(
        "2341720001",
        ChangePasswordRequest(
            current_password="mhs12345",
            new_password="newpassword123",
            confirm_password="newpassword123",
        ),
    )

    assert "berhasil" in result.message.lower()
    auth_repo.update_auth_password.assert_called_once_with(
        "uid-mhs", "newpassword123"
    )

    with pytest.raises(BadRequestError, match="tidak sesuai"):
        service.change_password(
            "2341720001",
            ChangePasswordRequest(
                current_password="wrong-password",
                new_password="newpassword123",
                confirm_password="newpassword123",
            ),
        )


def test_mahasiswa_change_password_negative_and_edge_cases() -> None:
    auth_repo = MagicMock()
    mahasiswa_repo = MagicMock()
    service = AuthService(
        auth_repo=auth_repo,
        mahasiswa_repo=mahasiswa_repo,
        whitelist_nim_repo=MagicMock(),
        foto_wajah_repo=MagicMock(),
        settings=_test_settings(),
    )

    # Konfirmasi tidak cocok & password baru sama.
    with pytest.raises(BadRequestError, match="tidak cocok"):
        service.change_password(
            "2341720001",
            ChangePasswordRequest(
                current_password="mhs12345",
                new_password="newpassword123",
                confirm_password="otherpassword",
            ),
        )
    with pytest.raises(BadRequestError, match="tidak boleh sama"):
        service.change_password(
            "2341720001",
            ChangePasswordRequest(
                current_password="mhs12345",
                new_password="mhs12345",
            ),
        )

    # Mahasiswa tidak ditemukan atau tanpa auth_user_id -> NotFoundError.
    for row in [None, {"nim": "2341720001", "email": None, "auth_user_id": None}]:
        mahasiswa_repo.get_by_nim.return_value = row
        with pytest.raises(NotFoundError):
            service.change_password(
                "2341720001",
                ChangePasswordRequest(
                    current_password="mhs12345",
                    new_password="newpassword123",
                ),
            )

    # Edge case: mahasiswa dengan email asli memakai email asli (bukan sintetik) + password > 72 byte.
    mahasiswa_repo.get_by_nim.return_value = {
        "nim": "2341720001",
        "email": "budi@student.polinema.ac.id",
        "auth_user_id": "uid-mhs",
    }
    auth_repo.verify_credentials.return_value = "uid-mhs"
    long_pw = "M" * 80
    res = service.change_password(
        "2341720001",
        ChangePasswordRequest(current_password="mhs12345", new_password=long_pw),
    )
    assert "berhasil" in res.message.lower()
    auth_repo.verify_credentials.assert_called_once_with(
        "budi@student.polinema.ac.id", "mhs12345"
    )
    auth_repo.update_auth_password.assert_called_once_with("uid-mhs", long_pw)


# ── HTTP Route-level, JWT Auth, and Cross-Role Isolation Tests ──────────────


def _build_route_client() -> tuple[TestClient, _InMemoryAuthRepo, Settings]:
    settings = _test_settings()
    auth_repo = _InMemoryAuthRepo(
        {
            "admin@hadirin.polinema.ac.id": ("uid-admin", "admin123"),
            "dosen@polinema.ac.id": ("uid-dosen", "dosen123"),
            "2341720001@hadirin.local": ("uid-mhs", "mhs12345"),
        }
    )

    admin_repo = MagicMock()
    admin_repo.get_by_auth_user_id.return_value = {
        "email": "admin@hadirin.polinema.ac.id",
        "auth_user_id": "uid-admin",
    }
    dosen_repo = MagicMock()
    dosen_repo.get_by_nip.side_effect = lambda nip: (
        {
            "nip": "198501012010121001",
            "nama": "Budi Santoso",
            "email": "dosen@polinema.ac.id",
            "auth_user_id": "uid-dosen",
        }
        if nip == "198501012010121001"
        else None
    )
    mahasiswa_repo = MagicMock()
    mahasiswa_repo.get_by_nim.side_effect = lambda nim: (
        {
            "nim": "2341720001",
            "nama_lengkap": "Mahasiswa Uji",
            "email": None,
            "auth_user_id": "uid-mhs",
        }
        if nim == "2341720001"
        else None
    )

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_dosen_repository] = lambda: dosen_repo
    app.dependency_overrides[get_mahasiswa_repository] = lambda: mahasiswa_repo
    app.dependency_overrides[get_admin_auth_service] = lambda: AdminAuthService(
        auth_repo=auth_repo, admin_repo=admin_repo, settings=settings
    )
    app.dependency_overrides[get_dosen_service] = lambda: DosenService(
        dosen_repo=dosen_repo, auth_repo=auth_repo, settings=settings
    )
    app.dependency_overrides[get_auth_service] = lambda: AuthService(
        auth_repo=auth_repo,
        mahasiswa_repo=mahasiswa_repo,
        whitelist_nim_repo=MagicMock(),
        foto_wajah_repo=MagicMock(),
        settings=settings,
    )
    return TestClient(app), auth_repo, settings


@pytest.mark.parametrize(
    ("role", "subject", "auth_uid", "email", "endpoint", "old_pw", "new_pw"),
    [
        (
            "admin",
            "adminhadirin",
            "uid-admin",
            "admin@hadirin.polinema.ac.id",
            "/auth/admin/change-password",
            "admin123",
            "adminBaru99",
        ),
        (
            "dosen",
            "198501012010121001",
            "uid-dosen",
            "dosen@polinema.ac.id",
            "/auth/dosen/change-password",
            "dosen123",
            "dosenBaru99",
        ),
        (
            "mahasiswa",
            "2341720001",
            "uid-mhs",
            "2341720001@hadirin.local",
            "/auth/change-password",
            "mhs12345",
            "mhsBaru99",
        ),
        (
            "mahasiswa",
            "2341720001",
            "uid-mhs",
            "2341720001@hadirin.local",
            "/mahasiswa/me/password",
            "mhs12345",
            "mhsBaru99",
        ),
    ],
)
def test_http_change_password_positive_and_validation_all_roles(
    role: str,
    subject: str,
    auth_uid: str,
    email: str,
    endpoint: str,
    old_pw: str,
    new_pw: str,
) -> None:
    client, auth_repo, settings = _build_route_client()
    token = create_access_token(
        subject=subject,
        role=role,
        extra_claims={"auth_user_id": auth_uid},
        settings=settings,
    )
    headers = {"Authorization": f"Bearer {token}"}

    # Negatif: tanpa token -> 401.
    no_auth = client.put(
        endpoint,
        json={"current_password": old_pw, "new_password": new_pw},
    )
    assert no_auth.status_code == 401

    # Negatif: password baru terlalu pendek (< 6 karakter) -> 422.
    too_short = client.put(
        endpoint,
        headers=headers,
        json={"current_password": old_pw, "new_password": "12345"},
    )
    assert too_short.status_code == 422

    # Negatif: password saat ini salah -> 400.
    wrong_pw = client.put(
        endpoint,
        headers=headers,
        json={
            "current_password": "salah-total",
            "new_password": new_pw,
            "confirm_password": new_pw,
        },
    )
    assert wrong_pw.status_code == 400
    assert "tidak sesuai" in wrong_pw.json()["detail"].lower()

    # Positif: camelCase alias diterima -> 200 dan password lama tidak berlaku lagi.
    ok = client.put(
        endpoint,
        headers=headers,
        json={
            "oldPassword": old_pw,
            "newPassword": new_pw,
            "confirmPassword": new_pw,
        },
    )
    assert ok.status_code == 200
    assert "berhasil" in ok.json()["message"].lower()
    assert auth_repo.verify_credentials(email, old_pw) is None
    assert auth_repo.verify_credentials(email, new_pw) == auth_uid


def test_http_change_password_rejects_expired_and_cross_role_tokens() -> None:
    client, _auth_repo, settings = _build_route_client()

    admin_token = create_access_token("adminhadirin", role="admin", settings=settings)
    dosen_token = create_access_token("198501012010121001", role="dosen", settings=settings)
    mhs_token = create_access_token("2341720001", role="mahasiswa", settings=settings)

    expired_token = jwt.encode(
        {
            "sub": "198501012010121001",
            "role": "dosen",
            "type": "access",
            "exp": int((datetime.now(timezone.utc) - timedelta(minutes=5)).timestamp()),
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )

    body = {
        "current_password": "passwordLama1",
        "new_password": "passwordBaru1",
        "confirm_password": "passwordBaru1",
    }

    # Token expired ditolak 401.
    assert (
        client.put(
            "/auth/dosen/change-password",
            headers={"Authorization": f"Bearer {expired_token}"},
            json=body,
        ).status_code
        == 401
    )

    # Isolasi antar role: token role lain tidak boleh mengganti password role berbeda.
    cross_role_cases = [
        (mhs_token, "/auth/admin/change-password", 403),
        (dosen_token, "/auth/admin/change-password", 403),
        (mhs_token, "/auth/dosen/change-password", 403),
        (admin_token, "/auth/dosen/change-password", 401),
        (dosen_token, "/auth/change-password", 401),
        (admin_token, "/auth/change-password", 401),
    ]
    for token, endpoint, expected_status in cross_role_cases:
        res = client.put(
            endpoint,
            headers={"Authorization": f"Bearer {token}"},
            json=body,
        )
        assert res.status_code == expected_status, (
            f"Expected {expected_status} for {endpoint}, got {res.status_code}"
        )
