"""Unit tests for password change flows across Admin, Dosen, and Mahasiswa."""

from unittest.mock import MagicMock

import pytest

from app.core.exceptions import BadRequestError
from app.schemas.admin_auth import AdminChangePasswordRequest
from app.schemas.auth import ChangePasswordRequest
from app.schemas.dosen import DosenChangePasswordRequest
from app.services.admin_auth_service import AdminAuthService
from app.services.auth_service import AuthService
from app.services.dosen_service import DosenService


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
