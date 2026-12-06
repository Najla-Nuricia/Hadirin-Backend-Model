"""API tests for public lecturer registration and email availability check."""

from fastapi.testclient import TestClient

from app.api.deps import get_dosen_service
from app.services.dosen_service import DosenService

from .conftest import FakeAuthRepo, FakeDosenWriteRepo


class _AuthRepoWithLogin(FakeAuthRepo):
    def verify_credentials(self, email: str, password: str) -> str | None:
        cleaned = email.strip().lower()
        for item in self.created:
            if item["email"] == cleaned and item["password"] == password:
                return str(item["auth_user_id"])
        return None


def _setup_service(
    override,
    *,
    rows=None,
    fail_on_create: bool = False,
):
    dosen_repo = FakeDosenWriteRepo(rows=rows, fail_on_create=fail_on_create)
    auth_repo = _AuthRepoWithLogin()
    service = DosenService(dosen_repo=dosen_repo, auth_repo=auth_repo)
    override(get_dosen_service, lambda: service)
    return dosen_repo, auth_repo


def test_check_dosen_email_reports_availability(client: TestClient, override) -> None:
    _setup_service(
        override,
        rows=[{"nip": "198501012010121001", "nama": "Budi", "email": "budi@univ.ac.id"}],
    )

    res_taken = client.get("/auth/dosen/check-email", params={"email": "Budi@Univ.ac.id"})
    assert res_taken.status_code == 200
    assert res_taken.json() == {"email": "budi@univ.ac.id", "registered": True}

    res_free = client.get("/auth/dosen/check-email", params={"email": "baru@univ.ac.id"})
    assert res_free.status_code == 200
    assert res_free.json() == {"email": "baru@univ.ac.id", "registered": False}


def test_register_dosen_persists_to_database_and_allows_login(
    client: TestClient, override
) -> None:
    dosen_repo, auth_repo = _setup_service(override)

    response = client.post(
        "/auth/dosen/register",
        json={
            "nip": "1987012020150420",
            "nama": "Dra. Siti Rahmawati, M.Pd.",
            "email": "Siti.Rahmawati@Univ.ac.id",
            "password": "rahasia123",
        },
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["nip"] == "1987012020150420"
    assert body["staffId"] == "1987012020150420"
    assert body["fullName"] == "Dra. Siti Rahmawati, M.Pd."
    assert body["email"] == "siti.rahmawati@univ.ac.id"
    assert body["role"] == "Dosen"

    saved = dosen_repo.get_by_nip("1987012020150420")
    assert saved is not None
    assert saved["email"] == "siti.rahmawati@univ.ac.id"
    assert saved["auth_user_id"] == "auth-1"
    assert auth_repo.linked == [("auth-1", "1987012020150420")]

    login_res = client.post(
        "/auth/dosen/login",
        json={"email": "siti.rahmawati@univ.ac.id", "password": "rahasia123"},
    )
    assert login_res.status_code == 200, login_res.text
    assert login_res.json()["nip"] == "1987012020150420"


def test_register_dosen_rejects_duplicate_email_or_nip(
    client: TestClient, override
) -> None:
    _setup_service(
        override,
        rows=[
            {
                "nip": "1987012020150420",
                "nama": "Dra. Siti Rahmawati",
                "email": "siti@univ.ac.id",
            }
        ],
    )

    dup_nip = client.post(
        "/auth/dosen/register",
        json={
            "nip": "1987012020150420",
            "nama": "Dosen Lain",
            "email": "lain@univ.ac.id",
            "password": "rahasia123",
        },
    )
    assert dup_nip.status_code == 409

    dup_email = client.post(
        "/auth/dosen/register",
        json={
            "nip": "199001012020011001",
            "nama": "Dosen Lain",
            "email": "siti@univ.ac.id",
            "password": "rahasia123",
        },
    )
    assert dup_email.status_code == 409


def test_register_dosen_rolls_back_auth_user_when_db_insert_fails(
    client: TestClient, override
) -> None:
    _, auth_repo = _setup_service(override, fail_on_create=True)

    response = client.post(
        "/auth/dosen/register",
        json={
            "nip": "199001012020011001",
            "nama": "Dosen Gagal DB",
            "email": "gagal@univ.ac.id",
            "password": "rahasia123",
        },
    )

    assert response.status_code == 502
    assert auth_repo.deleted == ["auth-1"]
